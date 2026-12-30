from __future__ import annotations

import contextlib
import io
import hashlib
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch


PE_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(PE_ROOT))

import session_cost


HISTORICAL_LOG = (
    Path.home()
    / ".copilot"
    / "session-state"
    / "d12075fe-919c-4823-a211-85985c81d0d5"
    / "events.jsonl"
)


class SessionCostControlTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary = tempfile.TemporaryDirectory()
        self.root = Path(self.temporary.name)

    def tearDown(self) -> None:
        self.temporary.cleanup()

    def test_work_and_wall_clocks_share_evidence_but_not_pause_credit(self) -> None:
        proof = self.root / "release.txt"
        proof.write_bytes(b"All workers returned; session released.")
        stamp = lambda time: "2026-01-01T" + time + ":00Z"
        intervals = [
            {"kind": "work", "start": stamp("00:00"), "end": stamp("00:20")},
            {"kind": "pause", "start": stamp("00:20"), "end": stamp("08:20"),
             "evidence": proof.name, "sha256": hashlib.sha256(proof.read_bytes()).hexdigest(),
             "in_flight": False},
            {"kind": "work", "start": stamp("08:20"), "end": stamp("08:30")},
        ]
        path = self.root / "intervals.json"
        def report(clock):
            path.write_text(json.dumps({"clock": clock, "start": stamp("00:00"),
                                        "end": stamp("08:30"), "intervals": intervals}))
            return session_cost.interval_accounting(path)
        self.assertEqual(report("wall")["charged"], 510)
        self.assertEqual(report("work")["charged"], 30)
        intervals[1]["in_flight"] = True
        with self.assertRaisesRegex(ValueError, "in-flight"):
            report("work")
        intervals.pop(1)
        self.assertEqual(report("work")["unknown"], 480)
        self.assertEqual(report("work")["charged"], 510)

    def write_events(self, *events: dict[str, object] | str) -> Path:
        path = self.root / "events.jsonl"
        with path.open("w", encoding="utf-8", newline="") as stream:
            for event in events:
                stream.write(
                    event if isinstance(event, str) else json.dumps(event)
                )
                stream.write("\n")
        return path

    def control(self, path: Path, since: str | None = None) -> dict[str, int]:
        return session_cost.read_cost(path, since)[-1]

    def test_categories_partition_main_lane_calls_and_control_share(self) -> None:
        path = self.write_events(
            {
                "type": "tool.execution_start",
                "timestamp": "2026-01-01T00:00:01Z",
                "data": {
                    "toolName": "view",
                    "arguments": {
                        "path": r"C:\repo\.github\instructions\example.md"
                    },
                },
            },
            {
                "type": "tool.execution_start",
                "timestamp": "2026-01-01T00:00:02Z",
                "data": {
                    "toolName": "powershell",
                    "arguments": {"command": "python scripts/pe/plan_run.py preflight plan"},
                },
            },
            {
                "type": "tool.execution_start",
                "timestamp": "2026-01-01T00:00:03Z",
                "data": {"toolName": "apply_patch", "arguments": "*** Begin Patch"},
            },
            {
                "type": "tool.execution_start",
                "timestamp": "2026-01-01T00:00:04Z",
                "data": {"toolName": "view", "arguments": {"path": "src/example.py"}},
            },
        )

        control = self.control(path)

        self.assertEqual(control["main_tool_calls"], 4)
        self.assertEqual(
            (
                control["guidance_reads"],
                control["plan_checks"],
                control["writes"],
                control["other"],
            ),
            (1, 1, 1, 1),
        )
        self.assertEqual(
            sum(
                control[key]
                for key in ("guidance_reads", "plan_checks", "writes", "other")
            ),
            control["main_tool_calls"],
        )
        self.assertEqual(session_cost.control_share(control), (0.5, None))

    def test_reference_classifier_categories_use_real_shaped_events(self) -> None:
        def tool_event(name: str, arguments: object) -> dict[str, object]:
            return {
                "type": "tool.execution_start",
                "timestamp": "2026-01-01T00:00:01Z",
                "data": {"toolName": name, "arguments": arguments},
            }

        beacon_path = self.root / "beacon.jsonl"
        beacon_path.write_text(
            json.dumps(
                {
                    "state": "done",
                    "outputs": [
                        "src/docs/90.00-issues/202601/example/asset/run/result.json"
                    ],
                }
            )
            + "\n",
            encoding="utf-8",
        )
        target_outputs = session_cost.read_beacon_target_outputs(beacon_path)
        path = self.write_events(
            *(
                tool_event(name, {})
                for name in (
                    "send_message",
                    "get_session_context",
                    "list_sessions",
                    "create_session",
                    "get_current_session",
                    "write_agent",
                    "read_agent",
                    "list_agents",
                    "task",
                    "archive_chat",
                    "isolate_session",
                    "rename_chat",
                )
            ),
            *(
                tool_event(name, {})
                for name in (
                    "task_complete",
                    "tool_search_tool",
                    "sql",
                    "report_intent",
                    "skill",
                    "store_memory",
                    "session_store_sql",
                )
            ),
            tool_event(
                "view",
                {
                    "path": (
                        r"C:\Users\someone\.copilot\session-state\checkpoint.md"
                    )
                },
            ),
            tool_event(
                "read_file",
                {
                    "file_path": (
                        r"C:\Users\someone\.copilot\session-state\scratch.md"
                    )
                },
            ),
            tool_event(
                "view",
                {"path": r"C:\repo\.github\instructions\example.md"},
            ),
            tool_event(
                "read_file",
                {"filePath": r"C:\repo\.copilot\context\example.md"},
            ),
            tool_event(
                "rg",
                {"paths": r"C:\repo\.github\instructions"},
            ),
            tool_event(
                "grep",
                {"path": r"C:\repo\.copilot\context\example.md"},
            ),
            tool_event(
                "glob",
                {"paths": r"C:\repo\.github\instructions"},
            ),
            *(
                tool_event(name, {"path": path_value})
                for name, path_value in (
                    ("view", r"C:\repo\docs\work.plan.md"),
                    ("read_file", r"C:\repo\docs\work.analysis.md"),
                    ("grep", r"C:\repo\docs\overview.md"),
                    ("glob", r"C:\repo\docs\autonomous-decisions.md"),
                    ("rg", r"C:\repo\docs\signals.md"),
                    (
                        "view",
                        r"C:\repo\src\docs\90.00-issues\202601\example\asset\research.md",
                    ),
                    (
                        "view",
                        r"C:\repo\src\docs\90.00-issues\202601\example\requirements.md",
                    ),
                )
            ),
            tool_event(
                "edit",
                {
                    "path": (
                        r"C:\repo\src\docs\90.00-issues\202601\example\asset\decision.md"
                    )
                },
            ),
            tool_event(
                "create",
                {
                    "path": r"C:\repo\docs\work.plan.md",
                }
            ),
            tool_event(
                "delete",
                {
                    "path": (
                        r"C:\repo\src\docs\90.00-issues\202601\example\asset\old.md"
                    )
                },
            ),
            tool_event("edit", {"path": r"C:\repo\.github\instructions\example.md"}),
            tool_event("create", {"path": r"C:\repo\.copilot\context\author.md"}),
            tool_event(
                "edit",
                {
                    "path": (
                        r"C:\repo\src\docs\90.00-issues\202601\example\asset\run\result.json"
                    )
                },
            ),
            tool_event(
                "powershell",
                {"command": r"python scripts\pe\plan_run.py preflight plan"},
            ),
            tool_event(
                "powershell",
                {"command": "python scripts/docs/traceability_anchors.py check"},
            ),
            tool_event(
                "powershell",
                {"command": r"pwsh -File C:\repo\run-tests.ps1"},
            ),
            tool_event(
                "powershell",
                {"command": r"pwsh -File C:\repo\scripts\pe-check-repo-agnostic.ps1"},
            ),
            tool_event(
                "powershell",
                {"command": r"git --no-pager -C C:\repo status --short"},
            ),
            tool_event(
                "powershell",
                {"command": r"git -C C:\repo diff --stat"},
            ),
            tool_event(
                "powershell",
                {"command": r"git hash-object C:\repo\src\backend\Program.cs"},
            ),
            tool_event(
                "powershell",
                {"command": r"git -C C:\repo rev-parse --show-toplevel"},
            ),
            tool_event(
                "powershell",
                {
                    "command": (
                        r"Get-Content C:\Users\someone\.copilot\session-state\notes.md"
                    )
                },
            ),
        )

        control = session_cost.read_cost(path, target_outputs=target_outputs)[-1]

        self.assertEqual(
            control["bookkeeping_categories"],
            {
                "coordination": 12,
                "bookkeeping_other": 7,
                "session_state_io": 2,
                "plan_doc_read": 6,
                "plan_doc_write": 3,
                "guidance_read": 5,
                "guidance_write": 2,
                "plan_scripts": 4,
                "git_state": 4,
            },
        )
        self.assertIsNone(
            session_cost.bookkeeping_call_category(
                {
                    "toolName": "edit",
                    "arguments": {
                        "path": (
                            r"C:\repo\src\docs\90.00-issues\202601\example\asset\other.md"
                        )
                    },
                },
                [r"C:\repo\src\docs\90.00-issues\202601\example\asset\other.md"],
            )
        )
        shell_text = {
            "toolName": "powershell",
            "arguments": {
                "command": (
                    r"Get-Content C:\Users\someone\.copilot\session-state\notes.md"
                )
            },
        }
        self.assertIsNone(session_cost.bookkeeping_call_category(shell_text))
        self.assertEqual(session_cost.classify_tool_call(shell_text), ("other", False))
        self.assertIsNone(
            session_cost.GUIDE.search(
                r"C:\Users\darioa\.copilot\session-state\checkpoint.md"
            )
        )

    def test_main_resolves_unique_session_id_prefix(self) -> None:
        path = self.write_events(
            {
                "type": "tool.execution_start",
                "timestamp": "2026-01-01T00:00:01Z",
                "data": {
                    "toolName": "view",
                    "arguments": {
                        "path": r"C:\repo\.github\instructions\example.md"
                    },
                },
            },
            {
                "type": "tool.execution_start",
                "timestamp": "2026-01-01T00:00:02Z",
                "data": {"toolName": "view", "arguments": {"path": "src/example.py"}},
            },
        )
        session_folder = self.root / "short-session-id-0001"
        session_folder.mkdir()
        (session_folder / "events.jsonl").write_bytes(path.read_bytes())

        output = io.StringIO()
        with patch.object(
            session_cost.sys,
            "argv",
            [
                "session_cost.py",
                "--session",
                "short-session-id",
                "--root",
                str(self.root),
                "--role",
                "standalone",
            ],
        ), contextlib.redirect_stdout(output):
            self.assertEqual(session_cost.main(), 0)

        self.assertIn("standalone bookkeeping share: 50.0%", output.getvalue())

    def test_processing_outputs_from_beacon_and_option_are_not_plan_writes(self) -> None:
        def tool_event(name: str, arguments: object) -> dict[str, object]:
            return {
                "type": "tool.execution_start",
                "timestamp": "2026-01-01T00:00:01Z",
                "data": {"toolName": name, "arguments": arguments},
            }

        beacon_output = (
            "src/docs/90.00-issues/202601/example/asset/run/beacon-output.json"
        )
        option_output = (
            "src/docs/90.00-issues/202601/example/asset/run/option-output.json"
        )
        path = self.write_events(
            tool_event("edit", {"path": beacon_output}),
            tool_event("edit", {"path": option_output}),
            tool_event("task_complete", {"summary": "Finished"}),
        )
        session_folder = self.root / "processing-session-0001"
        session_folder.mkdir()
        (session_folder / "events.jsonl").write_bytes(path.read_bytes())
        beacon_path = self.root / "processing-beacon.jsonl"
        beacon_path.write_text(
            json.dumps({"state": "done", "outputs": [beacon_output]}) + "\n",
            encoding="utf-8",
        )

        output = io.StringIO()
        with patch.object(
            session_cost.sys,
            "argv",
            [
                "session_cost.py",
                "--session",
                "processing-session",
                "--root",
                str(self.root),
                "--role",
                "processing",
                "--beacon",
                str(beacon_path),
                "--target-output",
                option_output,
            ],
        ), contextlib.redirect_stdout(output):
            self.assertEqual(session_cost.main(), 0)

        self.assertIn("processing bookkeeping share: 33.3%", output.getvalue())
        self.assertIn("bookkeeping calls: bookkeeping_other 1", output.getvalue())
        self.assertNotIn("plan_doc_write", output.getvalue())

    def test_since_window_excludes_older_calls_and_includes_boundary(self) -> None:
        path = self.write_events(
            {
                "type": "tool.execution_start",
                "timestamp": "2026-01-01T00:00:00Z",
                "data": {"toolName": "apply_patch", "arguments": "old"},
            },
            {
                "type": "tool.execution_start",
                "timestamp": "2026-01-01T00:00:01Z",
                "data": {"toolName": "apply_patch", "arguments": "boundary"},
            },
            {
                "type": "tool.execution_start",
                "timestamp": "2026-01-01T00:00:02Z",
                "data": {"toolName": "view", "arguments": {"path": "src/new.py"}},
            },
        )

        control = self.control(path, "2026-01-01T00:00:01Z")

        self.assertEqual(control["main_tool_calls"], 2)
        self.assertEqual(control["writes"], 1)
        self.assertEqual(control["other"], 1)
        self.assertEqual(control["missing_window_timestamps"], 0)

    def test_nested_and_delegate_calls_are_excluded(self) -> None:
        path = self.write_events(
            {
                "type": "tool.execution_start",
                "timestamp": "2026-01-01T00:00:01Z",
                "data": {
                    "parentToolCallId": "parent",
                    "toolName": "view",
                    "arguments": {"path": ".github/agent.md"},
                },
            },
            {
                "type": "tool.execution_start",
                "timestamp": "2026-01-01T00:00:02Z",
                "agentId": "delegate",
                "data": {
                    "toolName": "view",
                    "arguments": {"path": ".github/agent.md"},
                },
            },
            {
                "type": "tool.execution_complete",
                "timestamp": "2026-01-01T00:00:03Z",
                "data": {"toolName": "apply_patch", "arguments": "duplicate"},
            },
        )

        control = self.control(path)

        self.assertEqual(control["main_tool_calls"], 0)
        self.assertEqual(session_cost.control_share(control)[0], None)

    def test_missing_arguments_are_exposed_and_make_share_unavailable(self) -> None:
        path = self.write_events(
            {
                "type": "tool.execution_start",
                "timestamp": "2026-01-01T00:00:01Z",
                "data": {"toolName": "view"},
            }
        )

        control = self.control(path)

        self.assertEqual(control["main_tool_calls"], 1)
        self.assertEqual(control["other"], 1)
        self.assertEqual(control["missing_call_metadata"], 1)
        self.assertEqual(session_cost.control_share(control)[0], None)

    def test_missing_window_timestamp_is_exposed(self) -> None:
        path = self.write_events(
            {
                "type": "tool.execution_start",
                "data": {"toolName": "view", "arguments": {"path": "src/example.py"}},
            }
        )

        control = self.control(path, "2026-01-01T00:00:00Z")

        self.assertEqual(control["main_tool_calls"], 0)
        self.assertEqual(control["missing_window_timestamps"], 1)
        self.assertEqual(session_cost.control_share(control)[0], None)

    def test_empty_and_malformed_logs_do_not_report_zero_share(self) -> None:
        empty_path = self.write_events()
        empty_control = self.control(empty_path)
        self.assertEqual(empty_control["main_tool_calls"], 0)
        self.assertEqual(session_cost.control_share(empty_control)[0], None)
        self.assertIsNone(session_cost.read_cost(empty_path)[2])

        malformed_path = self.write_events("{not-json")
        malformed_control = self.control(malformed_path)
        self.assertEqual(malformed_control["malformed_lines"], 1)
        self.assertEqual(session_cost.control_share(malformed_control)[0], None)
        self.assertIsNone(session_cost.read_cost(malformed_path)[2])

        unusable_checkpoint_path = self.write_events(
            {
                "type": "session.usage_checkpoint",
                "timestamp": "2026-01-01T00:00:01Z",
                "data": {"totalNanoAiu": 2_000_000_000},
            },
            {
                "type": "session.usage_checkpoint",
                "timestamp": "2026-01-01T00:00:02Z",
                "data": {},
            },
        )
        self.assertIsNone(session_cost.read_cost(unusable_checkpoint_path)[2])

        zero_checkpoint_path = self.write_events(
            {
                "type": "session.usage_checkpoint",
                "timestamp": "2026-01-01T00:00:01Z",
                "data": {"totalNanoAiu": 0},
            }
        )
        self.assertEqual(session_cost.read_cost(zero_checkpoint_path)[2], 0.0)

    def test_since_ai_units_require_baseline_and_window_checkpoints(self) -> None:
        since = "2026-01-01T00:00:01Z"
        window_only_path = self.write_events(
            {
                "type": "session.usage_checkpoint",
                "timestamp": "2026-01-01T00:00:02Z",
                "data": {"totalNanoAiu": 3_500_000_000},
            }
        )
        self.assertIsNone(session_cost.read_cost(window_only_path, since)[2])

        measured_path = self.write_events(
            {
                "type": "session.usage_checkpoint",
                "timestamp": "2026-01-01T00:00:00Z",
                "data": {"totalNanoAiu": 2_000_000_000},
            },
            {
                "type": "session.usage_checkpoint",
                "timestamp": "2026-01-01T00:00:02Z",
                "data": {"totalNanoAiu": 3_500_000_000},
            },
        )
        self.assertEqual(session_cost.read_cost(measured_path, since)[2], 1.5)

    def test_main_reports_missing_ai_units_as_unavailable(self) -> None:
        session_folder = self.root / "no-usage-checkpoint"
        session_folder.mkdir()
        log_path = session_folder / "events.jsonl"
        log_path.write_text(
            json.dumps(
                {
                    "type": "tool.execution_start",
                    "timestamp": "2026-01-01T00:00:01Z",
                    "data": {"toolName": "view"},
                }
            )
            + "\n",
            encoding="utf-8",
        )

        output = io.StringIO()
        with patch.object(
            session_cost.sys,
            "argv",
            [
                "session_cost.py",
                "--session",
                session_folder.name,
                "--root",
                str(self.root),
            ],
        ), contextlib.redirect_stdout(output):
            result = session_cost.main()

        self.assertEqual(result, 0)
        self.assertIn("AI units unavailable (no usable usage checkpoints", output.getvalue())
        self.assertNotIn("0 AI units", output.getvalue())

    def test_missing_session_log_reports_unavailable_control_share(self) -> None:
        session_folder = self.root / "missing-log"
        session_folder.mkdir()
        output = io.StringIO()
        with patch.object(
            session_cost.sys,
            "argv",
            ["session_cost.py", "--session", "missing-log", "--root", str(self.root)],
        ), contextlib.redirect_stdout(output):
            result = session_cost.main()

        self.assertEqual(result, 2)
        self.assertIn("control share: unavailable (event log not found)", output.getvalue())
        self.assertIn(
            "standalone bookkeeping share: unavailable (event log not found)",
            output.getvalue(),
        )

    @unittest.skipUnless(HISTORICAL_LOG.is_file(), "host-local session log unavailable")
    def test_historical_guidance_count_and_partition(self) -> None:
        control = self.control(HISTORICAL_LOG)

        self.assertGreaterEqual(control["guidance_reads"], 1347)
        self.assertLessEqual(control["guidance_reads"], 1645)
        self.assertEqual(
            sum(
                control[key]
                for key in ("guidance_reads", "plan_checks", "writes", "other")
            ),
            control["main_tool_calls"],
        )
        share, reason = session_cost.control_share(control)
        self.assertIsNone(reason)
        self.assertIsNotNone(share)


if __name__ == "__main__":
    unittest.main()
