"""Focused tests for the documentation change planner."""

from __future__ import annotations

import contextlib
from datetime import date
import hashlib
import io
import json
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import unittest
from unittest.mock import patch

import yaml

from scripts.docs import doc_change_planner as planner


FACETS = """\
# Component facets

```yaml
facet_catalogue:
  composition:
    baseline: baseline
  facets:
    baseline:
      axis: baseline
      chapters:
        architecture:
          capture_slots: []
    desktop-ui:
      axis: surface
      chapters:
        use_cases:
          capture_slots: [application-ui]
    installed-on-user-machines:
      axis: hosting
      chapters:
        infrastructure:
          capture_slots: [application-ui]
```
"""

BINDINGS = """\
# Documentation bindings

| Component | Key | Axis | Detect | Chapters |
|---|---|---|---|---|
| host-shell | local-desktop | surface | Local desktop screens | use_cases |
"""

REGISTRY = """\
# Discovery registry

| Component | Root | Facets |
|---|---|---|
| host-shell | `src/Host/` | `desktop-ui`, `local-desktop` |
| package-worker | `src/Worker/` | `installed-on-user-machines` |
| mystery | `src/Mystery/` | `not-in-catalogue` |
"""

TEMPLATE_DIR = ".github/templates/10.20-app-documentation"
OLD_TEMPLATE_DIR = ".github/templates/10.00-application-development"

TEMPLATE = """\
---
description: Page format for one API unit in the Reference chapter
---

# API unit page

<!--
---
template_metadata:
  version: "{version}"
  last_updated: "2026-11-09"
  consumers:
    - "10.20-app-documentation internal-author"
---
-->
"""

GENERATED_PAGE = """\
---
title: API unit
source_sets:
- api-surface
---

# API unit

Body.

<!--
verification_stamp:
  generated: "2026-10-28"
  verified: "2026-10-28"
  template: {stamp}
  previous_stamp:
    generated: "2026-10-27"
    template: "doc-api-unit.template.md@0.1.0"
  gates: pass
  open_gaps: 0
-->
"""


FIGURE_PAGE = """\
![Host shell main view listing open documents](assets/main-view.png) <!-- ^[code-host-shell-001] -->

*Host shell [main view](https://example.invalid/host/main).*
<!-- capture: slot=application-ui; asset=main-view.png; date=2026-12-10 -->
"""

CURRENT_PROVENANCE = 'observed: "2026-12-10"\nsurface: "application-ui"\nevidence: "observed"\n'


