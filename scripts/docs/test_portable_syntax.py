from __future__ import annotations

import contextlib
import io
import json
from pathlib import Path
import tempfile
import unittest

from scripts.docs import portable_syntax as syntax


REPO_ROOT = Path(__file__).resolve().parents[2]

try:
    import markdown_callouts  # noqa: F401

    HAS_CALLOUTS = True
except ImportError:
    HAS_CALLOUTS = False


class PortableSyntaxScanTests(unittest.TestCase):
    def test_scan_counts_each_kind_outside_code_only(self) -> None:
        text = (
            "---\ntitle: \"!!! note in front matter\"\n---\n"
            "# Page\n\n"
            "!!! note \"Title\"\n    Body.\n\n"
            "??? tip\n    Hidden.\n\n"
            "| Control | :material-check-circle: Addressed |\n\n"
            "=== \"Tab\"\n\n"
            "--8<-- \"snippet.md\"\n\n"
            "Hello {{ name }} and [button](x.md){ .md-button }\n\n"
            "Inline `!!! note` and `:material-check-circle:` stay code.\n\n"
            "```text\n!!! warning \"in a fence\"\n:material-alert-circle:\n```\n\n"
            "<!--\n!!! danger \"in a comment\"\n-->\n"
        )
        counts = {kind: 0 for kind in syntax.KINDS}
        for finding in syntax.scan_text(text, "page.md"):
            counts[finding.kind] += 1
        self.assertEqual(
            counts,
            {"admonition": 1, "collapsible": 1, "icon": 1, "tabs": 1, "snippet": 1, "jinja": 1, "attr-list": 1},
        )

    def test_portable_constructs_are_not_findings(self) -> None:
        text = (
            "> [!NOTE]\n> Alert.\n\n"
            "<details markdown=\"1\">\n<summary>More</summary>\n\nBody.\n\n</details>\n\n"
            "Some <mark>marked</mark> text, a time 10:30:00 and an emoji \u2705.\n\n"
            "```mermaid\nflowchart LR\n  a --> b\n```\n"
        )
        self.assertEqual(syntax.scan_text(text), [])


