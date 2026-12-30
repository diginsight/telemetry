"""Focused integration fixtures for plan_run.py."""

from __future__ import annotations

import contextlib
import argparse
import hashlib
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
import plan_run
import plan_lint


FIXTURE_ROOT = Path(__file__).resolve().parent
GENERATED = (
    "intake-drift.plan.md",
    "intake-untracked.plan.md",
    "intake-interrupted.plan.md",
    "intake-blocked.plan.md",
    "overlap-current.plan.md",
    "overlap-other.plan.md",
    "overlap-cross-needs.plan.md",
    "overlap-needs-other.plan.md",
    "overlap-decision.plan.md",
    "overlap-decision-other.plan.md",
    "overlap-directory.plan.md",
    "overlap-directory-other.plan.md",
    "next-order.plan.md",
    "next-external.plan.md",
    "external-done.plan.md",
    "external-pending.plan.md",
    "carried-work.plan.md",
    "completion.plan.md",
    "finished.plan.md",
    "gated-next.plan.md",
    "bad-prerequisite.plan.md",
    "prerequisite-gate.plan.md",
    "owner-placeholder.plan.md",
    "size-over-budget.plan.md",
    "recorded-own.plan.md",
    "drift-target.txt",
    "interrupted-target.txt",
    "blocked-target.txt",
    "shared-main.txt",
    "shared-needs.txt",
    "shared-decision.txt",
    "generated/output.txt",
    "order-critical-start.txt",
    "order-critical-middle.txt",
    "order-critical-tail.txt",
    "order-high-long.txt",
    "order-short.txt",
    "order-high-risk.txt",
    "order-active.txt",
    "order-background.txt",
    "order-not-ready.txt",
    "external-ready.txt",
    "external-wait.txt",
    "external-done.txt",
    "external-pending.txt",
    "carried-target.txt",
    "current-target.txt",
    "future-target.txt",
    "completion-target.txt",
    "blocked-next.txt",
    "dependent-next.txt",
    "independent-next.txt",
    "prerequisite-target.txt",
    "prerequisite-independent.txt",
    "owner-target.txt",
    ".copilot/context/over-budget.md",
    "recorded-target.txt",
    "writer-target.txt",
    "shared-current-future.txt",
    "trace-top.plan.md",
    "trace-closing.plan.md",
    "deleted-output.txt",
)
EXTRA_FIXTURE_PATHS = ("untracked-target.txt",)