class DocChangePlannerTests(unittest.TestCase):
    def test_default_guidance_paths_resolve_after_category_relocation(self) -> None:
        root = Path(__file__).resolve().parents[2]
        facets, bindings = planner._default_paths(root)
        self.assertTrue(facets.is_file())
        self.assertTrue(bindings.is_file())
        self.assertEqual(facets.parent.name, "10.20-app-documentation")

    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory(dir=Path.cwd(), prefix=".doc-planner-test-")
        self.root = Path(self.temp.name)
        self.docs = self.root / "src" / "docs"
        (self.docs / "_evidence").mkdir(parents=True)
        self.facets = self.root / "facets.md"
        self.facets.write_text(FACETS, encoding="utf-8")
        self.bindings = self.root / "bindings.md"
        self.bindings.write_text(BINDINGS, encoding="utf-8")
        (self.docs / "_evidence" / "_discovery.md").write_text(REGISTRY, encoding="utf-8")

    def tearDown(self) -> None:
        self.temp.cleanup()

    def test_chapter_folders_accept_quoted_integer_orders_but_not_booleans(self) -> None:
        boolean_folder = self.docs / "00-boolean"
        boolean_folder.mkdir()
        (boolean_folder / "metadata.yml").write_text("order: true\n", encoding="utf-8")
        invalid_folder = self.docs / "01-invalid"
        invalid_folder.mkdir()
        (invalid_folder / "metadata.yml").write_text('order: "two"\n', encoding="utf-8")
        quoted_folder = self.docs / "01-quoted"
        quoted_folder.mkdir()
        (quoted_folder / "metadata.yml").write_text('order: "2"\n', encoding="utf-8")

        folders = planner._chapter_folders(self.docs)

        self.assertNotIn("Home", folders)
        self.assertNotIn("Architecture", folders)
        self.assertEqual(folders["Getting started"], quoted_folder)

    def test_coverage_reports_missing_capture_unprofiled_and_local_facet(self) -> None:
        dossier = self.docs / "_evidence" / "host-shell.md"
        dossier.write_text(
            """\
## `code-host-shell-001` Screens

- **where**: `src/Host/MainPage.xaml`
""",
            encoding="utf-8",
        )
        (self.docs / "host-shell-use-cases.md").write_text(
            """\
---
source_sets:
  - dossier: _evidence/host-shell.md
---
<!-- capture-slot: surface=application-ui; caption=TODO; environment=TODO; date=YYYY-MM-DD -->
<!-- capture-slot: surface=unlisted-surface; caption=TODO; environment=TODO; date=YYYY-MM-DD -->
""",
            encoding="utf-8",
        )

        result = planner.build_coverage(self.docs, self.facets, self.bindings)

        self.assertIn("local-desktop", result["binding_declared_local_facets"])
        self.assertTrue(any(item["component"] == "package-worker" for item in result["unprofiled_components"]))
        self.assertTrue(any(item["component"] == "mystery" for item in result["unmatched_components_or_facets"]))
        self.assertTrue(any(
            item["component"] == "host-shell" and item["slot"] == "application-ui"
            for item in result["missing_captures"]
        ))
        self.assertTrue(any(
            item["slot"] == "unlisted-surface" and item["page"] == "host-shell-use-cases.md"
            for item in result["missing_captures"]
        ))
        self.assertFalse(result["ok"])

    def test_coverage_fails_when_product_components_have_no_surface_facet(self) -> None:
        (self.docs / "_evidence" / "_discovery.md").write_text(
            """\
# Discovery registry

| Component | Root | Priority | Facets |
|---|---|---|---|
| host-shell | `src/Host/` | Core | `baseline` |
| test-tools | `tests/tools/` | Tooling | `baseline` |
""",
            encoding="utf-8",
        )

        result = planner.build_coverage(self.docs, self.facets, self.bindings)

        self.assertEqual(result["product_components_total"], 1)
        self.assertEqual(result["product_components_profiled"], 0)
        self.assertFalse(result["ok"])

    def test_coverage_reads_priority_and_facets_from_each_registry_row(self) -> None:
        (self.docs / "_evidence" / "_discovery.md").write_text(
            """\
# Discovery registry

| id | display_name | path | priority | facets |
|---|---|---|---|---|
| host-shell | Host shell | `src/Host/` | Core | `baseline`, `desktop-ui` |
| test-tools | Test tools | `tests/tools/` | Tooling | `baseline` |
""",
            encoding="utf-8",
        )

        result = planner.build_coverage(self.docs, self.facets, self.bindings)

        self.assertEqual(result["components_profiled"], 1)
        self.assertEqual(result["product_components_profiled"], 1)
        self.assertEqual(result["product_components_total"], 1)
        self.assertEqual([item["slot"] for item in result["missing_captures"]], ["application-ui"])
        self.assertFalse(result["ok"])

    def test_grouped_selection_profiles_ungrouped_service_library(self) -> None:
        (self.docs / "_evidence" / "_discovery.md").write_text(
            """\
# Discovery registry

| id | display_name | path | class | group | priority | facets |
|---|---|---|---|---|---|---|
| host-core | Host core | `src/Host.Core/` | library (`net9.0`) | application-shell | Core | |
| services-common | Services common | `src/Services.Common/` | library (`net9.0-desktop`) | ungrouped | Supporting | |

| Components | Selected surface facets | Selection evidence |
|---|---|---|
| Host core, boundary and service libraries, eight SDK packages | `library-sdk` | product selection |
""",
            encoding="utf-8",
        )

        components = planner._components(self.docs, {"library-sdk"})

        self.assertEqual(
            {component.key: component.facets for component in components},
            {"host-core": {"library-sdk"}, "services-common": {"library-sdk"}},
        )

    def test_coverage_passes_dated_capture_gap_and_reports_unprofiled_baseline(self) -> None:
        (self.docs / "_evidence" / "_discovery.md").write_text(
            """\
# Discovery registry

| Component | Root | Facets |
|---|---|---|
| host-shell | `src/Host/` | `baseline`, `desktop-ui` |
| package-worker | `src/Worker/` | `baseline` |
""",
            encoding="utf-8",
        )
        (self.docs / "_evidence" / "host-shell.md").write_text(
            """\
## `code-host-shell-001` Main view

- **where**: `src/Host/MainPage.xaml`
""",
            encoding="utf-8",
        )
        (self.docs / "host-shell-use-cases.md").write_text(
            """\
---
source_sets:
  - dossier: _evidence/host-shell.md
    records: [code-host-shell-001]
---
<!-- capture-gap: slot=application-ui; missing=screen capture; why=no approved live surface is available; date=2026-10-19 -->
""",
            encoding="utf-8",
        )

        result = planner.build_coverage(self.docs, self.facets, self.bindings)

        self.assertTrue(result["capture_ok"])
        self.assertFalse(result["ok"])
        self.assertIn("page inventory is missing", [item["reason"] for item in result["placement"]["findings"]])
        self.assertEqual(result["missing_captures"], [])
        self.assertEqual(
            [item["component"] for item in result["unprofiled_components"]],
            ["package-worker"],
        )

    AS_OF = date(2026, 12, 17)

    def _single_component(self) -> None:
        (self.docs / "_evidence" / "_discovery.md").write_text(
            "# Discovery registry\n\n| Component | Root | Facets |\n|---|---|---|\n"
            "| host-shell | `src/Host/` | `baseline`, `desktop-ui` |\n",
            encoding="utf-8",
        )
        (self.docs / "_evidence" / "host-shell.md").write_text(
            "## `code-host-shell-001` Main view\n\n- **where**: `src/Host/MainPage.xaml`\n", encoding="utf-8"
        )

    def _evidence_page(self, body: str, name: str = "host-shell-use-cases.md", records: str = "code-host-shell-001") -> Path:
        page = self.docs / name
        page.parent.mkdir(parents=True, exist_ok=True)
        page.write_text(
            "---\nsource_sets:\n  - dossier: _evidence/host-shell.md\n"
            f"    records: [{records}]\n---\n# Host shell\n\n{body}",
            encoding="utf-8",
        )
        return page

    def _asset(self, name: str, provenance: str | None = CURRENT_PROVENANCE, content: bytes = b"PNG fixture") -> Path:
        asset = self.docs / "assets" / name
        asset.parent.mkdir(parents=True, exist_ok=True)
        asset.write_bytes(content + name.encode("utf-8"))
        if provenance is not None:
            asset.with_name(asset.stem + ".provenance.yml").write_text(provenance, encoding="utf-8")
        return asset

    def _evidence_coverage(self) -> dict:
        return planner.build_coverage(self.docs, self.facets, self.bindings, as_of=self.AS_OF)

    @staticmethod
    def _slot(result: dict, slot: str = "application-ui") -> dict:
        return next(item for item in result["capture_slots"] if item["slot"] == slot)

    def test_keyed_capture_with_current_provenance_is_observed(self) -> None:
        self._single_component()
        self._asset("main-view.png")
        self._evidence_page(FIGURE_PAGE)

        result = self._evidence_coverage()

        self.assertEqual(self._slot(result)["state"], "observed")
        self.assertTrue(result["capture_ok"])
        self.assertTrue(result["figures_ok"], result["figure_diagnostics"])
        self.assertEqual(result["missing_captures"], [])
        self.assertEqual(
            {key: result["slot_summary"][key] for key in ("observed", "approved_gap", "accounted", "supported")},
            {"observed": 1, "approved_gap": 0, "accounted": 1, "supported": 1},
        )

    def test_dated_gap_accounts_for_slot_but_is_never_observed(self) -> None:
        self._single_component()
        self._evidence_page(
            "<!-- capture-gap: slot=application-ui; missing=screen capture; why=no approved live surface; date=2026-10-19 -->\n"
        )

        result = self._evidence_coverage()

        self.assertTrue(result["capture_ok"])
        self.assertEqual(self._slot(result)["state"], "approved-gap")
        self.assertEqual(
            {key: result["slot_summary"][key] for key in ("observed", "approved_gap", "accounted", "supported")},
            {"observed": 0, "approved_gap": 1, "accounted": 1, "supported": 0},
        )

    def test_keyword_only_slot_is_unresolved_not_evidence(self) -> None:
        self._single_component()
        self._evidence_page("The application-ui screen capture is described in the dossier.\n")

        result = self._evidence_coverage()

        self.assertFalse(result["capture_ok"])
        self.assertEqual(self._slot(result)["state"], "unresolved")
        missing = [item for item in result["missing_captures"] if item["slot"] == "application-ui"]
        self.assertEqual([item["detail"] for item in missing], ["keyword proximity is not evidence"])
        self.assertEqual(result["slot_summary"]["supported"], 0)

    def test_figure_structural_failures_are_separated_from_review(self) -> None:
        self._single_component()
        self._asset("stale.png", 'observed: "2026-01-01"\nsurface: "application-ui"\n')
        self._asset("other.png", 'observed: "2026-12-10"\nsurface: "api-explorer"\n')
        self._asset("plain.png")
        self._asset("bad.png")
        self._asset("long.png")
        self._asset("unrecorded.png", provenance=None)
        long_target = "https://example.invalid/" + "a" * 2100
        body = (
            "![](assets/absent.png)\n\n*Absent [view](https://example.invalid/absent).*\n\n"
            "![Stale view](assets/stale.png)\n\n*Stale [view](https://example.invalid/stale).*\n\n"
            "![Other slot view](assets/other.png)\n\n*Other [view](https://example.invalid/other).*\n"
            "<!-- capture: slot=application-ui; asset=other.png; date=2026-12-10 -->\n"
            "<!-- capture: slot=application-ui; asset=never-embedded.png; date=2026-12-10 -->\n\n"
            "![No caption view](assets/plain.png)\n\nAn ordinary paragraph.\n\n"
            "![" + "x" * 126 + "](assets/plain.png)\n\n*Plain [view](https://example.invalid/plain).*\n\n"
            "![Bad link view](assets/bad.png)\n\n*Broken [link]().*\n\n"
            "<img src=\"assets/plain.png\" alt=\"HTML image\">\n\n"
            f"![Long link view](assets/long.png)\n\n*Long [view]({long_target}).*\n\n"
            "![Unrecorded view](assets/unrecorded.png)\n\n*Unrecorded [view](https://example.invalid/unrecorded).*\n\n"
            "```markdown\n![Code example](assets/absent-example.png)\n```\n\n"
            "Inline `![x](assets/inline-example.png)` stays code.\n"
        )
        self._evidence_page(body)

        result = self._evidence_coverage()

        by_severity: dict[str, set[str]] = {"structural": set(), "review": set()}
        for item in result["figure_diagnostics"]:
            by_severity[item["severity"]].add(item["code"])
        self.assertTrue({
            "figure-asset-missing", "figure-alt-missing", "figure-alt-too-long", "figure-provenance-stale",
            "figure-slot-mismatch", "capture-orphan", "caption-missing", "caption-link-malformed",
        } <= by_severity["structural"], by_severity)
        self.assertTrue({"figure-unsupported-form", "caption-link-long", "figure-provenance-unrecorded"} <= by_severity["review"], by_severity)
        self.assertFalse(by_severity["review"] & by_severity["structural"] & {"caption-link-long", "figure-provenance-unrecorded"})
        details = " ".join(item["detail"] for item in result["figure_diagnostics"])
        self.assertNotIn("absent-example", details)
        self.assertNotIn("inline-example", details)
        self.assertFalse(result["figures_ok"])
        self.assertFalse(result["ok"])
        self.assertEqual(self._slot(result)["state"], "unresolved")

    def test_review_only_figure_findings_do_not_fail_the_figure_gate(self) -> None:
        self._single_component()
        self._asset("main-view.png", provenance=None)
        self._evidence_page(FIGURE_PAGE)

        result = self._evidence_coverage()

        self.assertEqual({item["code"] for item in result["figure_diagnostics"]}, {"figure-provenance-unrecorded"})
        self.assertTrue(result["figures_ok"])
        self.assertEqual(self._slot(result)["state"], "observed")

    def test_navigation_reports_only_missing_generated_children(self) -> None:
        self._single_component()
        guide = self.docs / "guide"
        stamp = "---\nsource_sets:\n  - fixture\n---\n"
        guide.mkdir()
        (guide / "00-overview.md").write_text(
            stamp + "# Guide\n\n| Page |\n|---|\n| [First](01-first.md) |\n\nSee [first](01-first.md#start).\n",
            encoding="utf-8",
        )
        (guide / "01-first.md").write_text(stamp + "# First\n", encoding="utf-8")
        (guide / "02-second.md").write_text(stamp + "# Second\n", encoding="utf-8")
        (guide / "notes.md").write_text("# Notes\n", encoding="utf-8")

        result = self._evidence_coverage()

        findings = {(item["code"], item["severity"], item["detail"]) for item in result["navigation"]}
        self.assertEqual(findings, {
            ("nav-missing-child", "structural", "overview does not link guide/02-second.md"),
            ("nav-repeated-link", "review", "overview links guide/01-first.md 2 times"),
        })
        self.assertFalse(result["navigation_ok"])

    def _consumer_site(self, manifest: str) -> None:
        (self.docs / "_evidence" / "host-shell.md").write_text(
            f"---\n{manifest}---\n\n## `code-host-shell-001` Main view\n\n- **where**: `src/Host/MainPage.xaml`\n\n"
            "## `code-host-shell-002` Settings view\n\n- **where**: `src/Host/Settings.xaml`\n",
            encoding="utf-8",
        )
        self._evidence_page("Main view.\n", "a-main.md", "code-host-shell-001")
        self._evidence_page("Settings view.\n", "b-settings.md", "code-host-shell-002")
        self._evidence_page("Both views, counted together.\n", "c-summary.md", "code-host-shell-001, code-host-shell-002")

    def _plan_for(self, changed: list[str]) -> dict:
        with patch.object(planner, "_changed_paths", return_value=changed):
            return planner.build_plan(self.root, "base", "head", self.docs, self.facets, self.bindings)

    def test_changed_record_selects_exactly_its_consumers(self) -> None:
        self._consumer_site("change_manifest:\n  state: complete\n  restated: [code-host-shell-002]\n  retired: []\n")

        result = self._plan_for(["src/docs/_evidence/host-shell.md"])

        self.assertEqual(result["consumers"], [{
            "input": "src/docs/_evidence/host-shell.md",
            "kind": "record",
            "records": ["code-host-shell-002"],
            "pages": ["b-settings.md", "c-summary.md"],
            "fallback": False,
        }])
        self.assertEqual(
            {item["page"]: item["action"] for item in result["selected_pages"]},
            {"b-settings.md": "rewrite", "c-summary.md": "rewrite"},
        )
        self.assertEqual(result["selection_summary"], {"mechanical": 0, "rewrite": 2, "review": 0, "total": 2})

    def test_incomplete_manifest_falls_back_to_dossier_citers_and_flags_it(self) -> None:
        self._consumer_site("change_manifest:\n  state: partial\n")

        result = self._plan_for(["src/docs/_evidence/host-shell.md"])

        self.assertTrue(result["consumers"][0]["fallback"])
        self.assertEqual(result["consumers"][0]["pages"], ["a-main.md", "b-settings.md", "c-summary.md"])
        self.assertTrue(all("conservative fallback" in item["reason"] for item in result["selected_pages"]))

    def test_changed_asset_or_provenance_selects_only_embedding_pages(self) -> None:
        self._single_component()
        self._asset("main-view.png")
        self._evidence_page(FIGURE_PAGE)
        self._evidence_page("No figure here.\n", "other.md")

        for changed in ("src/docs/assets/main-view.png", "src/docs/assets/main-view.provenance.yml"):
            with self.subTest(changed=changed):
                result = self._plan_for([changed])
                self.assertEqual(result["consumers"][0]["pages"], ["host-shell-use-cases.md"])
                self.assertEqual(
                    [(item["page"], item["action"]) for item in result["selected_pages"]],
                    [("host-shell-use-cases.md", "review")],
                )

    def test_source_change_alone_selects_no_consumer_or_unrelated_page(self) -> None:
        self._consumer_site("change_manifest:\n  state: complete\n  restated: []\n  retired: []\n")

        result = self._plan_for(["src/Host/MainPage.xaml"])

        self.assertEqual(result["consumers"], [])
        self.assertEqual(result["selected_pages"], [])
        self.assertEqual(result["selection_summary"]["total"], 0)

    def _stamped(self, name: str, gates: str, open_gaps: int, generated: str, verified: str, body: str) -> Path:
        return self._evidence_page(
            body + "\n<!--\nverification_stamp:\n"
            f'  generated: "{generated}"\n  verified: "{verified}"\n'
            '  template: "doc-use-case.template.md@1.0.0"\n'
            f"  gates: {gates}\n  open_gaps: {open_gaps}\n-->\n",
            name,
        )

    @staticmethod
    def _page_findings(result: dict, page: str) -> set[tuple[str, str]]:
        return {(item["code"], item["detail"]) for item in result["page_diagnostics"] if item["page"] == page}

    def test_stamp_state_dates_and_gap_count_are_checked(self) -> None:
        self._single_component()
        gap = "Retention is **Not established**. <!-- ^[gap] -->\n"
        self._stamped("valid.md", "pass-with-gaps", 1, "2026-12-01", "2026-12-02", gap)
        self._stamped("invalid.md", "not-run", 2, "2026-12-20", "2026-12-01", gap)
        self._stamped("bad-date.md", "pass", 0, "yesterday", "", "Body.\n")

        result = self._evidence_coverage()

        self.assertEqual(self._page_findings(result, "valid.md"), set())
        self.assertEqual(self._page_findings(result, "invalid.md"), {
            ("stamp-gates-invalid", "gates 'not-run' is not pass, pass-with-gaps or fail"),
            ("stamp-gap-count-mismatch", "open_gaps is 2 but the page shows 1 gap note(s)"),
            ("stamp-date-invalid", "generated 2026-12-20 is after 2026-12-17"),
            ("stamp-date-invalid", "verified precedes generated"),
        })
        self.assertEqual(self._page_findings(result, "bad-date.md"), {("stamp-date-invalid", "generated 'yesterday' is not an ISO date")})
        self.assertFalse(result["pages_ok"])
        self.assertFalse(result["ok"])

    def test_anchors_resolve_to_current_records_after_punctuation(self) -> None:
        self._single_component()
        (self.docs / "_evidence" / "host-shell.md").write_text(
            "## `code-host-shell-001` Main view\n\n- **where**: `src/Host/MainPage.xaml`\n\n"
            "## `code-host-shell-002` Old view (retired)\n\n- **where**: `src/Host/Old.xaml`\n\n"
            "## `code-host-shell-003` First copy\n\n## `code-host-shell-003` Second copy\n",
            encoding="utf-8",
        )
        self._evidence_page(
            "Supported claim. <!-- ^[code-host-shell-001] -->\n"
            "| Cell | Supported value. <!-- ^[code-host-shell-001] --> |\n"
            "Formal key. <!-- ^[_discovery:components] -->\n"
            "Retention is **Not established**. <!-- ^[gap] -->\n"
            "Retired claim. <!-- ^[code-host-shell-002] -->\n"
            "Duplicated claim. <!-- ^[code-host-shell-003] -->\n"
            "Unknown claim. <!-- ^[code-host-shell-404] -->\n"
            "Anchor first <!-- ^[code-host-shell-001] -->.\n"
            "A gap without its note. <!-- ^[gap] -->\n"
            "```markdown\nExample. <!-- ^[code-host-shell-999] -->\n```\n"
        )

        result = self._evidence_coverage()

        self.assertEqual(self._page_findings(result, "host-shell-use-cases.md"), {
            ("anchor-unresolved", "anchor code-host-shell-002 names a retired record"),
            ("anchor-unresolved", "anchor code-host-shell-003 names a duplicated record"),
            ("anchor-unresolved", "anchor code-host-shell-404 names a unknown record"),
            ("anchor-before-punctuation", "anchor code-host-shell-001 precedes punctuation"),
            ("anchor-gap-misplaced", "gap anchor is not beside **Not established**"),
        })
        self.assertFalse(result["pages_ok"])

    def test_repeated_heading_is_review_and_variation_selector_slugs_match(self) -> None:
        self._single_component()
        page = self._evidence_page("## \u26a0\ufe0f Limits\n\nText.\n\n## Setup\n\nOne.\n\n## Setup\n\nTwo.\n")
        bare = self._evidence_page("## \u26a0 Limits\n\nText.\n", "bare.md")

        result = self._evidence_coverage()

        self.assertEqual(self._page_findings(result, "host-shell-use-cases.md"), {
            ("heading-repeated", "heading fragment #setup repeats; its links are ambiguous"),
        })
        self.assertEqual(self._page_findings(result, "bare.md"), set())
        self.assertTrue(result["pages_ok"])
        self.assertIn("limits", planner._page_fragments(page))
        self.assertIn("limits", planner._page_fragments(bare))
        self.assertNotIn("warnings", planner._page_fragments(page))

    def test_partial_capture_markers_account_for_no_slot(self) -> None:
        self._single_component()
        self._asset("main-view.png")
        self._evidence_page(
            "<!-- capture-gap: slot=application-ui; date=2026-10-19 -->\n"
            "<!-- capture: slot=application-ui; asset=main-view.png -->\n"
        )

        result = self._evidence_coverage()

        partial = [item for item in result["figure_diagnostics"] if item["code"] == "capture-marker-partial"]
        self.assertEqual([(item["severity"], item["line"]) for item in partial], [("structural", 8), ("structural", 9)])
        self.assertEqual(self._slot(result)["state"], "unresolved")
        self.assertFalse(result["capture_ok"])

    def test_complete_capture_markers_raise_no_partial_diagnostic(self) -> None:
        self._single_component()
        self._asset("main-view.png")
        self._evidence_page(FIGURE_PAGE)
        self._evidence_page(
            "<!-- capture-gap: slot=application-ui; missing=screen capture; why=no approved live surface; date=2026-10-19 -->\n",
            "gap.md",
        )

        result = self._evidence_coverage()

        self.assertFalse([item for item in result["figure_diagnostics"] if item["code"] == "capture-marker-partial"])
        self.assertEqual(self._slot(result)["state"], "observed")

    def test_denied_capture_is_never_observed_but_a_dated_gap_still_accounts(self) -> None:
        self._single_component()
        self._asset("main-view.png", 'observed: "2026-12-10"\nsurface: "application-ui"\nstatus: "denied"\n')
        self._evidence_page(FIGURE_PAGE)

        denied = self._evidence_coverage()

        self.assertIn(("figure-no-access", "structural"), {(item["code"], item["severity"]) for item in denied["figure_diagnostics"]})
        self.assertEqual(self._slot(denied)["state"], "unresolved")
        self.assertEqual(denied["slot_summary"]["supported"], 0)
        self._evidence_page(
            "<!-- capture-gap: slot=application-ui; missing=screen capture; why=access denied; date=2026-12-10 -->\n",
            "gap.md",
        )

        with_gap = self._evidence_coverage()

        self.assertEqual(self._slot(with_gap)["state"], "approved-gap")
        self.assertEqual(with_gap["slot_summary"]["supported"], 0)
        self.assertFalse(with_gap["figures_ok"])

    def test_mixed_facet_component_has_one_slot_entry_and_does_not_lend_it(self) -> None:
        self._single_component()
        (self.docs / "_evidence" / "_discovery.md").write_text(
            "# Discovery registry\n\n| Component | Root | Facets |\n|---|---|---|\n"
            "| host-shell | `src/Host/` | `baseline`, `desktop-ui`, `installed-on-user-machines` |\n"
            "| package-worker | `src/Worker/` | `installed-on-user-machines` |\n",
            encoding="utf-8",
        )
        self._asset("main-view.png")
        self._evidence_page(FIGURE_PAGE)

        result = self._evidence_coverage()

        self.assertEqual(
            [(item["component"], item["slot"], item["state"]) for item in result["capture_slots"]],
            [("host-shell", "application-ui", "observed"), ("package-worker", "application-ui", "unresolved")],
        )

    def test_coverage_cli_requires_bound_documentation_root(self) -> None:
        with self.assertRaises(SystemExit) as raised:
            planner.main(["coverage"])

        self.assertEqual(raised.exception.code, 2)

    def test_plan_maps_changed_paths_to_records_and_citing_pages(self) -> None:
        dossier = self.docs / "_evidence" / "host-shell.md"
        dossier.write_text(
            """\
---
change_manifest:
  state: complete
  restated: [code-host-shell-001]
  retired: []
---

## `code-host-shell-001` Main view

- **where**: `src/Host/MainPage.xaml`
""",
            encoding="utf-8",
        )
        (self.docs / "host-shell-use-cases.md").write_text(
            """\
---
source_sets:
  - dossier: _evidence/host-shell.md
  - records: [code-host-shell-001]
---
""",
            encoding="utf-8",
        )
        with patch.object(planner, "_changed_paths", return_value=["src/Host/MainPage.xaml"]):
            result = planner.build_plan(
                self.root, "base", "head", self.docs, self.facets, self.bindings
            )

        self.assertEqual(result["changes"][0]["component"], "host-shell")
        self.assertEqual(result["changes"][0]["records"], ["code-host-shell-001"])
        self.assertEqual(result["changes"][0]["pages"], ["host-shell-use-cases.md"])
        self.assertFalse(result["template_stale_pages"])
        self.assertFalse(result["discovery_triggers"])

    def test_changed_template_marks_pages_with_an_older_version_stale(self) -> None:
        page = self.docs / "reference.md"
        page.write_text(
            """\
---
template: sample.template.md
template_version: 1.0.0
source_sets: []
---
""",
            encoding="utf-8",
        )
        with (
            patch.object(planner.traceability_records, "generated_pages", return_value=[page]),
            patch.object(planner, "_git", return_value="version: 2.0.0"),
        ):
            stale = planner._template_stale_pages(
                self.root, self.docs, [".github/templates/sample.template.md"], "head"
            )

        self.assertEqual(len(stale), 1)
        self.assertEqual(stale[0]["page"], "reference.md")
        self.assertEqual(stale[0]["current_template_version"], "2.0.0")
        self.assertEqual(stale[0]["action"], "rewrite")

    def _write_template(self, version: str, name: str = "10.10-doc-api-unit.template.md") -> str:
        relative = f"{TEMPLATE_DIR}/{name}"
        path = self.root / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(TEMPLATE.format(version=version), encoding="utf-8")
        return relative

    def _write_page(self, relative: str, stamp: str) -> Path:
        path = self.docs / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(GENERATED_PAGE.format(stamp=stamp), encoding="utf-8")
        return path

    def _classify(self, stamp: str, version: str, changed: list[str] | None = None) -> list[dict]:
        template = self._write_template(version)
        self._write_page("06-reference/api.md", stamp)
        return planner._template_stale_pages(self.root, self.docs, changed or [template])

    def test_template_names_match_across_directories_and_ordinal_prefixes(self) -> None:
        self.assertEqual(
            planner._template_name_key(f"{TEMPLATE_DIR}/10.10-doc-api-unit.template.md"),
            planner._template_name_key("doc-api-unit.template.md"),
        )
        self.assertEqual(
            planner._page_template_stamp(GENERATED_PAGE.format(stamp='"10.10-doc-api-unit.template.md@1.2.3"')),
            ("10.10-doc-api-unit.template.md", "1.2.3"),
        )

    def test_stamp_equal_to_current_template_version_is_not_selected(self) -> None:
        # The previous_stamp names an older version; only the active stamp counts.
        self.assertEqual(self._classify('"10.10-doc-api-unit.template.md@1.2.4"', "1.2.4"), [])

    def test_patch_bump_after_template_rename_is_a_mechanical_stamp_refresh(self) -> None:
        old = f"{OLD_TEMPLATE_DIR}/doc-api-unit.template.md"
        new = f"{TEMPLATE_DIR}/10.10-doc-api-unit.template.md"

        stale = self._classify('"doc-api-unit.template.md@1.2.0"', "1.2.4", [old, new])

        self.assertEqual(len(stale), 1)
        self.assertEqual(stale[0]["template"], new)
        self.assertEqual(stale[0]["page_template_version"], "1.2.0")
        self.assertEqual(stale[0]["current_template_version"], "1.2.4")
        self.assertEqual(stale[0]["action"], "mechanical")
        self.assertEqual(stale[0]["reason"], "template patch bump 1.2.0→1.2.4: stamp refresh only")

    def test_minor_version_change_is_a_rewrite(self) -> None:
        stale = self._classify('"10.10-doc-api-unit.template.md@1.1.0"', "1.2.4")

        self.assertEqual([item["action"] for item in stale], ["rewrite"])
        self.assertIn("minor", stale[0]["reason"])
        self.assertIn("1.1.0→1.2.4", stale[0]["reason"])

    def test_major_version_change_is_a_rewrite(self) -> None:
        stale = self._classify('"doc-api-unit.template.md@1.2.4"', "2.0.0")

        self.assertEqual([item["action"] for item in stale], ["rewrite"])
        self.assertIn("major", stale[0]["reason"])
        self.assertIn("1.2.4→2.0.0", stale[0]["reason"])

    def test_unparsable_or_missing_stamp_version_is_a_rewrite(self) -> None:
        for stamp, page_version in (("doc-api-unit.template.md@draft", "draft"), ('"doc-api-unit.template.md"', None)):
            with self.subTest(stamp=stamp):
                stale = self._classify(stamp, "1.2.4")

                self.assertEqual([item["action"] for item in stale], ["rewrite"])
                self.assertEqual(stale[0]["page_template_version"], page_version)
                self.assertIn("unparsable or missing", stale[0]["reason"])

    def test_stamp_naming_a_removed_template_is_a_rewrite(self) -> None:
        self._write_page("06-reference/api.md", '"doc-api-unit.template.md@1.2.0"')

        stale = planner._template_stale_pages(
            self.root, self.docs, [f"{OLD_TEMPLATE_DIR}/doc-api-unit.template.md"]
        )

        self.assertEqual([item["action"] for item in stale], ["rewrite"])
        self.assertEqual(stale[0]["reason"], "template not found")

    def _plan_with_review(self, scopes: list[str]) -> dict:
        template = self._write_template("1.2.4")
        self._write_page("06-reference/api.md", '"doc-api-unit.template.md@1.2.0"')
        self._write_page("06-reference/units/other.md", '"doc-api-unit.template.md@1.1.0"')
        self._write_page("02-architecture/arch.md", '"10.10-doc-api-unit.template.md@1.2.1"')
        self._write_page("05-guides/current.md", '"10.10-doc-api-unit.template.md@1.2.4"')
        with patch.object(planner, "_changed_paths", return_value=[template]):
            return planner.build_plan(self.root, "base", None, self.docs, self.facets, self.bindings, scopes)

    def test_plan_selects_template_pages_by_semver_without_review(self) -> None:
        result = self._plan_with_review([])

        self.assertEqual(
            {item["page"]: item["action"] for item in result["selected_pages"]},
            {
                "02-architecture/arch.md": "mechanical",
                "06-reference/api.md": "mechanical",
                "06-reference/units/other.md": "rewrite",
            },
        )
        self.assertEqual(result["selection_summary"], {"mechanical": 2, "rewrite": 1, "review": 0, "total": 3})

    def test_review_scope_prefix_overrides_template_classification(self) -> None:
        result = self._plan_with_review(["06-reference"])

        selected = {item["page"]: item for item in result["selected_pages"]}
        self.assertEqual(
            {page: item["action"] for page, item in selected.items()},
            {
                "02-architecture/arch.md": "mechanical",
                "06-reference/api.md": "review",
                "06-reference/units/other.md": "review",
            },
        )
        self.assertEqual(selected["06-reference/units/other.md"]["reason"], "in-depth review requested for 06-reference")
        self.assertEqual(
            {item["page"]: item["action"] for item in result["template_stale_pages"]}["06-reference/units/other.md"],
            "review",
        )
        self.assertEqual(result["selection_summary"], {"mechanical": 1, "rewrite": 0, "review": 2, "total": 3})
        self.assertEqual(result["review_scopes"], [{"prefix": "06-reference", "pages": 2}])

    def test_review_scope_dot_selects_every_generated_page(self) -> None:
        result = self._plan_with_review(["."])

        self.assertEqual(
            {item["page"]: (item["action"], item["reason"]) for item in result["selected_pages"]},
            {
                page: ("review", "in-depth review requested for .")
                for page in (
                    "02-architecture/arch.md",
                    "05-guides/current.md",
                    "06-reference/api.md",
                    "06-reference/units/other.md",
                )
            },
        )
        self.assertEqual(result["selection_summary"]["review"], 4)

    @unittest.skipUnless(shutil.which("git"), "git is required")
    def test_working_tree_mode_reads_unstaged_and_untracked_files_and_fingerprints_them(self) -> None:
        def git(*args: str) -> str:
            return subprocess.run(
                ["git", *args], cwd=self.root, check=True, capture_output=True, text=True
            ).stdout.strip()

        git("init", "--quiet")
        git("config", "user.email", "planner-test@example.invalid")
        git("config", "user.name", "Planner Test")
        git("config", "commit.gpgsign", "false")
        git("config", "core.autocrlf", "false")
        template = self._write_template("1.2.0")
        self._write_page("06-reference/api.md", '"doc-api-unit.template.md@1.2.0"')
        git("add", "--all")
        git("commit", "--quiet", "-m", "baseline")
        base = git("rev-parse", "HEAD")
        self._write_template("1.2.3")
        untracked = self.root / "src" / "Host" / "NewView.xaml"
        untracked.parent.mkdir(parents=True)
        untracked.write_text("<Page />\n", encoding="utf-8")

        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            code = planner.main([
                "plan", "--base", base, "--repo-root", str(self.root), "--docs-root", str(self.docs),
                "--facets", str(self.facets), "--bindings", str(self.bindings),
            ])
        result = json.loads(output.getvalue())

        self.assertEqual(code, 0)
        self.assertTrue(result["working_tree"])
        self.assertIsNone(result["head"])
        self.assertEqual(
            sorted(item["path"] for item in result["changes"]), sorted([template, "src/Host/NewView.xaml"])
        )
        self.assertEqual(
            result["dirty_fingerprint"],
            {
                template: hashlib.sha256((self.root / template).read_bytes()).hexdigest(),
                "src/Host/NewView.xaml": hashlib.sha256(untracked.read_bytes()).hexdigest(),
            },
        )
        self.assertEqual(
            [(item["page"], item["action"]) for item in result["template_stale_pages"]],
            [("06-reference/api.md", "mechanical")],
        )

        git("add", "--all")
        git("commit", "--quiet", "-m", "change")
        committed = planner.build_plan(self.root, base, "HEAD", self.docs, self.facets, self.bindings)

        self.assertFalse(committed["working_tree"])
        self.assertNotIn("dirty_fingerprint", committed)
        self.assertEqual([item["action"] for item in committed["template_stale_pages"]], ["mechanical"])