class PortableSyntaxConvertTests(unittest.TestCase):
    def test_titled_and_untitled_admonitions_become_github_alerts(self) -> None:
        text = (
            "Intro.\n\n"
            "!!! warning \"Legacy scheme\"\n    First line\n    continues.\n\n    Second paragraph.\n\n"
            "!!! info\n    Untitled body.\n\n"
            "!!! danger \"Danger\"\n    Title equal to the type is dropped.\n\n"
            "Outro.\n"
        )
        result = syntax.convert_text(text)
        self.assertEqual(
            result.text,
            "Intro.\n\n"
            "> [!WARNING]\n> **Legacy scheme**\n>\n> First line\n> continues.\n>\n> Second paragraph.\n\n"
            "> [!NOTE]\n> Untitled body.\n\n"
            "> [!CAUTION]\n> Title equal to the type is dropped.\n\n"
            "Outro.\n",
        )
        self.assertEqual(result.converted["admonition"], 3)

    def test_type_mapping_follows_the_contract(self) -> None:
        for kind, alert in (("note", "NOTE"), ("info", "NOTE"), ("tip", "TIP"), ("warning", "WARNING"),
                            ("danger", "CAUTION"), ("important", "IMPORTANT")):
            with self.subTest(kind=kind):
                self.assertTrue(syntax.convert_text(f"!!! {kind}\n    Body.\n").text.startswith(f"> [!{alert}]\n"))

    def test_indented_admonition_keeps_its_list_item_and_nested_blocks_convert(self) -> None:
        text = (
            "1. Step:\n\n"
            "   !!! warning \"Excluded\"\n       The file is ignored.\n\n"
            "       !!! tip\n           Nested tip.\n\n"
            "       ```bash\n       echo hi\n       ```\n\n"
            "2. Next step.\n"
        )
        self.assertEqual(
            syntax.convert_text(text).text,
            "1. Step:\n\n"
            "   > [!WARNING]\n   > **Excluded**\n   >\n   > The file is ignored.\n   >\n"
            "   > > [!TIP]\n   > > Nested tip.\n   >\n"
            "   > ```bash\n   > echo hi\n   > ```\n\n"
            "2. Next step.\n",
        )

    def test_collapsible_admonitions_become_details_with_a_blank_line_after_summary(self) -> None:
        result = syntax.convert_text("??? note \"More <detail>\"\n    Hidden body.\n\n???+ tip\n    Open body.\n")
        self.assertEqual(
            result.text,
            "<details markdown=\"1\">\n<summary>More &lt;detail&gt;</summary>\n\nHidden body.\n\n</details>\n\n"
            "<details markdown=\"1\" open>\n<summary>Tip</summary>\n\nOpen body.\n\n</details>\n",
        )
        self.assertEqual(result.converted["collapsible"], 2)

    def test_known_icons_become_emoji_and_unknown_ones_remain_findings(self) -> None:
        text = "| :material-check-circle: Addressed | :material-alert-circle: Partial | :material-minus-circle: Not | :material-rocket: |\n"
        result = syntax.convert_text(text)
        self.assertEqual(result.text, "| \u2705 Addressed | \u26a0\ufe0f Partial | \u2796 Not | :material-rocket: |\n")
        self.assertEqual([finding.text for finding in syntax.scan_text(result.text)], [":material-rocket:"])

    def test_unknown_admonition_type_is_left_for_the_table_to_be_extended(self) -> None:
        text = "!!! example \"Sample\"\n    Body.\n"
        self.assertEqual(syntax.convert_text(text).text, text)
        self.assertEqual(syntax.scan_text(text)[0].kind, "admonition")

    def test_code_front_matter_and_comments_are_never_changed(self) -> None:
        text = (
            "---\ntitle: \":material-check-circle:\"\n---\n"
            "```text\n!!! note\n    stays\n:material-check-circle:\n```\n\n"
            "Inline `:material-check-circle:`.\n\n<!-- :material-check-circle: -->\n"
        )
        self.assertEqual(syntax.convert_text(text).text, text)

    def test_a_blank_line_separates_the_block_from_following_text(self) -> None:
        self.assertEqual(syntax.convert_text("!!! note\n    Body.\nNext.\n").text, "> [!NOTE]\n> Body.\n\nNext.\n")

    def test_conversion_is_idempotent(self) -> None:
        once = syntax.convert_text("!!! tip \"T\"\n    Body :material-check-circle:.\n").text
        self.assertEqual(syntax.convert_text(once).text, once)

    @unittest.skipUnless(HAS_CALLOUTS, "markdown-callouts is not installed")
    def test_converted_alert_renders_through_github_callouts(self) -> None:
        import markdown

        converted = syntax.convert_text("!!! warning \"Title\"\n    Body.\n\n    ```bash\n    echo hi\n    ```\n").text
        rendered = markdown.markdown(converted, extensions=["github-callouts", "fenced_code"])
        self.assertIn('<div class="admonition warning">', rendered)
        self.assertIn("<p><strong>Title</strong></p>", rendered)
        self.assertIn("<code", rendered)


class PortableSyntaxCliTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory(dir=REPO_ROOT, prefix=".portable-syntax-test-")
        self.docs = Path(self.temp.name) / "docs"
        (self.docs / "section").mkdir(parents=True)

    def tearDown(self) -> None:
        self.temp.cleanup()

    def run_cli(self, *arguments: str) -> tuple[int, str]:
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            code = syntax.main(list(arguments))
        return code, output.getvalue()

    def test_convert_is_a_dry_run_until_write_and_preserves_crlf_and_bom(self) -> None:
        page = self.docs / "section" / "page.md"
        original = b"\xef\xbb\xbf# Page\r\n\r\n!!! note \"N\"\r\n    Body.\r\n"
        page.write_bytes(original)

        code, _ = self.run_cli("scan", str(self.docs))
        self.assertEqual(code, 1)
        code, printed = self.run_cli("convert", str(self.docs))
        self.assertEqual((code, page.read_bytes()), (0, original))
        self.assertIn("WOULD CONVERT section/page.md", printed)

        code, printed = self.run_cli("convert", str(self.docs), "--write", "--format", "json")
        summary = json.loads(printed)
        self.assertEqual((code, summary["converted"]["admonition"], summary["changed_files"]), (0, 1, ["section/page.md"]))
        self.assertEqual(page.read_bytes(), b"\xef\xbb\xbf# Page\r\n\r\n> [!NOTE]\r\n> **N**\r\n>\r\n> Body.\r\n")
        self.assertEqual(self.run_cli("scan", str(self.docs))[0], 0)

    def test_missing_root_is_an_input_error(self) -> None:
        with contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(syntax.main(["scan", str(self.docs / "absent")]), 2)


if __name__ == "__main__":
    unittest.main()
