from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path


PE_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(PE_ROOT))

import metadata_layout


LAYOUTS = metadata_layout.load_layout()


def findings_for(text: str, path: str = "sample.plan.md") -> set[str]:
    return {
        finding.check_id
        for finding in metadata_layout.check_text(text, path, LAYOUTS)
    }


def plan_text(
    frontmatter: str,
    *,
    closing: str = "",
    suffix: str = "# Plan\n",
) -> str:
    closing_text = f"\n{closing.rstrip()}\n" if closing else ""
    return f"---\n{frontmatter.rstrip()}\n---\n{suffix}{closing_text}"


class MetadataLayoutTests(unittest.TestCase):
    def test_template_paths_are_read_from_an_alternate_repository_root(self) -> None:
        with tempfile.TemporaryDirectory(prefix="layout-fixture-") as temporary:
            root = Path(temporary)
            (root / "authoring-config.yml").write_text(
                """repository:
  root: "."
  guidance_paths:
    work_item_plan_template: "templates/work-items/work-item-plan.template.md"
    article_template_root: "templates/articles"
""",
                encoding="utf-8",
            )
            layouts = {
                "plan": metadata_layout.FamilyLayout((), (), {}),
                "analysis": metadata_layout.FamilyLayout((), (), {}),
            }

            self.assertEqual(
                metadata_layout.infer_family(
                    "templates/work-items/work-item-plan.template.md",
                    {},
                    layouts,
                    root,
                ),
                "plan",
            )
            self.assertEqual(
                metadata_layout.infer_family(
                    "templates/articles/10.30-issue.template.md",
                    {},
                    layouts,
                    root,
                ),
                "analysis",
            )

    def test_legacy_trace_fields_at_frontmatter_end_are_valid(self) -> None:
        text = plan_text(
            """title: Plan
description: Keep the contract first.
status: in-progress
goal: Deliver the declared outcome.
scope:
  covers: [the outcome]
  excludes: []
boundaries: [MUST preserve behavior]
success_criteria: [The check passes]
domain: prompt-engineering
categories: [plan]
request: ./overview.md#request
source_analysis: ./analysis.md
work_item_id: work-item-example
author: Example author
date: 2026-10-20
preconditions: []
executor: {}
budget: {}
publish: false
verified_commit: abc123
origin_conversation:
  conversation_id: session-1
  conversation_link: agent-host-session://session-1"""
        )

        self.assertEqual(findings_for(text), set())

    def test_field_order_finding(self) -> None:
        text = plan_text("description: D\ntitle: T\nstatus: in-progress")
        self.assertIn("field-order", findings_for(text))

    def test_trace_placement_finding_when_not_at_end(self) -> None:
        text = plan_text(
            "title: T\nverified_commit: abc\nstatus: in-progress\n"
            "origin_conversation: {conversation_id: session-1}"
        )
        self.assertIn("field-placement", findings_for(text))

    def test_non_trace_closing_field_in_frontmatter_is_a_placement_finding(self) -> None:
        self.assertIn(
            "field-placement",
            findings_for(plan_text("title: T\nversion: '1.0.0'")),
        )

    def test_duplicate_keys_inside_frontmatter_are_reported(self) -> None:
        text = plan_text("title: first\ntitle: second")
        self.assertIn("duplicate-field", findings_for(text))

    def test_duplicate_keys_across_frontmatter_and_closing_block_are_reported(self) -> None:
        text = plan_text(
            "title: T\nverified_commit: abc",
            closing="""<!--
work_item_metadata:
  verified_commit: def
-->""",
        )
        self.assertIn("duplicate-field", findings_for(text))

    def test_undeclared_field_is_reported(self) -> None:
        self.assertIn(
            "undeclared-field",
            findings_for(plan_text("title: T\ncreated: 2026-10-20")),
        )

    def test_nested_key_order_is_reported(self) -> None:
        text = plan_text(
            """title: T
scope:
  excludes: []
  covers: [the outcome]"""
        )
        self.assertIn("nested-key-order", findings_for(text))

    def test_fix_preserves_canonical_flow_style_nested_mapping(self) -> None:
        text = plan_text(
            """title: Plan
description: Keep the contract first.
status: in-progress
goal: Deliver the declared outcome.
scope: {covers: [the outcome], excludes: []}"""
        )

        normalized, findings = metadata_layout.fix_text(
            text, "sample.plan.md", LAYOUTS
        )

        self.assertEqual(findings, [])
        self.assertIn(
            "scope: {covers: [the outcome], excludes: []}",
            normalized,
        )

    def test_decision_entry_uses_declared_nested_key_order(self) -> None:
        text = plan_text(
            """title: T
decisions:
  - reason: rationale
    decision: chosen
    id: decision-1"""
        )
        self.assertIn("nested-key-order", findings_for(text))
        normalized, findings = metadata_layout.fix_text(
            text, "sample.plan.md", LAYOUTS
        )
        self.assertEqual(findings, [])
        self.assertLess(normalized.index("  - id:"), normalized.index("    decision:"))
        self.assertLess(
            normalized.index("    decision:"), normalized.index("    reason:")
        )

    def test_execution_history_uses_declared_execution_entry_order(self) -> None:
        text = plan_text(
            "title: T",
            closing="""<!--
work_item_metadata:
  execution_history:
    - outcome: complete
      session: session-1
      execution_id: execution-1
-->""",
        )
        self.assertIn("nested-key-order", findings_for(text))
        normalized, findings = metadata_layout.fix_text(
            text, "sample.plan.md", LAYOUTS
        )
        self.assertEqual(findings, [])
        self.assertLess(
            normalized.index("    - execution_id:"),
            normalized.index("      session:"),
        )
        self.assertLess(
            normalized.index("      session:"),
            normalized.index("      outcome:"),
        )

    def test_unsafe_comment_terminator_in_closing_value_is_reported(self) -> None:
        text = plan_text(
            "title: T",
            closing='<!--\nwork_item_metadata:\n  verification_fingerprint: "value --> unsafe"\n-->',
        )
        self.assertIn("unsafe-closing-value", findings_for(text))

    def test_fenced_closing_block_example_is_not_merged_as_metadata(self) -> None:
        text = plan_text(
            """title: T
description: D
status: in-progress
verified_commit: abc
origin_conversation: {conversation_id: session-1}""",
            suffix="""```html
<!--
work_item_metadata:
  verified_commit: example
-->
```""",
        )
        self.assertEqual(findings_for(text), set())

    def test_closing_field_order_is_reported(self) -> None:
        text = plan_text(
            "title: T",
            closing="""<!--
work_item_metadata:
  origin_conversation: {conversation_id: s}
  verified_commit: abc
  version: "1.0.0"
-->""",
        )
        self.assertIn("field-order", findings_for(text))

    def test_schema_loads_six_document_families(self) -> None:
        self.assertEqual(
            set(LAYOUTS),
            {
                "analysis",
                "plan",
                "supporting",
                "article",
                "signals",
                "generated-page",
            },
        )
        documents = {
            "article.md": "title: T\ndescription: D\ndraft: true",
            "signals.md": "title: T\ndescription: D\ncontract: {}",
            "supporting.md": "title: T\ndescription: D\nnorth_star: ./overview.md",
            "generated.md": "title: T\ndescription: D\nlegacy_mode: false",
            "sample.analysis.md": "title: T\nanalysis_status: current",
            "sample.plan.md": "title: T\nstatus: in-progress",
        }
        for path, frontmatter in documents.items():
            with self.subTest(path=path):
                self.assertEqual(findings_for(plan_text(frontmatter), path), set())

    def test_tests_load_the_canonical_layout_schema(self) -> None:
        self.assertEqual(LAYOUTS, metadata_layout.load_layout())

    def test_template_paths_infer_their_declared_families(self) -> None:
        cases = (
            (
                ".github/templates/04.00-planning/10.20-work-item-plan.template.md",
                "plan",
            ),
            (
                ".github/templates/01.00-writing/10.30-issue.template.md",
                "analysis",
            ),
            (
                ".github/templates/01.00-writing/20.20-signals.template.md",
                "signals",
            ),
            (
                ".github/templates/01.00-writing/10.10-article.template.md",
                "article",
            ),
            (
                ".github/templates/01.00-writing/article-generate-techsession-analysis/input-techsession-analysis.template.md",
                "article",
            ),
        )
        for path, family in cases:
            with self.subTest(path=path):
                self.assertEqual(
                    metadata_layout.infer_family(path, {}, LAYOUTS),
                    family,
                )

    def test_generated_page_shape_keys_are_kept_in_reserved_schema_position(self) -> None:
        text = plan_text(
            """title: T
description: D
legacy_mode: false
requirement_identity: "product-security/cr/1"
control_id: CR-1
domain: security
categories: [requirement]
author: A
date: 2026-10-20
source_sets: []
publish: true""",
            suffix="",
        )
        self.assertEqual(findings_for(text, "generated.md"), set())
        normalized, findings = metadata_layout.fix_text(
            text, "generated.md", LAYOUTS
        )
        self.assertEqual(findings, [])
        self.assertLess(normalized.index("legacy_mode:"), normalized.index("requirement_identity:"))
        self.assertLess(normalized.index("control_id:"), normalized.index("domain:"))

    def test_generated_page_unknown_key_outside_shape_position_is_undeclared(self) -> None:
        text = plan_text(
            "title: T\nunknown: value\nlegacy_mode: false\ndomain: security",
            suffix="",
        )
        self.assertIn("undeclared-field", findings_for(text, "generated.md"))

    def test_fix_reorders_fields_and_moves_trace_values_without_rewriting_them(self) -> None:
        text = plan_text(
            """status: in-progress
description: A description
title: A plan
scope:
  excludes: [never rewrite]
  covers: [the required outcome]
goal: Deliver the outcome.
verified_commit: "abc123"
origin_conversation:
  conversation_id: "session-value"
  conversation_link: "agent-host-session://session-value" """
        )

        normalized, remaining = metadata_layout.fix_text(text, "sample.plan.md", LAYOUTS)

        self.assertEqual(remaining, [])
        self.assertLess(normalized.index("title:"), normalized.index("description:"))
        self.assertLess(normalized.index("goal:"), normalized.index("scope:\n  covers:"))
        self.assertNotIn("\nverified_commit:", normalized.split("---", 2)[1])
        self.assertIn('  verified_commit: "abc123"', normalized)
        self.assertIn('conversation_id: "session-value"', normalized)
        self.assertIn("never rewrite", normalized)
        repeated, repeated_findings = metadata_layout.fix_text(
            normalized, "sample.plan.md", LAYOUTS
        )
        self.assertEqual(repeated, normalized)
        self.assertEqual(repeated_findings, [])

    def test_fix_preserves_crlf_line_endings(self) -> None:
        text = plan_text(
            "status: in-progress\ndescription: D\ntitle: T"
        ).replace("\n", "\r\n")
        normalized, findings = metadata_layout.fix_text(
            text, "sample.plan.md", LAYOUTS
        )
        self.assertEqual(findings, [])
        self.assertNotIn("\n", normalized.replace("\r\n", ""))
        self.assertIn("\r\ntitle:", normalized)

    def test_fix_refuses_done_and_superseded_work_items(self) -> None:
        for family, state in (
            ("sample.plan.md", "status"),
            ("sample.analysis.md", "analysis_status"),
        ):
            for value in ("done", "superseded"):
                with self.subTest(family=family, state=value):
                    normalized, findings = metadata_layout.fix_text(
                        plan_text(f"title: T\n{state}: {value}\ndescription: D"),
                        family,
                        LAYOUTS,
                    )
                    self.assertTrue(
                        any(finding.check_id == "fix-refused" for finding in findings)
                    )
                    self.assertEqual(
                        normalized,
                        plan_text(f"title: T\n{state}: {value}\ndescription: D"),
                    )

    def test_fix_refuses_conflicting_duplicate_or_unsafe_metadata(self) -> None:
        cases = (
            plan_text("title: T\nverified_commit: first", closing="""<!--
work_item_metadata:
  verified_commit: second
-->"""),
            plan_text(
                "title: T",
                closing='<!--\nwork_item_metadata:\n  verification_fingerprint: "value --> unsafe"\n-->',
            ),
            plan_text("title: T", closing="""<!--
work_item_metadata:
  version: [malformed
-->"""),
            plan_text("title: T", closing="""<!--
work_item_metadata:
  version: "1.0.0"
"""),
        )
        for text in cases:
            with self.subTest(text=text):
                normalized, findings = metadata_layout.fix_text(
                    text, "sample.plan.md", LAYOUTS
                )
                self.assertEqual(normalized, text)
                self.assertTrue(
                    any(finding.check_id == "fix-refused" for finding in findings)
                )

    def test_fix_orders_other_declared_families(self) -> None:
        cases = (
            ("article.md", "publish: false\ndate: 2026-10-20\ntitle: T\ndraft: true"),
            ("signals.md", "contract: {}\nauthor: A\ntitle: T"),
            (
                "generated.md",
                "source_sets: []\ndomain: d\nlegacy_mode: false\ntitle: T",
            ),
            (
                "sample.analysis.md",
                "analysis_status: current\ndescription: D\ntitle: T",
            ),
        )
        for path, frontmatter in cases:
            with self.subTest(path=path):
                original = plan_text(frontmatter)
                normalized, findings = metadata_layout.fix_text(
                    original, path, LAYOUTS
                )
                self.assertEqual(findings, [])
                self.assertEqual(
                    metadata_layout.check_text(normalized, path, LAYOUTS), []
                )

    def test_unknown_family_is_reported(self) -> None:
        self.assertIn(
            "family-unknown",
            findings_for(plan_text("title: T"), "unknown.md"),
        )

    def test_analysis_filename_spellings_use_the_analysis_layout(self) -> None:
        text = plan_text("analysis_status: current\ndescription: D\ntitle: T")
        for path in ("sample.analysis.md", "sample.analisys.md"):
            with self.subTest(path=path):
                self.assertEqual(findings_for(text, path), {"field-order"})
                normalized, findings = metadata_layout.fix_text(text, path, LAYOUTS)
                self.assertEqual(findings, [])
                self.assertEqual(findings_for(normalized, path), set())

    def test_missing_frontmatter_and_invalid_yaml_are_reported_and_fix_refused(self) -> None:
        for text, finding_id in (
            ("# No metadata\n", "yaml-parses"),
            ("---\ntitle: [broken\n---\n", "yaml-parses"),
        ):
            with self.subTest(finding_id=finding_id):
                self.assertIn(
                    finding_id,
                    {finding.check_id for finding in metadata_layout.check_text(text, "sample.plan.md", LAYOUTS)},
                )
                normalized, findings = metadata_layout.fix_text(
                    text, "sample.plan.md", LAYOUTS
                )
                self.assertEqual(normalized, text)
                self.assertEqual(findings[0].check_id, "fix-refused")

    def test_fix_refuses_unknown_family(self) -> None:
        text = plan_text("title: T", suffix="")
        normalized, findings = metadata_layout.fix_text(text, "unknown.md", LAYOUTS)
        self.assertEqual(normalized, text)
        self.assertEqual(findings[0].check_id, "fix-refused")


if __name__ == "__main__":
    unittest.main()