STRUCTURE_ROUTES = (
    ("Home", "None", "flat"),
    ("Getting started", "Audience", "audience"),
    ("Architecture", "Component", "component, grouped"),
    ("Use cases", "Goal group", "goal-group"),
    ("Infrastructure", "Environment", "environment"),
    ("Reference", "Component", "component, grouped"),
    ("Other components", "Tooling kind", "tooling-kind"),
    ("Validation", "Test surface", "test-surface"),
    ("Security", "Assessed scope", "assessed-scope"),
    ("DevOps", "Pipeline or release route", "delivery"),
    ("Appendix", "Record type", "record-type"),
)

PLACEMENT_FACETS = """\
# Component facets

```yaml
facet_catalogue:
  composition:
    default_axis: surface
    default_shapes: {architecture: system-or-logical-architecture, reference: reference-entry, use_cases: use-case, security: security-posture, other_components: minor-component}
  facets:
    baseline:
      axis: baseline
      chapters:
        architecture: {required: [purpose]}
        reference: {required: [contracts]}
        security: {required: [scope]}
    http-api:
      chapters:
        reference: {shape: api-unit, required: [operations], capture_slots: [api-explorer]}
    web-ui:
      chapters:
        use_cases: {required: [user-goals], capture_slots: [application-ui]}
```
"""

