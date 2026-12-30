from __future__ import annotations

import contextlib
import hashlib
import io
import json
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import patch

import yaml
from markdown import Markdown

from scripts.docs import mkdocs_smartdocs_nav as nav


REPO_ROOT = Path(__file__).resolve().parents[2]
TEMPLATE_PATH = (
    REPO_ROOT
    / ".github"
    / "templates"
    / "10.20-app-documentation"
    / "30.10-doc-mkdocs-site.template.yml"
)
HOOK_PATH = REPO_ROOT / "scripts" / "docs" / "mkdocs_smartdocs_nav.py"


def write_page(path: Path, title: str, frontmatter: str = "") -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        f'---\ntitle: "{title}"\n{frontmatter}---\n# {title}\n',
        encoding="utf-8",
    )


def write_companion(public: Path, title: str = "Internal fixture") -> Path:
    companion = public.with_name(public.stem + ".internal.md")
    write_page(
        companion,
        title,
        f"companion_of: {public.name}\nclassification: internal\npublish: false\n"
        "search:\n  exclude: true\n",
    )
    return companion


class SmartDocsNavigationTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory(dir=REPO_ROOT, prefix=".mkdocs-smartdocs-nav-test-")
        self.root = Path(self.temp.name)
        self.docs = self.root / "docs"
        self.docs.mkdir()

    def tearDown(self) -> None:
        self.temp.cleanup()

    def test_folder_metadata_accepts_quoted_numeric_order_and_rejects_other_values(self) -> None:
        folder = self.docs / "chapter"
        folder.mkdir()
        metadata = folder / "metadata.yml"
        metadata.write_text('order: "2.5"\n', encoding="utf-8")

        self.assertEqual(nav._read_folder_metadata(folder).order, 2.5)

        metadata.write_text('order: "two"\n', encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "order must be numeric"):
            nav._read_folder_metadata(folder)

        metadata.write_text("order: true\n", encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "order must be numeric"):
            nav._read_folder_metadata(folder)

    def test_quoted_true_hides_folder_and_quoted_false_keeps_it_visible(self) -> None:
        folder = self.docs / "chapter"
        folder.mkdir()
        metadata = folder / "metadata.yml"
        metadata.write_text('hidden: "true"\n', encoding="utf-8")
        write_page(folder / "article.md", "Article")

        self.assertEqual(nav._navigation_menu(self.docs), [])

        metadata.write_text('hidden: "false"\n', encoding="utf-8")
        self.assertFalse(nav._read_folder_metadata(folder).hidden)

    def test_quoted_non_boolean_hidden_value_is_rejected(self) -> None:
        folder = self.docs / "chapter"
        folder.mkdir()
        (folder / "metadata.yml").write_text('hidden: "yes"\n', encoding="utf-8")

        with self.assertRaisesRegex(ValueError, "hidden must be a boolean"):
            nav._read_folder_metadata(folder)

    def test_requirement_facts_are_a_scoped_paragraph_not_a_list(self) -> None:
        page = SimpleNamespace(
            meta={"requirement_identity": "fixture/requirement"},
            file=SimpleNamespace(src_uri="fixture.md"),
        )
        markdown = (
            "# Requirement\n\n"
            "**Category:** Access  \n"
            "**Requirement type:** Component requirement  \n"
            "**Applicability:** Applicable  \n"
            "**Status:** Needs evidence  \n"
            "**Source locator:** Workbook row 7.\n\n"
            "## Content\n\n- Ordinary content list.\n"
        )
        rendered = Markdown(extensions=["toc"]).convert(markdown)
        styled = nav.on_page_content(rendered, page)
        self.assertIn('<p class="requirement-facts"><strong>Category:</strong>', styled)
        self.assertIn('class="requirement-title"', styled)
        self.assertEqual(styled.count("<br"), 4)
        self.assertNotIn("<ul", styled.split("<h2", 1)[0])
        self.assertIn("<ul>\n<li>Ordinary content list.</li>\n</ul>", styled)
        self.assertEqual(nav.on_page_content(styled, page), styled)

    def test_requirement_facts_list_is_rejected_but_other_pages_are_unchanged(self) -> None:
        rendered = "<h1>Title</h1>\n<ul><li>Ordinary list</li></ul>"
        page = SimpleNamespace(
            meta={"requirement_identity": "fixture/requirement"},
            file=SimpleNamespace(src_uri="fixture.md"),
        )
        with self.assertRaisesRegex(ValueError, "unbulleted facts paragraph"):
            nav.on_page_content(rendered, page)
        page.meta = {}
        self.assertEqual(nav.on_page_content(rendered, page), rendered)

    def test_dates_are_newest_first_at_root_and_inside_sections(self) -> None:
        write_page(self.docs / "20261015-old.md", "Old update")
        write_page(self.docs / "20261018-new.md", "New update")
        write_page(self.docs / "20261016-older-section" / "article.md", "Older section")
        write_page(self.docs / "20261019-newer-section" / "article.md", "Newer section")
        write_page(self.docs / "updates" / "20261014-old.md", "Old nested update")
        write_page(self.docs / "updates" / "20261019-new.md", "New nested update")

        menu = nav._navigation_menu(self.docs)

        root_labels = [next(iter(item)) for item in menu]
        self.assertLess(
            root_labels.index("20261019 - Newer section"),
            root_labels.index("New update"),
        )
        self.assertLess(
            root_labels.index("New update"),
            root_labels.index("20261016 - Older section"),
        )
        self.assertLess(
            root_labels.index("20261016 - Older section"),
            root_labels.index("Old update"),
        )
        update_entry = next(item for item in menu if "Updates" in item)
        update_children = update_entry["Updates"]
        self.assertEqual(
            [next(iter(item)) for item in update_children],
            ["New nested update", "Old nested update"],
        )

    def test_page_hidden_is_ignored_by_menu_but_reported_by_check(self) -> None:
        article = self.docs / "chapter" / "article.md"
        write_page(article, "Visible by shared rules", "hidden: true\n")

        menu = nav._navigation_menu(self.docs)
        errors, _, _, _ = nav._check_storage(self.docs, None)

        self.assertEqual(menu, [{"Visible by shared rules": "chapter/article.md"}])
        self.assertTrue(any(item.category == "visibility" and item.path.endswith("article.md") for item in errors))

    def test_moved_pages_are_unlisted_but_keep_their_addresses(self) -> None:
        write_page(self.docs / "old.md", "Moved: Old root", "legacy_mode: moved\n")
        write_page(self.docs / "chapter" / "01-current.md", "Current")
        write_page(self.docs / "chapter" / "02-old.md", "Moved: Old nested", "legacy_mode: moved\n")
        write_page(self.docs / "retired" / "01-old.md", "Moved: Old only", "legacy_mode: moved\n")

        menu = nav._navigation_menu(self.docs)

        self.assertEqual(menu, [{"Chapter": [{"Current": "chapter/01-current.md"}]}])
        for path in ("old.md", "chapter/02-old.md", "retired/01-old.md"):
            self.assertFalse(nav._read_article(self.docs / path, self.docs).hidden)
            self.assertTrue((self.docs / path).is_file())

    def test_moved_single_article_falls_back_to_current_index(self) -> None:
        write_page(self.docs / "chapter" / "01-old.md", "Moved: Old", "legacy_mode: moved\n")
        write_page(self.docs / "chapter" / "index.md", "Current index")

        self.assertEqual(
            nav._navigation_menu(self.docs),
            [{"Current index": "chapter/index.md"}],
        )

    def test_unpublished_root_requires_folder_hidden_metadata(self) -> None:
        write_page(self.docs / "draft-root" / "draft.md", "Draft", "draft: true\n")

        errors, _, _, _ = nav._check_storage(self.docs, None)

        self.assertTrue(
            any(
                item.category == "visibility"
                and "declare hidden: true" in item.message
                for item in errors
            )
        )

    def test_check_reports_invalid_frontmatter_and_prints_menu_without_aborting(self) -> None:
        (self.docs / "broken.md").write_text("---\ntitle: [unterminated\n---\n# Broken\n", encoding="utf-8")
        write_page(self.docs / "good.md", "Good page")
        output = io.StringIO()

        with contextlib.redirect_stdout(output):
            status = nav.main(["check", "--docs-dir", str(self.docs)])

        self.assertEqual(status, 1)
        self.assertIn("ERROR [metadata] broken.md:", output.getvalue())
        self.assertIn('"Good page": "good.md"', output.getvalue())

    def test_hidden_root_prunes_malformed_pages_and_nested_metadata(self) -> None:
        hidden = self.docs / "unpublished"
        (hidden / "nested").mkdir(parents=True)
        (hidden / "metadata.yml").write_text("hidden: true\n", encoding="utf-8")
        (hidden / "broken.plan.md").write_text(
            "---\ntitle: [unterminated\n---\n# Unpublished\n",
            encoding="utf-8",
        )
        (hidden / "nested" / "metadata.yml").write_text("- invalid mapping\n", encoding="utf-8")

        errors, debts, warnings, hidden_roots = nav._check_storage(self.docs, None)

        self.assertEqual(errors, [])
        self.assertEqual(debts, [])
        self.assertEqual(warnings, [])
        self.assertEqual(hidden_roots, [hidden])

    def test_emoji_icons_are_reported_as_violations_and_css_catalog_is_supported(self) -> None:
        (self.docs / "chapter").mkdir()
        (self.docs / "chapter" / "metadata.yml").write_text('icon: "🚀"\n', encoding="utf-8")
        write_page(self.docs / "chapter" / "article.md", "Article")

        errors, _, _, _ = nav._check_storage(self.docs, None)
        self.assertTrue(any(item.category == "icon" for item in errors))

        css = self.root / "bootstrap-icons.css"
        css.write_text(".bi-diagram-3::before { content: '\\f000'; }\n", encoding="utf-8")
        self.assertEqual(nav._load_icon_names(css), {"diagram-3"})

    def test_overview_index_sitting_beside_content_is_blocking(self) -> None:
        write_page(self.docs / "chapter" / "index.md", "Chapter overview")
        write_page(self.docs / "chapter" / "article.md", "Article")

        errors, debts, _, _ = nav._check_storage(self.docs, None)

        self.assertEqual([item.category for item in errors], ["overview-index"])
        self.assertEqual(debts, [])

    def test_cli_requires_explicit_documentation_root(self) -> None:
        with self.assertRaises(SystemExit) as raised:
            nav.main(["print"])

        self.assertEqual(raised.exception.code, 2)

    def test_section_and_root_redirects_use_relative_first_page_urls(self) -> None:
        write_page(self.docs / "01-section" / "01-first.md", "First page")
        write_page(self.docs / "01-section" / "02-second.md", "Second page")
        write_page(self.docs / "hidden-section" / "nested" / "01-hidden.md", "Hidden page")
        (self.docs / "hidden-section" / "metadata.yml").write_text("hidden: true\n", encoding="utf-8")
        write_page(self.docs / "with-index" / "index.md", "Existing section index")
        write_page(self.docs / "with-index" / "article.md", "Section article")
        menu = nav._navigation_menu(self.docs)
        site_dir = self.root / "site"
        existing_index = site_dir / "with-index" / "index.html"
        existing_index.parent.mkdir(parents=True)
        existing_index.write_text("existing generated index", encoding="utf-8")
        config = SimpleNamespace(
            docs_dir=self.docs,
            site_dir=site_dir,
            site_name="Fixture docs",
            nav=menu,
            use_directory_urls=True,
        )

        with patch.object(nav, "_exclude_spec", None):
            nav.on_post_build(config)

        root_html = (site_dir / "index.html").read_text(encoding="utf-8")
        section_html = (site_dir / "01-section" / "index.html").read_text(encoding="utf-8")
        self.assertIn('href="01-section/01-first/"', root_html)
        self.assertIn('href="01-first/"', section_html)
        self.assertFalse((site_dir / "hidden-section" / "index.html").exists())
        self.assertFalse((site_dir / "hidden-section" / "nested" / "index.html").exists())
        self.assertEqual(existing_index.read_text(encoding="utf-8"), "existing generated index")

    def test_declared_page_redirects_are_written_before_section_redirects(self) -> None:
        write_page(self.docs / "guide" / "00-overview.md", "Guide overview")
        write_page(self.docs / "guide" / "01-setup.md", "Setup")
        write_page(self.docs / "guide" / "steps" / "01-first.md", "First")
        write_page(self.docs / "guide" / "steps" / "02-second.md", "Second")
        site_dir = self.root / "site"
        config = SimpleNamespace(
            docs_dir=self.docs,
            site_dir=site_dir,
            site_name="Fixture docs",
            nav=nav._navigation_menu(self.docs),
            use_directory_urls=True,
        )
        redirects = {"guide/overview.md": "guide/00-overview.md", "guide/steps.md": "guide/01-setup.md"}

        with patch.object(nav, "_exclude_spec", None), patch.object(nav, "_page_redirects", redirects):
            nav.on_post_build(config)

        self.assertIn('href="../00-overview/"', (site_dir / "guide" / "overview" / "index.html").read_text(encoding="utf-8"))
        self.assertIn('href="../01-setup/"', (site_dir / "guide" / "steps" / "index.html").read_text(encoding="utf-8"))

        flat_site = self.root / "flat-site"
        config.site_dir = flat_site
        config.use_directory_urls = False
        with patch.object(nav, "_exclude_spec", None), patch.object(nav, "_page_redirects", redirects):
            nav.on_post_build(config)
        self.assertIn('href="00-overview.html"', (flat_site / "guide" / "overview.html").read_text(encoding="utf-8"))

    def test_moved_addresses_show_a_notice_and_redirect_after_the_declared_delay(self) -> None:
        write_page(self.docs / "guide" / "00-overview.md", "Guide overview")
        write_page(self.docs / "guide" / "01-first.md", "First")
        write_page(self.docs / "guide" / "02-second.md", "Second")
        site_dir = self.root / "site"
        config = SimpleNamespace(
            docs_dir=self.docs,
            site_dir=site_dir,
            site_name="Fixture docs",
            nav=nav._navigation_menu(self.docs),
            use_directory_urls=True,
        )
        redirects = {"guide/overview.md": "guide/00-overview.md"}

        with patch.object(nav, "_exclude_spec", None), patch.object(nav, "_page_redirects", redirects):
            nav.on_post_build(config)
        moved_html = (site_dir / "guide" / "overview" / "index.html").read_text(encoding="utf-8")
        section_html = (site_dir / "index.html").read_text(encoding="utf-8")
        self.assertIn('setTimeout(() => location.replace("../00-overview/"), 5000)', moved_html)
        self.assertIn('hidden>You will be redirected in 5 seconds. <button type="button">Stay on this page</button>', moved_html)
        self.assertNotIn('http-equiv="refresh"', moved_html)
        self.assertIn('This page has moved to <a href="../00-overview/">Guide overview</a>.', moved_html)
        self.assertIn("<title>Moved: Guide overview</title>", moved_html)
        self.assertIn('content="0; url=', section_html)

        immediate = nav.RepositoryDeclaration(redirect_delay_seconds=0)
        (site_dir / "guide" / "overview" / "index.html").unlink()
        with (
            patch.object(nav, "_exclude_spec", None),
            patch.object(nav, "_page_redirects", redirects),
            patch.object(nav, "_declaration", immediate),
        ):
            nav.on_post_build(config)
        moved_html = (site_dir / "guide" / "overview" / "index.html").read_text(encoding="utf-8")
        self.assertIn('content="0; url=../00-overview/"', moved_html)
        self.assertNotIn("Stay on this page", moved_html)

        declaration, problems = nav._parse_declaration({"smartdocs_nav": {"redirect_delay_seconds": 3}})
        self.assertEqual((declaration.effective_redirect_delay_seconds, problems), (3, []))
        for invalid in (-1, 61, True, "5"):
            declaration, problems = nav._parse_declaration({"smartdocs_nav": {"redirect_delay_seconds": invalid}})
            self.assertIsNone(declaration.redirect_delay_seconds)
            self.assertTrue(any("redirect_delay_seconds" in problem for problem in problems), invalid)

    def test_kept_moved_page_offers_a_stoppable_redirect_to_its_single_destination(self) -> None:
        content = (
            '<h1 id="moved-old">Moved: Old<a class="headerlink" href="#moved-old">&para;</a></h1>\n'
            '<p>This page has moved to <a href="../01-new/?a=1&amp;b=2">New</a>.</p>'
        )
        moved = SimpleNamespace(meta={"legacy_mode": "moved"}, file=SimpleNamespace(src_uri="guide/old.md"))

        with patch.object(nav, "_declaration", nav.RepositoryDeclaration(redirect_delay_seconds=7)):
            rendered = nav.on_page_content(content, page=moved)
        self.assertTrue(rendered.startswith(content))
        self.assertIn('setTimeout(() => location.replace("../01-new/?a=1&b=2"), 7000)', rendered)
        self.assertIn("Stay on this page", rendered)

        with patch.object(nav, "_declaration", nav.RepositoryDeclaration(redirect_delay_seconds=0)):
            immediate = nav.on_page_content(content, page=moved)
        self.assertEqual(immediate, content + '<script>location.replace("../01-new/?a=1&b=2");</script>\n')

        current = SimpleNamespace(meta={}, file=moved.file)
        self.assertEqual(nav.on_page_content(content, page=current), content)
        ambiguous = content + '<p><a href="../02-other/">Other</a></p>'
        self.assertEqual(nav.on_page_content(ambiguous, page=moved), ambiguous)

    def test_page_redirects_declaration_is_validated_by_config_and_check(self) -> None:
        write_page(self.docs / "01-new.md", "New")
        write_page(self.docs / "still-here.md", "Still here")
        redirects = self.root / "page-redirects.yml"
        redirects.write_text(
            "moved_pages:\n  old.md: 01-new.md\n  still-here.md: 01-new.md\n  gone.md: 02-absent.md\n",
            encoding="utf-8",
        )
        loaded, problems = nav._load_page_redirects("page-redirects.yml", self.root, self.docs, set())
        self.assertEqual(loaded, {"old.md": "01-new.md"})
        self.assertEqual(len(problems), 2, problems)
        self.assertTrue(any("still-here.md: the old page still exists" in problem for problem in problems))
        self.assertTrue(any("02-absent.md: the new page is not a built page" in problem for problem in problems))

        excluded, problems = nav._load_page_redirects("page-redirects.yml", self.root, self.docs, {"01-new.md"})
        self.assertEqual(excluded, {})
        self.assertEqual(len(problems), 3)

        _, problems = nav._load_page_redirects("absent.yml", self.root, self.docs, set())
        self.assertTrue(problems and "cannot read" in problems[0])
        declaration, problems = nav._parse_declaration({"smartdocs_nav": {"page_redirects": ""}})
        self.assertIsNone(declaration.page_redirects)
        self.assertTrue(any("page_redirects must be a path" in problem for problem in problems))

        config_path = self.root / "mkdocs.yml"
        config_path.write_text(
            f"""site_name: Redirects
site_url: https://example.invalid/redirects/
docs_dir: {self.docs.as_posix()}
hooks:
  - {HOOK_PATH.as_posix()}
extra:
  smartdocs_nav:
    page_redirects: page-redirects.yml
""",
            encoding="utf-8",
        )
        messages = [item.message for item in nav._check_config(config_path, self.docs, [])]
        self.assertEqual(sum("page redirect" in message for message in messages), 2, messages)

    def test_check_config_reports_handwritten_navigation_and_missing_hook(self) -> None:
        config_path = self.root / "mkdocs.yml"
        config_path.write_text(
            yaml.safe_dump(
                {
                    "site_name": "Fixture",
                    "site_url": "https://example.invalid/",
                    "docs_dir": str(self.docs),
                    "nav": [],
                    "exclude_docs": ["**/_evidence/**"],
                    "markdown_extensions": ["admonition", "tables", "toc"],
                }
            ),
            encoding="utf-8",
        )

        errors = nav._check_config(config_path, self.docs, [])

        self.assertTrue(any("hand-maintained nav" in item.message for item in errors))
        self.assertTrue(any("navigation hook" in item.message for item in errors))
        self.assertTrue(any("multiline string" in item.message for item in errors))

    def test_check_config_without_declaration_applies_no_repository_rules(self) -> None:
        peer_hook = self.root / "peer" / "scripts" / "docs" / "mkdocs_smartdocs_nav.py"
        peer_hook.parent.mkdir(parents=True)
        peer_hook.write_text("# peer copy\n", encoding="utf-8")
        config_path = self.root / "mkdocs.yml"
        config_path.write_text(
            f"""site_name: Peer
site_url: https://example.invalid/peer/
docs_dir: {self.docs.as_posix()}
exclude_docs: |
  **/metadata.yml
hooks:
  - {peer_hook.as_posix()}
markdown_extensions:
  - tables
""",
            encoding="utf-8",
        )

        self.assertEqual(nav._check_config(config_path, self.docs, []), [])

    def test_check_config_enforces_each_declared_repository_rule(self) -> None:
        config_path = self.root / "mkdocs.yml"
        config_path.write_text(
            f"""site_name: Declared
site_url: https://example.invalid/declared/
docs_dir: {self.docs.as_posix()}
exclude_docs: |
  **/metadata.yml
hooks:
  - elsewhere/mkdocs_smartdocs_nav.py
markdown_extensions:
  - tables
extra:
  smartdocs_nav:
    hook: {HOOK_PATH.as_posix()}
    excluded_roots: [_evidence]
    requirement_companions: {{root: 09-security/requirements, suffix: .internal.md}}
    markdown_extensions: [tables, footnotes]
""",
            encoding="utf-8",
        )

        messages = [item.message for item in nav._check_config(config_path, self.docs, [])]

        self.assertEqual(len(messages), 4, messages)
        self.assertTrue(any(f"navigation hook at {HOOK_PATH}" in message for message in messages))
        self.assertTrue(any("declared root '_evidence'" in message for message in messages))
        self.assertTrue(any("!09-security/requirements/**/*.internal.md" in message for message in messages))
        self.assertTrue(any("missing: footnotes" in message for message in messages))

    def test_declaration_rejects_unknown_keys_and_malformed_companions(self) -> None:
        _, problems = nav._parse_declaration(
            {"smartdocs_nav": {"hooks": "x", "requirement_companions": {"root": "a"}}}
        )

        self.assertEqual(len(problems), 2, problems)
        self.assertIn("unknown key 'hooks'", problems[0])
        self.assertIn("requirement_companions", problems[1])
        self.assertEqual(nav._parse_declaration({}), (nav.RepositoryDeclaration(), []))

    def test_requirement_companions_are_served_only_when_declared(self) -> None:
        companion = self.docs / "09-security" / "requirements" / "req-1.internal.md"
        write_page(companion.with_name("req-1.md"), "Req 1")
        companion.parent.mkdir(parents=True, exist_ok=True)
        companion.write_text(
            "---\ntitle: \"Req 1 internal\"\nrequirement_identity: \"fixture/req-1\"\n"
            "companion_of: \"req-1.md\"\nclassification: internal\npublish: false\n"
            "search:\n  exclude: true\n---\n# Req 1 internal\n",
            encoding="utf-8",
        )
        declared = nav.RepositoryDeclaration(
            requirement_companions=nav.RequirementCompanions("09-security/requirements", ".internal.md")
        )

        with patch.object(nav, "_exclude_spec", None), patch.object(nav, "_declaration", nav.RepositoryDeclaration()):
            undeclared = nav._collect_excluded_source_uris(self.docs)
        with patch.object(nav, "_exclude_spec", None), patch.object(nav, "_declaration", declared):
            declared_result = nav._collect_excluded_source_uris(self.docs)

        uri = "09-security/requirements/req-1.internal.md"
        self.assertEqual(undeclared, ({uri}, set()))
        self.assertEqual(declared_result, (set(), {uri}))

    def test_internal_companion_declaration_is_docs_wide_and_validated(self) -> None:
        declared, problems = nav._parse_declaration(
            {"smartdocs_nav": {"internal_companions": {"root": ".", "suffix": ".internal.md"}}}
        )
        self.assertEqual(problems, [])
        self.assertEqual(declared.internal_companions, nav.InternalCompanions(".", ".internal.md"))
        for root, suffix in (("../outside", ".internal.md"), ("/absolute", ".internal.md"), (".", ".md")):
            with self.subTest(root=root, suffix=suffix):
                _, problems = nav._parse_declaration(
                    {"smartdocs_nav": {"internal_companions": {"root": root, "suffix": suffix}}}
                )
                self.assertEqual(len(problems), 1)

    def test_docs_wide_companions_require_config_opt_in_and_keep_requirement_guard(self) -> None:
        config_path = self._write_publish_fixture_config(
            "  **/*.internal.md\n",
            f"hooks:\n  - {HOOK_PATH.as_posix()}\nextra:\n  smartdocs_nav:\n"
            "    internal_companions: {root: ., suffix: .internal.md}\n",
        )
        errors = nav._check_config(config_path, self.docs, [])
        self.assertEqual(len(errors), 1)
        self.assertIn("!**/*.internal.md", errors[0].message)

        public = self.docs / "requirements" / "01-page.md"
        write_page(public, "Published reader")
        companion = write_companion(public)
        legacy = nav.RepositoryDeclaration(
            requirement_companions=nav.RequirementCompanions("requirements", ".internal.md")
        )
        with patch.object(nav, "_exclude_spec", None), patch.object(nav, "_declaration", legacy):
            excluded, served = nav._collect_excluded_source_uris(self.docs)
        self.assertEqual(served, set())
        self.assertIn(companion.relative_to(self.docs).as_posix(), excluded)

    def test_internal_companions_require_matching_published_readers_and_metadata(self) -> None:
        declared = nav.RepositoryDeclaration(internal_companions=nav.InternalCompanions(".", ".internal.md"))
        valid = ("01-root.md", "guide/01-page.md", "09-security/01-security-posture.md")
        for uri in valid:
            public = self.docs / uri
            write_page(public, "Published reader")
            write_companion(public)

        rejected = []
        invalid_metadata = (
            ("classification", "classification: public", "classification: internal"),
            ("publication", "publish: true", "publish: false"),
            ("search-missing", "", "search:\n  exclude: true\n"),
            ("search-false", "  exclude: false", "  exclude: true"),
            ("companion-missing", "", "companion_of: 01-page.md\n"),
            ("companion-wrong", "companion_of: wrong.md", "companion_of: 01-page.md"),
            ("companion-empty", "companion_of: ''", "companion_of: 01-page.md"),
        )
        for name, replacement, original in invalid_metadata:
            public = self.docs / name / "01-page.md"
            write_page(public, "Reader")
            internal = write_companion(public)
            internal.write_text(internal.read_text(encoding="utf-8").replace(original, replacement), encoding="utf-8")
            rejected.append(internal.relative_to(self.docs).as_posix())

        for folder, frontmatter in (("draft-reader", "draft: true\n"), ("unpublished-reader", "publish: false\n")):
            public = self.docs / folder / "01-page.md"
            write_page(public, "Unpublished reader", frontmatter)
            rejected.append(write_companion(public).relative_to(self.docs).as_posix())

        orphan = self.docs / "orphan" / "01-page.md"
        rejected.append(write_companion(orphan).relative_to(self.docs).as_posix())
        for folder in ("hidden", "_evidence"):
            public = self.docs / folder / "01-page.md"
            write_page(public, "Hidden reader")
            rejected.append(write_companion(public).relative_to(self.docs).as_posix())
        (self.docs / "hidden" / "metadata.yml").write_text("hidden: true\n", encoding="utf-8")

        with patch.object(nav, "_exclude_spec", None), patch.object(nav, "_declaration", declared):
            excluded, served = nav._collect_excluded_source_uris(self.docs)
            menu = nav._navigation_menu(self.docs)
        self.assertEqual(served, {uri.replace(".md", ".internal.md") for uri in valid})
        self.assertTrue(set(rejected).issubset(excluded), rejected)
        self.assertNotIn(".internal.md", json.dumps(menu))
        for uri in valid:
            self.assertIn(uri, json.dumps(menu))

    def test_general_companions_respect_config_excluded_readers_and_hidden_roots(self) -> None:
        for uri in ("guide/page.md", "hidden/page.md", "guide/public.md"):
            public = self.docs / uri
            write_page(public, "Reader")
            write_companion(public)
        config_path = self._write_publish_fixture_config(
            "  **/*.internal.md\n  !**/*.internal.md\n  guide/page.md\n  /hidden/\n",
            "extra:\n  smartdocs_nav:\n    internal_companions: {root: ., suffix: .internal.md}\n",
        )
        self.assertEqual(
            nav._publish_set(config_path).served,
            {"guide/public.md", "guide/public.internal.md"},
        )

    def _write_publish_fixture_config(self, exclude_docs: str, extra: str = "") -> Path:
        config_path = self.root / "mkdocs.yml"
        config_path.write_text(
            f"site_name: Fixture\nsite_url: https://example.invalid/\ndocs_dir: docs\n"
            f"site_dir: site\nexclude_docs: |\n{exclude_docs}{extra}",
            encoding="utf-8",
        )
        return config_path

    def test_publish_set_keeps_declared_companions_and_folder_metadata(self) -> None:
        write_page(self.docs / "index.md", "Home")
        write_page(self.docs / "09-security" / "00-overview.md", "Security")
        (self.docs / "09-security" / "metadata.yml").write_text("label: Security\n", encoding="utf-8")
        companion = self.docs / "09-security" / "requirements" / "01-req.internal.md"
        companion.parent.mkdir(parents=True)
        companion.write_text(
            "---\ntitle: \"Req internal\"\nrequirement_identity: \"fixture/req\"\ncompanion_of: \"01-req.md\"\n"
            "classification: internal\npublish: false\nsearch:\n  exclude: true\n---\n# Req internal\n",
            encoding="utf-8",
        )
        write_page(self.docs / "09-security" / "requirements" / "01-req.md", "Req")
        write_page(self.docs / "02-guide" / "notes.internal.md", "Internal notes", "publish: false\n")
        write_page(self.docs / "_evidence" / "run" / "log.md", "Evidence")
        write_page(self.docs / "90.00-issues" / "item" / "overview.md", "Issue")
        (self.docs / "90.00-issues" / "metadata.yml").write_text("label: Issues\n", encoding="utf-8")
        config_path = self._write_publish_fixture_config(
            "  **/metadata.yml\n  **/*.internal.md\n  !09-security/requirements/**/*.internal.md\n"
            "  **/_evidence/**\n  /90.00-issues/\n",
            "extra:\n  smartdocs_nav:\n    requirement_companions:\n"
            "      root: 09-security/requirements\n      suffix: .internal.md\n",
        )

        publish_set = nav._publish_set(config_path)

        self.assertIn("09-security/requirements/01-req.internal.md", publish_set.served)
        self.assertEqual(publish_set.navigation_inputs, {"09-security/metadata.yml"})
        self.assertEqual(
            publish_set.exclusions,
            ("02-guide", "90.00-issues", "_evidence"),
        )
        self.assertEqual(nav._declaration, nav.RepositoryDeclaration())

    def test_publish_set_excludes_internal_pages_without_a_declaration(self) -> None:
        write_page(self.docs / "security" / "00-overview.md", "Security")
        write_page(self.docs / "security" / "threat-model.internal.md", "Threat model", "publish: false\n")
        write_page(self.docs / "security" / "[draft]-notes.md", "Draft notes", "draft: true\n")
        config_path = self._write_publish_fixture_config("  **/*.internal.md\n")

        publish_set = nav._publish_set(config_path)
        printed = io.StringIO()
        with contextlib.redirect_stdout(printed), contextlib.redirect_stderr(io.StringIO()):
            status = nav.main(["publish-set", "--config-file", str(config_path), "--format", "json"])

        self.assertEqual(publish_set.served, {"security/00-overview.md"})
        self.assertEqual(
            publish_set.exclusions,
            ("security/[draft]-notes.md", "security/threat-model.internal.md"),
        )
        self.assertEqual(status, 0)
        self.assertEqual(
            json.loads(printed.getvalue()),
            ["security/`[draft`]-notes.md", "security/threat-model.internal.md"],
        )

    def _write_compare_fixture(self) -> Path:
        write_page(self.docs / "index.md", "Home")
        write_page(self.docs / "architecture" / "overview.md", "Architecture Overview")
        write_page(self.docs / "architecture" / "components.md", "Components")
        write_page(self.docs / "architecture" / "data-flow.md", "Data flow")
        write_page(self.docs / "guide" / "install.md", "Install")
        write_page(self.docs / "guide" / "run.md", "Run")
        config_path = self.root / "mkdocs.yml"
        config_path.write_text(
            "site_name: Fixture\nsite_url: https://example.invalid/\ndocs_dir: docs\nnav:\n"
            "  - Home: index.md\n"
            "  - Guide:\n      - Run: guide/run.md\n      - Install: guide/install.md\n"
            "  - Design:\n      - Overview: architecture/overview.md\n"
            "      - Components: architecture/components.md\n      - Data Flow: architecture/data-flow.md\n"
            "  - Gone: guide/removed.md\n",
            encoding="utf-8",
        )
        return config_path

    def test_compare_nav_reports_each_difference_kind(self) -> None:
        config_path = self._write_compare_fixture()

        unaccepted, accepted, stale = nav._compare_nav_for_config(config_path, None, None)

        self.assertEqual(
            sorted(item.id for item in unaccepted),
            [
                "label-case:architecture/data-flow.md",
                "label:architecture/overview.md",
                "missing:guide/removed.md",
                "page-order:Design",
                "page-order:Guide",
                "section-label:Design",
                "section-order:(top level)",
            ],
        )
        self.assertEqual((accepted, stale), ([], []))

    def test_compare_nav_reports_a_hand_section_with_no_generated_counterpart(self) -> None:
        write_page(self.docs / "appendix" / "glossary.md", "Glossary")
        write_page(self.docs / "testing" / "01-overview.md", "Testing overview")
        write_page(self.docs / "testing" / "02-methodology.md", "Methodology")
        write_page(self.docs / "jobs" / "01-run.md", "Run")
        hand_nav = [
            {"Appendix": [{"Glossary": "appendix/glossary.md"}, {"Testing": [
                {"Testing overview": "testing/01-overview.md"}, {"Methodology": "testing/02-methodology.md"}]}]},
            {"Jobs": [{"Run": "jobs/01-run.md"}]},
        ]
        generated = nav._navigation_menu(self.docs)

        ids = sorted(item.id for item in nav._compare_nav(hand_nav, generated, {}))

        self.assertIn("section-missing:Appendix", ids)
        self.assertIn("section-missing:Jobs", ids)
        self.assertNotIn("section-missing:Appendix > Testing", ids)

    def test_compare_nav_subtracts_accepted_differences_and_applies_moved_pages(self) -> None:
        config_path = self._write_compare_fixture()
        hand_nav = self.root / "hand-nav.yml"
        hand_nav.write_text(
            "nav:\n  - Home: index.md\n  - Architecture:\n      - Components: architecture/components.md\n"
            "      - Data flow: architecture/data-flow.md\n"
            "      - Architecture Overview: architecture/old-overview.md\n"
            "  - Guide:\n      - Install: guide/install.md\n      - Run: guide/run.md\n",
            encoding="utf-8",
        )
        accepted_file = self.root / "accepted.yml"
        accepted_file.write_text(
            "moved_pages:\n  architecture/old-overview.md: architecture/overview.md\n"
            "accepted_differences:\n  - label:architecture/overview.md\n",
            encoding="utf-8",
        )

        output = io.StringIO()
        with contextlib.redirect_stdout(output), contextlib.redirect_stderr(io.StringIO()):
            status = nav.main(
                [
                    "compare-nav",
                    "--config-file",
                    str(config_path),
                    "--hand-nav",
                    str(hand_nav),
                    "--accepted",
                    str(accepted_file),
                    "--format",
                    "json",
                ]
            )

        report = json.loads(output.getvalue())
        self.assertEqual(status, 0, report)
        self.assertEqual(report["differences"], [])
        self.assertEqual(report["stale_accepted"], ["label:architecture/overview.md"])

    def test_check_config_accepts_python_name_tags_without_importing_them(self) -> None:
        config_path = self.root / "mkdocs.yml"
        config_path.write_text(
            f"""site_name: Fixture
site_url: https://example.invalid/
docs_dir: {self.docs.as_posix()}
exclude_docs: |
  **/*.internal.md
  !09-security/requirements/**/*.internal.md
  **/_evidence/**
hooks:
  - {HOOK_PATH.as_posix()}
markdown_extensions:
  - admonition
  - attr_list
  - footnotes
  - md_in_html
  - tables
  - toc
  - pymdownx.details
  - pymdownx.superfences:
      custom_fences:
        - name: mermaid
          class: mermaid
          format: !!python/name:module_that_must_not_be_imported.format_mermaid
  - pymdownx.emoji:
      emoji_index: !!python/name:module_that_must_not_be_imported.emoji_index
""",
            encoding="utf-8",
        )

        config = nav._load_config_for_check(config_path)
        errors = nav._check_config(config_path, self.docs, [])
        superfences = next(
            extension["pymdownx.superfences"]
            for extension in config["markdown_extensions"]
            if isinstance(extension, dict) and "pymdownx.superfences" in extension
        )

        self.assertIsInstance(
            superfences["custom_fences"][0]["format"],
            nav._PythonNameReference,
        )
        self.assertEqual(errors, [])

    def test_check_rejects_arbitrary_python_object_tags_without_executing_them(self) -> None:
        config_path = self.root / "mkdocs.yml"
        config_path.write_text(
            'value: !!python/object/apply:os.system ["ignored"]\n',
            encoding="utf-8",
        )

        with patch("os.system") as system:
            errors = nav._check_config(config_path, self.docs, [])

        system.assert_not_called()
        self.assertTrue(any("cannot read configuration" in item.message for item in errors))

    def test_docs_wide_companion_build_preserves_routes_and_excludes_navigation_and_search(self) -> None:
        readers = (
            "index.md",
            "01-overview.md",
            "guide/index.md",
            "guide/01-page.md",
            "09-security/01-security-posture.md",
            "09-security/requirements/01-req.md",
        )
        for uri in readers:
            public = self.docs / uri
            write_page(public, "Published reader")
            companion = write_companion(public, "Private companion sentinel")
            if "/requirements/" in uri:
                companion.write_text(
                    companion.read_text(encoding="utf-8").replace(
                        "companion_of:", "requirement_identity: fixture/req\ncompanion_of:"
                    ) + "\n**Category:** Fixture\n",
                    encoding="utf-8",
                )
        orphan = write_companion(self.docs / "orphan.md")
        for theme, directory_urls in (("material", True), ("material", False), ("mkdocs", True), ("mkdocs", False)):
            with self.subTest(theme=theme, use_directory_urls=directory_urls):
                config_path = self.root / "mkdocs.yml"
                config_path.write_text(
                    f"site_name: Fixture\nsite_url: https://example.invalid/fixture/\n"
                    f"docs_dir: docs\nsite_dir: site\nuse_directory_urls: {str(directory_urls).lower()}\n"
                    f"theme:\n  name: {theme}\nplugins:\n  - search\n"
                    f"hooks:\n  - {HOOK_PATH.as_posix()}\n"
                    "exclude_docs: |\n  **/*.internal.md\n  !**/*.internal.md\n"
                    "extra:\n  smartdocs_nav:\n"
                    "    internal_companions: {root: ., suffix: .internal.md}\n",
                    encoding="utf-8",
                )
                self.assertEqual(nav._check_config(config_path, self.docs, []), [])
                publish_set = nav._publish_set(config_path)
                self.assertTrue(set(readers).issubset(publish_set.served))
                for uri in readers:
                    self.assertIn(uri.replace(".md", ".internal.md"), publish_set.served)
                self.assertIn(orphan.name, publish_set.excluded_files)

                built = subprocess.run(
                    [sys.executable, "-m", "mkdocs", "build", "--strict", "-f", str(config_path)],
                    cwd=REPO_ROOT, capture_output=True, text=True, check=False,
                )
                output = built.stdout + built.stderr
                self.assertEqual(built.returncode, 0, output)
                menu_match = re.search(r"SmartDocs shared menu JSON: (.+)", output)
                self.assertIsNotNone(menu_match, output)
                self.assertNotIn(".internal.md", menu_match.group(1))

                site = self.root / "site"
                search = json.loads((site / "search" / "search_index.json").read_text(encoding="utf-8"))
                self.assertNotIn("Private companion sentinel", json.dumps(search))
                self.assertFalse(any(".internal" in item["location"] for item in search["docs"]))
                self.assertIn("Published reader", json.dumps(search))
                for uri in readers:
                    public_url = nav._page_url(uri, directory_urls)
                    internal_uri = uri.replace(".md", ".internal.md")
                    internal_url = nav._page_url(internal_uri, directory_urls)
                    internal_output = internal_url + "index.html" if directory_urls else internal_url
                    rendered = (site / internal_output).read_text(encoding="utf-8")
                    self.assertIn("Private companion sentinel", rendered)
                    self.assertIn(f"https://example.invalid/fixture/{internal_url}", rendered)
                    self.assertNotIn("/internal/", internal_url)
                    self.assertEqual(
                        internal_url,
                        uri.removesuffix(".md") + (".internal/" if directory_urls else ".internal.html"),
                    )
                    self.assertTrue(
                        any(item["location"] == public_url.removeprefix("./") for item in search["docs"]),
                        (public_url, search["docs"]),
                    )
                    public_output = public_url + "index.html" if directory_urls else public_url
                    public_html = (site / public_output).read_text(encoding="utf-8")
                    self.assertNotIn("Private companion sentinel", public_html)
                    self.assertNotIn(".internal/", public_html)
                self.assertFalse((site / "orphan.internal").exists())

    def test_search_pruning_removes_companion_sections_and_stale_prebuilt_index(self) -> None:
        index = self.root / "site" / "search" / "search_index.json"
        index.parent.mkdir(parents=True)
        index.write_text(
            json.dumps({
                "config": {"lang": ["en"]},
                "docs": [
                    {"location": "guide/page/", "text": "Public content"},
                    {"location": "guide/page.internal/", "text": "Private content"},
                    {"location": "guide/page.internal/#detail", "text": "Private section"},
                ],
                "index": {"private-cache": "Private content"},
            }),
            encoding="utf-8",
        )
        with patch.object(nav, "_served_unlisted_source_uris", {"guide/page.internal.md"}):
            nav._exclude_companions_from_search(self.root / "site", True)
            first = index.read_bytes()
            nav._exclude_companions_from_search(self.root / "site", True)
        result = json.loads(first)
        self.assertEqual(result["docs"], [{"location": "guide/page/", "text": "Public content"}])
        self.assertEqual(result["config"], {"lang": ["en"]})
        self.assertNotIn("index", result)
        self.assertEqual(first, index.read_bytes())

    def test_template_fixture_build_matches_printed_menu_and_redirects_idempotently(self) -> None:
        write_page(self.docs / "01-introduction" / "01-overview.md", "Introduction")
        write_page(self.docs / "05-updates" / "20261016-older.md", "Older update")
        write_page(self.docs / "05-updates" / "20261018-newer.md", "Newer update")
        (self.docs / "hidden-area").mkdir()
        (self.docs / "hidden-area" / "metadata.yml").write_text("hidden: true\n", encoding="utf-8")
        write_page(self.docs / "hidden-area" / "secret.md", "Secret")
        (self.docs / "_evidence").mkdir()
        write_page(self.docs / "_evidence" / "not-published.md", "Evidence")

        internal_root = "internal-area"
        (self.docs / internal_root).mkdir()
        (self.root / "page-redirects.yml").write_text(
            "moved_pages:\n  01-introduction/old-overview.md: 01-introduction/01-overview.md\n",
            encoding="utf-8",
        )

        template = TEMPLATE_PATH.read_text(encoding="utf-8")
        generated_config = (
            template.replace("[site name from rendering bindings]", "Fixture documentation")
            .replace("[site URL from rendering bindings]", "https://example.invalid/fixture/")
            .replace("[documentation root]", self.docs.as_posix())
            .replace("[navigation hook path from rendering bindings]", HOOK_PATH.as_posix())
            .replace("[hidden root relative path]", "hidden-area")
            .replace("[bound internal-companion glob]", f"{internal_root}/**/*.internal.md")
            .replace("[bound docs-relative companion root]", internal_root)
            .replace("[bound redirect register path]", "page-redirects.yml")
        )
        config_path = self.root / "mkdocs.yml"
        config_path.write_text(generated_config, encoding="utf-8")
        site_dir = self.root / "site"

        printed = subprocess.run(
            [
                sys.executable,
                str(HOOK_PATH),
                "print",
                "--docs-dir",
                str(self.docs),
            ],
            cwd=REPO_ROOT,
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(printed.returncode, 0, printed.stderr)
        printed_menu = json.loads(printed.stdout)

        check_output = io.StringIO()
        with contextlib.redirect_stdout(check_output):
            check_status = nav.main(
                [
                    "check",
                    "--docs-dir",
                    str(self.docs),
                    "--config-file",
                    str(config_path),
                    "--summary-only",
                ]
            )
        self.assertEqual(check_status, 0, check_output.getvalue())
        self.assertIn("Configuration: checked", check_output.getvalue())
        self.assertIn("Shared menu: omitted (--summary-only)", check_output.getvalue())

        build_command = [
            sys.executable,
            "-m",
            "mkdocs",
            "build",
            "--strict",
            "--config-file",
            str(config_path),
            "--site-dir",
            str(site_dir),
        ]
        outputs = []
        fingerprints = []
        for _ in range(2):
            built = subprocess.run(
                build_command,
                cwd=REPO_ROOT,
                capture_output=True,
                text=True,
                check=False,
            )
            combined_output = built.stdout + built.stderr
            self.assertEqual(built.returncode, 0, combined_output)
            match = re.search(r"SmartDocs shared menu JSON: (.+)", combined_output)
            self.assertIsNotNone(match, combined_output)
            outputs.append(json.loads(match.group(1)))
            fingerprints.append(
                {
                    path.relative_to(site_dir).as_posix(): hashlib.sha256(path.read_bytes()).hexdigest()
                    for path in sorted(site_dir.rglob("*"))
                    if path.is_file()
                }
            )
        self.assertEqual(outputs[0], printed_menu)
        self.assertEqual(outputs[1], printed_menu)
        self.assertEqual(
            [next(iter(item)) for item in printed_menu],
            ["Introduction", "Updates"],
        )
        updates = printed_menu[1]["Updates"]
        self.assertEqual(
            [next(iter(item)) for item in updates],
            ["Newer update", "Older update"],
        )
        root_redirect = (site_dir / "index.html").read_text(encoding="utf-8")
        updates_redirect = (site_dir / "05-updates" / "index.html").read_text(encoding="utf-8")
        self.assertIn('href="01-introduction/01-overview/"', root_redirect)
        self.assertIn('href="20261018-newer/"', updates_redirect)
        moved_redirect = (site_dir / "01-introduction" / "old-overview" / "index.html").read_text(encoding="utf-8")
        self.assertIn('location.replace("../01-overview/"), 5000)', moved_redirect)
        self.assertFalse((site_dir / "hidden-area").exists())
        self.assertFalse((site_dir / "_evidence").exists())

        self.assertEqual(fingerprints[0], fingerprints[1])


    def _write_reader_site(self, security_excluded: bool = True, exclude_security_docs: bool = True) -> Path:
        chapters = (
            "Home", "Getting started", "Architecture", "Use cases", "Infrastructure", "Reference",
            "Other components", "Validation", "Security", "DevOps", "Appendix",
        )
        write_page(self.docs / "index.md", "Product")
        for order, label in enumerate(chapters, start=1):
            folder = self.docs / f"{order:02d}-{label.casefold().replace(' ', '-')}"
            folder.mkdir()
            (folder / "metadata.yml").write_text(f"label: {label}\norder: {order}\n", encoding="utf-8")
            frontmatter = "publish: false\n" if label == "Security" else ""
            write_page(folder / "00-overview.md", "Overview", frontmatter)
        write_page(self.docs / "09-security" / "00-overview.internal.md", "Overview", "publish: false\n")
        roots = "      - _evidence\n" + ("      - 09-security\n" if security_excluded else "")
        excludes = "  **/*.internal.md\n  **/_evidence/**\n" + ("  /09-security/\n" if exclude_security_docs else "")
        config_path = self.root / "mkdocs.yml"
        config_path.write_text(
            "site_name: Fixture\nsite_url: https://example.invalid/\ndocs_dir: docs\n"
            f"extra:\n  smartdocs_nav:\n    excluded_roots:\n{roots}"
            f"exclude_docs: |\n{excludes}",
            encoding="utf-8",
        )
        return config_path

    def test_declared_excluded_root_is_source_only_and_reader_set_matches(self) -> None:
        config_path = self._write_reader_site()
        errors, debts, warnings, _ = nav._check_storage(self.docs, None, ("_evidence", "09-security"))
        self.assertFalse([item for item in errors if item.category == "visibility"], errors)
        reader_errors, summary = nav._reader_set(self.docs, config_path)
        self.assertEqual(reader_errors, [])
        self.assertEqual(
            summary,
            "Reader set: 9 of 9 expected section(s) served; Home reachable; source-only excluded: 09-security",
        )

    def test_reader_set_rejects_missing_sections_unreachable_home_and_leakage(self) -> None:
        config_path = self._write_reader_site(exclude_security_docs=False)
        write_page(self.docs / "09-security" / "00-overview.md", "Overview")
        write_page(self.docs / "08-validation" / "00-overview.md", "Overview", "publish: false\n")
        write_page(self.docs / "index.md", "Product", "publish: false\n")
        reader_errors, summary = nav._reader_set(self.docs, config_path)
        messages = [item.message for item in reader_errors]
        self.assertTrue(any("excluded or internal root '09-security' appears in navigation" in item for item in messages), messages)
        self.assertTrue(any("'Validation' is absent from navigation" in item for item in messages), messages)
        self.assertIn("Home is not reachable: the root index is missing or unpublished.", messages)
        self.assertIn("8 of 9 expected section(s) served; Home not reachable", summary)

    def test_hiding_a_chapter_without_explicit_exclusion_is_reported(self) -> None:
        config_path = self._write_reader_site()
        (self.docs / "04-use-cases" / "metadata.yml").write_text("label: Use cases\norder: 4\nhidden: true\n", encoding="utf-8")
        messages = [item.message for item in nav._reader_set(self.docs, config_path)[0]]
        self.assertTrue(any("'Use cases' is absent from navigation" in item for item in messages), messages)


if __name__ == "__main__":
    unittest.main()
