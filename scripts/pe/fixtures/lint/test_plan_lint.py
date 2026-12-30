from __future__ import annotations

import hashlib
import io
import json
import math
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import patch

import yaml


PE_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(PE_ROOT))

import guidance_checks
import plan_lint


FIXTURE_ROOT = Path(__file__).resolve().parent


def execution_history_entry(path: Path) -> yaml.Node:
    text = path.read_text(encoding="utf-8")
    frontmatter, _, _ = plan_lint.frontmatter_parts(text)
    assert frontmatter is not None
    root = yaml.compose("\n".join(frontmatter), Loader=yaml.SafeLoader)
    history = plan_lint.mapping_value(root, "execution_history")
    assert isinstance(history, yaml.SequenceNode)
    assert history.value
    return history.value[0]


class PlanLintTests(unittest.TestCase):
    def test_promotion_checks_the_candidate_without_changing_its_source(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "candidate.plan.md"
            source = (FIXTURE_ROOT / "session-state.plan.md").read_text(encoding="utf-8")
            path.write_text(source.replace("status: in-progress", "status: draft"), encoding="utf-8")
            before = path.read_bytes()
            findings = plan_lint.lint_file(str(path), "plan", prospective=True)
            self.assertIn("deliverable-path", {f.check_id for f in findings})
            self.assertEqual(before, path.read_bytes())

    def test_reopened_blocker_with_no_affected_criterion_is_not_clearance(self) -> None:
        path = FIXTURE_ROOT / "session-state.plan.md"
        section = """## Readiness

Actionable: yes

| Criterion | Result | Evidence or blocker |
|---|---|---|
| Executable | ✅ pass | All work released |

### Readiness blockers

| Status | Blocker | Criterion · check | Why it blocks | Best resolution | Resolver and cost | Gates |
|---|---|---|---|---|---|---|
| 🟡 todo | proof-needed | Executable | No evidence | Provide receipt | Planner | None |

"""
        source = path.read_text(encoding="utf-8").replace("## How to run this plan", section + "## How to run this plan")
        parity = next(
            finding for finding in self.findings_with_text(path, source)
            if finding.check_id == "blocker-table-parity"
        )
        self.assertEqual(parity.severity, "warning")

        draft = source.replace("status: in-progress", "status: draft", 1)
        draft_parity = next(
            finding for finding in self.findings_with_text(path, draft)
            if finding.check_id == "blocker-table-parity"
        )
        self.assertEqual(draft_parity.severity, "error")

        refreshed_parity = next(
            finding for finding in self.findings_with_text(path, source, prospective=True)
            if finding.check_id == "blocker-table-parity"
        )
        self.assertEqual(refreshed_parity.severity, "error")
        cleared = source.replace("🟡 todo | proof-needed", "✅ done | proof-needed")
        self.assertNotIn("blocker-table-parity", {f.check_id for f in self.findings_with_text(path, cleared)})

    def test_launch_wait_must_match_a_typed_and_visible_dependency(self) -> None:
        path = FIXTURE_ROOT / "session-state.plan.md"
        original = path.read_text(encoding="utf-8")
        clause = "after plan 02 is done"
        message = f"\n```text\nExecute {path.name}, session 1, {clause}.\n```\n"
        text = original.replace("## Steps", message + "\n## Steps").replace(
            "The first session is finished | ✅ done", "The first session is finished | 🟡 todo")
        def wait_findings(source: str) -> list[str]:
            return [f.message for f in self.findings_with_text(path, source)
                    if f.check_id == "undeclared-launch-wait"]

        self.assertTrue(wait_findings(text))
        peer = "02-inputs.plan.md"
        named = text.replace(clause, f"after {peer} is done")
        typed = named.replace("status: in-progress", "status: in-progress\npreconditions:\n"
                              f"  - {{kind: plan-status, plan: ./{peer}, status: done, gates: [finished-step]}}")
        self.assertTrue(wait_findings(typed))
        visible = typed.replace("| — | 15", f"| {peer} | 15", 1)
        self.assertFalse(wait_findings(visible))
        self.assertTrue(wait_findings(visible.replace("gates: [finished-step]", "gates: [open-step]")))
        self.assertFalse(wait_findings(visible.replace(f"after {peer} is done", clause)))
        self.assertEqual(plan_lint.session_predecessors(f"Session 1 and {peer}"), {1})
        self.assertFalse(wait_findings(text.replace(clause, "from the verified inputs")))

    def test_agent_registry_and_delegates_use_explicit_names_with_spaces(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            manager = "10.10-development-documentation devdoc-manager"
            worker = "10.10-development-documentation internal-devdoc-author"
            (root / "devdoc-manager.agent.md").write_text(
                f'---\nname: "{manager}"\nagents: ["{worker}"]\n---\n', encoding="utf-8"
            )
            (root / "internal-devdoc-author.agent.md").write_text(
                f'---\nname: "{worker}"\n---\n', encoding="utf-8"
            )
            (root / "legacy.agent.md").write_text("---\ndescription: Legacy\n---\n", encoding="utf-8")
            known, allowlists = plan_lint._agent_registry(str(root))
            self.assertEqual(known, {manager, worker, "legacy"})
            self.assertEqual(allowlists[manager], {worker})
            self.assertEqual(plan_lint.agent_identity(f"`{manager}` — session executor"), manager)
            self.assertEqual(
                plan_lint.declared_delegate_agents(
                    [f"`{worker}` — writes the page", f"{worker} (standard)", "internal-devdoc-author"],
                    known,
                ),
                [worker],
            )

    def test_completion_contract_checks_producers_cycles_and_same_session_paths(self) -> None:
        with tempfile.TemporaryDirectory(prefix="plan-lint-contract-") as temporary:
            root = Path(temporary)
            plan_file = root / "plan.md"
            (root / "input.md").write_text("evidence\n", encoding="utf-8")
            body = """## Checks

| Check | When | Pass | On failure |
|---|---|---|---|
| static-proof | check-contracts | Pass | Repair the parser |

## Completion

| Deliverable | Session | Producer steps | Outputs | Acceptance checks | External evidence |
|---|---|---|---|---|---|
| `static-contracts` | 1 | `producer-one` | `output.md` | `static-proof` | `input.md` |
"""
            steps = [
                {"id": "producer-one", "session": "1", "mechanism": "script", "text": "Writes `output.md`"},
                {"id": "producer-two", "session": "1", "mechanism": "script", "text": "Writes `output.md`"},
            ]
            with (
                patch.object(plan_lint, "repository_root", return_value=root),
                patch.object(plan_lint, "agent_registry", return_value=(frozenset(), {})),
                patch.object(plan_lint, "plan_session_rows", return_value=[{"session": 1}]),
            ):
                valid = plan_lint._static_contract_findings(
                    body, body, 1, plan_file, steps, {"producer-one": [], "producer-two": []}, {}, "in-progress"
                )
                missing = plan_lint._static_contract_findings(
                    body.replace("`producer-one`", "`missing-producer`", 1),
                    body.replace("`producer-one`", "`missing-producer`", 1),
                    1,
                    plan_file,
                    steps,
                    {"producer-one": [], "producer-two": []},
                    {},
                    "in-progress",
                )
                cyclic = plan_lint._static_contract_findings(
                    body,
                    body,
                    1,
                    plan_file,
                    steps,
                    {"producer-one": ["producer-two"], "producer-two": ["producer-one"]},
                    {},
                    "in-progress",
                )

            self.assertNotIn("deliverable-path", {finding.check_id for finding in valid})
            self.assertIn("unknown producer", " ".join(finding.message for finding in missing))
            self.assertIn("cyclic dependency path", " ".join(finding.message for finding in cyclic))

    def test_dispatch_contract_rejects_unfit_targets_and_wrong_template_selector(self) -> None:
        with tempfile.TemporaryDirectory(prefix="plan-lint-dispatch-") as temporary:
            root = Path(temporary)
            plan_file = root / "plan.md"
            agent = "10.20-app-documentation internal-author"
            source_path = Path(".github/agents/internal-author.agent.md")
            source = root / source_path
            source.parent.mkdir(parents=True)
            source_text = f"""---
name: "{agent}"
model_tier: standard
tools: [read]
scope:
  covers:
    - "One page, or up to two compatible pages sharing a dossier set and template family"
capabilities:
  - "Render pages from templates"
---

## Process

Require target page paths before writing.
"""
            source.write_text(source_text, encoding="utf-8")
            template = root / ".github/templates/docs/page.md"
            template.parent.mkdir(parents=True)
            template.write_text("# Page\n", encoding="utf-8")
            wrong_template = root / "input.md"
            wrong_template.write_text("not a template\n", encoding="utf-8")
            source_locator = f"{source_path.as_posix()}#process"
            register = {
                "schema_version": 1,
                "agents": {
                    agent: {
                        "source": source_path.as_posix(),
                        "source_sha256": hashlib.sha256(source.read_bytes()).hexdigest(),
                        "target_cap": 2,
                        "target_unit": "pages",
                        "model_tier": "standard",
                        "tools": ["read"],
                        "required_handoff_fields": ["target page paths"],
                        "required_handoff_sources": [source_locator],
                        "capabilities": ["Render pages from templates"],
                    }
                },
            }
            register_path = root / ".copilot/config/guidance/dispatch-register.yml"
            register_path.parent.mkdir(parents=True)
            register_path.write_text(yaml.safe_dump(register, sort_keys=False), encoding="utf-8")
            body = f"""## Dispatch

| Step | Agent | Targets | Template family | Handoff fields | Handoff sources | Capabilities |
|---|---|---|---|---|---|---|
| `write-pages` | `{agent}` | `page-one.md`, `page-two.md`, `page-three.md` | `input.md` | `target page paths: page-one.md, page-two.md, page-three.md` | `{source_locator}` | `Render pages from templates` |
"""
            steps = [{
                "id": "write-pages",
                "session": "1",
                "mechanism": "delegate",
                "text": "Writes `page-one.md` `page-two.md` `page-three.md`",
            }]
            with (
                patch.object(plan_lint, "repository_root", return_value=root),
                patch.object(plan_lint, "agent_registry", return_value=(frozenset({agent.casefold()}), {})),
                patch.object(plan_lint, "plan_session_rows", return_value=[]),
            ):
                findings = plan_lint._static_contract_findings(
                    body,
                    body,
                    1,
                    plan_file,
                    steps,
                    {"write-pages": []},
                    {"delegates": [agent]},
                    "in-progress",
                )

            messages = " ".join(finding.message for finding in findings)
            self.assertIn("exceed", messages)
            self.assertIn("template selector", messages)

    def test_read_only_dispatch_binds_inputs_without_claiming_writes(self) -> None:
        with tempfile.TemporaryDirectory(prefix="plan-lint-review-") as temporary:
            root = Path(temporary)
            plan_file = root / "plan.md"
            (root / "input.md").write_text("evidence\n", encoding="utf-8")
            agent = "test-reviewer"
            profile = {
                "target_cap": None,
                "read_only": True,
                "required_handoff_fields": ["mode"],
                "required_handoff_sources": ["input.md"],
                "capabilities": ["Review pages"],
            }
            body = f"""## Dispatch

| Step | Agent | Targets | Template family | Handoff fields | Handoff sources | Capabilities |
|---|---|---|---|---|---|---|
| `review-pages` | `{agent}` | `input.md`, `new-page.md` | `none` | `mode: read-only`, `target cap: 2` | `input.md` | `Review pages` |
"""
            steps = [
                {"id": "write-page", "session": "1", "mechanism": "script", "text": "Writes `new-page.md`"},
                {"id": "review-pages", "session": "1", "mechanism": "delegate", "text": "Reviews the frozen pages"},
            ]
            dependencies = {"write-page": [], "review-pages": ["write-page"]}

            def findings(source: str = body) -> list[str]:
                return [
                    finding.message
                    for finding in plan_lint._static_contract_findings(
                        source, source, 1, plan_file, steps, dependencies,
                        {"delegates": [agent]}, "draft"
                    )
                ]

            with (
                patch.object(plan_lint, "repository_root", return_value=root),
                patch.object(plan_lint, "agent_registry", return_value=(frozenset({agent}), {})),
                patch.object(plan_lint, "_dispatch_profiles", return_value=({agent: profile}, [])),
            ):
                self.assertEqual(findings(), [])
                dependencies["review-pages"] = []
                self.assertIn("read-only target", " ".join(findings()))
                dependencies["review-pages"] = ["write-page"]
                steps[0]["session"] = "2"
                self.assertIn("read-only target", " ".join(findings()))
                steps[0]["session"] = "1"
                steps[1]["text"] = "Writes `input.md`"
                self.assertIn("cannot declare writes", " ".join(findings()))
                steps[1]["text"] = "Reviews the frozen pages"
                self.assertIn("read-only target", " ".join(findings(body.replace("`new-page.md`", "`missing.md`"))))
                self.assertIn("template", " ".join(findings(body.replace("`none`", "`input.md`"))))
                profile["read_only"] = False
                self.assertIn("read-only tools", " ".join(findings()))

    def test_dispatch_local_cap_is_required_valid_and_cannot_raise_agent_cap(self) -> None:
        with tempfile.TemporaryDirectory(prefix="plan-lint-cap-") as temporary:
            root = Path(temporary)
            (root / "input.md").write_text("evidence\n", encoding="utf-8")
            agent = "test-reviewer"
            profile = {
                "target_cap": None,
                "read_only": True,
                "required_handoff_fields": ["mode"],
                "required_handoff_sources": ["input.md"],
                "capabilities": ["Review pages"],
            }
            body = f"""## Dispatch

| Step | Agent | Targets | Template family | Handoff fields | Handoff sources | Capabilities |
|---|---|---|---|---|---|---|
| `review-page` | `{agent}` | `input.md` | `none` | `mode: read-only`, `target cap: 1` | `input.md` | `Review pages` |
"""
            steps = [{"id": "review-page", "session": "1", "mechanism": "delegate", "text": "Review input"}]
            with (
                patch.object(plan_lint, "repository_root", return_value=root),
                patch.object(plan_lint, "agent_registry", return_value=(frozenset({agent}), {})),
                patch.object(plan_lint, "_dispatch_profiles", return_value=({agent: profile}, [])),
            ):
                def findings(source: str) -> str:
                    return " ".join(
                        finding.message
                        for finding in plan_lint._static_contract_findings(
                            source, source, 1, root / "plan.md", steps, {"review-page": []},
                            {"delegates": [agent]}, "draft"
                        )
                    )

                self.assertEqual(findings(body), "")
                self.assertIn("target cap", findings(body.replace(", `target cap: 1`", "")))
                for invalid in ("0", "-1", "1.5", "unlimited"):
                    with self.subTest(cap=invalid):
                        self.assertIn("target cap", findings(body.replace("target cap: 1", f"target cap: {invalid}")))
                profile["target_cap"] = 1
                self.assertIn("exceeds", findings(body.replace("target cap: 1", "target cap: 2")))

    def test_system_parameter_path_comes_from_alternate_repository_metadata(self) -> None:
        with tempfile.TemporaryDirectory(prefix="plan-lint-root-") as temporary:
            root = Path(temporary)
            (root / "authoring-config.yml").write_text(
                """repository:
  root: "."
  guidance_paths:
    system_parameters: "standards/system-parameters.md"
""",
                encoding="utf-8",
            )
            parameter_file = root / "standards" / "system-parameters.md"
            parameter_file.parent.mkdir(parents=True)
            parameter_file.write_text(
                "## Parameters\n\n| plan_concurrency_lanes | 7 |\n",
                encoding="utf-8",
            )

            self.assertEqual(
                plan_lint.system_parameter_integer("plan_concurrency_lanes", root),
                7,
            )

    def test_closing_fingerprint_is_metadata_not_body_content(self) -> None:
        path = FIXTURE_ROOT / "trace-closing.plan.md"
        text = path.read_text(encoding="utf-8").replace("fixture-fingerprint", "a" * 64)
        self.assertNotIn("no-content-hashes", {f.check_id for f in self.findings_with_text(path, text)})
        text = text.replace("# Trace placement fixture", "# Trace placement fixture\n\n" + "b" * 64)
        self.assertIn("no-content-hashes", {f.check_id for f in self.findings_with_text(path, text)})

    def test_unproduced_path_precondition_is_an_error_for_active_plans(self) -> None:
        path = FIXTURE_ROOT / "trace-top.plan.md"
        original = path.read_text(encoding="utf-8")
        precondition = (
            "preconditions:\n"
            "  - id: missing-input\n"
            "    kind: path\n"
            "    path: ./not-produced.json\n"
            "    gates: [trace-reader]"
        )
        for status in ("actionable", "in-progress"):
            with self.subTest(status=status):
                text = original.replace(
                    'status: "in-progress"', f'status: "{status}"', 1
                ).replace("preconditions: []", precondition, 1)
                findings = self.findings_with_text(path, text)
                unproduced = [
                    finding
                    for finding in findings
                    if finding.check_id == "unproduced-intake-input"
                ]
                self.assertEqual(len(unproduced), 1)
                self.assertEqual(unproduced[0].severity, "error")

        draft = original.replace(
            'status: "in-progress"', 'status: "draft"', 1
        ).replace("preconditions: []", precondition, 1)
        self.assertNotIn(
            "unproduced-intake-input",
            {finding.check_id for finding in self.findings_with_text(path, draft)},
        )

    def test_earlier_session_write_satisfies_absent_path_precondition(self) -> None:
        path = FIXTURE_ROOT / "trace-top.plan.md"
        original = path.read_text(encoding="utf-8")
        precondition = (
            "preconditions:\n"
            "  - id: produced-input\n"
            "    kind: path\n"
            "    path: ./not-produced.json\n"
            "    gates: [trace-reader]"
        )
        original_row = (
            "| `trace-reader` | Reads trace metadata | script | none | "
            "Metadata is available | 🟡 todo | 1 | medium · low risk | 2 min · 20 AIU |"
        )
        consumer_row = original_row.replace("| 1 |", "| 2 |")
        producer_row = (
            "| `input-producer` | Writes `./not-produced.json` | script | none | "
            "Input exists | ✅ done | 1 | medium · low risk | 2 min · 20 AIU |"
        )
        text = (
            original.replace("preconditions: []", precondition, 1)
            .replace(original_row, consumer_row, 1)
            .rstrip()
            + "\n"
            + producer_row
            + "\n"
        )

        findings = self.findings_with_text(path, text)

        self.assertNotIn(
            "unproduced-intake-input",
            {finding.check_id for finding in findings},
        )

    def test_unknown_precondition_gate_is_reported(self) -> None:
        path = FIXTURE_ROOT / "trace-top.plan.md"
        original = path.read_text(encoding="utf-8")
        precondition = (
            "preconditions:\n"
            "  - id: missing-input\n"
            "    kind: path\n"
            "    path: ./not-produced.json\n"
            "    gates: [not-a-step]"
        )
        text = original.replace("preconditions: []", precondition, 1)

        findings = [
            finding
            for finding in self.findings_with_text(path, text)
            if finding.check_id == "unproduced-intake-input"
        ]

        self.assertEqual(len(findings), 1)
        self.assertEqual(findings[0].severity, "error")
        self.assertIn("unknown steps: not-a-step", findings[0].message)

    def test_undeclared_work_item_evidence_warns_unless_row_or_manifest_covers_it(self) -> None:
        source = FIXTURE_ROOT / "trace-top.plan.md"
        original = source.read_text(encoding="utf-8")
        path = FIXTURE_ROOT / "trace-evidence.plan.md"
        evidence = 'evidence: ["./02-evidence/proof.json"]'
        text = original.replace("evidence: []", evidence, 1)
        findings = self.findings_with_text(path, text)
        warnings = [
            finding
            for finding in findings
            if finding.check_id == "undeclared-evidence-output"
        ]
        self.assertEqual(len(warnings), 1)
        self.assertEqual(warnings[0].severity, "warning")

        producer_row = (
            "| `proof-producer` | Writes `./02-evidence/proof.json` | script | none | "
            "Proof is recorded | ✅ done | 1 | medium · low risk | 2 min · 20 AIU |"
        )
        covered_text = text.rstrip() + "\n" + producer_row + "\n"
        self.assertNotIn(
            "undeclared-evidence-output",
            {finding.check_id for finding in self.findings_with_text(path, covered_text)},
        )

        with tempfile.TemporaryDirectory(prefix="plan-lint-output-manifest-") as temporary:
            root = Path(temporary)
            (root / ".git").mkdir()
            evidence_path = root / "02-evidence" / "proof.json"
            evidence_path.parent.mkdir()
            evidence_path.write_text("proof\n", encoding="utf-8")
            evidence_digest = hashlib.sha256(evidence_path.read_bytes()).hexdigest()
            manifest_data = (
                json.dumps(
                    {"02-evidence/proof.json": evidence_digest},
                    indent=2,
                    sort_keys=True,
                )
                + "\n"
            ).encode("utf-8")
            (root / "outputs.json").write_bytes(manifest_data)
            manifest_digest = hashlib.sha256(manifest_data).hexdigest()
            fixture_plan = root / path.name
            fixture_plan.write_text(original, encoding="utf-8")
            manifest_text = text.replace(
                evidence,
                evidence
                + "\n    outputs:\n"
                + '      manifest: "./outputs.json"\n'
                + f'      sha256: "{manifest_digest}"',
                1,
            )
            findings = self.findings_with_text(fixture_plan, manifest_text)
            self.assertNotIn(
                "undeclared-evidence-output",
                {finding.check_id for finding in findings},
            )

    def test_bare_evidence_locator_existing_only_at_repository_root_is_not_work_item_output(self) -> None:
        source = FIXTURE_ROOT / "trace-top.plan.md"
        original = source.read_text(encoding="utf-8")
        with tempfile.TemporaryDirectory(prefix="plan-lint-root-locator-") as temporary:
            root = Path(temporary)
            (root / ".git").mkdir()
            shared = root / "docs" / "_evidence" / "terms.md"
            shared.parent.mkdir(parents=True)
            shared.write_text("terms\n", encoding="utf-8")
            plan = root / "items" / "trace-evidence.plan.md"
            plan.parent.mkdir()
            plan.write_text(original, encoding="utf-8")
            text = original.replace(
                "evidence: []",
                'evidence: ["docs/_evidence/terms.md", "notes/missing.md"]',
                1,
            )
            warnings = [
                finding
                for finding in self.findings_with_text(plan, text)
                if finding.check_id == "undeclared-evidence-output"
            ]
            self.assertEqual(len(warnings), 1)
            self.assertIn("notes/missing.md", warnings[0].message)

    def test_sixteen_line_history_entries_do_not_count_the_next_entry(self) -> None:
        path = FIXTURE_ROOT / "trace-closing.plan.md"
        text = path.read_text(encoding="utf-8")
        original = "    - execution_id: trace-fixture-run\n      session: 1\n      outcome: completed\n      evidence: []"
        entry = (
            "    - execution_id: trace-fixture-run\n      session: 1\n"
            "      conversation_id: null\n      conversation_link: null\n"
            "      executor_agent: default\n      host: fixture\n      model_tiers: unavailable\n"
            "      intake: pass\n      started_at: null\n      ended_at: null\n"
            "      outcome: completed\n      cost: unavailable\n      variance: fixture\n"
            "      stop: fixture\n      judgement: []\n      evidence: []"
        )
        text = text.replace(original, entry + "\n" + entry)
        self.assertNotIn("history-entry-size", {f.check_id for f in self.findings_with_text(path, text)})
        text = text.replace("      evidence: []", "      evidence:\n        - ./proof.json", 1)
        self.assertIn("history-entry-size", {f.check_id for f in self.findings_with_text(path, text)})

    def test_resource_targets_resolve_default_threefold_caps(self) -> None:
        budget = {"minutes_per_session": 15, "ai_units_per_session": 200}
        self.assertEqual(
            plan_lint.resource_envelope(budget),
            {"minutes_per_session": 15.0, "minutes_hard_cap_per_session": 45.0,
             "ai_units_per_session": 200.0, "ai_units_hard_cap_per_session": 600.0},
        )
        self.assertEqual(budget, {"minutes_per_session": 15, "ai_units_per_session": 200})

    def test_fractional_resource_targets_are_preserved(self) -> None:
        envelope = plan_lint.resource_envelope({
            "minutes_per_session": 1.5,
            "ai_units_per_session": 0.25,
        })
        self.assertEqual(envelope["minutes_per_session"], 1.5)
        self.assertEqual(envelope["ai_units_per_session"], 0.25)
        self.assertEqual(envelope["minutes_hard_cap_per_session"], 4.5)
        self.assertEqual(envelope["ai_units_hard_cap_per_session"], 0.75)

    def test_explicit_resource_caps_are_not_silently_raised(self) -> None:
        envelope = plan_lint.resource_envelope({
            "minutes_per_session": 15, "ai_units_per_session": 200,
            "minutes_hard_cap_per_session": 10, "ai_units_hard_cap_per_session": 300,
        })
        self.assertEqual(envelope["minutes_hard_cap_per_session"], 10)
        self.assertEqual(envelope["ai_units_hard_cap_per_session"], 300)

    def test_explicit_null_caps_are_uncapped(self) -> None:
        envelope = plan_lint.resource_envelope({
            "minutes_per_session": 15, "ai_units_per_session": 200,
            "minutes_hard_cap_per_session": None, "ai_units_hard_cap_per_session": None,
        })
        self.assertTrue(math.isinf(envelope["minutes_hard_cap_per_session"]))
        self.assertTrue(math.isinf(envelope["ai_units_hard_cap_per_session"]))

    def test_resource_envelope_rejects_invalid_values(self) -> None:
        for key in ("minutes_per_session", "ai_units_per_session",
                    "minutes_hard_cap_per_session", "ai_units_hard_cap_per_session"):
            values = (True, "15", 0, -1, float("nan"), float("inf"))
            for value in values:
                with self.subTest(key=key, value=value), self.assertRaises(ValueError):
                    plan_lint.resource_envelope({
                        "minutes_per_session": 15, "ai_units_per_session": 200, key: value,
                    })
        for budget in (None, [], {}, {"minutes_per_session": 15}):
            with self.subTest(budget=budget), self.assertRaises(ValueError):
                plan_lint.resource_envelope(budget)

    def findings_with_text(
        self, path: Path, text: str, *, prospective: bool = False
    ) -> list[plan_lint.Finding]:
        original_read_text = Path.read_text

        def read_text(target: Path, *args: object, **kwargs: object) -> str:
            if target.resolve() == path.resolve():
                return text
            return original_read_text(target, *args, **kwargs)

        with patch.object(Path, "read_text", read_text):
            return plan_lint.lint_file(str(path), "plan", prospective=prospective)

    OPPORTUNITY_HEADER = (
        "\n\n| Step | Actor | Authority | Opens | Expires | Duration | Reserve | Delay loss | Fallback | Release |\n"
        "|---|---|---|---|---|---|---|---|---|---|\n"
    )
    VALID_OPPORTUNITY = (
        "| `open-step` | Maintainer | granted: dec-window | 2026-12-17T09:00:00+00:00 | "
        "2026-12-17T09:08:00+00:00 | 4 | 1 | Interview lost | `finished-step` | Notes saved |"
    )

    def opportunity_text(self, rows: list[str]) -> str:
        source = (FIXTURE_ROOT / "session-state.plan.md").read_text(encoding="utf-8")
        return source.rstrip("\n") + self.OPPORTUNITY_HEADER + "\n".join(rows) + "\n"

    def opportunity_lint(self, rows: list[str]) -> list[plan_lint.Finding]:
        path = FIXTURE_ROOT / "session-state.plan.md"
        return [
            finding
            for finding in self.findings_with_text(path, self.opportunity_text(rows))
            if finding.check_id == "opportunity"
        ]

    def test_plan_without_opportunities_keeps_legacy_findings(self) -> None:
        path = FIXTURE_ROOT / "session-state.plan.md"
        findings = plan_lint.lint_file(str(path), "plan")
        self.assertNotIn("opportunity", {finding.check_id for finding in findings})
        self.assertEqual(plan_lint.plan_opportunities(path.read_text(encoding="utf-8")), ([], []))

    def test_valid_window_passes_with_latest_safe_start_0903(self) -> None:
        from datetime import datetime, timezone

        self.assertEqual(self.opportunity_lint([self.VALID_OPPORTUNITY]), [])
        rows, problems = plan_lint.plan_opportunities(self.opportunity_text([self.VALID_OPPORTUNITY]))
        self.assertEqual(problems, [])
        self.assertEqual(rows[0].latest_safe_start, datetime(2026, 12, 17, 9, 3, tzinfo=timezone.utc))
        self.assertTrue(rows[0].granted)

    def test_unknown_expiry_is_valid_and_stays_unknown(self) -> None:
        row = self.VALID_OPPORTUNITY.replace("2026-12-17T09:08:00+00:00", "unknown")
        self.assertEqual(self.opportunity_lint([row]), [])
        rows, _ = plan_lint.plan_opportunities(self.opportunity_text([row]))
        self.assertIsNone(rows[0].expires)
        self.assertIsNone(rows[0].latest_safe_start)

    def test_malformed_or_impossible_windows_fail_on_their_step(self) -> None:
        cases = {
            "unzoned opening": (("2026-12-17T09:00:00+00:00 |", "2026-12-17T09:00:00 |"), "opens must be a zoned"),
            "unzoned expiry": (("2026-12-17T09:08:00+00:00", "2026-12-17T09:08:00"), "expires must be a zoned"),
            "ends before opening": (("2026-12-17T09:08:00+00:00", "2026-12-17T08:58:00+00:00"), "ends before it opens"),
            "cannot fit": (("2026-12-17T09:08:00+00:00", "2026-12-17T09:04:00+00:00"), "cannot fit the interval"),
            "negative reserve": (("| 4 | 1 |", "| 4 | -1 |"), "reserve must be nonnegative"),
            "zero duration": (("| 4 | 1 |", "| 0 | 1 |"), "duration must be positive"),
            "implied grant": (("granted: dec-window", "approved by timing"), "timing never implies a grant"),
            "empty grant": (("granted: dec-window", "granted:"), "timing never implies a grant"),
        }
        for name, ((old, new), message) in cases.items():
            with self.subTest(name=name):
                findings = self.opportunity_lint([self.VALID_OPPORTUNITY.replace(old, new, 1)])
                self.assertTrue(findings, name)
                self.assertTrue(any(message in f.message and "opportunity open-step" in f.message for f in findings))

    def test_duplicate_orphan_and_unapproved_fallback_rows_fail(self) -> None:
        duplicate = self.opportunity_lint([self.VALID_OPPORTUNITY, self.VALID_OPPORTUNITY])
        self.assertTrue(any("duplicate row" in f.message for f in duplicate))
        orphan = self.opportunity_lint([self.VALID_OPPORTUNITY.replace("`open-step`", "`ghost-step`")])
        self.assertTrue(any("opportunity ghost-step: orphan row" in f.message for f in orphan))
        for fallback in ("`open-step`", "`missing-step`"):
            with self.subTest(fallback=fallback):
                findings = self.opportunity_lint([self.VALID_OPPORTUNITY.replace("`finished-step`", fallback)])
                self.assertTrue(any("fallback must name another existing step" in f.message for f in findings))
        no_fallback = self.opportunity_lint([self.VALID_OPPORTUNITY.replace("`finished-step`", "none")])
        self.assertEqual(no_fallback, [])

    def test_cross_step_fallback_cycle_fails(self) -> None:
        reverse = (
            self.VALID_OPPORTUNITY.replace("`open-step`", "`finished-step`", 1)
            .replace("| `finished-step` | Notes", "| `open-step` | Notes")
        )
        findings = self.opportunity_lint([self.VALID_OPPORTUNITY, reverse])
        self.assertTrue(any("fallback cycle" in f.message for f in findings))

    def test_paused_in_progress_readiness_requires_documented_blockers(self) -> None:
        path = FIXTURE_ROOT / "session-state.plan.md"
        original = path.read_text(encoding="utf-8")
        readiness = """## Readiness

Actionable: {verdict}

| Criterion | Result | Evidence or blocker |
|---|---|---|
| Executable | 🟡 todo — approval-needed | Approval is pending |

"""
        blockers = """### Readiness blockers

| Status | Blocker | Criterion · check | Why it blocks | Best resolution | Resolver and cost | Gates |
|---|---|---|---|---|---|---|
| 🟡 todo | approval-needed | Executable · 21 | Owner approval is absent | Obtain approval before resuming | Owner · existing budget | open-step |

"""
        cases = (
            ("in-progress", "no", True, set()),
            ("in-progress", "no", False, {"blockers-table"}),
            ("in-progress", "yes", True, {"readiness-consistent"}),
            ("actionable", "no", True, {"readiness-consistent"}),
            ("draft", "no", True, set()),
        )
        for status, verdict, documented, expected in cases:
            with self.subTest(status=status, verdict=verdict, documented=documented):
                text = original.replace("status: in-progress", f"status: {status}", 1)
                section = readiness.format(verdict=verdict) + (blockers if documented else "")
                text = text.replace("## How to run this plan", section + "## How to run this plan", 1)
                findings = {
                    finding.check_id for finding in self.findings_with_text(path, text)
                    if finding.check_id in {"readiness-consistent", "blockers-table"}
                }
                self.assertEqual(findings, expected)

    def test_zero_delegate_runs_is_valid_but_other_budget_zeros_are_not(self) -> None:
        path = FIXTURE_ROOT / "trace-top.plan.md"
        original = path.read_text(encoding="utf-8")

        def budget_messages(delegates: object, minutes: object) -> set[str]:
            text = original.replace(
                "budget: {}",
                "budget: {sessions: 1, minutes_per_session: %s, "
                "delegate_runs_per_session: %s, ai_units_per_session: 10}" % (minutes, delegates),
                1,
            )
            return {
                finding.message for finding in self.findings_with_text(path, text)
                if finding.check_id == "budget-declared"
            }

        delegate_error = "budget.delegate_runs_per_session must be numeric"
        minutes_error = "budget.minutes_per_session must be numeric"
        self.assertNotIn(delegate_error, budget_messages(0, 5))
        self.assertIn(delegate_error, budget_messages(-1, 5))
        self.assertIn(minutes_error, budget_messages(0, 0))

    def test_trace_metadata_placement_has_identical_lint_findings(self) -> None:
        def signature(name: str) -> list[tuple[int, str, str, str]]:
            findings = plan_lint.lint_file(str(FIXTURE_ROOT / name), "plan")
            return [
                (finding.line, finding.check_id, finding.message, finding.severity)
                for finding in findings
            ]

        self.assertEqual(
            signature("trace-top.plan.md"),
            signature("trace-closing.plan.md"),
        )

    def test_closing_metadata_after_references_is_not_linted_as_citations(self) -> None:
        path = FIXTURE_ROOT / "trace-closing.plan.md"
        text = path.read_text(encoding="utf-8")
        closing = "\n<!--\nwork_item_metadata:"
        text = text.replace(
            closing,
            "\n## 📚 Table of contents\n\n- [References](#references)\n\n"
            "## References\n\n"
            "- **[Analysis](./analysis.md)** 📘 [Official] — Source.\n\n"
            "<!--\nwork_item_metadata:",
            1,
        )

        findings = self.findings_with_text(path, text)

        self.assertNotIn(
            "references-classified",
            {finding.check_id for finding in findings},
        )

    def test_layout_findings_are_warnings(self) -> None:
        path = FIXTURE_ROOT / "trace-top.plan.md"
        text = path.read_text(encoding="utf-8").replace(
            'title: "Trace placement fixture"\n'
            'description: "Equivalent trace metadata at the end of frontmatter or in the closing block."',
            'description: "Equivalent trace metadata at the end of frontmatter or in the closing block."\n'
            'title: "Trace placement fixture"',
            1,
        )
        findings = self.findings_with_text(path, text)

        layout_findings = [
            finding for finding in findings if finding.check_id == "field-order"
        ]
        self.assertEqual(len(layout_findings), 1)
        self.assertEqual(layout_findings[0].severity, "warning")

    def test_duplicate_trace_key_across_blocks_is_an_error(self) -> None:
        path = FIXTURE_ROOT / "trace-top.plan.md"
        text = path.read_text(encoding="utf-8").rstrip() + (
            "\n\n<!--\nwork_item_metadata:\n"
            "  verified_commit: duplicate-value\n-->\n"
        )
        findings = self.findings_with_text(path, text)

        duplicate_findings = [
            finding for finding in findings if finding.check_id == "duplicate-field"
        ]
        self.assertEqual(len(duplicate_findings), 1)
        self.assertEqual(duplicate_findings[0].severity, "error")

    def test_empty_evidence_ignores_intake_paths(self) -> None:
        path = FIXTURE_ROOT / "ledger-counts.plan.md"
        findings = plan_lint.lint_file(str(path), "plan")
        self.assertNotIn(
            "history-entry-size",
            {finding.check_id for finding in findings},
        )
        self.assertEqual(plan_lint.evidence_locator_count(execution_history_entry(path)), 0)

    def test_four_evidence_items_exceed_the_limit_once(self) -> None:
        path = FIXTURE_ROOT / "ledger-evidence.plan.md"
        findings = plan_lint.lint_file(str(path), "plan")
        history_findings = [
            finding for finding in findings if finding.check_id == "history-entry-size"
        ]
        self.assertEqual(len(history_findings), 1)
        self.assertIn("4 evidence locators", history_findings[0].message)

    def test_judgement_limit_is_reported_once(self) -> None:
        path = FIXTURE_ROOT / "judgement-limit.plan.md"
        with patch.object(plan_lint, "judgement_call_limit", return_value=1):
            findings = plan_lint.lint_file(str(path), "plan")
        self.assertEqual(
            sum(finding.check_id == "judgement-limit" for finding in findings),
            1,
        )

    def test_fallback_ignores_intake_stop_variance_and_cost(self) -> None:
        entry = execution_history_entry(FIXTURE_ROOT / "ledger-fallback.plan.md")
        self.assertEqual(plan_lint.evidence_locator_count(entry), 1)

    def test_owner_placeholder_warns_but_executor_placeholders_do_not(self) -> None:
        findings = plan_lint.lint_file(
            str(FIXTURE_ROOT / "owner-placeholder.plan.md"),
            "plan",
        )
        owner_warnings = [
            finding
            for finding in findings
            if finding.check_id == "owner-placeholder"
            and finding.severity == "warning"
        ]
        self.assertEqual(len(owner_warnings), 1)
        self.assertIn("<all 19 | none>", owner_warnings[0].message)

    def test_glued_numbers_count_as_separate_words(self) -> None:
        self.assertEqual(plan_lint.count_words("Target135min/1620AIU/18launches"), 7)
        self.assertEqual(plan_lint.count_words("Target 135 min/1620 AIU/18 launches"), 7)
        self.assertEqual(plan_lint.count_words("utf8 and sha256 stay single words"), 6)
        self.assertEqual(plan_lint.count_words("`18launches` is code"), 3)

    def test_readable_text_warns_on_glued_numbers(self) -> None:
        path = FIXTURE_ROOT / "session-state.plan.md"
        text = path.read_text(encoding="utf-8")
        clean = [f for f in self.findings_with_text(path, text) if f.check_id == "readable-text"]
        self.assertEqual(clean, [])
        glued = text.replace(
            "## Steps\n", "## Steps\n\nRepairs and39-pair gates persisted;80 notes, 18launches.\n\n"
        )
        warnings = [f for f in self.findings_with_text(path, glued) if f.check_id == "readable-text"]
        self.assertEqual(len(warnings), 1)
        self.assertEqual(warnings[0].severity, "warning")
        self.assertIn("and39", warnings[0].message)
        self.assertIn("18launches", warnings[0].message)

    def test_session_state_compares_sessions_with_their_rows(self) -> None:
        findings = [
            finding
            for finding in plan_lint.lint_file(str(FIXTURE_ROOT / "session-state.plan.md"), "plan")
            if finding.check_id == "session-state"
        ]
        self.assertEqual(len(findings), 2)
        self.assertTrue(all(finding.severity == "warning" for finding in findings))
        first, second = sorted(findings, key=lambda finding: finding.message)
        self.assertIn("session 1: all 1 rows are ✅ done", first.message)
        self.assertIn("heading lacks (✅ done)", first.message)
        self.assertIn("session 2: 1 of 1 rows remain open", second.message)
        self.assertIn("heading says (✅ done)", second.message)

    def test_session_order_needs_starts_after_and_diagram(self) -> None:
        missing = [
            finding.message
            for finding in plan_lint.lint_file(
                str(FIXTURE_ROOT / "session-order-missing.plan.md"),
                "plan",
            )
            if finding.check_id == "session-order" and finding.severity == "warning"
        ]
        self.assertEqual(len(missing), 2)
        self.assertTrue(any("Starts after" in message for message in missing))
        self.assertTrue(any("missing S1, S2" in message for message in missing))
        shown = [
            finding
            for finding in plan_lint.lint_file(
                str(FIXTURE_ROOT / "session-order-shown.plan.md"),
                "plan",
            )
            if finding.check_id == "session-order"
        ]
        self.assertEqual(shown, [])

    def test_processing_brief_requires_all_fields_existing_inputs_and_disjoint_writes(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            work_item = Path(temporary) / "work-item"
            brief_path = work_item / "asset" / "run" / "session-1.brief.md"
            brief_path.parent.mkdir(parents=True)
            (work_item / "asset").mkdir(exist_ok=True)
            (work_item / "asset" / "input.md").write_text("frozen input\n", encoding="utf-8")
            value_fields = [
                ("Session", "1 — processing"),
                ("Model", "standard model"),
                ("Tier · shape", "Standard · method and example"),
                ("Budget", "30 minutes and 100 AI units."),
                ("Units, in order", "unit-one, unit-two"),
                ("Frozen inputs", "`./asset/input.md`"),
                ("Decided defaults", "Use the standard library."),
                ("Write set", "`scripts/pe/example.py`"),
            ]
            content_fields = [
                ("Frozen inputs", "`./asset/input.md`"),
                ("Authority", "Edit only the declared paths."),
                ("Checks", "Run the named checks."),
                ("Stop", "Stop only for a protected operation."),
                ("Telemetry", "Append one event per unit."),
                ("Commands", "Acknowledge command ids before action."),
                ("Exemptions", "No coordinator work."),
                ("Budget", "30 minutes and 100 AI units."),
                ("Judgement", "Open judgement points: 2."),
            ]
            value_rows = "\n".join(f"| {name} | {value} |" for name, value in value_fields)
            content_rows = "\n".join(f"| {name} | {value} |" for name, value in content_fields)
            source = (
                "## Session\n\n| Field | Value |\n|---|---|\n"
                + value_rows
                + "\n\n## Common fields\n\n| Field | Content |\n|---|---|\n"
                + content_rows
                + "\n\n## Checks\n\n| Check | When | Pass | On failure |\n"
                "|---|---|---|---|\n| brief-self-sufficient | always | Pass | Repair once |\n"
            )
            brief_path.write_text(source, encoding="utf-8")

            valid = plan_lint.lint_file(str(brief_path), "brief")
            self.assertEqual(valid, [])

            overlapping = source.replace(
                "| Write set | `scripts/pe/example.py` |",
                "| Write set | `./asset/input.md` |",
            )
            brief_path.write_text(overlapping, encoding="utf-8")
            invalid = plan_lint.lint_file(str(brief_path), "brief")
            self.assertIn("brief-write-set", {finding.check_id for finding in invalid})

            missing_input = source.replace(
                "`./asset/input.md`", "`./asset/missing.md`"
            )
            brief_path.write_text(missing_input, encoding="utf-8")
            invalid = plan_lint.lint_file(str(brief_path), "brief")
            self.assertIn("brief-inputs", {finding.check_id for finding in invalid})

            excessive_judgement = source.replace(
                "Open judgement points: 2", "Open judgement points: 4"
            )
            brief_path.write_text(excessive_judgement, encoding="utf-8")
            invalid = plan_lint.lint_file(str(brief_path), "brief")
            self.assertIn("brief-judgement-limit", {finding.check_id for finding in invalid})

    def test_coordinated_promotion_defers_only_exact_pending_coordinator_brief_writes(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / "staged.plan.md"
            source = """---
status: actionable
topology: coordinated
---
## How to run this plan

| Session | Agent | Model · effort · tier | Starts after | Minutes | AI units | Delegate runs | State |
|---|---|---|---|---|---|---|---|
| 0 | default | gpt-6-luna · medium · default | — | 15 | 200 | 0 | 🟡 todo |
| 1 | default | gpt-6-luna · medium · default | — | 15 | 200 | 0 | 🟡 todo |

```text
Process Session 1 of staged.plan.md using asset/run/session-1.brief.md only.
```

## Steps

| Step | What it does | Mechanism | Needs | Session | Priority | Estimate | Done when | State |
|---|---|---|---|---|---|---|---|---|
| prepare-brief | Write `./asset/run/session-1.brief.md` | review | none | 0 | high · low risk | 1 min · 10 AIU | Brief frozen | 🟡 todo |
| write-specification | Write `./specification.md` | edit | **prepare-brief** | 1 | high · low risk | 1 min · 10 AIU | Specification ready | 🟡 todo |
"""
            for producer_session, producer_state, declared_path, deferred in (
                ("0", "🟡 todo", "./asset/run/session-1.brief.md", True),
                ("1", "🟡 todo", "./asset/run/session-1.brief.md", False),
                ("0", "✅ done", "./asset/run/session-1.brief.md", False),
                ("0", "🟡 todo", "./asset/run/", False),
            ):
                with self.subTest(producer_session=producer_session, producer_state=producer_state, declared_path=declared_path):
                    candidate = source.replace(
                        "| review | none | 0 |", f"| review | none | {producer_session} |"
                    ).replace("| Brief frozen | 🟡 todo |", f"| Brief frozen | {producer_state} |")
                    path.write_text(
                        candidate.replace("./asset/run/session-1.brief.md`", declared_path + "`"),
                        encoding="utf-8",
                    )
                    findings = plan_lint.lint_file(str(path), "plan")
                    missing = [
                        finding for finding in findings
                        if finding.check_id == "brief-completeness"
                        and "does not exist" in finding.message
                    ]
                    self.assertEqual(bool(missing), not deferred)
                    if deferred:
                        self.assertFalse(any(finding.check_id == "concurrent-sessions" for finding in findings))

            path.write_text(source, encoding="utf-8")
            brief_path = path.parent / "asset" / "run" / "session-1.brief.md"
            brief_path.parent.mkdir(parents=True)
            brief_path.write_text("Incomplete brief\n", encoding="utf-8")
            findings = plan_lint.lint_file(str(path), "plan")
            self.assertTrue(any(finding.check_id == "brief-completeness" for finding in findings))

    def test_actionable_coordinated_plan_rejects_topology_mismatch(self) -> None:
        path = FIXTURE_ROOT / "session-state.plan.md"
        text = path.read_text(encoding="utf-8")
        text = text.replace(
            "---\n",
            "---\ntopology: coordinated\ntopology_reason: " 
            "Useful parallel work\n",
            1,
        )
        text = text.replace("status: draft", "status: actionable", 1)
        with tempfile.TemporaryDirectory() as temporary:
            candidate = Path(temporary) / "mismatched.plan.md"
            candidate.write_text(text, encoding="utf-8")
            findings = plan_lint.lint_file(str(candidate), "plan")

        topology_findings = [
            finding for finding in findings if finding.check_id == "plan-topology"
        ]
        self.assertEqual(len(topology_findings), 1)
        self.assertEqual(topology_findings[0].severity, "error")
        self.assertIn("Session 0 coordinator", topology_findings[0].message)

    def test_coordinator_stays_active_while_processing_sessions_pend(self) -> None:
        source = """---
status: in-progress
topology: coordinated
executor: {agent: specialist}
---
## How to run this plan

| Session | Agent | Model · effort · tier | Starts after | Minutes | AI units | Delegate runs | State |
|---|---|---|---|---|---|---|---|
| 0 | default | gpt-6-luna · medium · default | — | 15 | 200 | 0 | COORDINATOR |
| 1 | specialist | gpt-6-luna · medium · default | — | 15 | 200 | 0 | PROCESSOR |
"""
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / "coordinator.plan.md"
            for coordinator, processor, flagged in (
                ("✅ done", "🟡 todo", True),
                ("🟡 todo — active", "🟡 todo", False),
                ("✅ done", "✅ done", False),
            ):
                with self.subTest(coordinator=coordinator, processor=processor):
                    path.write_text(
                        source.replace("COORDINATOR", coordinator).replace("PROCESSOR", processor),
                        encoding="utf-8",
                    )
                    findings = plan_lint.lint_file(str(path), "plan")
                    self.assertEqual(
                        any(finding.check_id == "coordinator-active" for finding in findings),
                        flagged,
                    )
                    self.assertFalse(any(
                        finding.check_id == "executor-owner" and "session 0" in finding.message
                        for finding in findings
                    ))

    def test_steps_headings_resolve_cross_plan_needs(self) -> None:
        target = FIXTURE_ROOT / "heading-steps.plan.md"
        self.assertEqual(plan_lint.plan_step_ids(target), {"heading-step"})
        consumer_findings = plan_lint.lint_file(
            str(FIXTURE_ROOT / "heading-steps-consumer.plan.md"),
            "plan",
        )
        unresolved = [
            finding
            for finding in consumer_findings
            if finding.check_id == "ids-resolve"
            and "unresolved cross-plan step" in finding.message
        ]
        self.assertEqual(unresolved, [])

    def test_legacy_history_shapes_pass_history_entry_size(self) -> None:
        target = FIXTURE_ROOT / "ledger-counts.plan.md"

        def entry(session: int, path_count: int) -> dict[str, object]:
            return {
                "session": session,
                "intake": "intake: pass; own changes: " + ", ".join(
                    f"src/fixture-input-{index}.md" for index in range(path_count)
                ),
                "started_at": "2000-01-01T00:00:00Z",
                "cost": "fixture cost",
                "variance": "fixture variance",
            }

        first = entry(1, 3)
        resumed = entry(2, 23)
        resumed["previous_attempt"] = {
            key: value for key, value in entry(2, 3).items() if key != "session"
        }
        compact = dict(resumed, intake="intake: pass; own changes committed")
        blocked = dict(entry(3, 31), outcome="blocked: prerequisite remains open")
        histories = (
            ("separate-attempts", [first, entry(2, 3), entry(2, 23)]),
            ("nested-previous-attempt", [first, resumed]),
            ("compact-resume-and-blocked-session", [first, compact, blocked]),
        )
        for shape, history in histories:
            with self.subTest(shape=shape):
                frontmatter = yaml.safe_dump(
                    {"status": "in-progress", "execution_history": history},
                    sort_keys=False, width=4096,
                )
                text = f"---\n{frontmatter}---\n\n# Synthetic legacy ledger\n"
                findings = self.findings_with_text(target, text)
                self.assertNotIn(
                    "history-entry-size",
                    {finding.check_id for finding in findings},
                )
                root = yaml.compose(frontmatter, Loader=yaml.SafeLoader)
                entries = plan_lint.mapping_value(root, "execution_history")
                self.assertIsInstance(entries, yaml.SequenceNode)
                self.assertEqual(
                    [plan_lint.evidence_locator_count(item) for item in entries.value],
                    [0] * len(history),
                )

    def test_summary_names_failing_check_ids(self) -> None:
        stdout = io.StringIO()
        with redirect_stdout(stdout):
            result = plan_lint.main([str(FIXTURE_ROOT / "ledger-evidence.plan.md")])
        self.assertEqual(result, 1)
        self.assertRegex(
            stdout.getvalue().splitlines()[-1],
            r"\d+ finding\(s\) \[[^]]*history-entry-size[^]]*\], \d+ warning\(s\)",
        )

    def test_output_streams_are_reconfigured_from_cp1252(self) -> None:
        stdout_buffer = io.BytesIO()
        stderr_buffer = io.BytesIO()
        stdout = io.TextIOWrapper(stdout_buffer, encoding="cp1252")
        stderr = io.TextIOWrapper(stderr_buffer, encoding="cp1252")
        with redirect_stdout(stdout), redirect_stderr(stderr):
            result = plan_lint.main(["missing.plan.md", "--🧪"])
            stdout.flush()
            stderr.flush()
            self.assertEqual(stdout.encoding.lower().replace("_", "-"), "utf-8")
            self.assertEqual(stderr.encoding.lower().replace("_", "-"), "utf-8")
        self.assertEqual(result, 2)
        self.assertIn("🧪", stderr_buffer.getvalue().decode("utf-8"))


class GuidanceRulePreservationTests(unittest.TestCase):
    def test_processing_brief_requires_existing_metadata_companions(self) -> None:
        with tempfile.TemporaryDirectory(prefix="brief-companions-") as directory:
            root = Path(directory)
            work_item = root / "work-item"
            brief_path = work_item / "asset" / "run" / "session-1.brief.md"
            brief_path.parent.mkdir(parents=True)
            (work_item / "asset" / "input.md").write_text(
                "frozen input\n", encoding="utf-8"
            )
            target = root / ".copilot" / "context" / "x.md"
            target.parent.mkdir(parents=True)
            target.write_text("# Guidance\n", encoding="utf-8")
            companion = root / ".metadata" / "copilot" / "context" / "x.metadata.md"
            companion.parent.mkdir(parents=True)
            companion.write_text("# Metadata\n", encoding="utf-8")
            text = (
                "## Brief\n\n| Field | Content |\n|---|---|\n"
                "| Goal and units | Complete the guidance update. |\n"
                "| Frozen inputs | `./asset/input.md` |\n"
                "| Write set | `.copilot/context/x.md` |\n"
                "| Authority | Edit only the declared paths. |\n"
                "| Method | Apply each frozen edit exactly. |\n"
                "| Decided defaults | Preserve existing behavior. |\n"
                "| Checks | Run the named checks. |\n"
                "| Stop conditions | Stop on a protected operation. |\n"
                "| Telemetry | Append unit outcomes. |\n"
                "| Commands | Acknowledge command ids before action. |\n"
                "| Exemptions | No coordinator work. |\n"
                "| Budget | Finish within the declared target. |\n\n"
                "## Checks\n\n| Check | When | Pass | On failure |\n"
                "|---|---|---|---|\n"
                "| brief-self-sufficient | always | Pass | Repair once |\n"
            )

            with patch.object(plan_lint, "repository_root", return_value=root):
                omitted = plan_lint.lint_brief_text(str(brief_path), text)
                included_text = text.replace(
                    "`.copilot/context/x.md`",
                    "`.copilot/context/x.md`, `.metadata/copilot/context/x.metadata.md`",
                )
                included = plan_lint.lint_brief_text(
                    str(brief_path), included_text
                )
                local_text = text.replace(
                    "`.copilot/context/x.md`", "`./asset/generated.md`"
                )
                local = plan_lint.lint_brief_text(str(brief_path), local_text)

        self.assertIn("brief-companions", {finding.check_id for finding in omitted})
        self.assertNotIn("brief-companions", {finding.check_id for finding in included})
        self.assertNotIn("brief-companions", {finding.check_id for finding in local})

    def test_logic_map_owner_heading_must_resolve(self) -> None:
        with tempfile.TemporaryDirectory(prefix="logic-map-owners-") as directory:
            root = Path(directory)
            (root / "a.md").write_text(
                "---\ntitle: Fixture\n---\n\n## Present\n", encoding="utf-8"
            )
            (root / "logic.json").write_text(
                json.dumps(
                    {
                        "clauses": [
                            {
                                "id": "missing-owner",
                                "source": "a.md",
                                "rationale": "Test missing anchor.",
                                "owner": "a.md § Missing",
                            },
                            {
                                "id": "comma-owner",
                                "source": "a.md",
                                "rationale": "Test trailing detail.",
                                "owner": "a.md § Present, bullet 2",
                            },
                            {
                                "id": "frontmatter-owner",
                                "source": "a.md",
                                "rationale": "Test frontmatter anchor.",
                                "owner": "a.md § frontmatter",
                            },
                        ],
                        "tree_gaps": [],
                    }
                ),
                encoding="utf-8",
            )

            passed, detail = guidance_checks.check_logic_maps(root, ["logic.json"])

        self.assertFalse(passed)
        self.assertIn("missing-owner owner does not resolve", detail)
        self.assertNotIn("comma-owner owner does not resolve", detail)
        self.assertNotIn("frontmatter-owner owner does not resolve", detail)

    def test_compare_rules_rejects_uncovered_removed_rule(self) -> None:
        with tempfile.TemporaryDirectory(prefix="compare-rules-") as directory:
            root = Path(directory)
            before = root / "a.before.md"
            after = root / "a.md"
            before.write_text(
                "# Rule owner\n\nWriters MUST preserve all links.\n",
                encoding="utf-8",
            )
            after.write_text("# Rule owner\n", encoding="utf-8")
            bundle = root / "bundle.json"
            bundle.write_text(json.dumps({"logic_maps": []}), encoding="utf-8")

            with patch.object(guidance_checks, "REPOSITORY_ROOT", root):
                with redirect_stdout(uncovered_output := io.StringIO()):
                    uncovered_code = guidance_checks.main(
                        [
                            "compare-rules",
                            "--before",
                            str(before),
                            "--after",
                            str(after),
                            "--bundle",
                            str(bundle),
                        ]
                    )

                logic_map = root / "logic.json"
                logic_map.write_text(
                    json.dumps(
                        {
                            "clauses": [
                                {
                                    "id": "removed-rule",
                                    "source": "a.md § Rules",
                                    "rationale": "The rule moved to its owner.",
                                    "owner": "a.md § Rule owner",
                                    "move_mark": "moved",
                                    "rule": "Writers MUST preserve all links.",
                                }
                            ]
                        }
                    ),
                    encoding="utf-8",
                )
                bundle.write_text(
                    json.dumps({"logic_maps": ["logic.json"]}), encoding="utf-8"
                )
                with redirect_stdout(covered_output := io.StringIO()):
                    covered_code = guidance_checks.main(
                        [
                            "compare-rules",
                            "--before",
                            str(before),
                            "--after",
                            str(after),
                            "--bundle",
                            str(bundle),
                        ]
                    )

        self.assertEqual(uncovered_code, 1)
        self.assertIn("compare-rules: FAIL", uncovered_output.getvalue())
        self.assertEqual(covered_code, 0, covered_output.getvalue())
        self.assertIn("compare-rules: PASS", covered_output.getvalue())

    def test_compare_rules_rejects_removed_consumer_link(self) -> None:
        with tempfile.TemporaryDirectory(prefix="compare-links-") as directory:
            root = Path(directory)
            before = root / "a.before.md"
            after = root / "a.md"
            before.write_text(
                "# Guide\n\nSee [the consumer](./consumer.md).\n", encoding="utf-8"
            )
            after.write_text("# Guide\n", encoding="utf-8")
            bundle = root / "bundle.json"
            bundle.write_text(json.dumps({"logic_maps": []}), encoding="utf-8")

            with patch.object(guidance_checks, "REPOSITORY_ROOT", root):
                with redirect_stdout(output := io.StringIO()):
                    code = guidance_checks.main(
                        [
                            "compare-rules",
                            "--before",
                            str(before),
                            "--after",
                            str(after),
                            "--bundle",
                            str(bundle),
                        ]
                    )

        self.assertEqual(code, 1)
        self.assertIn("compare-rules: FAIL", output.getvalue())
        self.assertIn("link: ./consumer.md", output.getvalue())


if __name__ == "__main__":
    unittest.main()