PLACEMENT_SHAPES = """\
# Page shapes

| Page shape | Template | Chapters |
|---|---|---|
| Chapter or section overview | `t-overview.template.md` | All |
| System or logical architecture | `t-arch.template.md` | Architecture |
| API unit | `t-api.template.md` | Reference |
| Use case | `t-uc.template.md` | Use cases |
| Minor component | `t-minor.template.md` | Other components, Appendix |
| Security posture | `t-sec.template.md` | Security |
"""


class PlacementCoverageTests(unittest.TestCase):
    """Fixtures for the placement part of the single coverage gate."""

    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory(dir=Path.cwd(), prefix=".doc-placement-test-")
        self.root = Path(self.temp.name)
        self.context = self.root / "ctx"
        self.context.mkdir()
        self.docs = self.root / "src" / "docs"
        (self.docs / "_evidence").mkdir(parents=True)
        self.facets = self.context / "10.20-component-facets.md"
        self.facets.write_text(PLACEMENT_FACETS, encoding="utf-8")
        self.bindings = self.context / "10.50-documentation-bindings.md"
        self.bindings.write_text("# Bindings\n", encoding="utf-8")
        self.structure = self.context / "10.60-documentation-structure.md"
        rows = "".join(
            f"| {chapter} | {axis} | {modes} | `c{index:02d}.md` |\n"
            for index, (chapter, axis, modes) in enumerate(STRUCTURE_ROUTES, start=1)
        )
        self.structure.write_text(
            "# Structure\n\n| Chapter | Pivot axis | Modes | Contract |\n|---|---|---|---|\n" + rows,
            encoding="utf-8",
        )
        for index in range(1, len(STRUCTURE_ROUTES) + 1):
            (self.context / f"c{index:02d}.md").write_text("# Contract\n\n## Checks\n\nVerify.\n", encoding="utf-8")
        self.shapes = self.context / "20.30-page-shape-catalogue.md"
        self.shapes.write_text(PLACEMENT_SHAPES, encoding="utf-8")
        templates = self.root / ".github" / "templates" / "10.20-app-documentation"
        templates.mkdir(parents=True)
        for name in ("t-overview", "t-arch", "t-api", "t-uc", "t-minor", "t-sec"):
            (templates / f"{name}.template.md").write_text(f"# {name}\n", encoding="utf-8")
        self.templates = templates
        self.folders = {}
        for index, (chapter, _, _) in enumerate(STRUCTURE_ROUTES, start=1):
            folder = self.docs / f"{index:02d}-{planner._slug(chapter).replace('_', '-')}"
            folder.mkdir()
            (folder / "metadata.yml").write_text(f"label: {chapter}\norder: {index}\n", encoding="utf-8")
            self.folders[chapter] = folder
        (self.docs / "index.md").write_text("---\ntitle: Home\n---\n# Home\n", encoding="utf-8")

    def tearDown(self) -> None:
        self.temp.cleanup()

    def _components(self, components: list[dict[str, str]]) -> None:
        lines = ["# Discovery\n\n| Id | Path | Priority | Class | Facets | Group |\n|---|---|---|---|---|---|\n"]
        for item in components:
            lines.append(
                f"| `{item['key']}` | `src/{item['key']}/` | {item.get('priority', 'core')} | "
                f"{item.get('class', 'application')} | {item['facets']} | {item.get('group', '')} |\n"
            )
            dossier = self.docs / "_evidence" / item["key"] / "code.md"
            dossier.parent.mkdir(parents=True, exist_ok=True)
            dossier.write_text(f"## `code-{item['key']}-01` Entry\n\n- **where**: `src/{item['key']}/Program.cs`\n", encoding="utf-8")
        (self.docs / "_evidence" / "_discovery.md").write_text("".join(lines), encoding="utf-8")

    def _write_site(
        self,
        components: list[dict[str, str]],
        relevant: dict[str, list[str]],
        modes: dict[str, str] | None = None,
        home_of=None,
        mutate_rows=None,
        fingerprint: bool = True,
        layout_extension: tuple[str, ...] = (),
    ) -> None:
        self._components(components)
        modes = modes or {}
        catalogue = planner._catalogue_facets(self.facets)
        parsed = planner._components(self.docs, set(catalogue))
        counted = [item for item in parsed if "aggregate" not in item.component_type.casefold()]
        expected, _ = planner._expected_obligations(counted, catalogue)
        groups = {item["key"]: item.get("group", "") for item in components}
        layout = []
        for chapter, axis, _ in STRUCTURE_ROUTES:
            names = relevant.get(chapter, [item.key for item in counted if item.priority not in {"tooling", "peripheral"}])
            group_names = sorted({groups[name] or name for name in names})
            mode = modes.get(chapter, "flat")
            layout_values = [chapter, axis, "; ".join(names) or "-", "; ".join(group_names) or "-", mode, "Registry rows"]
            layout.append("| " + " | ".join([*layout_values, *("-" for _ in layout_extension)]) + " |\n")
        rows = []
        pages: dict[Path, tuple[list[str], set[str]]] = {}
        for key in sorted(expected):
            component, chapter, facet, element = key
            folder = self.folders[chapter]
            mode = modes.get(chapter, "flat")
            if home_of is not None and mode in {"component", "grouped"}:
                page = folder / home_of(component, chapter) / "00-overview.md"
            else:
                page = folder / "01-shared.md"
            pages.setdefault(page, ([], set()))[0].append(element)
            pages[page][1].add(component)
            relative = page.relative_to(self.docs).as_posix()
            rows.append([component, chapter, facet, element, relative, element, "Chapter or section overview", "covered", f"code-{component}-01", "-"])
        if mutate_rows is not None:
            rows = mutate_rows(rows)
        for page, (elements, owners) in pages.items():
            page.parent.mkdir(parents=True, exist_ok=True)
            body = f"Components: {', '.join(sorted(owners))}.\n\n" + "".join(
                f"## {element}\n\nText.\n\n" for element in sorted(set(elements))
            )
            gaps = "".join(
                f"<!-- capture-gap: slot={slot}; missing=capture; why=no live surface; date=2026-11-13 -->\n"
                for slot in ("api-explorer", "application-ui")
            )
            page.write_text(f"---\ntitle: Page\nsource_sets:\n  - fixture\n---\n# Page\n\n{body}{gaps}", encoding="utf-8")
        table = "".join("| " + " | ".join(row) + " |\n" for row in rows)
        inventory = self.docs / "_evidence" / "_page-inventory.md"
        layout_columns = [
            "Chapter", "Axis", "Relevant components", "Relevant groups", "Mode", "Evidence", *layout_extension,
        ]
        layout_header = "| " + " | ".join(layout_columns) + " |"
        layout_separator = "| " + " | ".join("---" for _ in layout_columns) + " |"

        def write(inputs: dict[str, str] | None) -> None:
            frontmatter = yaml.safe_dump(
                {"title": "Inventory", "publish": False, "coverage_schema_version": 1, "coverage_inputs": inputs or {}},
                sort_keys=False,
            )
            inventory.write_text(
                f"---\n{frontmatter}---\n\n# Inventory\n\n## Pages\n\n| Path | Settled title | Shape | Writer |\n|---|---|---|---|\n\n"
                f"## Layout decisions\n\n{layout_header}\n{layout_separator}\n{''.join(layout)}\n"
                "## Coverage obligations\n\n| Component | Chapter | Facet | Element | Path | Fragment | Shape | Disposition | Evidence | Blocking reason |\n"
                f"|---|---|---|---|---|---|---|---|---|---|\n{table}",
                encoding="utf-8",
            )

        write(None)
        if fingerprint:
            write(planner.coverage_inputs(self.root, self.docs, self.facets, self.bindings, self.structure, self.shapes))

    def _coverage(self) -> dict:
        return planner.build_coverage(
            self.docs, self.facets, self.bindings,
            repo_root=self.root, structure_path=self.structure, shapes_path=self.shapes,
        )

    def _reasons(self, result: dict) -> list[str]:
        return [item["reason"] for item in result["placement"]["findings"]]

    API = {"key": "api", "facets": "baseline, http-api", "group": "backend"}
    PANEL = {"key": "panel", "facets": "baseline, web-ui", "group": "frontend"}

    def _two_applications(self, **kwargs) -> None:
        self._write_site(
            [self.API, self.PANEL],
            relevant={},
            modes={"Architecture": "grouped", "Reference": "grouped", "Infrastructure": "environment", "Security": "assessed-scope"},
            home_of=lambda component, chapter: f"0{1 if component == 'api' else 2}.00-{component}",
            **kwargs,
        )

    def test_two_applications_with_separate_homes_and_mixed_axes_pass(self) -> None:
        self._two_applications()
        result = self._coverage()
        self.assertEqual(result["placement"]["findings"], [])
        self.assertEqual(result["placement"]["stale_inputs"], [])
        self.assertTrue(result["ok"], result)

    def test_unchanged_rerun_is_idempotent(self) -> None:
        self._two_applications()
        first = json.dumps(self._coverage(), sort_keys=True)
        inputs = planner.coverage_inputs(self.root, self.docs, self.facets, self.bindings, self.structure, self.shapes)
        self.assertEqual(json.dumps(self._coverage(), sort_keys=True), first)
        self.assertEqual(planner.coverage_inputs(self.root, self.docs, self.facets, self.bindings, self.structure, self.shapes), inputs)

    def test_six_column_layout_inventory_remains_valid(self) -> None:
        self._write_site([self.API], relevant={})
        self.assertTrue(self._coverage()["ok"])

    def test_nine_column_layout_inventory_is_valid(self) -> None:
        self._write_site(
            [self.API],
            relevant={},
            layout_extension=("Sub-layout", "Page order", "Deciding record"),
        )
        self.assertTrue(self._coverage()["ok"])

    def test_eight_column_layout_inventory_is_rejected(self) -> None:
        self._write_site(
            [self.API],
            relevant={},
            layout_extension=("Sub-layout", "Page order"),
        )
        reasons = self._reasons(self._coverage())
        column_finding = next(reason for reason in reasons if "Layout decisions' columns must be exactly" in reason)
        self.assertIn("Sub-layout", column_finding)
        self.assertIn("Deciding record", column_finding)

    def test_second_component_kept_in_flat_layout_is_collapsed(self) -> None:
        self._write_site([self.API, self.PANEL], relevant={})
        reasons = self._reasons(self._coverage())
        self.assertTrue(any(reason.startswith("collapsed multi-component coverage") for reason in reasons), reasons)

    def test_shared_home_folder_fails_in_component_mode(self) -> None:
        worker = {"key": "worker", "facets": "baseline, http-api", "group": "backend"}
        self._write_site(
            [self.API, worker], relevant={}, modes={"Architecture": "component", "Reference": "component"},
            home_of=lambda component, chapter: "01.00-backend",
        )
        reasons = self._reasons(self._coverage())
        self.assertTrue(any("is shared by" in reason for reason in reasons), reasons)

    def test_two_components_in_one_release_group_pass_with_component_homes(self) -> None:
        worker = {"key": "worker", "facets": "baseline, http-api", "group": "backend"}
        self._write_site(
            [self.API, worker], relevant={}, modes={"Architecture": "component", "Reference": "component"},
            home_of=lambda component, chapter: f"0{1 if component == 'api' else 2}.00-{component}",
        )
        self.assertEqual(self._reasons(self._coverage()), [])

    def test_single_application_and_its_library_pass_flat(self) -> None:
        library = {"key": "lib", "facets": "baseline", "group": "backend", "priority": "supporting", "class": "library"}
        self._write_site([self.API, library], relevant={"Architecture": ["api"], "Reference": ["api"]})
        self.assertEqual(self._reasons(self._coverage()), [])

    def test_mention_only_component_has_missing_rows(self) -> None:
        self._two_applications(mutate_rows=lambda rows: [row for row in rows if row[0] != "panel"])
        findings = self._coverage()["placement"]["findings"]
        missing = [item for item in findings if item["reason"].startswith("expected obligation has no row")]
        self.assertTrue(missing and all(item["component"] == "panel" for item in missing), findings)
        self.assertTrue(all(item["expected_home"] and item["disposition"] == "missing" for item in missing))

    def test_aggregate_cannot_own_rows_or_supply_component_evidence(self) -> None:
        aggregate = {"key": "product", "facets": "baseline, http-api, web-ui", "class": "product-aggregate", "group": "product"}

        def mutate(rows):
            rows[0][8] = "code-product-01"
            return rows + [["product", "Architecture", "baseline", "purpose", rows[0][4], "-", rows[0][6], "covered", "code-product-01", "-"]]

        self._write_site(
            [aggregate, self.API, self.PANEL], relevant={},
            modes={"Architecture": "grouped", "Reference": "grouped", "Security": "assessed-scope"},
            home_of=lambda component, chapter: f"0{1 if component == 'api' else 2}.00-{component}",
            mutate_rows=mutate,
        )
        result = self._coverage()
        reasons = self._reasons(result)
        self.assertEqual(result["placement"]["aggregate_components"], ["product"])
        self.assertIn("an aggregate cannot own a coverage obligation", reasons)
        self.assertTrue(any("a mention or aggregate record does not discharge it" in reason for reason in reasons), reasons)

    def test_absent_inventory_tables_and_fingerprints_fail_closed(self) -> None:
        self._components([self.API])
        self.assertIn("page inventory is missing", self._reasons(self._coverage()))
        (self.docs / "_evidence" / "_page-inventory.md").write_text("# Inventory\n\n## Pages\n", encoding="utf-8")
        reasons = self._reasons(self._coverage())
        self.assertIn("page inventory has no 'Layout decisions' table", reasons)
        self.assertIn("page inventory has no 'Coverage obligations' table", reasons)
        self.assertIn("coverage_inputs fingerprint map is missing", reasons)
        self.assertIn("coverage_schema_version must be 1", reasons)

    def test_changed_input_marks_rows_stale(self) -> None:
        self._two_applications()
        self.facets.write_text(PLACEMENT_FACETS + "\n<!-- changed -->\n", encoding="utf-8")
        result = self._coverage()
        stale = {item["input"]: item for item in result["placement"]["stale_inputs"]}
        self.assertIn("ctx/10.20-component-facets.md", stale)
        self.assertEqual(stale["ctx/10.20-component-facets.md"]["affected_rows"], result["placement"]["rows"])
        self.assertFalse(result["ok"])

    def test_dispositions_never_hide_missing_structural_content(self) -> None:
        def mutate(rows):
            rows[0][7] = "planned"
            rows[1][7] = "evidence-gap"
            rows[1][9] = "Not written yet"
            rows.append(["api", "Reference", "http-api", "api-explorer", "-", "-", "API unit", "evidence-gap", "code-api-01", "No approved live surface"])
            return rows

        self._two_applications(mutate_rows=mutate)
        reasons = self._reasons(self._coverage())
        self.assertTrue(any(reason.startswith("planned obligations never pass") for reason in reasons), reasons)
        self.assertEqual(sum("never structural content" in reason for reason in reasons), 1, reasons)

    def test_metadata_mapped_folder_names_resolve_and_missing_mapping_fails(self) -> None:
        self.folders["Architecture"].rename(self.docs / "03.00-design")
        self.folders["Architecture"] = self.docs / "03.00-design"
        self._two_applications()
        self.assertEqual(self._reasons(self._coverage()), [])
        (self.docs / "03.00-design" / "metadata.yml").unlink()
        reasons = self._reasons(self._coverage())
        self.assertIn("canonical chapter has no folder mapped by metadata.yml order", reasons)

    def test_serialization_rejects_pipes_duplicates_and_unknown_values(self) -> None:
        def mutate(rows):
            rows[0] = rows[0][:5] + ["a|b"] + rows[0][6:]
            rows[1][7] = "done"
            return rows + [list(rows[2])]

        self._two_applications(mutate_rows=mutate)
        inventory = self.docs / "_evidence" / "_page-inventory.md"
        inventory.write_text(
            inventory.read_text(encoding="utf-8").replace("| Infrastructure | Environment |", "| Infrastructure | Environment | x |", 1),
            encoding="utf-8",
        )
        reasons = self._reasons(self._coverage())
        self.assertTrue(any("embedded pipes are not allowed" in reason for reason in reasons), reasons)
        self.assertIn("unknown disposition", reasons)
        self.assertTrue(any(reason.startswith("'Coverage obligations' duplicates key") for reason in reasons), reasons)

    def test_routing_fails_closed_without_contract_route_or_template_binding(self) -> None:
        self._two_applications()
        (self.context / "c03.md").unlink()
        (self.templates / "t-orphan.template.md").write_text("# orphan\n", encoding="utf-8")
        self.structure.write_text(self.structure.read_text(encoding="utf-8").replace("| DevOps |", "| Deliveries |"), encoding="utf-8")
        reasons = self._reasons(self._coverage())
        self.assertIn("routed chapter contract is missing", reasons)
        self.assertIn("page template has no shape binding", reasons)
        self.assertIn("chapter has no route; a generic fallback is not permitted", reasons)

    def test_split_template_routes_bind_exact_paths_and_fingerprint_sibling_templates(self) -> None:
        chapters = self.templates.with_name("10.21-app-documentation-chapters")
        security = self.templates.with_name("10.22-app-documentation-security")
        for folder, name in ((chapters, "t-overview"), (security, "t-sec")):
            folder.mkdir()
            (self.templates / f"{name}.template.md").rename(folder / f"{name}.template.md")
            reference = f"../{folder.name}/{name}.template.md"
            self.shapes.write_text(
                self.shapes.read_text(encoding="utf-8").replace(f"`{name}.template.md`", f"`{reference}`"),
                encoding="utf-8",
            )
        self._two_applications()
        self.assertTrue(self._coverage()["ok"])
        inputs = planner.coverage_inputs(self.root, self.docs, self.facets, self.bindings, self.structure, self.shapes)
        self.assertIn(".github/templates/10.21-app-documentation-chapters/t-overview.template.md", inputs)
        for folder in (chapters, security):
            with self.subTest(folder=folder.name):
                orphan = folder / "unbound.template.md"
                orphan.write_text("# Unbound\n", encoding="utf-8")
                self.assertIn("page template has no shape binding", self._reasons(self._coverage()))
                orphan.unlink()
        self.shapes.write_text(
            self.shapes.read_text(encoding="utf-8").replace("../10.22-app-documentation-security/", ""),
            encoding="utf-8",
        )
        self.assertIn("bound template does not exist", self._reasons(self._coverage()))

    def test_malformed_catalogue_and_unknown_conditions_fail_closed(self) -> None:
        self._two_applications()
        cases = (
            "# No catalogue\n",
            "```yaml\nfacet_catalogue: [\n```\n",
            "```yaml\nfacet_catalogue: {facets: []}\n```\n",
            PLACEMENT_FACETS.replace("security: {required: [scope]}", "security: {required: {scope: true}}"),
            PLACEMENT_FACETS.replace("security: {required: [scope]}", "securty: {required: [scope]}"),
            PLACEMENT_FACETS.replace("security: {required: [scope]}", "security: {when: maybe, required: [scope]}"),
            PLACEMENT_FACETS.replace("security: {required: [scope]}", "security: {required: [scope], required: []}"),
        )
        for text in cases:
            with self.subTest(catalogue=text):
                self.facets.write_text(text, encoding="utf-8")
                with self.assertRaises(ValueError):
                    planner._catalogue_facets(self.facets)
                result = self._coverage()
                self.assertFalse(result["ok"])
                self.assertTrue(result["unmatched_components_or_facets"])

    def test_security_absence_removes_only_explicitly_conditional_obligations(self) -> None:
        self._two_applications()
        text = PLACEMENT_FACETS.replace(
            "security: {required: [scope]}",
            'security: {when: "the binding declares security inputs", required: [scope]}',
        ).replace(
            "    http-api:\n      chapters:\n",
            "    http-api:\n      chapters:\n        security: {required: [authentication]}\n",
        )
        self.facets.write_text(text, encoding="utf-8")
        facets = planner._catalogue_facets(self.facets)
        for declaration in ("none", "none; no source is bound"):
            with self.subTest(declaration=declaration):
                self.bindings.write_text(
                    f"| Input | Value |\n|---|---|\n| Requirement sources | {declaration} |\n", encoding="utf-8",
                )
                selected = planner._conditioned_facets(facets, self.bindings)
                expected, _ = planner._expected_obligations([planner.Component("api", facets={"http-api"})], selected)
                self.assertNotIn(("api", "Security", "baseline", "scope"), expected)
                self.assertIn(("api", "Security", "http-api", "authentication"), expected)
                self.assertIn(("api", "Reference", "http-api", "operations"), expected)
        self._two_applications(mutate_rows=lambda rows: [
            row for row in rows if not (row[1] == "Security" and row[2] == "baseline")
        ])
        self.assertTrue(self._coverage()["ok"])
        self.bindings.write_text(
            "| Input | Value |\n|---|---|\n| Requirement sources | `security/source.md` |\n", encoding="utf-8",
        )
        selected = planner._conditioned_facets(facets, self.bindings)
        expected, _ = planner._expected_obligations([planner.Component("api", facets={"http-api"})], selected)
        self.assertIn(("api", "Security", "baseline", "scope"), expected)
        for declaration in ("", "-", "unknown", "unbound", "unavailable"):
            with self.subTest(declaration=declaration):
                self.bindings.write_text(
                    f"| Input | Value |\n|---|---|\n| Security inputs | {declaration} |\n", encoding="utf-8",
                )
                with self.assertRaisesRegex(ValueError, "explicit security-input binding"):
                    planner._conditioned_facets(facets, self.bindings)
        self.bindings.write_text("# No declaration\n", encoding="utf-8")
        result = self._coverage()
        self.assertFalse(result["ok"])
        self.assertTrue(any("explicit security-input binding" in item["reason"] for item in result["unmatched_components_or_facets"]))

    def test_empty_obligation_set_cannot_pass_placement(self) -> None:
        self._two_applications()
        self.facets.write_text(
            re.sub(r"required: \[[^]]+\]", "required: []", PLACEMENT_FACETS), encoding="utf-8",
        )
        self.assertIn("facet catalogue produced no required coverage obligations", self._reasons(self._coverage()))

    def test_shape_not_bound_for_chapter_fails(self) -> None:
        def mutate(rows):
            rows[0][6] = "Use case"
            return rows

        self._two_applications(mutate_rows=mutate)
        self.assertTrue(any("is not bound for this chapter" in reason for reason in self._reasons(self._coverage())))

    def _plan_all_rows(self, rows):
        for row in rows:
            row[7] = "planned"
            row[9] = "Future page"
        return rows

    def test_planned_homes_pass_structure_without_existing_pages_but_fail_content(self) -> None:
        self._two_applications(mutate_rows=self._plan_all_rows)
        for chapter in ("Architecture", "Reference"):
            for page in self.folders[chapter].rglob("*.md"):
                page.unlink()
        result = self._coverage()
        reasons = self._reasons(result)
        self.assertTrue(reasons)
        self.assertTrue(all(reason.startswith("planned obligations never pass") for reason in reasons), reasons)
        self.assertFalse(result["ok"])
        self.assertEqual(result["placement"]["rows"], result["placement"]["expected_obligations"])

    def test_planned_missing_invalid_and_flat_paths_do_not_supply_homes(self) -> None:
        self._two_applications(mutate_rows=self._plan_all_rows)
        inventory = self.docs / "_evidence" / "_page-inventory.md"
        original = inventory.read_text(encoding="utf-8")
        for path in ("-", "../outside.md", "wrong/01-page.md", "03-architecture/01-flat.md", "03-architecture/01.00-api/not-markdown.txt"):
            with self.subTest(path=path):
                text = re.sub(r"03-architecture/01\.00-api/00-overview\.md", lambda _: path, original)
                inventory.write_text(text, encoding="utf-8")
                reasons = self._reasons(self._coverage())
                self.assertIn("relevant component or group has no home folder in this chapter", reasons)
                if path != "03-architecture/01-flat.md":
                    self.assertTrue(any("page placement must be" in reason for reason in reasons), reasons)

    def test_planned_conflicting_and_shared_homes_fail(self) -> None:
        self._two_applications(mutate_rows=self._plan_all_rows)
        inventory = self.docs / "_evidence" / "_page-inventory.md"
        text = inventory.read_text(encoding="utf-8")
        inventory.write_text(text.replace("02.00-panel", "01.00-api"), encoding="utf-8")
        self.assertTrue(any("is shared by" in reason for reason in self._reasons(self._coverage())))
        inventory.write_text(
            text.replace("06-reference/01.00-api/00-overview.md", "06-reference/03.00-alternative/00-overview.md", 1),
            encoding="utf-8",
        )
        self.assertIn("component or group has conflicting home folders in this chapter", self._reasons(self._coverage()))

    def test_planned_rows_still_validate_evidence_and_shape(self) -> None:
        def mutate(rows):
            self._plan_all_rows(rows)
            rows[0][8] = "data-administration-portal-preference-keys"
            rows[1][8] = "-"
            rows[2][6] = "Not a bound shape"
            return rows

        self._two_applications(mutate_rows=mutate)
        reasons = self._reasons(self._coverage())
        self.assertTrue(any("does not resolve to a dossier record" in reason for reason in reasons), reasons)
        self.assertIn("planned obligation needs component-addressed evidence", reasons)
        self.assertTrue(any("is not bound for this chapter" in reason for reason in reasons), reasons)

    def test_descriptive_heading_and_table_evidence_resolve_and_duplicates_fail(self) -> None:
        self._two_applications()
        dossier = self.docs / "_evidence" / "api" / "code.md"
        inventory = self.docs / "_evidence" / "_page-inventory.md"
        text = inventory.read_text(encoding="utf-8")
        for definition in (
            "## `code-customization-unparented-census-membership` Census\n\n- **where**: `src/api/Program.cs`\n",
            "| `code-customization-unparented-census-membership` | Census | `src/api/Program.cs` |\n",
        ):
            with self.subTest(definition=definition):
                dossier.write_text(definition, encoding="utf-8")
                inventory.write_text(text.replace("code-api-01", "code-customization-unparented-census-membership"), encoding="utf-8")
                self.assertEqual(self._reasons(self._coverage()), [])
                record = next(item for item in planner._records(self.docs) if item.dossier == dossier)
                self.assertEqual(record.where, ("src/api/Program.cs",))
                dossier.write_text(definition + definition, encoding="utf-8")
                self.assertTrue(any("duplicate component-addressed records" in reason for reason in self._reasons(self._coverage())))

    def test_minor_facets_route_detail_home_and_keep_shared_contributions(self) -> None:
        context = Path(__file__).resolve().parents[2] / ".copilot/context/10.20-app-documentation"
        facets = planner._catalogue_facets(context / "10.20-component-facets.md")
        components = [
            planner.Component("cli", facets={"command-line-tool"}, priority="tooling"),
            planner.Component("test-library", facets={"library-sdk", "test-system"}, priority="tooling"),
            planner.Component("automation", facets={"command-line-tool", "infrastructure-definition", "test-system"}, priority="tooling"),
            planner.Component("unassigned", facets={"baseline"}, priority="tooling", component_type="artifact-family"),
        ]
        expected, optional = planner._expected_obligations(components, facets)
        declared_elements = {
            (component.key, facet, element)
            for component in components
            for facet in component.facets - {"baseline"}
            for elements in facets[facet].required.values()
            for element in elements
        }
        self.assertEqual(
            {(component, facet, element) for component, _, facet, element in expected if facet != "baseline"},
            declared_elements,
        )
        for component in components:
            own = [key for key in expected if key[0] == component.key]
            self.assertIn((component.key, "Other components", "baseline", "component-entry"), own)
            self.assertFalse(any(key[1] in {"Architecture", "Reference", "Use cases", "Security", "DevOps"} for key in own))
        for chapter, facet in (("Infrastructure", "infrastructure-definition"), ("Validation", "test-system")):
            self.assertEqual(
                {(key[0], key[3]) for key in expected if key[1] == chapter},
                {
                    (component.key, element)
                    for component in components if facet in component.facets
                    for element in facets[facet].required[planner._slug(chapter)]
                },
            )
        self.assertIn(("cli", "Other components", "command-line-tool", "command-help-output"), optional)
        self.assertNotIn(("cli", "Reference", "command-line-tool", "command-help-output"), optional)
        self.assertEqual({shape for key, shape in expected.items() if key[1] == "Other components"}, {"minor-component"})

    def test_minor_is_not_required_or_permitted_as_an_application_home(self) -> None:
        cli = {"key": "cli", "facets": "baseline, http-api", "priority": "tooling"}
        self._write_site([self.API, cli], relevant={"Other components": ["cli"]})
        self.assertEqual(self._reasons(self._coverage()), [])
        inventory = self.docs / "_evidence" / "_page-inventory.md"
        text = inventory.read_text(encoding="utf-8")
        inventory.write_text(text.replace("| Architecture | Component | api |", "| Architecture | Component | api; cli |"), encoding="utf-8")
        self.assertIn("a minor component cannot own a main-chapter application home", self._reasons(self._coverage()))

    def test_peripheral_detail_uses_appendix_without_losing_elements(self) -> None:
        facets = planner._catalogue_facets(self.facets)
        components = [planner.Component("fixture", facets={"http-api"}, priority="peripheral")]
        expected, optional = planner._expected_obligations(components, facets)
        self.assertEqual(expected, {
            ("fixture", "Appendix", "http-api", "operations"): "minor-component",
            ("fixture", "Appendix", "baseline", "component-entry"): "minor-component",
        })
        self.assertEqual(optional, {("fixture", "Appendix", "http-api", "api-explorer")})

    def test_live_guidance_routes_every_chapter_and_binds_every_page_template(self) -> None:
        root = Path(__file__).resolve().parents[2]
        context = root / ".copilot" / "context" / "10.20-app-documentation"
        routes, findings = planner.resolve_routing(
            root, context / "10.60-documentation-structure.md", context / "20.30-page-shape-catalogue.md",
        )
        self.assertEqual(findings, [])
        self.assertEqual(sorted(routes), sorted(planner.CANONICAL_CHAPTERS))
        bound = {
            (root / planner._TEMPLATE_DIR / template).resolve()
            for route in routes.values() for template in route.shapes.values()
        }
        expected = {
            template.resolve()
            for folder in planner._TEMPLATE_DIRS
            for template in (root / folder).rglob("*.template.md")
            if template.name not in planner._STRUCTURAL_TEMPLATES
        }
        self.assertEqual(bound, expected)
        self.assertIn("security_posture", routes["Security"].shapes)
        self.assertIn("documentation_root_home", routes["Home"].shapes)
        onboarding = routes["Getting started"].shapes
        for shape, template in (
            ("chapter_or_section_overview", "10.40-doc-chapter-overview.template.md"),
            ("getting_started_build_and_run", "20.20-doc-getting-started-build-and-run.template.md"),
            ("getting_started_task", "20.21-doc-getting-started-task.template.md"),
        ):
            with self.subTest(shape=shape):
                self.assertEqual(Path(onboarding[shape]).name, template)
        self.assertEqual(
            [name for name, route in routes.items() if "getting_started_task" in route.shapes],
            ["Getting started"],
        )


if __name__ == "__main__":
    unittest.main()
