from __future__ import annotations

import contextlib
import io
import json
from pathlib import Path
import tempfile
import unittest

import yaml

from scripts.docs import page_moves as moves


REPO_ROOT = Path(__file__).resolve().parents[2]


def write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


class PageMovesTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory(dir=REPO_ROOT, prefix=".page-moves-test-")
        self.root = Path(self.temp.name)
        self.docs = self.root / "docs"
        write(self.docs / "index.md", "# Home\n\nSee [overview](overview.md) and [setup](guide/setup.md#steps).\n")
        write(self.docs / "overview.md", "# Project Overview\n\nNext: [setup](guide/setup.md).\n")
        write(self.docs / "guide" / "overview.md", "---\ndescription: Guide\n---\n# Guide Overview\n\n[Back](../overview.md)\n")
        write(
            self.docs / "guide" / "setup.md",
            "# Setup\n\n[Top](../index.md) ![diagram](../img/flow.png) [ref][r]\n\n"
            "`[code](../overview.md)`\n\n```text\n[fenced](../overview.md)\n```\n\n"
            "[`Overview.load()`](../overview.md) uses inline code in its link text.\n\n"
            "[missing](../absent.md) <a href=\"../overview.md\">html</a>\n\n[r]: ../overview.md\n",
        )
        write(self.docs / "guide" / "RunBook.md", "# RunBook\n")
        write(self.docs / "img" / "flow.png", "png")

    def tearDown(self) -> None:
        self.temp.cleanup()

    def mapping(self, **values: object) -> moves.Mapping:
        path = self.root / "mapping.yml"
        path.write_text(yaml.safe_dump(values), encoding="utf-8")
        return moves.read_mapping(path)

    def test_plan_rewrites_links_for_moved_pages_and_moved_targets_only(self) -> None:
        mapping = self.mapping(moved_pages={"overview.md": "01-overview.md", "guide/setup.md": "guide/01-setup.md"})
        plan = moves.plan_moves(self.docs, mapping)

        self.assertEqual(plan.errors, [])
        self.assertIn("[overview](01-overview.md)", plan.contents["index.md"])
        self.assertIn("[setup](guide/01-setup.md#steps)", plan.contents["index.md"])
        setup = plan.contents["guide/setup.md"]
        self.assertIn("[Top](../index.md)", setup)
        self.assertIn('<a href="../01-overview.md">', setup)
        self.assertIn("[r]: ../01-overview.md", setup)
        self.assertIn("`[code](../overview.md)`", setup)
        self.assertIn("[fenced](../overview.md)", setup)
        self.assertIn("[`Overview.load()`](../01-overview.md)", setup)
        kinds = sorted((issue.kind, issue.target) for issue in plan.issues)
        self.assertEqual(kinds, [("already-broken", "../absent.md")])

    def test_moves_into_another_folder_rewrite_the_moved_pages_own_links(self) -> None:
        mapping = self.mapping(moved_pages={"guide/setup.md": "01-setup.md"})
        setup = moves.plan_moves(self.docs, mapping).contents["guide/setup.md"]
        self.assertIn("[Top](index.md)", setup)
        self.assertIn("![diagram](img/flow.png)", setup)

    def test_validation_rejects_missing_sources_collisions_and_repeated_orders(self) -> None:
        write(self.docs / "guide" / "01-existing.md", "# Existing\n")
        mapping = self.mapping(
            moved_pages={"absent.md": "02-absent.md", "guide/setup.md": "guide/01-existing.md", "overview.md": "guide/01-existing.md"},
            titles={"nowhere.md": "Nowhere"},
            folders={"guide": {"order": 1}, "img": {"order": 1}, "renamed": {"label": "X"}},
        )
        errors = moves.plan_moves(self.docs, mapping).errors
        joined = "\n".join(errors)
        self.assertIn("absent.md does not exist", joined)
        self.assertIn("would overwrite an existing page", joined)
        self.assertIn("target of more than one page", joined)
        self.assertIn("titles: nowhere.md", joined)
        self.assertIn("folders: renamed is not an existing folder", joined)
        self.assertIn("repeats sibling folder", joined)

    def test_folder_order_must_not_repeat_a_sibling_page_number(self) -> None:
        mapping = self.mapping(moved_pages={"overview.md": "01-overview.md"}, folders={"guide": {"order": 1}})
        self.assertTrue(any("repeats a sibling page number" in error for error in moves.plan_moves(self.docs, mapping).errors))

    def test_read_mapping_accepts_quoted_numeric_folder_order(self) -> None:
        mapping = self.mapping(folders={"guide": {"order": "2.5"}})

        self.assertEqual(mapping.folders["guide"]["order"], "2.5")
        self.assertEqual(moves.plan_moves(self.docs, mapping).errors, [])

        with self.assertRaisesRegex(ValueError, "folders.guide.order must be a number"):
            self.mapping(folders={"guide": {"order": "two"}})

        with self.assertRaisesRegex(ValueError, "folders.guide.order must be a number"):
            self.mapping(folders={"guide": {"order": True}})

    def test_apply_moves_retitles_writes_metadata_and_redirects_preserving_crlf(self) -> None:
        (self.docs / "overview.md").write_bytes(b"# Project Overview\r\n\r\nNext: [setup](guide/setup.md).\r\n")
        mapping_path = self.root / "mapping.yml"
        mapping_path.write_text(
            yaml.safe_dump({
                "moved_pages": {"overview.md": "01-overview.md", "guide/overview.md": "guide/00-overview.md"},
                "titles": {"01-overview.md": "Overview", "guide/00-overview.md": "Overview"},
                "folders": {"guide": {"label": "User Guide", "order": 2}},
            }),
            encoding="utf-8",
        )
        redirects = self.root / "mkdocs" / "page-redirects.yml"
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            code = moves.main(["apply", "--mapping", str(mapping_path), "--docs-dir", str(self.docs), "--redirects-file", str(redirects)])

        self.assertEqual(code, 0, output.getvalue())
        self.assertFalse((self.docs / "overview.md").exists())
        self.assertEqual(
            (self.docs / "01-overview.md").read_bytes(),
            b"---\r\ntitle: \"Overview\"\r\n---\r\n# Project Overview\r\n\r\nNext: [setup](guide/setup.md).\r\n",
        )
        self.assertEqual(
            (self.docs / "guide" / "00-overview.md").read_text(encoding="utf-8"),
            "---\ntitle: \"Overview\"\ndescription: Guide\n---\n# Guide Overview\n\n[Back](../01-overview.md)\n",
        )
        self.assertEqual(yaml.safe_load((self.docs / "guide" / "metadata.yml").read_text(encoding="utf-8")), {"label": "User Guide", "order": 2})
        self.assertEqual(
            yaml.safe_load(redirects.read_text(encoding="utf-8")),
            {"moved_pages": {"overview.md": "01-overview.md", "guide/overview.md": "guide/00-overview.md"}},
        )
        self.assertTrue(
            redirects.read_text(encoding="utf-8").startswith(
                "# Maintained by page_moves.py apply, which merges each mapping into this register.\n"
            )
        )

    def test_write_redirects_preserves_entries_and_repoints_chained_destinations(self) -> None:
        redirects = self.root / "page-redirects.yml"
        redirects.write_text(
            "moved_pages:\n"
            "  legacy.md: old.md\n"
            "  retained.md: archive.md\n"
            "  old.md: superseded.md\n",
            encoding="utf-8",
        )

        moves.write_redirects(
            redirects,
            {"old.md": "new.md", "new.md": "current.md"},
        )

        self.assertEqual(
            yaml.safe_load(redirects.read_text(encoding="utf-8")),
            {
                "moved_pages": {
                    "legacy.md": "new.md",
                    "retained.md": "archive.md",
                    "old.md": "new.md",
                    "new.md": "current.md",
                }
            },
        )

    def test_apply_refuses_a_mapping_with_errors(self) -> None:
        mapping_path = self.root / "mapping.yml"
        mapping_path.write_text(yaml.safe_dump({"moved_pages": {"absent.md": "01-absent.md"}}), encoding="utf-8")
        with contextlib.redirect_stdout(io.StringIO()):
            code = moves.main(["apply", "--mapping", str(mapping_path), "--docs-dir", str(self.docs), "--redirects-file", str(self.root / "r.yml")])
        self.assertEqual(code, 1)
        self.assertFalse((self.root / "r.yml").exists())

    def test_draft_follows_hand_order_labels_and_numbering_rules(self) -> None:
        hand_nav = [
            {"Home": "index.md"},
            {"Overview": "overview.md"},
            {"Guide": [
                {"Overview": "guide/overview.md"},
                {"Run Book": "guide/RunBook.md"},
                {"Setup": "guide/setup.md"},
            ]},
        ]
        draft, notes = moves.draft_mapping(hand_nav, self.docs)

        self.assertEqual(notes, [])
        self.assertEqual(draft["moved_pages"], {
            "overview.md": "01-overview.md",
            "guide/overview.md": "guide/00-overview.md",
            "guide/RunBook.md": "guide/01-run-book.md",
            "guide/setup.md": "guide/02-setup.md",
        })
        self.assertEqual(draft["titles"], {"01-overview.md": "Overview", "guide/00-overview.md": "Overview", "guide/01-run-book.md": "Run Book"})
        self.assertEqual(draft["folders"], {"guide": {"label": "Guide", "order": 2}})

    def test_draft_places_a_folder_between_pages_with_a_fractional_order(self) -> None:
        write(self.docs / "guide" / "steps" / "first.md", "# First\n")
        write(self.docs / "guide" / "steps" / "second.md", "# Second\n")
        hand_nav = [{"Guide": [
            {"Overview": "guide/overview.md"},
            {"Setup": "guide/setup.md"},
            {"Steps": [{"First": "guide/steps/first.md"}, {"Second": "guide/steps/second.md"}]},
            {"RunBook": "guide/RunBook.md"},
        ]}]
        draft, _ = moves.draft_mapping(hand_nav, self.docs)
        self.assertEqual(draft["folders"]["guide/steps"], {"label": "Steps", "order": 1.5})
        self.assertEqual(draft["moved_pages"]["guide/RunBook.md"], "guide/02-run-book.md")

    def test_kebab_keeps_digit_runs_with_their_acronym(self) -> None:
        self.assertEqual(moves._kebab("M1MNormalizer"), "m1m-normalizer")
        self.assertEqual(moves._kebab("CMTCN12Normalizer"), "cmtcn12-normalizer")
        self.assertEqual(moves._kebab("ArcGuardNormalizer"), "arc-guard-normalizer")

    def test_plan_json_reports_counts(self) -> None:
        mapping_path = self.root / "mapping.yml"
        mapping_path.write_text(yaml.safe_dump({"moved_pages": {"overview.md": "01-overview.md"}}), encoding="utf-8")
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            code = moves.main(["plan", "--mapping", str(mapping_path), "--docs-dir", str(self.docs), "--format", "json"])
        report = json.loads(output.getvalue())
        self.assertEqual((code, report["applied"], report["moves"]), (0, False, 1))
        self.assertTrue((self.docs / "overview.md").exists())


if __name__ == "__main__":
    unittest.main()