class ResourceReportTests(unittest.TestCase):
    def test_missing_coordinator_produced_brief_blocks_worker_not_startup(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / "staged.plan.md"
            path.write_text(
                _plan(
                    [
                        _row("prepare-brief", "./asset/run/session-1.brief.md", session=0),
                        _row("write-specification", "./specification.md", session=1),
                    ],
                    frontmatter_extra="topology: coordinated\n",
                ),
                encoding="utf-8",
            )
            plan = plan_run.load_plan(path)
            with (
                patch.object(plan_run, "lint_file", return_value=[]),
                patch.object(plan_run, "_repository_binding", return_value=("private", "private", None)),
            ):
                startup_findings, startup_gates = plan_run._preflight_analysis(plan)
                worker_findings, worker_gates = plan_run._preflight_analysis(plan, 1)

            self.assertFalse(any("processing brief" in finding for finding in startup_findings))
            self.assertEqual(startup_gates, set())
            self.assertTrue(any("processing brief for session 1" in finding for finding in worker_findings))
            self.assertEqual(worker_gates, {"write-specification"})

    def test_next_accepted_unit_is_priced_separately_from_chapter(self) -> None:
        plan = plan_run.Plan(FIXTURE_ROOT / "unit.plan.md", {"budget": {
            "minutes_per_session": 220, "minutes_hard_cap_per_session": 660,
            "ai_units_per_session": 100, "ai_units_hard_cap_per_session": 1000}}, ())
        args = ["resources", str(plan.path), "--elapsed-minutes", "608", "--used-ai-units",
                "100", "--forecast-minutes", "740", "--forecast-ai-units", "1400",
                "--stabilization-minutes", "10", "--next-unit-minutes", "15",
                "--next-unit-ai-units", "50"]
        with patch.object(plan_run, "load_plan", return_value=plan):
            for used, verdict in (("100", "yes"), ("unknown", "unknown"), ("1000", "no")):
                args[5] = used
                with contextlib.redirect_stdout(io.StringIO()) as output:
                    self.assertEqual(plan_run.main(args), 0)
                self.assertIn("fits with reserve: " + verdict, output.getvalue())
                if verdict == "yes":
                    self.assertIn("resources: replan", output.getvalue())

    def report(
        self,
        minutes: str,
        units: str,
        *,
        forecast_minutes: str | None = None,
        forecast_ai_units: str | None = None,
        estimated_minutes: str | None = None,
        estimated_ai_units: str | None = None,
        **budget: float | None,
    ) -> tuple[int, str]:
        plan = plan_run.Plan(
            FIXTURE_ROOT / "resource-report.plan.md",
            {"budget": {"minutes_per_session": 15, "ai_units_per_session": 200, **budget}},
            (),
        )
        args = [
            "resources", str(plan.path), "--elapsed-minutes", minutes,
            "--used-ai-units", units,
        ]
        for option, value in (
            ("--forecast-minutes", forecast_minutes),
            ("--forecast-ai-units", forecast_ai_units),
            ("--estimated-minutes", estimated_minutes),
            ("--estimated-ai-units", estimated_ai_units),
        ):
            if value is not None:
                args.extend((option, value))
        output = io.StringIO()
        with patch.object(plan_run, "load_plan", return_value=plan), contextlib.redirect_stdout(output):
            status = plan_run.main(args)
        return status, output.getvalue()

    def test_cumulative_usage_moves_from_execution_through_replan_to_stability(self) -> None:
        for minutes, units, state in (
            ("5", "40", "execute"), ("12", "160", "replan"),
            ("16", "210", "replan"), ("30", "400", "stabilize"),
            ("45", "600", "hard-cap"),
        ):
            with self.subTest(minutes=minutes, units=units):
                status, output = self.report(minutes, units)
                self.assertEqual(status, 0)
                self.assertIn(f"resources: {state};", output)
                self.assertIn("minutes: target 15; cap 45;", output)
                self.assertIn("ai_units: target 200; cap 600;", output)

    def test_earliest_binding_resource_controls_the_state(self) -> None:
        self.assertIn("resources: hard-cap;", self.report("45", "0")[1])
        self.assertIn("resources: hard-cap;", self.report("0", "600")[1])
        self.assertIn("resources: stabilize;", self.report("0", "400")[1])

    def test_null_caps_allow_completion_past_targets(self) -> None:
        status, output = self.report(
            "5000", "90000",
            minutes_hard_cap_per_session=None,
            ai_units_hard_cap_per_session=None,
        )
        self.assertEqual(status, 0)
        self.assertIn("minutes: target 15; cap inf; used 5000;", output)
        self.assertIn("ai_units: target 200; cap inf; used 90000;", output)
        self.assertNotIn("resources: hard-cap;", output)

    def test_stricter_cap_preserves_reserve_instead_of_expanding_authorization(self) -> None:
        status, output = self.report("0", "0", minutes_hard_cap_per_session=10)
        self.assertEqual(status, 0)
        self.assertIn("minutes: target 15; cap 10; used 0; reserve 15; dispatch headroom 0", output)
        self.assertIn("resources: stabilize;", output)

    def test_invalid_cumulative_usage_is_an_explicit_failure(self) -> None:
        for minutes, units in (("nan", "0"), ("0", "inf"), ("-1", "0")):
            with self.subTest(minutes=minutes, units=units):
                status, output = self.report(minutes, units)
                self.assertEqual(status, 1)
                self.assertIn("resources: fail", output)

    def test_forecast_miss_replans_before_eighty_percent_of_target(self) -> None:
        status, output = self.report(
            "5", "40", forecast_minutes="16", forecast_ai_units="180"
        )
        self.assertEqual(status, 0)
        self.assertIn("resources: replan;", output)
        self.assertIn("forecast 16", output)

    def test_fifty_percent_estimate_overrun_triggers_replanning(self) -> None:
        status, output = self.report(
            "8", "0", estimated_minutes="5", estimated_ai_units="0"
        )
        self.assertEqual(status, 0)
        self.assertIn("minutes: target 15; cap 45; used 8;", output)
        self.assertIn("estimate overrun yes", output)
        self.assertIn("resources: replan;", output)

    def test_positive_usage_exceeds_a_zero_estimate(self) -> None:
        status, output = self.report(
            "0.5", "0", estimated_minutes="0", estimated_ai_units="0"
        )
        self.assertEqual(status, 0)
        self.assertIn("minutes: target 15;", output)
        self.assertIn("estimate overrun yes", output)
        self.assertIn("resources: replan;", output)

    def test_forecast_that_consumes_stabilization_reserve_stabilizes(self) -> None:
        status, output = self.report(
            "5", "40", forecast_minutes="31", forecast_ai_units="180"
        )
        self.assertEqual(status, 0)
        self.assertIn("resources: stabilize;", output)

    def test_fractional_forecasts_and_ai_units_are_supported(self) -> None:
        status, output = self.report(
            "1.25", "10.5",
            forecast_minutes="2.75", forecast_ai_units="12.25",
            estimated_minutes="1.2", estimated_ai_units="10.25",
        )
        self.assertEqual(status, 0)
        self.assertIn("minutes: target 15;", output)
        self.assertIn("ai_units: target 200;", output)
        self.assertIn("forecast 12.25", output)

    def test_incomplete_or_below_usage_forecasts_fail_explicitly(self) -> None:
        for options in (
            {"forecast_minutes": "4"},
            {"forecast_minutes": "4", "forecast_ai_units": "1"},
            {"forecast_minutes": "4", "forecast_ai_units": "3", "minutes_hard_cap_per_session": 5},
        ):
            with self.subTest(options=options):
                status, output = self.report("5", "4", **options)
                self.assertEqual(status, 1)
                self.assertIn("resources: fail", output)

    def test_next_surfaces_recorded_stop_when_no_requested_row_is_ready(self) -> None:
        temporary_directory = tempfile.TemporaryDirectory(prefix="blocked-next-")
        self.addCleanup(temporary_directory.cleanup)
        plan_path = Path(temporary_directory.name) / "blocked-next.plan.md"
        plan_path.write_text("# Plan\n", encoding="utf-8")
        plan = plan_run.Plan(
            plan_path,
            {
                "execution_history": [
                    {
                        "session": 2,
                        "outcome": "blocked",
                        "stop": "Waiting for prerequisite row to be ✅ done.",
                    }
                ]
            },
            (),
        )
        output = io.StringIO()
        with (
            patch.object(plan_run, "load_plan", return_value=plan),
            patch.object(plan_run, "_preflight_analysis", return_value=([], set())),
            patch.object(plan_run, "_ready_steps", return_value=[]),
            patch.object(plan_run, "_lane_limit", return_value=2),
            contextlib.redirect_stdout(output),
        ):
            status = plan_run.main([
                "next", str(plan.path), "--session", "2",
            ])
        self.assertEqual(status, 0)
        self.assertIn(
            "last stop (recheck its exact resume condition): "
            "Waiting for prerequisite row to be ✅ done.",
            output.getvalue(),
        )

    def test_next_discloses_draft_status_and_document_level_findings(self) -> None:
        temporary_directory = tempfile.TemporaryDirectory(prefix="draft-next-")
        self.addCleanup(temporary_directory.cleanup)
        plan_path = Path(temporary_directory.name) / "draft-next.plan.md"
        plan_path.write_text("# Plan\n", encoding="utf-8")
        plan = plan_run.Plan(plan_path, {"status": "draft"}, ())
        output = io.StringIO()
        with (
            patch.object(plan_run, "load_plan", return_value=plan),
            patch.object(plan_run, "_preflight_analysis", return_value=(["lint session-order: missing diagram"], set())),
            patch.object(plan_run, "_ready_steps", return_value=[]),
            patch.object(plan_run, "_lane_limit", return_value=2),
            contextlib.redirect_stdout(output),
        ):
            status = plan_run.main(["next", str(plan.path)])
        self.assertEqual(status, 0)
        self.assertIn("dependency-ready, not execution approval", output.getvalue())
        self.assertIn("preflight --promote", output.getvalue())
        self.assertIn("pre-flight has 1 finding(s)", output.getvalue())
        self.assertIn("missing diagram", output.getvalue())


def _row(
    step_id: str,
    writes: str,
    *,
    mechanism: str = "script",
    needs: str = "none",
    state: str = "🟡 todo",
    session: int = 2,
    priority: str = "medium · low risk",
    estimate: int = 2,
) -> str:
    background = ""
    if "~" in mechanism:
        background = mechanism.rsplit("~", 1)[1].split()[0]
    return (
        f"| `{step_id}` | Writes `{writes}` | {mechanism} | {needs} | "
        f"Observable result | {state} | {session} | {priority} | "
        f"{estimate} min · {estimate * 10} AIU |"
    )


def _plan(
    rows: list[str],
    *,
    status: str = "draft",
    history: str = "",
    decisions: str = "",
    frontmatter_extra: str = "",
    body_extra: str = "",
) -> str:
    return f"""---
title: "Run-helper fixture"
status: "{status}"
verified_commit: "FIXTURE_BASELINE"
source_analysis: "./source.analysis.md"
request: "./request.md"
{frontmatter_extra}{history}{decisions}---

# Run-helper fixture

| Step | What it does | Mechanism | Needs | Done when | State | Session | Priority | Estimate |
|---|---|---|---|---|---|---:|---|---|
{chr(10).join(rows)}
{body_extra}
"""


def _git(root: Path, *arguments: str) -> str:
    result = subprocess.run(
        ["git", *arguments],
        cwd=root,
        check=True,
        text=True,
        encoding="utf-8",
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    return result.stdout.strip()


class PlanRunFixtures(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.temporary_directory = tempfile.TemporaryDirectory(
            prefix="plan-run-fixtures-"
        )
        cls.addClassCleanup(cls.temporary_directory.cleanup)
        cls.root = Path(cls.temporary_directory.name)
        for relative in GENERATED:
            target = cls.root / relative
            if target.exists():
                raise RuntimeError(f"Refusing to overwrite existing fixture path: {target}")

        plans = {
            "intake-drift.plan.md": _plan([_row("drift-writer", "./drift-target.txt")]),
            "intake-untracked.plan.md": _plan(
                [_row("untracked-writer", "./untracked-target.txt")]
            ),
            "intake-interrupted.plan.md": _plan(
                [_row("interrupted-writer", "./interrupted-target.txt", session=2)],
                history=(
                    "execution_history:\n"
                    "  - session: 1\n"
                    "    outcome: completed\n"
                    "  - session: 2\n"
                    "    outcome: interrupted\n"
                ),
            ),
            "intake-blocked.plan.md": _plan(
                [_row("blocked-writer", "./blocked-target.txt", session=3)],
                history="execution_history:\n  - session: 3\n    outcome: blocked\n",
            ),
            "overlap-current.plan.md": _plan(
                [_row("main-writer", "./shared-main.txt")], status="actionable"
            ),
            "overlap-other.plan.md": _plan(
                [_row("other-writer", "./shared-main.txt")], status="in-progress"
            ),
            "overlap-cross-needs.plan.md": _plan(
                [
                    _row(
                        "cross-needs-writer",
                        "./shared-needs.txt",
                        needs="`./overlap-needs-other.plan.md#other-writer`",
                    )
                ],
                status="actionable",
            ),
            "overlap-needs-other.plan.md": _plan(
                [_row("other-writer", "./shared-needs.txt")], status="actionable"
            ),
            "overlap-decision.plan.md": _plan(
                [_row("decision-writer", "./shared-decision.txt")],
                status="actionable",
                decisions=(
                    'decisions:\n  - id: "DEC-overlap-other-plan"\n'
                    '    state: active\n'
                    '    decision: "Accept overlap with overlap-decision-other.plan.md"\n'
                ),
            ),
            "overlap-decision-other.plan.md": _plan(
                [_row("other-writer", "./shared-decision.txt")], status="actionable"
            ),
            "overlap-directory.plan.md": _plan(
                [_row("directory-writer", "./generated/")], status="actionable"
            ),
            "overlap-directory-other.plan.md": _plan(
                [_row("directory-child-writer", "./generated/output.txt")],
                status="actionable",
            ),
            "next-order.plan.md": _plan(
                [
                    _row(
                        "critical-start",
                        "./order-critical-start.txt",
                        priority="medium · low risk",
                        estimate=4,
                    ),
                    _row(
                        "critical-middle",
                        "./order-critical-middle.txt",
                        needs="`critical-start`",
                        estimate=12,
                    ),
                    _row(
                        "critical-tail",
                        "./order-critical-tail.txt",
                        needs="`critical-middle`",
                        estimate=10,
                    ),
                    _row(
                        "longer-same-priority",
                        "./order-high-long.txt",
                        priority="high · low risk",
                        estimate=6,
                    ),
                    _row(
                        "shorter-same-priority",
                        "./order-short.txt",
                        priority="high · low risk",
                        estimate=2,
                    ),
                    _row(
                        "high-risk-short",
                        "./order-high-risk.txt",
                        priority="high · high risk",
                        estimate=2,
                    ),
                    _row(
                        "active-background",
                        "./order-active.txt",
                        mechanism="`delegate · background ~12 min`",
                        state="🔵 in progress",
                        estimate=12,
                    ),
                    _row(
                        "background-first",
                        "./order-background.txt",
                        mechanism="delegate · background ~3 min",
                        estimate=2,
                    ),
                    _row(
                        "background-second",
                        "./order-background.txt",
                        mechanism="delegate · background ~3 min",
                        estimate=2,
                    ),
                    _row(
                        "not-ready-local",
                        "./order-not-ready.txt",
                        needs="`critical-tail`",
                    ),
                    _row(
                        "writer-conflicts-with-active",
                        "./order-active.txt",
                        mechanism="delegate · background ~3 min",
                        priority="low · high risk",
                        estimate=2,
                    ),
                ]
            ),
            "next-external.plan.md": _plan(
                [
                    _row(
                        "external-ready",
                        "./external-ready.txt",
                        needs="`./external-done.plan.md#external-done`",
                    ),
                    _row(
                        "external-wait",
                        "./external-wait.txt",
                        needs="`./external-pending.plan.md#external-pending`",
                    ),
                ]
            ),
            "external-done.plan.md": _plan(
                [
                    _row(
                        "external-done",
                        "./external-done.txt",
                        state="✅ done",
                    )
                ],
                status="actionable",
            ),
            "external-pending.plan.md": _plan(
                [_row("external-pending", "./external-pending.txt")],
                status="actionable",
            ),
            "carried-work.plan.md": _plan(
                [
                    _row("earlier-row", "./carried-target.txt", session=1),
                    _row("current-row", "./current-target.txt", session=2),
                    _row("future-row", "./future-target.txt", session=3),
                ]
            ),
            "current-future-shared.plan.md": _plan(
                [
                    _row("current-row", "./shared-current-future.txt", session=2),
                    _row("future-row", "./shared-current-future.txt", session=3),
                ]
            ),
            "completion.plan.md": _plan(
                [
                    _row("completed-row", "./completion-target.txt", state="✅ done", session=1),
                    _row("later-row", "./external-pending.txt", session=2),
                ]
            ),
            "finished.plan.md": _plan(
                [_row("finished-row", "./completion-target.txt", state="✅ done", session=1)]
            ),
            "gated-next.plan.md": _plan(
                [
                    _row("blocked-step", "./blocked-next.txt", session=1),
                    _row(
                        "dependent-step",
                        "./dependent-next.txt",
                        needs="`blocked-step`",
                        session=1,
                    ),
                    _row("independent-step", "./independent-next.txt", session=1),
                ],
                frontmatter_extra=(
                    "preconditions:\n"
                    "  - id: missing-commit\n"
                    "    kind: git-commit\n"
                    "    repo: .\n"
                    f"    commit: {'0' * 40}\n"
                    "    gates: [blocked-step]\n"
                ),
            ),
            "bad-prerequisite.plan.md": _plan(
                [
                    _row("duplicate-step", "./external-ready.txt"),
                    _row("duplicate-step", "./external-wait.txt"),
                ],
                status="actionable",
            ),
            "prerequisite-gate.plan.md": _plan(
                [
                    _row("prerequisite-step", "./prerequisite-target.txt", session=1),
                    _row(
                        "prerequisite-independent",
                        "./prerequisite-independent.txt",
                        session=1,
                    ),
                ],
                frontmatter_extra=(
                    "preconditions:\n"
                    "  - id: runnable-prerequisite\n"
                    "    kind: plan-runnable\n"
                    "    plan: ./bad-prerequisite.plan.md\n"
                    "    gates: [prerequisite-step]\n"
                ),
            ),
            "owner-placeholder.plan.md": _plan(
                [_row("owner-row", "./owner-target.txt")],
                status="actionable",
                body_extra=(
                    "\n## How to run this plan\n\nStart message:\n\n"
                    "```text\nExecute this plan for <owner|decision>.\n```\n"
                ),
            ),
            "size-over-budget.plan.md": _plan(
                [_row("oversized-context", "./.copilot/context/over-budget.md")]
            ),
            "recorded-own.plan.md": _plan(
                [_row("recorded-writer", "./recorded-target.txt")],
                history=(
                    "execution_history:\n"
                    "  - session: 1\n"
                    "    outcome: completed\n"
                    "    evidence: []\n"
                ),
            ),
        }
        plans["trace-top.plan.md"] = (
            FIXTURE_ROOT / "trace-top.plan.md"
        ).read_text(encoding="utf-8")
        plans["trace-closing.plan.md"] = (
            FIXTURE_ROOT / "trace-closing.plan.md"
        ).read_text(encoding="utf-8")
        for name, content in plans.items():
            (cls.root / name).write_text(content, encoding="utf-8", newline="\n")
        (cls.root / "generated").mkdir()
        for relative in (*GENERATED, *EXTRA_FIXTURE_PATHS):
            target = cls.root / relative
            if target.suffix == ".txt":
                target.write_text("baseline\n", encoding="utf-8", newline="\n")
        oversized = cls.root / ".copilot" / "context" / "over-budget.md"
        oversized.parent.mkdir(parents=True)
        oversized.write_text("oversized " * 12000, encoding="utf-8", newline="\n")

        _git(cls.root, "init", "--quiet")
        _git(cls.root, "config", "user.email", "fixture@example.invalid")
        _git(cls.root, "config", "user.name", "Plan-run fixture")
        _git(cls.root, "add", "-A")
        _git(cls.root, "commit", "--quiet", "-m", "Create isolated plan-run fixture baseline")
        cls.baseline = _git(cls.root, "rev-parse", "HEAD")
        for name in plans:
            path = cls.root / name
            path.write_text(
                path.read_text(encoding="utf-8").replace("FIXTURE_BASELINE", cls.baseline),
                encoding="utf-8",
                newline="\n",
            )

    def _run_intake(self, name: str, session: int | None = None) -> tuple[int, str]:
        arguments = ["intake", str(self.root / name)]
        if session is not None:
            arguments.extend(["--session", str(session)])
        output = io.StringIO()
        with patch.object(plan_run, "lint_file", return_value=[]):
            with contextlib.redirect_stdout(output):
                code = plan_run.main(arguments)
        return code, output.getvalue().strip()

    def _run_intake_with_lint(
        self, name: str, session: int | None = None
    ) -> tuple[int, str]:
        arguments = ["intake", str(self.root / name)]
        if session is not None:
            arguments.extend(["--session", str(session)])
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            code = plan_run.main(arguments)
        return code, output.getvalue().strip()

    def _run_overlap(self, name: str) -> tuple[int, str]:
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            code = plan_run.main(
                ["overlap", str(self.root / name), "--root", str(self.root)]
            )
        return code, output.getvalue().strip()

    def _run_preflight(
        self, name: str, *options: str
    ) -> tuple[int, str]:
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            code = plan_run.main(
                ["preflight", str(self.root / name), *options]
            )
        return code, output.getvalue().strip()

    def test_plan_discovery_ignores_asset_snapshots(self) -> None:
        with tempfile.TemporaryDirectory(prefix="plan-discovery-") as directory:
            root = Path(directory)
            active = root / "active.plan.md"
            snapshot = root / "asset" / "session-1" / "plan-before-implementation.plan.md"
            active.touch()
            snapshot.parent.mkdir(parents=True)
            snapshot.touch()

            self.assertEqual(plan_run._plans_under(root), [active])

    def test_repository_binding_keeps_unknown_fallback_separate(self) -> None:
        with tempfile.TemporaryDirectory(prefix="repository-binding-") as directory:
            root = Path(directory)
            (root / "metadata.yml").write_text(
                "schema: smartdocs-metadata/v1\nrepository:\n  visibility: unknown\n", encoding="utf-8"
            )

            self.assertEqual(
                plan_run._repository_binding(root),
                ("unknown", "public-safe", None),
            )

    def test_repository_binding_uses_verified_private_metadata_without_peer(self) -> None:
        with tempfile.TemporaryDirectory(prefix="repository-binding-") as directory:
            root = Path(directory)
            (root / "metadata.yml").write_text(
                "schema: smartdocs-metadata/v1\nrepository:\n  visibility: private\n  internal_peer: {}\n", encoding="utf-8"
            )

            self.assertEqual(
                plan_run._repository_binding(root),
                ("private", "private", None),
            )

    def test_repository_binding_reads_canonical_peer_identity(self) -> None:
        with tempfile.TemporaryDirectory(prefix="repository-binding-") as directory:
            root = Path(directory)
            (root / "metadata.yml").write_text(
                "schema: smartdocs-metadata/v1\nrepository:\n  visibility: public\n"
                "  internal_peer:\n    id: internal-docs\n", encoding="utf-8"
            )
            self.assertEqual(
                plan_run._repository_binding(root),
                ("public", "public", "internal-docs"),
            )

    def test_repository_binding_rejects_unversioned_flat_classification(self) -> None:
        with tempfile.TemporaryDirectory(prefix="repository-binding-") as directory:
            root = Path(directory)
            (root / "metadata.yml").write_text("visibility: private\n", encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "expected schema"):
                plan_run._repository_binding(root)

    def test_repository_binding_rejects_scalar_peer(self) -> None:
        with tempfile.TemporaryDirectory(prefix="repository-binding-") as directory:
            root = Path(directory)
            (root / "metadata.yml").write_text(
                "schema: smartdocs-metadata/v1\nrepository:\n  internal_peer: internal-docs\n",
                encoding="utf-8",
            )
            with self.assertRaisesRegex(ValueError, "internal_peer must be a mapping"):
                plan_run._repository_binding(root)

    def _deliverable_fixture(
        self,
        output: str,
        *,
        writer_output: str | None = None,
        writer_needs: str = "",
        verifier_session: int = 1,
        history: str = "",
    ) -> tuple[Path, Path]:
        directory = tempfile.TemporaryDirectory(prefix="deliverable-contract-")
        self.addCleanup(directory.cleanup)
        root = Path(directory.name)
        (root / "evidence.txt").write_text("evidence\n", encoding="utf-8")
        (root / "metadata.yml").write_text(
            "schema: smartdocs-metadata/v1\nrepository:\n  visibility: private\n", encoding="utf-8"
        )
        content = _plan(
            [
                _row(
                    "runtime-writer",
                    f"./{writer_output or output}",
                    needs=writer_needs,
                    session=1,
                ),
                _row(
                    "runtime-verifier",
                    "./proof.txt",
                    needs="`runtime-writer`",
                    session=verifier_session,
                ),
            ],
            history=history,
            body_extra=(
                "\n## Minimum deliverables\n\n"
                "| Deliverable | Session | Producer steps | Outputs | Acceptance checks | External evidence |\n"
                "|---|---:|---|---|---|---|\n"
                f"| runtime-proof | 1 | `runtime-writer`, `runtime-verifier` | "
                f"`./{output}`, `./proof.txt` | `runtime-proof` | `./evidence.txt` |\n\n"
                "## Checks\n\n"
                "| Check | When | Pass | On failure |\n"
                "|---|---|---|---|\n"
                "| `runtime-proof` | `runtime-verifier` | proof exists | repair proof |\n"
                "\n## How to run this plan\n\n"
                "| Session | Agent | Model | Minutes | AI units | Delegate runs | Starts after |\n"
                "|---:|---|---|---:|---:|---:|---|\n"
                "| 1 | default | gpt-6-luna | 10 | 100 | 0 | — |\n"
            ),
        )
        path = root / "runtime.plan.md"
        path.write_text(content, encoding="utf-8", newline="\n")
        return root, path

    def test_private_repository_does_not_require_a_sensitivity_peer(self) -> None:
        root, path = self._deliverable_fixture("artifact.internal.md")
        plan = plan_run.load_plan(path)

        with patch.object(plan_run, "repository_root", return_value=root):
            findings, gated = plan_run._deliverable_path_analysis(
                plan, 1, ("private", "private", None)
            )

        self.assertEqual(findings, [])
        self.assertEqual(gated, set())

    def test_required_internal_companion_has_a_distinct_storage_gate(self) -> None:
        root, path = self._deliverable_fixture("artifact.internal.md")
        plan = plan_run.load_plan(path)

        with patch.object(plan_run, "repository_root", return_value=root):
            findings, gated = plan_run._deliverable_path_analysis(
                plan, 1, ("unknown", "public-safe", None)
            )

        self.assertTrue(any("required companion" in finding for finding in findings))
        self.assertTrue(any("internal storage route" in finding for finding in findings))
        self.assertTrue(gated)

    def test_required_audience_companion_remains_bound_without_peer_sync(self) -> None:
        root, path = self._deliverable_fixture(
            "required-audience.internal.md",
            writer_output="other-output.md",
        )
        plan = plan_run.load_plan(path)

        with patch.object(plan_run, "repository_root", return_value=root):
            findings, gated = plan_run._deliverable_path_analysis(
                plan, 1, ("private", "private", None)
            )

        self.assertTrue(any("has no declared producer write" in finding for finding in findings))
        self.assertFalse(any("internal storage route" in finding for finding in findings))
        self.assertTrue(gated)

    def test_blocked_verifier_path_gates_minimum_deliverable(self) -> None:
        root, path = self._deliverable_fixture("artifact.md", verifier_session=2)
        plan = plan_run.load_plan(path)

        with patch.object(plan_run, "repository_root", return_value=root):
            findings, gated = plan_run._deliverable_path_analysis(
                plan, 1, ("private", "private", None)
            )

        self.assertTrue(any("outside the declared session" in finding for finding in findings))
        self.assertTrue(gated)

    def test_dependency_cycle_blocks_deliverable_closure(self) -> None:
        root, path = self._deliverable_fixture(
            "artifact.md",
            writer_needs="`runtime-verifier`",
        )
        plan = plan_run.load_plan(path)

        with patch.object(plan_run, "repository_root", return_value=root):
            findings, gated = plan_run._deliverable_path_analysis(
                plan, 1, ("private", "private", None)
            )

        self.assertTrue(any("cycle at runtime-writer" in finding for finding in findings))
        self.assertTrue(gated)

    def test_board_and_preflight_agree_on_open_current_session(self) -> None:
        root, path = self._deliverable_fixture(
            "artifact.md",
            history="execution_history:\n  - session: 1\n    outcome: in-progress\n",
        )
        path.write_text(path.read_text(encoding="utf-8").replace('status: "draft"', 'status: "in-progress"', 1),
                        encoding="utf-8")
        preflight_output = io.StringIO()
        board_output = io.StringIO()

        with patch.object(plan_run, "repository_root", return_value=root):
            with patch.object(plan_run, "lint_file", return_value=[]):
                with contextlib.redirect_stdout(preflight_output):
                    preflight_code = plan_run.main(
                        ["preflight", str(path), "--session", "1"]
                    )
                with contextlib.redirect_stdout(board_output):
                    board_code = plan_run.main(["board", str(root)])

        self.assertEqual(preflight_code, 0)
        self.assertEqual(board_code, 0)
        self.assertIn("session 1 state: running", preflight_output.getvalue())
        self.assertIn("session 1: running", board_output.getvalue())

    def test_session_receipt_requires_current_hash_bound_evidence(self) -> None:
        with tempfile.TemporaryDirectory(prefix="session-receipt-") as directory:
            root = Path(directory)
            proof = root / "proof.txt"
            proof.write_text("proof\n", encoding="utf-8")
            outputs = {"proof.txt": hashlib.sha256(proof.read_bytes()).hexdigest()}
            manifest = root / "receipt.outputs.json"
            manifest_data = (json.dumps(outputs, sort_keys=True) + "\n").encode("utf-8")
            manifest.write_bytes(manifest_data)
            history = (
                "execution_history:\n"
                "  - session: 1\n"
                "    outcome: completed\n"
                "    evidence: [\"./proof.txt\"]\n"
                "    outputs:\n"
                "      manifest: \"./receipt.outputs.json\"\n"
                f"      sha256: \"{hashlib.sha256(manifest_data).hexdigest()}\"\n"
            )
            path = root / "receipt.plan.md"
            path.write_text(
                _plan(
                    [_row("receipt-proof", "./proof.txt", state="✅ done", session=1)],
                    history=history,
                ),
                encoding="utf-8",
                newline="\n",
            )
            plan = plan_run.load_plan(path)

            with patch.object(plan_run, "_git_root", return_value=root):
                self.assertIsNone(plan_run._session_receipt_failure(plan, 1))
                proof.write_text("stale proof\n", encoding="utf-8")
                failure = plan_run._session_receipt_failure(plan, 1)

        self.assertIsNotNone(failure)
        self.assertIn("stale", failure)

    def test_revalidation_binds_the_prior_bytes_later_writer_and_current_checks(self) -> None:
        root, path = self._deliverable_fixture("page.md")
        page = root / "page.md"
        page.write_bytes(b"old")
        digest = lambda p: hashlib.sha256(p.read_bytes()).hexdigest()
        before = digest(page)
        receipt = root / "original.json"
        receipt.write_text(json.dumps({"page.md": before}))
        binding = {"manifest": receipt.name, "sha256": digest(receipt)}
        page.write_bytes(b"new")
        report = root / "review.json"
        def check(check_status):
            report.write_text(json.dumps({"predecessor_sha256": binding["sha256"], "files": {
                "page.md": {"row": "later-writer", "before": before, "after": digest(page),
                            "checks": {"verify-change": check_status}}}}))
            plan = plan_run.load_plan(path)
            history = [{"session": 2, "receipt_revalidation": {
                "manifest": report.name, "sha256": digest(report)}}]
            plan.metadata["execution_history"] = history
            return plan_run._revalidated_outputs(plan, root, 2, binding, {str(page).casefold()})
        path.write_text(_plan([_row("later-writer", "./page.md", session=2, state="✅ done")],
            body_extra="\n| Deliverable | Session | Producer steps | Outputs | Acceptance checks | External evidence |\n"
                       "|---|---|---|---|---|---|\n| revision | 2 | `later-writer` | `./page.md` | `verify-change` | none |\n"),
            encoding="utf-8")
        self.assertFalse(check("fail"))
        self.assertEqual(check("pass"), {str(page).casefold()})
        self.assertEqual(digest(receipt), binding["sha256"])

    def test_missing_gate_and_historical_stop_are_reconciled_from_current_inputs(self) -> None:
        root, path = self._deliverable_fixture("page.md", history="execution_history:\n  - {session: 1, outcome: blocked}\n")
        source = path.read_text(encoding="utf-8").replace('status: "draft"', 'status: "in-progress"')
        path.write_text(source.replace('title:', 'preconditions:\n  - {id: input-needed, kind: path, path: ./late.txt, gates: [runtime-writer]}\ntitle:', 1), encoding="utf-8")
        plan = plan_run.load_plan(path)
        with patch.object(plan_run, "repository_root", return_value=root), patch.object(plan_run, "lint_file", return_value=[]):
            findings, gated = plan_run._preflight_analysis(plan, 1)
            self.assertTrue(any("missing open gate" in f for f in findings))
            self.assertIn("runtime-writer", gated)
            (root / "late.txt").write_text("available")
            findings, gated = plan_run._preflight_analysis(plan, 1)
            self.assertEqual(plan_run._session_execution_state(plan, 1, findings, gated, list(plan.steps)), "launchable")

    def _run_next(self, name: str, *options: str) -> tuple[int, str]:
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            code = plan_run.main(["next", str(self.root / name), *options])
        return code, output.getvalue().strip()

    def _run_outputs(self, name: str, *options: str) -> tuple[int, str]:
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            code = plan_run.main(["outputs", str(self.root / name), *options])
        return code, output.getvalue().strip()

    def _run_handoff(self, name: str, *options: str) -> tuple[int, str]:
        output = io.StringIO()
        with patch.object(plan_run, "lint_file", return_value=[]):
            with contextlib.redirect_stdout(output):
                code = plan_run.main(["handoff", str(self.root / name), *options])
        return code, output.getvalue().strip()

    def _write_session_output(self, name: str) -> tuple[Path, str]:
        started_at = datetime.now(timezone.utc)
        target = self.root / name
        target.write_text("session output\n", encoding="utf-8", newline="\n")
        stat = target.stat()
        self.addCleanup(os.utime, target, ns=(stat.st_atime_ns, stat.st_mtime_ns))
        # Filesystem timestamps can lag the clock; make session membership deterministic.
        os.utime(target, (stat.st_atime, started_at.timestamp() + 1))
        return target, started_at.isoformat()

    def _output_record_plan(
        self,
        slug: str,
        consumer_paths: list[str],
        outputs: dict[str, str | None],
        *,
        manifest_digest: str | None = None,
        started_at: str | None = None,
        session_output_paths: tuple[str, ...] = (),
        earlier_outputs: dict[str, str | None] | None = None,
    ) -> Path:
        manifest_name = f"{slug}.outputs.json"
        manifest_data = (json.dumps(outputs, sort_keys=True) + "\n").encode("utf-8")
        (self.root / manifest_name).write_bytes(manifest_data)
        digest = manifest_digest or hashlib.sha256(manifest_data).hexdigest()
        earlier_history = ""
        if earlier_outputs is not None:
            earlier_name = f"{slug}.earlier.outputs.json"
            earlier_data = (json.dumps(earlier_outputs, sort_keys=True) + "\n").encode("utf-8")
            (self.root / earlier_name).write_bytes(earlier_data)
            earlier_history = (
                "  - session: 1\n"
                "    outcome: completed\n"
                "    outputs:\n"
                "      manifest: \"./"
                + earlier_name
                + "\"\n      sha256: \""
                + hashlib.sha256(earlier_data).hexdigest()
                + "\"\n"
            )
        history = (
            "execution_history:\n"
            + earlier_history
            + "  - session: 1\n"
            "    outcome: completed\n"
            + (f'    started_at: "{started_at}"\n' if started_at else "")
            + "    outputs:\n"
            "      manifest: \"./"
            + manifest_name
            + "\"\n      sha256: \""
            + digest
            + "\"\n"
        )
        rows = [
            _row(f"{slug}-manifest", f"./{manifest_name}", state="✅ done", session=1),
            *[
                _row(
                    f"{slug}-output-{index}",
                    f"./{path}",
                    state="✅ done",
                    session=1,
                )
                for index, path in enumerate(session_output_paths, start=1)
            ],
            *[
                _row(f"{slug}-consumer-{index}", f"./{path}", session=2)
                for index, path in enumerate(consumer_paths, start=1)
            ],
        ]
        plan = self.root / f"{slug}.plan.md"
        plan.write_text(
            _plan(rows, status="in-progress", history=history).replace(
                "FIXTURE_BASELINE", self.baseline
            ),
            encoding="utf-8",
            newline="\n",
        )
        return plan

    def test_unexpected_tracked_drift_fails_intake(self) -> None:
        plan = self.root / "intake-drift.plan.md"
        plan.write_text(
            plan.read_text(encoding="utf-8").replace(
                f'verified_commit: "{self.baseline}"',
                f'verified_commit: "{self.baseline}+dirty"',
            ),
            encoding="utf-8",
            newline="\n",
        )
        (self.root / "drift-target.txt").write_text("unexpected edit\n", encoding="utf-8")
        code, output = self._run_intake("intake-drift.plan.md")
        self.assertEqual(code, 1, output)
        self.assertIn("drift 1", output)
        self.assertIn("own 2 file(s)", output.splitlines()[0])
        self.assertIn("source.analysis.md", output)

    def test_hash_recorded_uncommitted_output_passes_intake(self) -> None:
        target = self.root / "recorded-output.txt"
        target.write_text("session output\n", encoding="utf-8", newline="\n")
        digest = hashlib.sha256(target.read_bytes()).hexdigest()
        plan = self._output_record_plan(
            "recorded-output",
            ["recorded-output.txt"],
            {"recorded-output.txt": digest},
        )

        code, output = self._run_intake(plan.name, 2)

        self.assertEqual(code, 0, output)
        self.assertIn("drift 0", output.splitlines()[0])
        self.assertIn("own 3 file(s)", output.splitlines()[0])

    def test_tampered_recorded_output_fails_intake_as_drift(self) -> None:
        target = self.root / "tampered-output.txt"
        target.write_text("recorded content\n", encoding="utf-8", newline="\n")
        digest = hashlib.sha256(target.read_bytes()).hexdigest()
        plan = self._output_record_plan(
            "tampered-output",
            ["tampered-output.txt"],
            {"tampered-output.txt": digest},
        )
        target.write_text("changed after recording\n", encoding="utf-8", newline="\n")

        code, output = self._run_intake(plan.name, 2)

        self.assertEqual(code, 1, output)
        self.assertIn("drift 1", output.splitlines()[0])
        self.assertIn("changed after recording: tampered-output.txt", output)

    def test_later_output_record_supersedes_earlier_digest(self) -> None:
        target = self.root / "rerecorded-output.txt"
        target.write_text("first recording\n", encoding="utf-8", newline="\n")
        earlier_digest = hashlib.sha256(target.read_bytes()).hexdigest()
        target.write_text("second recording\n", encoding="utf-8", newline="\n")
        plan = self._output_record_plan(
            "rerecorded-output",
            ["rerecorded-output.txt"],
            {"rerecorded-output.txt": hashlib.sha256(target.read_bytes()).hexdigest()},
            earlier_outputs={"rerecorded-output.txt": earlier_digest},
        )

        code, output = self._run_intake(plan.name, 2)
        self.assertEqual(code, 0, output)
        self.assertIn("drift 0", output.splitlines()[0])

        target.write_text("first recording\n", encoding="utf-8", newline="\n")
        code, output = self._run_intake(plan.name, 2)
        self.assertEqual(code, 1, output)
        self.assertIn("changed after recording: rerecorded-output.txt", output)

    def test_recorded_deleted_output_is_own(self) -> None:
        (self.root / "deleted-output.txt").unlink()
        plan = self._output_record_plan(
            "deleted-output",
            ["deleted-output.txt"],
            {"deleted-output.txt": None},
        )

        code, output = self._run_intake(plan.name, 2)

        self.assertEqual(code, 0, output)
        self.assertIn("drift 0", output.splitlines()[0])

    def test_invalid_or_tampered_output_digest_fails_intake(self) -> None:
        target = self.root / "bad-output-digest.txt"
        target.write_text("session output\n", encoding="utf-8", newline="\n")
        plan = self._output_record_plan(
            "bad-output-digest",
            ["bad-output-digest.txt"],
            {"bad-output-digest.txt": "0" * 64},
        )
        code, output = self._run_intake(plan.name, 2)
        self.assertEqual(code, 1, output)
        self.assertIn("changed after recording: bad-output-digest.txt", output)

        plan = self._output_record_plan(
            "tampered-output-manifest",
            ["bad-output-digest.txt"],
            {"bad-output-digest.txt": hashlib.sha256(target.read_bytes()).hexdigest()},
            manifest_digest="0" * 64,
        )
        code, output = self._run_intake(plan.name, 2)
        self.assertEqual(code, 1, output)
        self.assertIn("session output manifest digest mismatch", output)

    def test_unrecorded_output_still_fails_intake(self) -> None:
        target = self.root / "unrecorded-output.txt"
        target.write_text("session output\n", encoding="utf-8", newline="\n")
        plan = self._output_record_plan(
            "unrecorded-output",
            ["unrecorded-output.txt"],
            {},
        )

        code, output = self._run_intake(plan.name, 2)

        self.assertEqual(code, 1, output)
        self.assertIn("drift 1", output.splitlines()[0])
        self.assertIn("unexpected: unrecorded-output.txt", output)

    def test_all_null_output_record_means_no_outputs(self) -> None:
        plan = self.root / "null-output-record.plan.md"
        plan.write_text(
            _plan(
                [_row("null-output-record-step", "./null-output-record.txt", session=1)],
                status="in-progress",
                history=(
                    "execution_history:\n"
                    "  - session: 1\n"
                    "    outcome: blocked\n"
                    "    outputs: {manifest: null, sha256: null}\n"
                ),
            ).replace("FIXTURE_BASELINE", self.baseline),
            encoding="utf-8",
            newline="\n",
        )

        code, output = self._run_intake(plan.name, 1)
        self.assertEqual(code, 0, output)
        self.assertIn("drift 0", output.splitlines()[0])

        plan.write_text(
            plan.read_text(encoding="utf-8").replace("sha256: null", f'sha256: "{"0" * 64}"'),
            encoding="utf-8",
            newline="\n",
        )
        code, output = self._run_intake(plan.name, 1)
        self.assertEqual(code, 1, output)
        self.assertIn("requires manifest and SHA-256 digest", output)

    def test_outputs_command_writes_hash_bound_manifest(self) -> None:
        target, started_at = self._write_session_output("outputs-declared.txt")
        digest = hashlib.sha256(target.read_bytes()).hexdigest()
        plan = self._output_record_plan(
            "outputs-command",
            ["outputs-declared.txt"],
            {"outputs-declared.txt": digest},
            started_at=started_at,
            session_output_paths=("outputs-declared.txt",),
        )

        code, output = self._run_outputs(
            plan.name, "--session", "1", "--write", "./outputs-command.outputs.json"
        )

        self.assertEqual(code, 0, output)
        self.assertIn("undeclared 0", output)
        self.assertRegex(output, r"manifest: outputs-command\.outputs\.json sha256 [0-9a-f]{64}")
        data = (self.root / "outputs-command.outputs.json").read_bytes()
        self.assertEqual(
            json.loads(data),
            {"outputs-declared.txt": digest},
        )
        self.assertEqual(hashlib.sha256(data).hexdigest(), output.rsplit("sha256 ", 1)[1])

    def test_outputs_command_reports_undeclared_work_item_output(self) -> None:
        target, started_at = self._write_session_output("reported-output.txt")
        digest = hashlib.sha256(target.read_bytes()).hexdigest()
        plan = self._output_record_plan(
            "reported-output",
            ["reported-output.txt"],
            {"reported-output.txt": digest},
            started_at=started_at,
        )

        code, output = self._run_outputs(plan.name, "--session", "1")

        self.assertEqual(code, 1, output)
        self.assertIn("undeclared 1", output)
        self.assertIn("undeclared: reported-output.txt", output)

    def test_handoff_passes_after_declared_outputs_and_hash_record(self) -> None:
        target, started_at = self._write_session_output("handoff-output.txt")
        digest = hashlib.sha256(target.read_bytes()).hexdigest()
        plan = self._output_record_plan(
            "handoff-pass",
            ["handoff-output.txt"],
            {"handoff-output.txt": digest},
            started_at=started_at,
            session_output_paths=("handoff-output.txt",),
        )

        code, output = self._run_handoff(plan.name, "--session", "1")

        self.assertEqual(code, 0, output)
        self.assertIn("outputs: ", output)
        self.assertIn("undeclared 0", output)
        self.assertIn("next intake (session 2): intake: pass", output)

    def test_handoff_reports_undeclared_outputs_even_when_intake_passes(self) -> None:
        target, started_at = self._write_session_output("handoff-undeclared.txt")
        digest = hashlib.sha256(target.read_bytes()).hexdigest()
        plan = self._output_record_plan(
            "handoff-undeclared",
            ["handoff-undeclared.txt"],
            {"handoff-undeclared.txt": digest},
            started_at=started_at,
        )

        code, output = self._run_handoff(plan.name, "--session", "1")

        self.assertEqual(code, 1, output)
        self.assertIn("undeclared: handoff-undeclared.txt", output)
        self.assertIn("next intake (session 2): intake: pass", output)

    def _write_fixture_plan(
        self, name: str, rows: list[str], frontmatter_extra: str = ""
    ) -> None:
        (self.root / name).write_text(
            _plan(rows, frontmatter_extra=frontmatter_extra).replace(
                "FIXTURE_BASELINE", self.baseline
            ),
            encoding="utf-8",
            newline="\n",
        )

    def test_reconciled_input_change_is_reported_not_drift(self) -> None:
        (self.root / "reconciled-register.md").write_text("external append\n", encoding="utf-8")
        self._write_fixture_plan(
            "reconcile-pass.plan.md",
            [_row("register-merge", "./reconciled-register.md")],
            'reconciled_inputs:\n  - path: "./reconciled-register.md"\n'
            '    row: "register-merge"\n',
        )

        code, output = self._run_intake("reconcile-pass.plan.md", 2)

        self.assertEqual(code, 0, output)
        self.assertIn("drift 0", output.splitlines()[0])
        self.assertIn("reconcile: reconciled-register.md at register-merge", output)

    def test_invalid_reconciled_input_fails_intake(self) -> None:
        cases = {
            "row": ('    row: "missing-row"\n', "row is not a plan step: missing-row"),
            "path": ('    row: "other-row"\n', "path is not written by other-row"),
        }
        for case, (row_line, message) in cases.items():
            with self.subTest(case=case):
                name = f"reconcile-invalid-{case}.plan.md"
                self._write_fixture_plan(
                    name,
                    [
                        _row("register-row", "./reconcile-invalid.md"),
                        _row("other-row", "./reconcile-other.md"),
                    ],
                    f'reconciled_inputs:\n  - path: "./reconcile-invalid.md"\n{row_line}',
                )

                code, output = self._run_intake(name, 2)

                self.assertEqual(code, 1, output)
                self.assertIn(f"reconciled_inputs {message}", output)

    def test_drift_names_gated_dependent_and_independent_rows(self) -> None:
        (self.root / "gated-drift.txt").write_text("external edit\n", encoding="utf-8")
        self._write_fixture_plan(
            "gated-rows.plan.md",
            [
                _row("gated-write", "./gated-drift.txt"),
                _row("gated-dependent", "./gated-dependent.txt", needs="`gated-write`"),
                _row("free-row", "./gated-free.txt"),
            ],
        )

        code, output = self._run_intake("gated-rows.plan.md", 2)

        self.assertEqual(code, 1, output)
        self.assertIn("gated rows: gated-write, gated-dependent", output)
        self.assertIn("independent rows: free-row", output)

    def test_drift_on_output_no_pending_row_writes_gates_no_row(self) -> None:
        target = self.root / "ungated-output.txt"
        target.write_text("recorded content\n", encoding="utf-8", newline="\n")
        plan = self._output_record_plan(
            "ungated-output",
            ["ungated-consumer.txt"],
            {"ungated-output.txt": hashlib.sha256(target.read_bytes()).hexdigest()},
        )
        target.write_text("appended by another plan\n", encoding="utf-8", newline="\n")

        code, output = self._run_intake(plan.name, 2)

        self.assertEqual(code, 1, output)
        self.assertIn("changed after recording: ungated-output.txt", output)
        self.assertIn("gated rows: none", output)
        self.assertIn("independent rows: ungated-output-consumer-1", output)

    def test_ledger_only_lint_is_labelled(self) -> None:
        self._write_fixture_plan("ledger-lint.plan.md", [_row("ledger-row", "./ledger-row.txt")])
        finding = plan_lint.Finding(
            "ledger-lint.plan.md", 1, "history-entry-size", "entry too long"
        )

        with patch.object(plan_run, "lint_file", return_value=[finding]):
            code, output = self._run_intake_with_lint("ledger-lint.plan.md", 2)

        self.assertEqual(code, 1, output)
        self.assertIn("ledger lint: history-entry-size — affects no row", output)

    def test_outputs_attributes_other_plans_and_records_declared_only(self) -> None:
        target, started_at = self._write_session_output("outputs-own.txt")
        digest = hashlib.sha256(target.read_bytes()).hexdigest()
        plan = self._output_record_plan(
            "outputs-own",
            ["outputs-own.txt"],
            {"outputs-own.txt": digest},
            started_at=started_at,
            session_output_paths=("outputs-own.txt",),
        )
        self._write_fixture_plan(
            "outputs-other.plan.md", [_row("other-write", "./outputs-other.txt")]
        )
        (self.root / "outputs-other.txt").write_text("other writer\n", encoding="utf-8")
        (self.root / "outputs-stray.txt").write_text("stray\n", encoding="utf-8")
        session_time = datetime.fromisoformat(started_at).timestamp() + 1
        for name in ("outputs-other.plan.md", "outputs-other.txt", "outputs-stray.txt"):
            os.utime(self.root / name, (session_time, session_time))
            self.addCleanup(os.utime, self.root / name)

        code, output = self._run_outputs(
            plan.name, "--session", "1", "--write", "./outputs-own.outputs.json"
        )

        self.assertEqual(code, 1, output)
        self.assertIn("undeclared 1; other plans 2", output.splitlines()[0])
        self.assertIn("undeclared: outputs-stray.txt", output)
        self.assertIn("other plans: outputs-other.plan.md, outputs-other.txt", output)
        self.assertEqual(
            json.loads((self.root / "outputs-own.outputs.json").read_bytes()),
            {"outputs-own.txt": digest},
        )

    def test_outputs_write_refuses_manifest_pinned_by_earlier_entry(self) -> None:
        plan = self._output_record_plan("outputs-pinned", [], {})
        manifest = self.root / "outputs-pinned.outputs.json"
        before = manifest.read_bytes()
        digest = hashlib.sha256(before).hexdigest()
        plan.write_text(
            plan.read_text(encoding="utf-8").replace(
                f'      sha256: "{digest}"\n',
                f'      sha256: "{digest}"\n'
                "  - session: 1\n"
                "    outcome: in-progress\n"
                '    started_at: "2026-01-01T00:00:00+00:00"\n',
            ),
            encoding="utf-8",
            newline="\n",
        )

        code, output = self._run_outputs(
            plan.name, "--session", "1", "--write", "./outputs-pinned.outputs.json"
        )

        self.assertEqual(code, 1, output)
        self.assertIn("output manifest is pinned by execution entry", output)
        self.assertEqual(manifest.read_bytes(), before)

    def test_closing_trace_metadata_matches_top_metadata_for_run_checks(self) -> None:
        top = plan_run.load_plan(self.root / "trace-top.plan.md")
        closing = plan_run.load_plan(self.root / "trace-closing.plan.md")
        trace_fields = plan_lint.metadata_layout.load_layout()["plan"].legacy_top
        for key in trace_fields:
            with self.subTest(key=key):
                self.assertEqual(top.metadata[key], closing.metadata[key])
        self.assertEqual(top.metadata["verified_commit"], "HEAD")

        with patch.object(plan_run, "lint_file", return_value=[]):
            top_intake = self._run_intake_with_lint("trace-top.plan.md", 2)
            closing_intake = self._run_intake_with_lint("trace-closing.plan.md", 2)
        normalize_paths = lambda result: (
            result[0],
            result[1]
            .replace("trace-top.plan.md", "trace-plan.md")
            .replace("trace-closing.plan.md", "trace-plan.md"),
        )
        self.assertEqual(normalize_paths(top_intake), normalize_paths(closing_intake))
        self.assertEqual(
            self._run_preflight("trace-top.plan.md", "--session", "2"),
            self._run_preflight("trace-closing.plan.md", "--session", "2"),
        )

    def test_layout_warning_only_blocks_promote_preflight(self) -> None:
        path = self.root / "trace-warning.plan.md"
        text = (self.root / "trace-top.plan.md").read_text(encoding="utf-8")
        path.write_text(
            text.replace(
                'title: "Trace placement fixture"\n'
                'description: "Equivalent trace metadata at the end of frontmatter or in the closing block."',
                'description: "Equivalent trace metadata at the end of frontmatter or in the closing block."\n'
                'title: "Trace placement fixture"',
                1,
            ),
            encoding="utf-8",
            newline="\n",
        )

        warnings = [
            finding
            for finding in plan_lint.lint_file(str(path), "plan")
            if finding.check_id == "field-order" and finding.severity == "warning"
        ]
        self.assertEqual(len(warnings), 1)

        with patch.object(plan_run, "lint_file", return_value=warnings):
            with patch.object(plan_run, "_overlaps", return_value=[]):
                code, output = self._run_intake_with_lint(
                    "trace-warning.plan.md", 2
                )
            self.assertEqual(code, 0, output)
            self.assertIn("warning(s)", output)
            code, output = self._run_preflight(
                "trace-warning.plan.md", "--session", "2"
            )
            self.assertEqual(code, 0, output)
            self.assertIn("lint field-order: warning", output)
            self.assertIn("preflight: pass", output)

            code, output = self._run_preflight(
                "trace-warning.plan.md", "--promote"
            )
            self.assertEqual(code, 1, output)
            self.assertIn("lint field-order: warning", output)

    def test_promote_preflight_reports_source_analysis_layout_warnings(self) -> None:
        source_analysis = self.root / "source.analysis.md"
        source_analysis.write_text(
            "---\n"
            'description: "A valid description."\n'
            'title: "A valid title"\n'
            'analysis_status: "current"\n'
            'remediation_status: "in-progress"\n'
            'documentation_status: "pending"\n'
            'last_verified_at: "2026-10-20"\n'
            'goal: "Prove the behavior."\n'
            "scope: {covers: [the change], excludes: []}\n"
            "boundaries: [MUST preserve behavior]\n"
            "success_criteria: [The check passes]\n"
            'domain: "prompt-engineering"\n'
            "categories: [issue, analysis]\n"
            'request: "#-request"\n'
            'work_item_id: "work-item-example"\n'
            'author: "Example author"\n'
            'date: "2026-10-20"\n'
            "publish: false\n"
            "---\n"
            "# Analysis\n",
            encoding="utf-8",
            newline="\n",
        )

        code, output = self._run_preflight(
            "trace-top.plan.md", "--promote"
        )
        self.assertEqual(code, 1, output)
        self.assertIn("source_analysis field-order: warning", output)

        _, session_output = self._run_preflight(
            "trace-top.plan.md", "--session", "2"
        )
        self.assertNotIn("source_analysis", session_output)

    def test_untracked_pending_write_is_detected(self) -> None:
        (self.root / "untracked-target.txt").write_text("untracked edit\n", encoding="utf-8")
        code, output = self._run_intake("intake-untracked.plan.md")
        self.assertEqual(code, 1, output)
        self.assertIn("untracked-target.txt", output)

    def test_interrupted_session_edits_pass_only_for_matching_session(self) -> None:
        (self.root / "interrupted-target.txt").write_text("partial session edit\n", encoding="utf-8")
        code, output = self._run_intake("intake-interrupted.plan.md")
        self.assertEqual(code, 1, output)
        code, output = self._run_intake("intake-interrupted.plan.md", 1)
        self.assertEqual(code, 0, output)
        self.assertIn("deferred drift 1", output)
        code, output = self._run_intake("intake-interrupted.plan.md", 2)
        self.assertEqual(code, 0, output)
        self.assertIn("own changes", output)

    def test_blocked_session_edits_pass_only_for_matching_session(self) -> None:
        (self.root / "blocked-target.txt").write_text("partial blocked edit\n", encoding="utf-8")
        code, output = self._run_intake("intake-blocked.plan.md")
        self.assertEqual(code, 1, output)
        code, output = self._run_intake("intake-blocked.plan.md", 2)
        self.assertEqual(code, 0, output)
        self.assertIn("deferred drift 1", output)
        code, output = self._run_intake("intake-blocked.plan.md", 3)
        self.assertEqual(code, 0, output)
        self.assertIn("own changes", output)

    def test_overlap_detects_another_actionable_plan(self) -> None:
        code, output = self._run_overlap("overlap-current.plan.md")
        self.assertEqual(code, 1)
        self.assertIn("shared-main.txt", output)

    def test_later_overlap_is_reported_but_only_gates_its_own_session(self) -> None:
        plan = self.root / "split-writer.plan.md"
        plan.write_text(_plan([
            _row("read-inputs", "./split-inputs.txt", session=1),
            _row("merge-ledger", "./shared-main.txt", session=2),
            _row("check-merge", "./split-check.txt", needs="merge-ledger", session=2),
            _row("review-notes", "./split-notes.txt", session=2),
        ]).replace("FIXTURE_BASELINE", self.baseline), encoding="utf-8")
        code, output = self._run_intake(plan.name, 1)
        self.assertEqual(code, 0, output)
        self.assertIn("deferred overlap", output)
        code, output = self._run_intake(plan.name, 2)
        self.assertEqual(code, 1, output)
        self.assertIn("gated rows: merge-ledger, check-merge", output)
        self.assertIn("independent rows: review-notes", output)

    def test_scoped_writer_probe_only_tolerates_unreadability_outside_its_targets(self) -> None:
        target = self.root / "writer-target.txt"
        target.write_text("dirty\n", encoding="utf-8")
        read_bytes = Path.read_bytes
        def read(candidate: Path) -> bytes:
            if candidate == target:
                raise PermissionError("fixture locked")
            return read_bytes(candidate)
        with patch.object(Path, "read_bytes", read):
            skipped: set[str] = set()
            plan_run._writer_snapshot(self.root, {str(self.root / "other.txt").casefold()}, skipped)
            self.assertIn("writer-target.txt", skipped)
            with self.assertRaises(PermissionError):
                plan_run._writer_snapshot(self.root, {str(target).casefold()}, set())
            with self.assertRaises(PermissionError):
                plan_run._writer_snapshot(self.root)

    def test_known_editor_lock_is_reported_without_hashing(self) -> None:
        lock = self.root / ".writer-target.txt.swp"
        lock.write_bytes(b"editor lock")
        self.addCleanup(lock.unlink, missing_ok=True)
        read_bytes = Path.read_bytes

        def read(candidate: Path) -> bytes:
            if candidate == lock:
                raise AssertionError("known unrelated editor lock must not be read")
            return read_bytes(candidate)

        noise: set[str] = set()
        with patch.object(Path, "read_bytes", read):
            snapshot = plan_run._writer_snapshot(self.root, set(), set(), noise)

        self.assertIn(lock.name, noise)
        self.assertIn((lock.name, None), snapshot[3])

    def test_declared_editor_lock_input_is_not_skipped(self) -> None:
        lock = self.root / ".required-input.swp"
        lock.write_bytes(b"required input")
        self.addCleanup(lock.unlink, missing_ok=True)
        path = self.root / "required-input.plan.md"
        self.addCleanup(path.unlink, missing_ok=True)
        path.write_text(
            _plan(
                [_row("read-required-input", "./output.txt")],
                frontmatter_extra=(
                    "preconditions:\n"
                    "  - {id: required-input, kind: path, path: \"./.required-input.swp\", "
                    "gates: [read-required-input]}\n"
                ),
            ),
            encoding="utf-8",
            newline="\n",
        )
        plan = plan_run.load_plan(path)

        with patch.object(plan_run, "repository_root", return_value=self.root):
            protected = plan_run._declared_inputs(plan)
            noise: set[str] = set()
            snapshot = plan_run._writer_snapshot(self.root, protected, set(), noise)

        self.assertIn(str(lock).casefold(), protected)
        self.assertNotIn(lock.name, noise)
        self.assertIsNotNone(dict(snapshot[3])[lock.name])

    def test_shared_plan_ledger_is_not_tolerated_as_a_sibling_write(self) -> None:
        with tempfile.TemporaryDirectory(prefix="sibling-write-") as directory:
            root = Path(directory)
            path = root / "shared-ledger.plan.md"
            body = (
                "\n## How to run this plan\n\n"
                "| Session | Agent | Model | Minutes | AI units | Delegate runs | Starts after |\n"
                "|---:|---|---|---:|---:|---:|---|\n"
                "| 1 | default | gpt-6-luna | 10 | 100 | 0 | — |\n"
                "| 2 | default | gpt-6-luna | 10 | 100 | 0 | — |\n"
            )
            path.write_text(
                _plan(
                    [
                        _row("first-writer", "./first.txt", session=1),
                        _row("second-writer", "./second.txt", session=2),
                    ],
                    body_extra=body,
                ),
                encoding="utf-8",
                newline="\n",
            )

            tolerated, own, siblings = plan_run._sibling_writes(path, 1)

        self.assertEqual(siblings, [2])
        self.assertNotIn(str(path).casefold(), tolerated)
        self.assertIn(str(path).casefold(), own)

    def test_cross_plan_needs_suppresses_named_overlap(self) -> None:
        code, output = self._run_overlap("overlap-cross-needs.plan.md")
        self.assertEqual(code, 0, output)
        self.assertEqual(output, "overlap: none")

    def test_scoped_overlap_decision_does_not_waive_the_same_file_in_another_row(self) -> None:
        name = "overlap-decision.plan.md"
        path = self.root / name
        path.write_text(_plan([
            _row("merge-input", "./shared-decision.txt", session=1),
            _row("close-ledger", "./shared-decision.txt", session=2),
        ], decisions=(
            "decisions:\n  - state: active\n    decision: Coordinate with overlap-decision-other.plan.md\n"
            "    overlap_rows: [merge-input]\nreconciled_inputs:\n"
            "  - {path: ./shared-decision.txt, row: merge-input}\n"
        )).replace("FIXTURE_BASELINE", self.baseline), encoding="utf-8")
        code, output = self._run_intake(name, 1)
        self.assertEqual(code, 0, output)
        self.assertIn("serialized write: shared-decision.txt", output)
        self.assertIn("deferred overlap 1", output)
        code, output = self._run_intake(name, 2)
        self.assertEqual(code, 1, output)
        self.assertIn("gated rows: close-ledger", output)

    def test_active_decision_suppresses_named_overlap(self) -> None:
        code, output = self._run_overlap("overlap-decision.plan.md")
        self.assertEqual(code, 0, output)
        self.assertEqual(output, "overlap: none")

    def test_directory_writes_overlap_descendants(self) -> None:
        code, output = self._run_overlap("overlap-directory.plan.md")
        self.assertEqual(code, 1)
        self.assertIn("generated/", output)

    def test_next_orders_critical_path_then_priority_and_estimate(self) -> None:
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            code = plan_run.main(
                ["next", str(self.root / "next-order.plan.md"), "--minutes-left", "5"]
            )
        self.assertEqual(code, 0)
        text = output.getvalue()
        plan = plan_run.load_plan(self.root / "next-order.plan.md")
        active_background = next(
            step for step in plan.steps if step.step_id == "active-background"
        )
        self.assertEqual(active_background.background_minutes, 12)
        lines = [line for line in text.splitlines() if line[:1].isdigit() and ". " in line]
        ordered_ids = [line.split(". ", 1)[1].split(" — ", 1)[0] for line in lines]
        self.assertEqual(
            ordered_ids[:4],
            [
                "critical-start",
                "shorter-same-priority",
                "longer-same-priority",
                "high-risk-short",
            ],
        )
        self.assertNotIn("not-ready-local", ordered_ids)
        self.assertIn("fit: yes", text)
        self.assertIn("fit: no", text)
        self.assertIn("Free lanes: main 1/1; background 1/2", text)
        self.assertIn("queued after background-first (same-file writer)", text)
        self.assertIn("queued after active-background (same-file writer)", text)

    def test_next_resolves_cross_plan_needs(self) -> None:
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            with patch.object(plan_run, "lint_file", return_value=[]):
                code = plan_run.main(["next", str(self.root / "next-external.plan.md")])
        self.assertEqual(code, 0)
        text = output.getvalue()
        self.assertIn("external-ready", text)
        self.assertNotIn("external-wait", text)

    def test_lane_limit_reads_the_system_parameter(self) -> None:
        with tempfile.TemporaryDirectory(prefix="lane-limit-fixture-") as directory:
            root = Path(directory)
            (root / "authoring-config.yml").write_text(
                "repository:\n  root: .\n  guidance_paths:\n"
                "    system_parameters: fixture-parameters.md\n",
                encoding="utf-8",
            )
            (root / "fixture-parameters.md").write_text(
                "| `plan_concurrency_lanes` | default 3 | Background lanes |\n",
                encoding="utf-8",
            )
            host_file = root / ".github" / "copilot-instructions.md"
            host_file.parent.mkdir()
            host_file.write_text(
                "| **Delegate concurrency budget** | 4 | Host role |\n",
                encoding="utf-8",
            )
            with patch.object(plan_run, "repository_root", return_value=root):
                self.assertEqual(plan_run._lane_limit(), 3)
                host_file.write_text(
                    "| **Delegate concurrency budget** | 2 | Host role |\n",
                    encoding="utf-8",
                )
                self.assertEqual(plan_run._lane_limit(), 2)
                authority = root / "AGENTS.md"
                for host_limit, expected in ((4, 3), (2, 2)):
                    with self.subTest(host_limit=host_limit):
                        authority.write_text(
                            f"| **Delegate concurrency budget** | {host_limit} | Host role |\n",
                            encoding="utf-8",
                        )
                        self.assertEqual(plan_run._lane_limit(), expected)

    def test_earlier_session_work_is_own_and_future_session_drift_is_deferred(self) -> None:
        (self.root / "carried-target.txt").write_text("earlier partial\n", encoding="utf-8")
        (self.root / "future-target.txt").write_text("later partial\n", encoding="utf-8")
        code, output = self._run_intake("carried-work.plan.md", 2)
        self.assertEqual(code, 0, output)
        first_line, *details = output.splitlines()
        self.assertRegex(
            first_line,
            r"^intake: pass — lint \d+ error\(s\) \[.*\], \d+ warning\(s\); "
            r"overlap \d+; drift 0; own 2 file\(s\)$",
        )
        self.assertIn("own changes: carried-target.txt", output)
        self.assertIn("deferred drift 1: future-target.txt", output)
        self.assertGreaterEqual(len(details), 2)
        code, output = self._run_intake("carried-work.plan.md", 3)
        self.assertEqual(code, 1, output)
        self.assertIn("drift 1", output.splitlines()[0])
        (self.root / "current-target.txt").write_text(
            "current-session partial\n", encoding="utf-8"
        )
        code, output = self._run_intake("carried-work.plan.md", 2)
        self.assertEqual(code, 1, output)
        self.assertIn("drift 1", output.splitlines()[0])

    def test_preflight_detects_missing_commit_and_gates_only_dependent_rows(self) -> None:
        code, output = self._run_preflight(
            "gated-next.plan.md", "--session", "1"
        )
        self.assertEqual(code, 0, output)
        self.assertIn("precondition missing-commit:", output)
        self.assertIn("gates blocked-step", output)
        self.assertIn("gated 2 of 3 pending step(s)", output)
        code, output = self._run_next(
            "gated-next.plan.md", "--session", "1"
        )
        self.assertEqual(code, 0, output)
        self.assertIn("independent-step", output)
        self.assertNotIn(". blocked-step ", output)
        self.assertNotIn(". dependent-step ", output)

    def test_plan_runnable_precondition_fails_for_lint_errors(self) -> None:
        code, output = self._run_preflight(
            "prerequisite-gate.plan.md", "--session", "1"
        )
        self.assertEqual(code, 0, output)
        self.assertIn("prerequisite ", output)
        self.assertIn("lint has", output)
        self.assertIn("gates prerequisite-step", output)

    def test_done_prerequisite_output_changed_by_successor_does_not_gate(self) -> None:
        target = self.root / "successor-edited-output.txt"
        target.write_text("prerequisite output\n", encoding="utf-8", newline="\n")
        prerequisite = self._output_record_plan(
            "successor-edited",
            [],
            {"successor-edited-output.txt": hashlib.sha256(target.read_bytes()).hexdigest()},
        )
        target.write_text("successor edit\n", encoding="utf-8", newline="\n")
        consumer = self.root / "successor-consumer.plan.md"
        consumer.write_text(
            _plan(
                [
                    _row(
                        "consumer-step",
                        "./successor-consumer.txt",
                        needs=f"`./{prerequisite.name}#successor-edited-manifest`",
                        session=1,
                    )
                ]
            ).replace("FIXTURE_BASELINE", self.baseline),
            encoding="utf-8",
            newline="\n",
        )

        with patch.object(plan_run, "lint_file", return_value=[]):
            _, output = self._run_preflight(consumer.name, "--session", "1")
        self.assertIn("changed after recording", output)
        self.assertIn("gates consumer-step", output)

        prerequisite.write_text(
            prerequisite.read_text(encoding="utf-8").replace(
                'status: "in-progress"', 'status: "done"'
            ),
            encoding="utf-8",
            newline="\n",
        )
        with patch.object(plan_run, "lint_file", return_value=[]):
            _, output = self._run_preflight(consumer.name, "--session", "1")
        self.assertNotIn("prerequisite ", output)
        self.assertIn("gated 0 of 1", output)

    def test_owner_placeholder_fails_promote(self) -> None:
        code, output = self._run_preflight(
            "owner-placeholder.plan.md", "--promote"
        )
        self.assertEqual(code, 1, output)
        self.assertIn("owner-placeholder", output)

    def test_size_over_budget_is_reported_by_preflight(self) -> None:
        code, output = self._run_preflight(
            "size-over-budget.plan.md", "--promote"
        )
        self.assertEqual(code, 1, output)
        self.assertIn("budget", output)
        self.assertIn("Done-when must say", output)

    def test_completed_session_intake_ignores_later_session_drift(self) -> None:
        target = self.root / "external-pending.txt"
        self.addCleanup(target.write_bytes, target.read_bytes())
        target.write_text("later edit\n", encoding="utf-8")
        code, output = self._run_intake("completion.plan.md", 1)
        self.assertEqual(code, 0, output)
        self.assertEqual(
            output,
            "intake: complete — session 1 1/1 row(s) done; next session 2",
        )
        code, output = self._run_next("completion.plan.md", "--session", "1")
        self.assertEqual(code, 0, output)
        self.assertIn("later-row", output)

        code, output = self._run_intake("finished.plan.md", 1)
        self.assertEqual(code, 0, output)
        self.assertEqual(
            output,
            "intake: complete — session 1 1/1 row(s) done; next session none",
        )

    def test_current_session_drift_is_not_deferred_by_shared_future_write(self) -> None:
        target = self.root / "shared-current-future.txt"
        target.write_text("current-session drift\n", encoding="utf-8")
        code, output = self._run_intake("current-future-shared.plan.md", 2)
        self.assertEqual(code, 1, output)
        self.assertIn("drift 1", output.splitlines()[0])
        self.assertIn("shared-current-future.txt", output)

    def test_recorded_committed_work_is_own_but_uncommitted_edit_still_drifts(self) -> None:
        target = self.root / "recorded-target.txt"
        target.write_text("recorded commit\n", encoding="utf-8")
        _git(self.root, "add", "recorded-target.txt")
        _git(self.root, "commit", "--quiet", "-m", "Record session output")
        commit = _git(self.root, "rev-parse", "HEAD")
        plan_path = self.root / "recorded-own.plan.md"
        text = plan_path.read_text(encoding="utf-8")
        plan_path.write_text(
            text.replace(
                "evidence: []", f'evidence: ["{commit[:8]}"]'
            ).replace(
                f'verified_commit: "{self.baseline}"',
                f'verified_commit: "{self.baseline}+dirty"',
            ),
            encoding="utf-8",
            newline="\n",
        )
        code, output = self._run_intake("recorded-own.plan.md", 2)
        self.assertEqual(code, 0, output)
        self.assertIn("own 3 file(s)", output)
        self.assertIn("source.analysis.md", output)
        target.write_text("uncommitted on top\n", encoding="utf-8")
        code, output = self._run_intake("recorded-own.plan.md", 2)
        self.assertEqual(code, 1, output)
        self.assertIn("drift 1", output)

    def test_recorded_paths_batches_git_status_and_commit_history(self) -> None:
        plan = plan_run.load_plan(self.root / "recorded-own.plan.md")
        commit = "a" * 40
        plan.metadata["verified_commit"] = self.baseline
        plan.metadata["execution_history"] = [{"evidence": [commit]}]
        changed_path = str((self.root / "recorded-target.txt").resolve()).casefold()
        git_calls: list[tuple[str, ...]] = []

        def git(_: Path, *arguments: str) -> str:
            git_calls.append(arguments)
            if arguments[0] == "status":
                return ""
            if arguments[0] == "log":
                return f"{commit}\nrecorded-target.txt\n"
            raise AssertionError(f"Unexpected git command: {arguments}")

        with patch.object(plan_run, "_changed_paths", return_value={changed_path}):
            with patch.object(plan_run, "_git", side_effect=git):
                result = plan_run._recorded_own_paths(plan, self.root)

        self.assertEqual(result, {changed_path})
        self.assertEqual(len(git_calls), 2)
        self.assertEqual(git_calls[0][0], "status")
        self.assertEqual(git_calls[1][0], "log")
        self.assertIn("--name-only", git_calls[1])
        self.assertNotIn("--", git_calls[1])

    def test_repository_root_is_cached(self) -> None:
        plan_run.repository_root.cache_clear()
        try:
            with patch.object(plan_run, "_repository_root", return_value=self.root) as lookup:
                self.assertEqual(plan_run.repository_root(), self.root)
                self.assertEqual(plan_run.repository_root(), self.root)
            lookup.assert_called_once_with()
        finally:
            plan_run.repository_root.cache_clear()

    def test_writers_uses_prior_snapshot_without_sleeping(self) -> None:
        plan_path = self.root / "intake-drift.plan.md"
        snapshot_before = ("", "", "head", (), set(), set())
        snapshot_after = (
            " M writer-target.txt\0",
            "",
            "head",
            (("writer-target.txt", "digest"),),
            {"writer-target.txt"},
            set(),
        )

        with tempfile.TemporaryDirectory(prefix="writers-snapshot-") as directory:
            snapshot_path = Path(directory) / "snapshot.json"
            with patch.object(plan_run, "repository_root", return_value=self.root):
                with patch.object(
                    plan_run,
                    "_git",
                    return_value=str(self.root),
                ):
                    with patch.object(
                        plan_run,
                        "_writer_snapshot",
                        side_effect=[snapshot_before, snapshot_after],
                    ):
                        with patch.object(
                            plan_run,
                            "_writer_snapshot_state_path",
                            return_value=snapshot_path,
                        ):
                            with patch.object(plan_run.time, "sleep") as sleep:
                                with contextlib.redirect_stdout(output := io.StringIO()):
                                    first_code = plan_run.main(
                                        ["writers", "--plan", str(plan_path), "--session", "2"]
                                    )
                                self.assertEqual(first_code, 0, output.getvalue())
                                self.assertEqual(
                                    output.getvalue(),
                                    "writers: baseline — no previous session snapshot\n",
                                )

                                with contextlib.redirect_stdout(output := io.StringIO()):
                                    second_code = plan_run.main(
                                        ["writers", "--plan", str(plan_path), "--session", "2"]
                                    )
                                self.assertEqual(second_code, 1, output.getvalue())
                                self.assertIn("writers: changed", output.getvalue())
                                self.assertIn("writer-target.txt", output.getvalue())
                                sleep.assert_not_called()

    def test_writers_detects_file_changed_during_wait(self) -> None:
        target = self.root / "writer-target.txt"

        def commit_during_wait(_: float) -> None:
            target.write_text("writer active\n", encoding="utf-8")
            _git(self.root, "add", "writer-target.txt")
            _git(self.root, "commit", "--quiet", "-m", "Commit during writer check")

        output = io.StringIO()
        with patch.object(plan_run, "repository_root", return_value=self.root):
            with patch.object(plan_run.time, "sleep", side_effect=commit_during_wait):
                with contextlib.redirect_stdout(output):
                    code = plan_run.main(["writers", "--seconds", "1"])
        self.assertEqual(code, 1, output.getvalue())
        self.assertIn("writers: changed", output.getvalue())
        self.assertIn("writer-target.txt", output.getvalue())
        self.assertIn("HEAD", output.getvalue())

        with patch.object(plan_run, "repository_root", return_value=self.root):
            with patch.object(plan_run.time, "sleep", return_value=None):
                with contextlib.redirect_stdout(output := io.StringIO()):
                    code = plan_run.main(["writers", "--seconds", "1"])
        self.assertEqual(code, 0, output.getvalue())
        self.assertEqual(output.getvalue(), "writers: stable\n")

    def test_writers_stable_dirty_tree_is_not_an_active_writer(self) -> None:
        (self.root / "writer-target.txt").write_text("own work\n", encoding="utf-8")
        with patch.object(plan_run, "repository_root", return_value=self.root):
            with patch.object(plan_run.time, "sleep", return_value=None):
                with contextlib.redirect_stdout(output := io.StringIO()):
                    code = plan_run.main(["writers", "--seconds", "1"])
        self.assertEqual(code, 0, output.getvalue())
        self.assertEqual(output.getvalue(), "writers: stable\n")

    def test_writers_reports_only_changed_paths_and_hashes(self) -> None:
        target = self.root / "writer-target.txt"
        target.write_text("before\n", encoding="utf-8")
        (self.root / "drift-target.txt").write_text("unchanged own work\n", encoding="utf-8")

        def edit_during_wait(_: float) -> None:
            target.write_text("after!\n", encoding="utf-8")

        with patch.object(plan_run, "repository_root", return_value=self.root):
            with patch.object(plan_run.time, "sleep", side_effect=edit_during_wait):
                with contextlib.redirect_stdout(output := io.StringIO()):
                    code = plan_run.main(["writers", "--seconds", "1"])
        self.assertEqual(code, 1, output.getvalue())
        self.assertIn("writer-target.txt", output.getvalue())
        self.assertNotIn("drift-target.txt", output.getvalue())
        self.assertIn("sha256", output.getvalue())
        self.assertIn("not proof of an active writer or ownership", output.getvalue())
        self.assertNotIn("\\x00", output.getvalue())

    def test_writers_reports_index_only_change(self) -> None:
        target = self.root / "writer-target.txt"
        target.write_text("staged during wait\n", encoding="utf-8")

        def stage_during_wait(_: float) -> None:
            _git(self.root, "add", "writer-target.txt")

        with patch.object(plan_run, "repository_root", return_value=self.root):
            with patch.object(plan_run.time, "sleep", side_effect=stage_during_wait):
                with contextlib.redirect_stdout(output := io.StringIO()):
                    code = plan_run.main(["writers", "--seconds", "1"])
        self.assertEqual(code, 1, output.getvalue())
        self.assertIn("writer-target.txt", output.getvalue())
        self.assertIn("status ' M' -> 'M '", output.getvalue())

    def test_writers_detects_line_ending_only_change(self) -> None:
        target = self.root / "writer-target.txt"
        target.write_bytes(b"same text\n")

        def normalize_during_wait(_: float) -> None:
            target.write_bytes(b"same text\r\n")

        with patch.object(plan_run, "repository_root", return_value=self.root):
            with patch.object(plan_run.time, "sleep", side_effect=normalize_during_wait):
                with contextlib.redirect_stdout(output := io.StringIO()):
                    code = plan_run.main(["writers", "--seconds", "1"])
        self.assertEqual(code, 1, output.getvalue())
        self.assertIn("writer-target.txt", output.getvalue())

    def test_writer_status_entries_keeps_both_rename_paths(self) -> None:
        states = plan_run._writer_status_entries("R  new name.txt\0old name.txt\0")
        self.assertEqual(set(states), {"new name.txt", "old name.txt"})
        self.assertIn("old name.txt", states["new name.txt"])

    def test_dependents_finds_consumers_from_preconditions_and_needs(self) -> None:
        with tempfile.TemporaryDirectory(prefix="dependents-") as directory:
            root = Path(directory)
            producer = root / "producer.plan.md"
            producer.write_text(
                _plan(
                    [_row("producer-step", "./producer.txt", state="✅ done", session=1)],
                    status="done",
                ),
                encoding="utf-8",
                newline="\n",
            )
            precondition_consumer = root / "precondition-consumer.plan.md"
            precondition_consumer.write_text(
                _plan(
                    [_row("consumer-step", "./consumer.txt", session=1)],
                    frontmatter_extra=(
                        "topology: coordinated\n"
                        "preconditions:\n"
                        "  - id: producer-complete\n"
                        "    kind: plan-status\n"
                        "    plan: ./producer.plan.md\n"
                        "    status: done\n"
                        "    gates: [consumer-step]\n"
                    ),
                ),
                encoding="utf-8",
                newline="\n",
            )
            needs_consumer = root / "needs-consumer.plan.md"
            needs_consumer.write_text(
                _plan(
                    [
                        _row(
                            "needs-step",
                            "./needs.txt",
                            needs="`./producer.plan.md#producer-step`",
                            session=1,
                        )
                    ]
                ),
                encoding="utf-8",
                newline="\n",
            )

            with (
                patch.object(plan_run, "lint_file", return_value=[]),
                patch.object(plan_run, "_git_root", return_value=root),
                contextlib.redirect_stdout(output := io.StringIO()),
            ):
                code = plan_run.main(
                    ["dependents", str(producer), "--root", str(root)]
                )

        text = output.getvalue()
        self.assertEqual(code, 0, text)
        self.assertIn("2 edge(s), 0 linked-only", text)
        self.assertIn("gate precondition producer-complete", text)
        self.assertIn("disposition satisfied | owner Session 0 of precondition-consumer.plan.md", text)
        self.assertIn("gate needs needs-step → producer-step", text)
        self.assertIn("owner standalone executor of needs-consumer.plan.md", text)

    def test_dependents_ignores_unreadable_non_candidates(self) -> None:
        with tempfile.TemporaryDirectory(prefix="dependents-candidate-filter-") as directory:
            root = Path(directory)
            producer = root / "producer.plan.md"
            producer.write_text(
                _plan([_row("producer-step", "./producer.txt")]),
                encoding="utf-8",
                newline="\n",
            )
            unrelated = root / "unrelated.plan.md"
            unrelated.write_text("not a plan\n", encoding="utf-8", newline="\n")

            with (
                patch.object(plan_run, "_git_root", return_value=root),
                contextlib.redirect_stdout(non_candidate_output := io.StringIO()),
            ):
                non_candidate_code = plan_run.main(
                    ["dependents", str(producer), "--root", str(root)]
                )

            non_candidate_text = non_candidate_output.getvalue()
            self.assertEqual(non_candidate_code, 0, non_candidate_text)
            self.assertNotIn("unreadable", non_candidate_text)

            candidate = root / "candidate.plan.md"
            candidate.write_text(
                f"references {producer.name} but has no YAML frontmatter\n",
                encoding="utf-8",
                newline="\n",
            )

            with (
                patch.object(plan_run, "_git_root", return_value=root),
                contextlib.redirect_stdout(candidate_output := io.StringIO()),
            ):
                candidate_code = plan_run.main(
                    ["dependents", str(producer), "--root", str(root)]
                )

            candidate_text = candidate_output.getvalue()
            self.assertEqual(candidate_code, 1, candidate_text)
            self.assertIn("dependents: unreadable candidate.plan.md", candidate_text)
            self.assertNotIn("dependents: unreadable unrelated.plan.md", candidate_text)

    def test_dependents_flags_open_blocker_whose_gate_is_satisfied(self) -> None:
        with tempfile.TemporaryDirectory(prefix="dependents-stale-gate-") as directory:
            root = Path(directory)
            producer = root / "producer.plan.md"
            producer.write_text(
                _plan([_row("producer-step", "./producer.txt")], status="done"),
                encoding="utf-8",
                newline="\n",
            )
            consumer = root / "consumer.plan.md"
            consumer.write_text(
                _plan(
                    [_row("consumer-step", "./consumer.txt", session=1)],
                    frontmatter_extra=(
                        "preconditions:\n"
                        "  - id: producer-ready\n"
                        "    kind: plan-status\n"
                        "    plan: ./producer.plan.md\n"
                        "    status: done\n"
                        "    gates: [consumer-step]\n"
                    ),
                    body_extra=(
                        "### Readiness blockers\n\n"
                        "| Status | Blocker | Criterion · check | Why it blocks | "
                        "Best resolution | Resolver and cost | Gates |\n"
                        "|---|---|---|---|---|---|---|\n"
                        "| 🟡 open | producer.plan.md receipt | Ready · producer | "
                        "Waiting for producer | Check receipt | Session 0 · 1 min | consumer-step |\n"
                    ),
                ),
                encoding="utf-8",
                newline="\n",
            )

            with (
                patch.object(plan_run, "lint_file", return_value=[]),
                contextlib.redirect_stdout(output := io.StringIO()),
            ):
                code = plan_run.main(
                    ["dependents", str(producer), "--root", str(root)]
                )

        self.assertEqual(code, 0, output.getvalue())
        self.assertIn("disposition stale-gate-candidate", output.getvalue())

    def test_dependents_keeps_unrelated_owner_gate(self) -> None:
        with tempfile.TemporaryDirectory(prefix="dependents-owner-gate-") as directory:
            root = Path(directory)
            producer = root / "producer.plan.md"
            producer.write_text(
                _plan([_row("producer-step", "./producer.txt")], status="done"),
                encoding="utf-8",
                newline="\n",
            )
            consumer = root / "consumer.plan.md"
            consumer.write_text(
                _plan(
                    [
                        _row("consumer-step", "./consumer.txt", session=1),
                        _row("owner-step", "./owner.txt", session=1),
                    ],
                    frontmatter_extra=(
                        "preconditions:\n"
                        "  - id: producer-ready\n"
                        "    kind: plan-status\n"
                        "    plan: ./producer.plan.md\n"
                        "    status: done\n"
                        "    gates: [consumer-step]\n"
                        "  - id: owner-approval\n"
                        "    kind: owner-decision\n"
                        "    decision: approve-work\n"
                        "    gates: [owner-step]\n"
                    ),
                ),
                encoding="utf-8",
                newline="\n",
            )

            with (
                patch.object(plan_run, "lint_file", return_value=[]),
                contextlib.redirect_stdout(dependents_output := io.StringIO()),
            ):
                dependents_code = plan_run.main(
                    ["dependents", str(producer), "--root", str(root)]
                )
            with (
                patch.object(plan_run, "lint_file", return_value=[]),
                patch.object(plan_run, "repository_root", return_value=root),
                contextlib.redirect_stdout(preflight_output := io.StringIO()),
            ):
                preflight_code = plan_run.main(
                    ["preflight", str(consumer), "--session", "1"]
                )

        self.assertEqual(dependents_code, 0, dependents_output.getvalue())
        self.assertIn("disposition satisfied", dependents_output.getvalue())
        self.assertEqual(preflight_code, 0, preflight_output.getvalue())
        self.assertIn("precondition owner-approval", preflight_output.getvalue())
        self.assertIn("gates owner-step", preflight_output.getvalue())

    def test_dependents_reports_superseded_producer_and_terminal_consumer(self) -> None:
        with tempfile.TemporaryDirectory(prefix="dependents-terminal-") as directory:
            root = Path(directory)
            producer = root / "producer.plan.md"
            producer.write_text(
                _plan(
                    [_row("producer-step", "./producer.txt")],
                    status="superseded",
                    frontmatter_extra='superseded_by: "./missing.plan.md"\n',
                ),
                encoding="utf-8",
                newline="\n",
            )
            open_consumer = root / "open-consumer.plan.md"
            open_consumer.write_text(
                _plan(
                    [_row("consumer-step", "./consumer.txt")],
                    frontmatter_extra=(
                        "preconditions:\n"
                        "  - id: producer-ready\n"
                        "    kind: plan-status\n"
                        "    plan: ./producer.plan.md\n"
                        "    status: done\n"
                        "    gates: [consumer-step]\n"
                    ),
                ),
                encoding="utf-8",
                newline="\n",
            )
            terminal_consumer = root / "terminal-consumer.plan.md"
            terminal_consumer.write_text(
                _plan(
                    [_row("terminal-step", "./terminal.txt")],
                    status="done",
                    frontmatter_extra=(
                        "preconditions:\n"
                        "  - id: producer-ready\n"
                        "    kind: plan-status\n"
                        "    plan: ./producer.plan.md\n"
                        "    status: done\n"
                        "    gates: [terminal-step]\n"
                    ),
                ),
                encoding="utf-8",
                newline="\n",
            )

            with contextlib.redirect_stdout(output := io.StringIO()):
                code = plan_run.main(
                    ["dependents", str(producer), "--root", str(root)]
                )

        text = output.getvalue()
        self.assertEqual(code, 0, text)
        self.assertIn("disposition unresolved (no successor)", text)
        self.assertIn("disposition terminal (history; no edit) | owner none (terminal)", text)

    def test_dependents_is_read_only_and_repeatable(self) -> None:
        with tempfile.TemporaryDirectory(prefix="dependents-repeatable-") as directory:
            root = Path(directory)
            producer = root / "producer.plan.md"
            producer.write_text(
                _plan([_row("producer-step", "./producer.txt")], status="done"),
                encoding="utf-8",
                newline="\n",
            )
            consumer = root / "consumer.plan.md"
            consumer.write_text(
                _plan(
                    [
                        _row(
                            "consumer-step",
                            "./consumer.txt",
                            needs="`./producer.plan.md#producer-step`",
                        )
                    ]
                ),
                encoding="utf-8",
                newline="\n",
            )
            before = {path: path.read_bytes() for path in root.glob("*.plan.md")}

            with (
                patch.object(plan_run, "lint_file", return_value=[]),
                patch.object(plan_run, "_git_root", return_value=root),
                contextlib.redirect_stdout(first_output := io.StringIO()),
            ):
                first_code = plan_run.main(
                    ["dependents", str(producer), "--root", str(root)]
                )
            with (
                patch.object(plan_run, "lint_file", return_value=[]),
                patch.object(plan_run, "_git_root", return_value=root),
                contextlib.redirect_stdout(second_output := io.StringIO()),
            ):
                second_code = plan_run.main(
                    ["dependents", str(producer), "--root", str(root)]
                )
            after = {path: path.read_bytes() for path in root.glob("*.plan.md")}

        self.assertEqual(first_code, 0, first_output.getvalue())
        self.assertEqual(second_code, 0, second_output.getvalue())
        self.assertEqual(first_output.getvalue(), second_output.getvalue())
        self.assertEqual(before, after)

    def test_done_prerequisite_with_missing_output_still_gates(self) -> None:
        target = self.root / "missing-output-target.txt"
        target.write_text("recorded output\n", encoding="utf-8", newline="\n")
        prerequisite = self._output_record_plan(
            "missing-output-prerequisite",
            [],
            {"missing-output-target.txt": hashlib.sha256(target.read_bytes()).hexdigest()},
        )
        prerequisite.write_text(
            prerequisite.read_text(encoding="utf-8").replace(
                'status: "in-progress"', 'status: "done"'
            ),
            encoding="utf-8",
            newline="\n",
        )
        target.unlink()
        consumer = self.root / "missing-output-consumer.plan.md"
        consumer.write_text(
            _plan(
                [
                    _row(
                        "consumer-step",
                        "./missing-output-consumer.txt",
                        needs=f"`./{prerequisite.name}#missing-output-prerequisite-manifest`",
                        session=1,
                    )
                ]
            ).replace("FIXTURE_BASELINE", self.baseline),
            encoding="utf-8",
            newline="\n",
        )

        with patch.object(plan_run, "lint_file", return_value=[]):
            _, output = self._run_preflight(consumer.name, "--session", "1")

        self.assertIn("done plan's recorded output is missing", output)
        self.assertIn("gates consumer-step", output)

    def test_promote_checks_later_session_deliverables_without_briefs(self) -> None:
        plan = self.root / "promote-later-deliverable.plan.md"
        plan.write_text(
            _plan(
                [
                    _row("producer-step", "./producer-output.txt", session=1),
                    _row("later-step", "./later-output.txt", session=2),
                ],
                status="actionable",
                frontmatter_extra="topology: coordinated\n",
                body_extra=(
                    "\n## How to run this plan\n\n"
                    "| Session | Agent | Model · effort · tier | Starts after | Minutes | "
                    "AI units | Delegate runs | State |\n"
                    "|---|---|---|---|---:|---:|---:|---|\n"
                    "| 1 | default | gpt-6-luna · medium · default | — | 10 | 100 | 0 | 🟡 todo |\n"
                    "| 2 | default | gpt-6-luna · medium · default | 1 | 10 | 100 | 0 | 🟡 todo |\n"
                    "\n## Minimum deliverables\n\n"
                    "| Deliverable | Session | Producer steps | Outputs | Acceptance checks | External evidence |\n"
                    "|---|---:|---|---|---|---|\n"
                    "| later-deliverable | 2 | producer-step | `./later-output.txt` | later-check | none |\n"
                    "\n## Checks\n\n"
                    "| Check | When | Pass | On failure |\n"
                    "|---|---|---|---|\n"
                    "| later-check | producer-step | Pass | Repair once |\n"
                ),
            ).replace("FIXTURE_BASELINE", self.baseline),
            encoding="utf-8",
            newline="\n",
        )

        with (
            patch.object(plan_run, "lint_file", return_value=[]),
            patch.object(plan_run, "repository_root", return_value=self.root),
            contextlib.redirect_stdout(output := io.StringIO()),
        ):
            code = plan_run.main(["preflight", str(plan), "--promote"])

        text = output.getvalue()
        self.assertEqual(code, 1, text)
        self.assertIn("session 2 (prospective): deliverable later-deliverable", text)
        self.assertIn("producer steps are outside the declared session", text)
        self.assertNotIn("processing brief", text)

    def test_final_handoff_points_to_dependents_without_gating(self) -> None:
        plan = self.root / "final-handoff-dependents.plan.md"
        plan.write_text(
            _plan([_row("final-step", "./final-output.txt", session=1)]).replace(
                "FIXTURE_BASELINE", self.baseline
            ),
            encoding="utf-8",
            newline="\n",
        )

        with patch.object(
            plan_run,
            "_outputs_report",
            return_value=(1, "outputs: 1 changed since start; undeclared 1"),
        ):
            code, output = self._run_handoff(plan.name, "--session", "1")

        self.assertEqual(code, 1)
        self.assertIn(
            "dependent plans: run plan_run.py dependents <plan> and record each "
            "disposition before marking this plan done",
            output,
        )


class BeaconTests(unittest.TestCase):
    def test_beacon_fields_allow_null_check_note_and_command_acknowledgement(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / "session-1.beacon.jsonl"
            events = [
                {
                    "at": "2026-12-11T00:00:00+00:00",
                    "session": 1,
                    "unit": "first-unit",
                    "state": "started",
                    "outputs": [],
                    "check": None,
                    "note": None,
                    "ack_of": None,
                },
                {
                    "at": "2026-12-11T00:00:01+00:00",
                    "session": 1,
                    "unit": "first-unit",
                    "state": "done",
                    "outputs": [],
                    "check": None,
                    "note": None,
                    "ack_of": "command-1",
                },
            ]
            path.write_text(
                "\n".join(json.dumps(event) for event in events) + "\n",
                encoding="utf-8",
            )

            parsed, problems = plan_run.read_beacon(path)

        self.assertEqual(len(parsed), 2)
        self.assertEqual(problems, [])

    def test_watch_uses_valid_events_and_beacon_check_still_rejects_bad_lines(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            work_item = Path(temporary)
            run_root = work_item / "asset" / "run"
            run_root.mkdir(parents=True)
            beacon = run_root / "session-1.beacon.jsonl"
            event = {
                "at": "2026-12-11T00:00:00+00:00",
                "session": 1,
                "unit": "second-unit",
                "state": "done",
                "outputs": [],
                "check": None,
                "note": None,
                "ack_of": "command-1",
            }
            beacon.write_text(
                json.dumps(event) + "\n{bad-json\n",
                encoding="utf-8",
            )

            reports, failures = plan_run._watch_snapshot(
                work_item,
                now=datetime(2026, 12, 11, 0, 1, tzinfo=timezone.utc),
            )
            with contextlib.redirect_stdout(io.StringIO()):
                check_result = plan_run._beacon_check(beacon)

        self.assertEqual(failures, 1)
        self.assertIn("session 1: done; unit second-unit", reports[0])
        self.assertIn("1 invalid line(s)", reports[0])
        self.assertEqual(check_result, 1)

    def test_watch_reports_old_end_event_as_ended_not_stale(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            work_item = Path(temporary)
            run_root = work_item / "asset" / "run"
            run_root.mkdir(parents=True)
            beacon = run_root / "session-1.beacon.jsonl"
            event = {
                "at": "2026-01-01T00:00:00+00:00",
                "session": 1,
                "unit": "last-unit",
                "state": "end",
                "outputs": [],
                "check": "pass",
                "note": "",
                "ack_of": None,
            }
            beacon.write_text(json.dumps(event) + "\n", encoding="utf-8")

            reports, failures = plan_run._watch_snapshot(
                work_item,
                now=datetime(2026, 12, 11, 0, 1, tzinfo=timezone.utc),
            )

        self.assertEqual(failures, 0)
        self.assertIn("session 1: ended", reports[0])
        self.assertIn("staleness n/a (ended)", reports[0])
        self.assertNotIn("(stale)", reports[0])

    def test_beacon_check_accepts_complete_offset_timestamp_events(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / "session-2.beacon.jsonl"
            event = {
                "at": "2026-12-11T01:00:00+01:00",
                "session": 2,
                "unit": "first-unit",
                "state": "done",
                "outputs": ["scripts/pe/example.py"],
                "check": "pass",
                "note": "",
                "ack_of": None,
            }
            path.write_text(json.dumps(event) + "\n", encoding="utf-8")

            self.assertEqual(plan_run._beacon_check(path), 0)

            event["state"] = "ack"
            path.write_text(json.dumps(event) + "\n", encoding="utf-8")
            _, problems = plan_run.read_beacon(path)
            self.assertTrue(any("ack events require ack_of" in problem for problem in problems))

    def test_watch_reports_staleness_open_items_and_missing_acknowledgements(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            work_item = Path(temporary)
            run_root = work_item / "asset" / "run"
            run_root.mkdir(parents=True)
            beacon = run_root / "session-2.beacon.jsonl"
            event = {
                "at": "2026-12-11T00:00:00+00:00",
                "session": 2,
                "unit": "lint-session-zero",
                "state": "open-item",
                "outputs": [],
                "check": "pending",
                "note": "waiting",
                "ack_of": None,
            }
            beacon.write_text(json.dumps(event) + "\n", encoding="utf-8")

            reports, failures = plan_run._watch_snapshot(
                work_item,
                now=datetime(2026, 12, 11, 0, 21, tzinfo=timezone.utc),
                expected_commands=("command-1",),
            )

        self.assertEqual(failures, 1)
        self.assertIn("session 2: open-item", reports[0])
        self.assertIn("21.0m (stale)", reports[0])
        self.assertIn("open items lint-session-zero", reports[0])
        self.assertEqual(reports[-1], "missing acks: command-1")

    def test_watch_wait_is_capped_at_ten_minutes(self) -> None:
        self.assertEqual(plan_run._bounded_wait("600"), 600)
        with self.assertRaises(argparse.ArgumentTypeError):
            plan_run._bounded_wait("601")

    def test_watch_wait_rechecks_and_catches_a_stale_beacon(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            work_item = Path(temporary)
            run_root = work_item / "asset" / "run"
            run_root.mkdir(parents=True)
            beacon = run_root / "session-2.beacon.jsonl"

            def write_event(stamp: datetime) -> None:
                event = {
                    "at": stamp.isoformat(),
                    "session": 2,
                    "unit": "watch-loop-live",
                    "state": "started",
                    "outputs": [],
                    "check": "pending",
                    "note": "",
                    "ack_of": None,
                }
                beacon.write_text(json.dumps(event) + "\n", encoding="utf-8")

            write_event(datetime.now(timezone.utc))

            def inject_stale_beacon(_: int) -> None:
                write_event(datetime.now(timezone.utc) - timedelta(minutes=21))

            with (
                patch.object(plan_run.time, "sleep", side_effect=inject_stale_beacon),
                contextlib.redirect_stdout(output := io.StringIO()),
            ):
                result = plan_run.main(
                    [
                        "watch",
                        str(work_item),
                        "--wait",
                        "1",
                        "--command-id",
                        "command-1",
                    ]
                )

        self.assertEqual(result, 1)
        self.assertIn("21.0m (stale)", output.getvalue())
        self.assertIn("missing acks: command-1", output.getvalue())

    def test_preflight_accepts_session_zero_as_coordinator_scope(self) -> None:
        plan = plan_run.Plan(Path("coordinated.plan.md"), {}, ())
        with (
            patch.object(plan_run, "load_plan", return_value=plan),
            patch.object(plan_run, "_preflight_analysis", return_value=([], set())) as preflight,
            patch.object(plan_run, "_repository_binding", return_value=("private", "private", None)),
            contextlib.redirect_stdout(output := io.StringIO()),
        ):
            result = plan_run.main(
                ["preflight", "coordinated.plan.md", "--session", "0"]
            )

        self.assertEqual(result, 0)
        preflight.assert_called_once_with(plan, None, prospective=False)
        self.assertIn("session 0 state: coordinator", output.getvalue())


class OpportunityAndWriterProofFixtures(unittest.TestCase):
    """Fixed-clock opportunity ranking and writer-chain proof; synthetic plans only."""

    CLOCK = datetime(2026, 12, 17, 9, 0, tzinfo=timezone.utc)
    HEADER = (
        "\n## Opportunities\n\n"
        "| Step | Actor | Authority | Opens | Expires | Duration | Reserve | Delay loss | Fallback | Release |\n"
        "|---|---|---|---|---|---|---|---|---|---|\n"
    )

    def setUp(self) -> None:
        temporary = tempfile.TemporaryDirectory(prefix="opportunity-")
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)

    def _window(self, *, authority: str = "granted: dec-interview",
                opens: str = "2026-12-17T09:00:00+00:00",
                expires: str = "2026-12-17T09:08:00+00:00") -> str:
        return (
            self.HEADER
            + f"| `owner-interview` | Maintainer | {authority} | {opens} | {expires} | 4 | 1 | "
            "Interview lost | `offline-edit` | Interview notes saved |\n"
        )

    def _order(self, body_extra: str = "", extra_rows: tuple[str, ...] = ()) -> tuple[list[str], list[str]]:
        path = self.root / "window.plan.md"
        path.write_text(
            _plan(
                [
                    _row("offline-edit", "./edit.txt", priority="high · low risk", estimate=15),
                    _row("owner-interview", "./interview.md", priority="low · low risk", estimate=4),
                    *extra_rows,
                ],
                body_extra=body_extra,
            ),
            encoding="utf-8",
            newline="\n",
        )
        plan = plan_run.load_plan(path)
        ready = plan_run._ready_steps(plan)
        ordered, notes = plan_run._opportunity_order(
            plan, ready, plan_run._critical_path_steps(plan), self.CLOCK
        )
        return [step.step_id for step in ordered], notes

    def test_four_minute_interview_starts_by_0903_before_offline_edit(self) -> None:
        order, notes = self._order(self._window())
        self.assertEqual(order[:2], ["owner-interview", "offline-edit"])
        self.assertTrue(any(
            "latest safe start 2026-12-17T09:03:00+00:00" in note and "ranked before offline-edit" in note
            for note in notes
        ))

    def test_without_window_order_and_notes_match_legacy(self) -> None:
        order, notes = self._order()
        self.assertEqual(order, ["offline-edit", "owner-interview"])
        self.assertEqual(notes, [])

    def test_no_window_next_output_is_clock_independent(self) -> None:
        path = self.root / "legacy-next.plan.md"
        path.write_text(_plan([_row("only-step", "./only.txt")]), encoding="utf-8", newline="\n")
        outputs = []
        for options in ([], ["--as-of", "2026-12-17T09:00:00+00:00"]):
            with (
                patch.object(plan_run, "_preflight_analysis", return_value=([], set())),
                patch.object(plan_run, "_lane_limit", return_value=2),
                contextlib.redirect_stdout(output := io.StringIO()),
            ):
                self.assertEqual(plan_run.main(["next", str(path), *options]), 0)
            outputs.append(output.getvalue())
        self.assertEqual(outputs[0], outputs[1])
        self.assertNotIn("Opportunities", outputs[0])

    def test_window_with_slack_keeps_legacy_order(self) -> None:
        order, notes = self._order(self._window(expires="2026-12-17T09:30:00+00:00"))
        self.assertEqual(order, ["offline-edit", "owner-interview"])
        self.assertFalse(any("ranked before" in note for note in notes))

    def test_pending_grant_and_future_opening_wait_without_urgency(self) -> None:
        for window, message in (
            (self._window(authority="pending"), "waits for authority (pending)"),
            (self._window(authority="owner-only"), "waits for authority (owner-only)"),
            (self._window(opens="2026-12-17T09:10:00+00:00", expires="2026-12-17T09:30:00+00:00"),
             "waits for its window to open"),
        ):
            with self.subTest(message=message):
                order, notes = self._order(window)
                self.assertEqual(order, ["offline-edit"])
                self.assertTrue(any(message in note for note in notes))

    def test_unknown_expiry_is_reported_and_never_urgent(self) -> None:
        order, notes = self._order(self._window(expires="unknown"))
        self.assertEqual(order, ["offline-edit", "owner-interview"])
        self.assertTrue(any("expiry unknown" in note for note in notes))

    def test_expired_window_parks_only_its_step_with_fallback(self) -> None:
        order, notes = self._order(
            self._window(opens="2026-12-17T08:00:00+00:00", expires="2026-12-17T08:59:00+00:00")
        )
        self.assertEqual(order, ["offline-edit"])
        self.assertTrue(any("window expired" in note and "fallback offline-edit" in note for note in notes))

    def test_accepted_interview_releases_successor_and_holds_same_file_writer(self) -> None:
        path = self.root / "refill.plan.md"
        path.write_text(
            _plan([
                _row("owner-interview", "./interview.md", state="✅ done", estimate=4),
                _row("interview-summary", "./summary.md", needs="`owner-interview`", estimate=5),
                _row("active-edit", "./edit.txt", state="🔄 in progress", estimate=15),
                _row("conflicting-edit", "./edit.txt", estimate=3),
            ]),
            encoding="utf-8",
            newline="\n",
        )
        plan = plan_run.load_plan(path)
        ready = plan_run._ready_steps(plan)
        self.assertIn("interview-summary", {step.step_id for step in ready})
        with patch.object(plan_run, "_lane_limit", return_value=2):
            placements, _, _ = plan_run._lane_schedule(plan, ready)
        self.assertEqual(placements["conflicting-edit"], "queued after active-edit (same-file writer)")

    def _beacon(self, events: list[dict]) -> Path:
        run_root = self.root / "asset" / "run"
        run_root.mkdir(parents=True, exist_ok=True)
        base = {"session": 1, "unit": "unit-a", "outputs": [], "check": "", "note": "", "ack_of": None}
        (run_root / "session-1.beacon.jsonl").write_text(
            "".join(json.dumps({**base, **event}) + "\n" for event in events), encoding="utf-8"
        )
        return self.root

    def test_steering_ack_counts_and_late_instruction_after_end_is_refused(self) -> None:
        steered = self._beacon([
            {"at": "2026-12-17T09:00:00+00:00", "state": "started"},
            {"at": "2026-12-17T09:02:00+00:00", "state": "ack", "ack_of": "steer-1"},
            {"at": "2026-12-17T09:05:00+00:00", "state": "done"},
        ])
        reports, failures = plan_run._watch_snapshot(
            steered, now=self.CLOCK.replace(minute=6), expected_commands=("steer-1",)
        )
        self.assertEqual((failures, reports[-1]), (0, "missing acks: none"))
        late = self._beacon([
            {"at": "2026-12-17T09:00:00+00:00", "state": "started"},
            {"at": "2026-12-17T09:05:00+00:00", "state": "end"},
        ])
        reports, failures = plan_run._watch_snapshot(
            late, now=self.CLOCK.replace(minute=6), expected_commands=("late-1",)
        )
        self.assertEqual(failures, 1)
        self.assertIn("late instructions after end", reports[-2])
        self.assertEqual(reports[-1], "missing acks: late-1")

    def _session_table(self, starts_after: dict[int, str]) -> str:
        rows = "".join(
            f"| {session} | default | gpt-6-luna · medium · default | {after} | 10 | 100 | 0 | 🟡 todo |\n"
            for session, after in starts_after.items()
        )
        return (
            "\n## How to run this plan\n\n"
            "| Session | Agent | Model · effort · tier | Starts after | Minutes | AI units | Delegate runs | State |\n"
            "|---|---|---|---|---:|---:|---:|---|\n" + rows
        )

    def _future_producer_plan(self, starts_after_two: str) -> plan_run.Plan:
        path = self.root / f"future-{abs(hash(starts_after_two))}.plan.md"
        path.write_text(
            _plan(
                [
                    _row("producer-step", "./producer-output.txt", session=1),
                    _row("consumer-step", "./consumer-output.txt", needs="`producer-step`", session=2),
                ],
                body_extra=self._session_table({1: "—" if starts_after_two != "1, 2" else "2",
                                                2: starts_after_two.split(",")[0].strip()})
                + "\n## Minimum deliverables\n\n"
                "| Deliverable | Session | Producer steps | Outputs | Acceptance checks | External evidence |\n"
                "|---|---:|---|---|---|---|\n"
                "| consumer-deliverable | 2 | consumer-step | `./consumer-output.txt` | consumer-check | none |\n"
                "\n## Checks\n\n| Check | When | Pass | On failure |\n|---|---|---|---|\n"
                "| consumer-check | consumer-step | Pass | Repair once |\n",
            ),
            encoding="utf-8",
            newline="\n",
        )
        return plan_run.load_plan(path)

    def _dependency_findings(self, plan: plan_run.Plan, prospective: bool) -> list[str]:
        with patch.object(plan_run, "repository_root", return_value=self.root):
            findings, _ = plan_run._deliverable_path_analysis(
                plan, 2, ("private", "private", None), prospective=prospective
            )
        return [finding for finding in findings if "prior-session dependency" in finding]

    def test_declared_future_producer_passes_planning_but_not_dispatch(self) -> None:
        plan = self._future_producer_plan("1")
        self.assertEqual(self._dependency_findings(plan, prospective=True), [])
        dispatch = self._dependency_findings(plan, prospective=False)
        self.assertTrue(any("prior-session dependency producer-step is not done" in f for f in dispatch))

    def test_unordered_or_cyclic_producer_fails_planning(self) -> None:
        for starts_after in ("—", "1, 2"):
            with self.subTest(starts_after=starts_after):
                findings = self._dependency_findings(self._future_producer_plan(starts_after), prospective=True)
                self.assertTrue(any("has no acyclic Starts after path to session 2" in f for f in findings))

    def _diamond(self, *, starts_after: dict[int, str] | None = None,
                 sibling_writes_shared: bool = False, drop_session: int | None = None) -> plan_run.Plan:
        digest = lambda data: hashlib.sha256(data).hexdigest()
        versions = {"v1": b"producer\n", "v2": b"successor\n", "v3": b"sibling\n"}
        (self.root / "shared.txt").write_bytes(versions["v2"])
        (self.root / "sibling.txt").write_bytes(versions["v3"])
        manifests = {
            1: {"shared.txt": digest(versions["v1"])},
            2: {"shared.txt": digest(versions["v2"])},
            3: {"sibling.txt": digest(versions["v3"])},
        }
        if sibling_writes_shared:
            manifests[3]["shared.txt"] = digest(versions["v2"])
        history = "execution_history:\n"
        for session, outputs in manifests.items():
            if session == drop_session:
                continue
            data = (json.dumps(outputs, sort_keys=True) + "\n").encode("utf-8")
            (self.root / f"m{session}.json").write_bytes(data)
            history += (
                f"  - session: {session}\n    outcome: completed\n    outputs:\n"
                f"      manifest: \"./m{session}.json\"\n      sha256: \"{digest(data)}\"\n"
            )
        path = self.root / "diamond.plan.md"
        path.write_text(
            _plan(
                [
                    _row("producer-write", "./shared.txt", state="✅ done", session=1),
                    _row("successor-update", "./shared.txt", needs="`producer-write`", state="✅ done", session=2),
                    _row("sibling-write", "./sibling.txt", needs="`producer-write`", state="✅ done", session=3),
                    _row("join-step", "./join.txt", needs="`successor-update`, `sibling-write`", session=4),
                ],
                history=history,
                body_extra=self._session_table(starts_after or {1: "—", 2: "1", 3: "1", 4: "2, 3"}),
            ),
            encoding="utf-8",
            newline="\n",
        )
        return plan_run.load_plan(path)

    def _receipt(self, plan: plan_run.Plan, session: int, consumer: int | None = None) -> str | None:
        with patch.object(plan_run, "_git_root", return_value=self.root):
            return plan_run._session_receipt_failure(plan, session, consumer)

    def test_valid_join_accepts_ordered_accepted_writer_chain(self) -> None:
        plan = self._diamond()
        self.assertIn("stale", self._receipt(plan, 1) or "")
        for session in (1, 2, 3):
            with self.subTest(session=session):
                self.assertIsNone(self._receipt(plan, session, 4))

    def test_join_refuses_changed_disk_after_acceptance(self) -> None:
        plan = self._diamond()
        (self.root / "shared.txt").write_bytes(b"tampered\n")
        self.assertIn("stale", self._receipt(plan, 1, 4) or "")
        self.assertIn("stale", self._receipt(plan, 2, 4) or "")

    def test_join_refuses_competing_or_unordered_writers(self) -> None:
        competing = self._diamond(sibling_writes_shared=True)
        self.assertIn("competing writers", self._receipt(competing, 1, 4) or "")
        unordered = self._diamond(starts_after={1: "—", 2: "—", 3: "1", 4: "1, 2, 3"})
        self.assertIn("competing writers", self._receipt(unordered, 1, 4) or "")

    def test_join_refuses_missing_receipt_and_digest_mismatch(self) -> None:
        missing = self._diamond(drop_session=2)
        self.assertIn("stale", self._receipt(missing, 1, 4) or "")
        self.assertIn("no completed execution entry", self._receipt(missing, 2, 4) or "")
        tampered = self._diamond()
        (self.root / "m2.json").write_text("{}\n", encoding="utf-8")
        self.assertIn("digest mismatch", self._receipt(tampered, 1, 4) or "")

    def test_dispatch_refuses_starts_after_cycle(self) -> None:
        path = self.root / "cycle.plan.md"
        path.write_text(
            _plan(
                [
                    _row("first-step", "./first.txt", session=1),
                    _row("second-step", "./second.txt", session=2),
                ],
                body_extra=self._session_table({1: "2", 2: "1"}),
            ),
            encoding="utf-8",
            newline="\n",
        )
        plan = plan_run.load_plan(path)
        with (
            patch.object(plan_run, "lint_file", return_value=[]),
            patch.object(plan_run, "repository_root", return_value=self.root),
            patch.object(plan_run, "_repository_binding", return_value=("private", "private", None)),
        ):
            findings, gated = plan_run._preflight_analysis(plan, 2)
        self.assertTrue(any(f.startswith("session order: Starts after has a cycle through session 2") for f in findings))
        self.assertIn("second-step", gated)

    def test_dispatch_before_any_receipt_waits(self) -> None:
        plan = self._diamond(drop_session=1)
        self.assertIn("no completed execution entry", self._receipt(plan, 1, 4) or "")


if __name__ == "__main__":
    unittest.main(verbosity=2)
