"""Print a privacy-preserving cost summary for a Copilot CLI session."""

import argparse
import datetime
import hashlib
import json
import os
from pathlib import Path
import re
import sys


GUIDE = re.compile(r"(?<!darioa)[\\/](\.github|\.copilot)[\\/](?!session-state)", re.IGNORECASE)
SSTATE = re.compile(r"[\\/]\.copilot[\\/]session-state[\\/]", re.IGNORECASE)
PLANDOC = re.compile(
    r"(\.plan\.md|\.analysis\.md|overview\.md|autonomous-decisions\.md|signals\.md|"
    r"[\\/]90\.00-issues[\\/].*[\\/]asset[\\/])",
    re.IGNORECASE,
)
PLAN_CHECK = re.compile(
    r"(?:scripts[\\/](?:pe[\\/](?:plan_run|plan_lint|size_budget|guidance_checks|"
    r"traceability_anchors|requirement_page_projection|session_cost)\.py|docs[\\/]traceability_anchors\.py)"
    r"|run-tests\.ps1|python\s+-m\s+unittest\b)",
    re.IGNORECASE,
)
SCRIPTS = re.compile(
    r"scripts[\\/](pe|docs)[\\/]\w+\.py|run-tests\.ps1|pe-check-", re.IGNORECASE
)
GITSTAT = re.compile(
    r"\bgit\b[^|;]*\b(status|diff|log|show|hash-object|rev-parse)\b",
    re.IGNORECASE,
)
WRITE_COMMAND = re.compile(
    r"(?:\b(?:Set-Content|Add-Content|Out-File|Remove-Item|Move-Item|Copy-Item|New-Item)\b"
    r"|\bgit\s+(?:add|apply|commit|push)\b|\bwrite_(?:text|bytes)\s*\()",
    re.IGNORECASE,
)
COORD = {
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
}
BOOK = {
    "task_complete",
    "tool_search_tool",
    "sql",
    "report_intent",
    "skill",
    "store_memory",
    "session_store_sql",
}
WRITE_TOOLS = {"edit", "create", "apply_patch", "write", "delete"}
BOOKKEEPING_CATEGORY_FIELDS = (
    "coordination",
    "session_state_io",
    "plan_scripts",
    "plan_doc_read",
    "plan_doc_write",
    "guidance_read",
    "guidance_write",
    "bookkeeping_other",
    "git_state",
)


def parse_timestamp(value):
    if not value:
        return None
    try:
        timestamp = datetime.datetime.fromisoformat(value.replace("Z", "+00:00"))
        if timestamp.tzinfo is None:
            return timestamp.replace(tzinfo=datetime.timezone.utc)
        return timestamp.astimezone(datetime.timezone.utc)
    except (AttributeError, TypeError, ValueError):
        return None


def parse_since(value):
    timestamp = parse_timestamp(value)
    if timestamp is None:
        raise argparse.ArgumentTypeError("must be an ISO-8601 timestamp")
    return value


def parse_workspace_cwd(path):
    """Read the cwd scalar from workspace.yaml without requiring a YAML package."""
    try:
        with path.open(encoding="utf-8", errors="replace") as stream:
            for line in stream:
                match = re.match(r"^\s*cwd\s*:\s*(.*?)\s*$", line)
                if not match:
                    continue
                value = match.group(1)
                if value.startswith('"') and value.endswith('"'):
                    try:
                        return json.loads(value)
                    except ValueError:
                        return value[1:-1]
                if value.startswith("'") and value.endswith("'"):
                    return value[1:-1].replace("''", "'")
                return re.split(r"\s+#", value, maxsplit=1)[0].strip()
    except OSError:
        return None
    return None


def matching_latest_session(root, repository_root):
    try:
        expected_cwd = os.path.normcase(os.path.abspath(repository_root))
        candidates = []
        for folder in root.iterdir():
            if not folder.is_dir():
                continue
            workspace = parse_workspace_cwd(folder / "workspace.yaml")
            if workspace and os.path.normcase(os.path.abspath(os.path.expanduser(workspace))) == expected_cwd:
                try:
                    candidates.append((folder.stat().st_mtime, folder))
                except OSError:
                    continue
        return max(candidates, default=(None, None), key=lambda item: item[0])[1]
    except OSError:
        return None


def resolve_session_folder(root, session_id):
    if session_id in (".", "..") or any(
        separator in session_id for separator in ("/", "\\")
    ):
        return None, "invalid session id"

    exact_folder = root / session_id
    if exact_folder.is_dir():
        return exact_folder, None

    try:
        matches = [
            folder
            for folder in root.iterdir()
            if folder.is_dir() and folder.name.startswith(session_id)
        ]
    except OSError:
        return None, "session folder not found"
    if len(matches) == 1:
        return matches[0], None
    if len(matches) > 1:
        return None, "ambiguous session id prefix"
    return None, "session folder not found"


def empty_control_counts():
    return {
        "main_tool_calls": 0,
        "guidance_reads": 0,
        "plan_checks": 0,
        "writes": 0,
        "other": 0,
        "bookkeeping_calls": 0,
        "bookkeeping_categories": {},
        "malformed_lines": 0,
        "missing_call_metadata": 0,
        "missing_window_timestamps": 0,
    }


def classify_tool_call(data):
    tool_name = data.get("toolName")
    arguments = data.get("arguments")
    if not isinstance(tool_name, str) or not tool_name or arguments is None:
        return "other", True

    if not isinstance(arguments, (str, dict, list)):
        return "other", True

    if tool_name == "view" and isinstance(arguments, dict):
        path = arguments.get("path")
        if isinstance(path, str) and GUIDE.search(path.replace("\\", "/")):
            return "guidance_reads", False

    command = ""
    if isinstance(arguments, dict):
        command = arguments.get("command") or ""
    if not isinstance(command, str):
        command = ""

    if tool_name in {"powershell", "runTests"} and PLAN_CHECK.search(command):
        return "plan_checks", False
    if tool_name in WRITE_TOOLS or (
        tool_name == "powershell" and WRITE_COMMAND.search(command)
    ):
        return "writes", False
    return "other", False


def path_from_arguments(arguments):
    if not isinstance(arguments, dict):
        return ""
    for key in ("path", "filePath", "file_path"):
        value = arguments.get(key)
        if isinstance(value, str):
            return value
    paths = arguments.get("paths")
    return paths if isinstance(paths, str) else ""


def normalize_path(path):
    normalized = path.replace("\\", "/").strip().casefold()
    while normalized.startswith("./"):
        normalized = normalized[2:]
    return normalized.rstrip("/")


def is_declared_target_output(path, target_outputs):
    normalized_path = normalize_path(path)
    return any(
        normalized_path == normalized_output
        or normalized_path.endswith("/" + normalized_output)
        for normalized_output in (normalize_path(output) for output in target_outputs)
        if normalized_output
    )


def bookkeeping_call_category(data, target_outputs=()):
    tool_name = data.get("toolName")
    arguments = data.get("arguments")
    if not isinstance(tool_name, str) or not tool_name or arguments is None:
        return None

    if tool_name in COORD:
        return "coordination"
    if tool_name in BOOK:
        return "bookkeeping_other"

    path = path_from_arguments(arguments)
    command = arguments.get("command", "") if isinstance(arguments, dict) else ""
    command = command if isinstance(command, str) else ""
    if SSTATE.search(path):
        return "session_state_io"
    if tool_name in WRITE_TOOLS:
        if PLANDOC.search(path):
            return (
                None
                if is_declared_target_output(path, target_outputs)
                else "plan_doc_write"
            )
        if GUIDE.search(path):
            return "guidance_write"
        return None
    if tool_name in ("view", "read_file", "grep", "glob", "rg"):
        if GUIDE.search(path):
            return "guidance_read"
        if PLANDOC.search(path):
            return "plan_doc_read"
        return None
    if tool_name == "powershell":
        if SCRIPTS.search(command):
            return "plan_scripts"
        if GITSTAT.search(command):
            return "git_state"
    return None


def bookkeeping_share(control):
    problems = []
    if control["malformed_lines"]:
        problems.append(f"{control['malformed_lines']} malformed event line(s)")
    if control["missing_call_metadata"]:
        problems.append(
            f"{control['missing_call_metadata']} main-lane call(s) lack tool metadata"
        )
    if control["missing_window_timestamps"]:
        problems.append(
            f"{control['missing_window_timestamps']} call(s) lack timestamps for the requested window"
        )
    if problems:
        return None, "incomplete telemetry: " + "; ".join(problems)

    calls = control["main_tool_calls"]
    if not calls:
        return None, "no main-lane tool-call telemetry"
    if "bookkeeping_calls" in control:
        bookkeeping_calls = control["bookkeeping_calls"]
    elif all(field in control for field in BOOKKEEPING_CATEGORY_FIELDS):
        bookkeeping_calls = sum(control[field] for field in BOOKKEEPING_CATEGORY_FIELDS)
    else:
        return None, "bookkeeping call categories are unavailable"
    return bookkeeping_calls / calls, None


def print_bookkeeping_share(control, role, unavailable_reason=None):
    if control is None:
        print(f"{role} bookkeeping share: unavailable ({unavailable_reason})")
        return
    share, reason = bookkeeping_share(control)
    if share is None:
        print(f"{role} bookkeeping share: unavailable ({reason})")
        return
    print(
        f"{role} bookkeeping share: {share:.1%} "
        "(bookkeeping main-lane calls / main-lane tool calls)"
    )
    if share > 0.15:
        categories = control.get("bookkeeping_categories", {})
        if not categories:
            categories = {
                field: control[field]
                for field in BOOKKEEPING_CATEGORY_FIELDS
                if control.get(field, 0)
            }
        details = ", ".join(
            f"{category} {count}"
            for category, count in sorted(categories.items())
            if count
        )
        print(
            "bookkeeping calls: "
            + (details if details else "category details unavailable")
        )


def control_share(control):
    problems = []
    if control["malformed_lines"]:
        problems.append(f"{control['malformed_lines']} malformed event line(s)")
    if control["missing_call_metadata"]:
        problems.append(
            f"{control['missing_call_metadata']} main-lane call(s) lack tool metadata"
        )
    if control["missing_window_timestamps"]:
        problems.append(
            f"{control['missing_window_timestamps']} call(s) lack timestamps for the requested window"
        )
    if problems:
        return None, "incomplete telemetry: " + "; ".join(problems)

    calls = control["main_tool_calls"]
    if not calls:
        return None, "no main-lane tool-call telemetry"
    return (
        (control["guidance_reads"] + control["plan_checks"]) / calls,
        None,
    )


def print_control_share(control, unavailable_reason=None):
    if control is None:
        print(f"control share: unavailable ({unavailable_reason})")
        return

    calls = control["main_tool_calls"]
    categories = (
        control["guidance_reads"]
        + control["plan_checks"]
        + control["writes"]
        + control["other"]
    )
    print(
        f"control calls: {calls:,} = {control['guidance_reads']:,} guidance reads + "
        f"{control['plan_checks']:,} plan checks + {control['writes']:,} writes + "
        f"{control['other']:,} other"
    )
    if categories != calls:
        print("control share: unavailable (control categories do not partition main-lane calls)")
        return

    share, reason = control_share(control)
    if share is None:
        print(f"control share: unavailable ({reason})")
    else:
        print(
            f"control share: {share:.1%} "
            f"(guidance reads + plan checks / main-lane tool calls; target <=15%)"
        )


def read_cost(path, since=None, target_outputs=()):
    since_timestamp = parse_timestamp(since) if since else None
    first_timestamp = None
    last_timestamp = None
    active_seconds = 0.0
    active_turn_start = None
    latest_ai_units = None
    baseline_ai_units = None
    window_ai_units = None
    delegate_runs = 0
    compactions = 0
    shutdown = None
    control = empty_control_counts()

    with path.open(encoding="utf-8", errors="ignore") as stream:
        for line in stream:
            try:
                event = json.loads(line)
            except (TypeError, ValueError):
                control["malformed_lines"] += 1
                continue
            if not isinstance(event, dict):
                control["malformed_lines"] += 1
                continue

            timestamp = parse_timestamp(event.get("timestamp"))
            if timestamp:
                first_timestamp = first_timestamp or timestamp
                last_timestamp = timestamp

            event_type = event.get("type")
            data = event.get("data") or {}
            if not isinstance(data, dict):
                data = {}
            main_conversation = not event.get("agentId")
            in_window = since_timestamp is None or (
                timestamp is not None and timestamp >= since_timestamp
            )

            if event_type == "tool.execution_start":
                nested_call = data.get("parentToolCallId") or event.get("parentToolCallId")
                if not main_conversation or nested_call:
                    continue
                if since_timestamp is not None and timestamp is None:
                    control["missing_window_timestamps"] += 1
                    continue
                if not in_window:
                    continue
                control["main_tool_calls"] += 1
                category, missing_metadata = classify_tool_call(data)
                control[category] += 1
                bookkeeping_category = bookkeeping_call_category(data, target_outputs)
                if bookkeeping_category:
                    control["bookkeeping_calls"] += 1
                    categories = control["bookkeeping_categories"]
                    categories[bookkeeping_category] = (
                        categories.get(bookkeeping_category, 0) + 1
                    )
                if missing_metadata:
                    control["missing_call_metadata"] += 1

            if event_type == "assistant.turn_start" and main_conversation:
                active_turn_start = timestamp if in_window else None
            elif event_type == "assistant.turn_end" and main_conversation and active_turn_start and timestamp:
                active_seconds += max(0.0, (timestamp - active_turn_start).total_seconds())
                active_turn_start = None
            elif (
                event_type == "session.usage_checkpoint"
                and main_conversation
                and (since_timestamp is None or timestamp is not None)
            ):
                raw_checkpoint_units = data.get("totalNanoAiu")
                try:
                    checkpoint_units = (
                        int(raw_checkpoint_units) / 1_000_000_000
                        if raw_checkpoint_units is not None
                        else None
                    )
                except (TypeError, ValueError):
                    checkpoint_units = None
                if since_timestamp is None:
                    latest_ai_units = checkpoint_units
                elif timestamp <= since_timestamp:
                    baseline_ai_units = checkpoint_units
                else:
                    window_ai_units = checkpoint_units
            elif event_type == "subagent.started" and in_window:
                delegate_runs += 1
            elif event_type == "session.compaction_complete" and main_conversation and in_window:
                compactions += 1
            elif event_type == "session.shutdown" and main_conversation:
                shutdown = data

    if since_timestamp is not None:
        has_events_since = last_timestamp is not None and last_timestamp >= since_timestamp
        wall_seconds = max(0.0, (last_timestamp - since_timestamp).total_seconds()) if has_events_since else None
        ai_units = (
            window_ai_units - baseline_ai_units
            if baseline_ai_units is not None and window_ai_units is not None
            else None
        )
    else:
        wall_seconds = (
            max(0.0, (last_timestamp - first_timestamp).total_seconds())
            if first_timestamp and last_timestamp
            else 0.0
        )
        ai_units = latest_ai_units
    return wall_seconds, active_seconds, ai_units, delegate_runs, compactions, shutdown, control


def format_duration(seconds):
    total_minutes = int(seconds // 60)
    hours, minutes = divmod(total_minutes, 60)
    if hours:
        return f"{hours}h {minutes:02d}m"
    return f"{minutes}m"


def print_detail(shutdown):
    if not isinstance(shutdown, dict):
        return

    models = []
    for name, metrics in (shutdown.get("modelMetrics") or {}).items():
        if isinstance(metrics, dict):
            try:
                units = int(metrics.get("totalNanoAiu") or 0) / 1_000_000_000
            except (TypeError, ValueError):
                continue
            models.append((name, units))
    agents = {}
    for agent_id, metrics in (shutdown.get("agentMetrics") or {}).items():
        if not isinstance(metrics, dict):
            continue
        name = "main" if agent_id == "main" else (metrics.get("agentName") or "").split("--")[-1]
        if not name:
            name = "unknown"
        try:
            units = int(metrics.get("totalNanoAiu") or 0) / 1_000_000_000
        except (TypeError, ValueError):
            continue
        agents[name] = agents.get(name, 0.0) + units

    for heading, entries in (
        ("models", sorted(models, key=lambda item: item[1], reverse=True)[:5]),
        ("agents", sorted(agents.items(), key=lambda item: item[1], reverse=True)[:5]),
    ):
        if entries:
            print(f"  {heading}: " + ", ".join(f"{name} {units:,.0f}" for name, units in entries))


def interval_accounting(path):
    """Charge all elapsed time except positively evidenced pauses on a work clock."""
    ledger = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(ledger, dict) or ledger.get("clock") not in ("work", "wall"):
        raise ValueError("declare clock as work or wall")
    start, end = (parse_timestamp(ledger.get(key)) for key in ("start", "end"))
    if start is None or end is None or end < start:
        raise ValueError("expected an ordered accounting window")
    elapsed = (end - start).total_seconds() / 60
    previous, paused, worked = start, 0.0, 0.0
    intervals = ledger.get("intervals")
    if not isinstance(intervals, list):
        raise ValueError("expected an intervals list")
    for interval in intervals:
        if not isinstance(interval, dict):
            raise ValueError("invalid accounting interval")
        left, right = (parse_timestamp(interval.get(key)) for key in ("start", "end"))
        if left is None or right is None or not previous <= left <= right <= end:
            raise ValueError("overlapping or invalid accounting interval")
        previous = right
        minutes = (right - left).total_seconds() / 60
        if interval.get("kind") == "work":
            worked += minutes
        elif interval.get("kind") == "pause":
            name = interval.get("evidence")
            if not isinstance(name, str) or not name or interval.get("in_flight") is not False:
                raise ValueError("pause needs release evidence and no in-flight work")
            evidence = (path.parent / name).resolve()
            evidence.relative_to(path.parent.resolve())
            if hashlib.sha256(evidence.read_bytes()).hexdigest() != interval.get("sha256"):
                raise ValueError("pause evidence digest mismatch")
            paused += minutes
        else:
            raise ValueError("unknown accounting interval kind")
    return {"elapsed": elapsed, "work": worked, "paused": paused,
            "unknown": elapsed - worked - paused,
            "charged": elapsed - paused if ledger["clock"] == "work" else elapsed}


def read_beacon_target_outputs(path):
    outputs = []
    with path.open(encoding="utf-8") as stream:
        for line_number, line in enumerate(stream, start=1):
            if not line.strip():
                continue
            try:
                event = json.loads(line)
            except ValueError as error:
                raise ValueError(f"invalid JSON on line {line_number}") from error
            if not isinstance(event, dict):
                raise ValueError(f"invalid event on line {line_number}")
            if event.get("state") != "done":
                continue
            event_outputs = event.get("outputs")
            if not isinstance(event_outputs, list) or not all(
                isinstance(output, str) and output for output in event_outputs
            ):
                raise ValueError(
                    f"done event on line {line_number} has invalid outputs"
                )
            outputs.extend(event_outputs)
    return outputs


def main():
    parser = argparse.ArgumentParser()
    selection = parser.add_mutually_exclusive_group()
    selection.add_argument("--session", metavar="ID")
    selection.add_argument("--latest", action="store_true")
    parser.add_argument(
        "--root",
        type=Path,
        default=Path(os.environ.get("USERPROFILE") or Path.home()) / ".copilot" / "session-state",
    )
    parser.add_argument("--detail", action="store_true")
    parser.add_argument("--since", type=parse_since, metavar="ISO-8601")
    parser.add_argument(
        "--beacon",
        type=Path,
        help="Processing-session beacon; outputs from done events are target writes.",
    )
    parser.add_argument(
        "--target-output",
        action="append",
        default=[],
        metavar="PATH",
        help="Declared processing output path; may be supplied more than once.",
    )
    parser.add_argument(
        "--role",
        choices=("standalone", "coordinator", "processing"),
        default="standalone",
        help="Label the bookkeeping share for this session role.",
    )
    selection.add_argument("--interval-ledger", type=Path, help="Account a dated, evidenced work/wall window.")
    args = parser.parse_args()
    target_outputs = []
    if args.role == "processing":
        target_outputs.extend(args.target_output)
        if args.beacon is not None:
            try:
                target_outputs.extend(read_beacon_target_outputs(args.beacon))
            except (OSError, ValueError) as error:
                print(f"cost: invalid processing beacon — {error}")
                return 1
    if args.interval_ledger is not None:
        try:
            report = interval_accounting(args.interval_ledger)
        except (OSError, ValueError) as error:
            print(f"cost: invalid interval ledger — {error}")
            return 1
        print("minutes: " + "; ".join(f"{key} {value:g}" for key, value in report.items()))
        return 0

    root = args.root.expanduser()
    selection_error = None
    if args.session is not None:
        session_folder, selection_error = resolve_session_folder(
            root, args.session
        )
    else:
        repository_root = Path(__file__).resolve().parents[2]
        session_folder = matching_latest_session(root, repository_root)

    if session_folder is None:
        reason = selection_error or "no session folder matches this repository"
        print(f"cost: unavailable — {reason}")
        print_control_share(None, "session event log unavailable")
        print_bookkeeping_share(None, args.role, "session event log unavailable")
        return 2

    log_path = session_folder / "events.jsonl"
    if not log_path.is_file():
        print(f"cost: unavailable — event log not found for {session_folder.name}")
        print_control_share(None, "event log not found")
        print_bookkeeping_share(None, args.role, "event log not found")
        return 2

    try:
        wall, active, units, runs, compactions, shutdown, control = read_cost(
            log_path, args.since, target_outputs
        )
    except OSError:
        print(f"cost: unavailable — event log could not be read for {session_folder.name}")
        print_control_share(None, "event log could not be read")
        print_bookkeeping_share(None, args.role, "event log could not be read")
        return 2

    since_suffix = f" (since {args.since})" if args.since else ""
    if args.since and wall is None:
        print(f"cost: unavailable — no events since {args.since}")
        print_control_share(control)
        print_bookkeeping_share(control, args.role)
        return 2

    ai_unit_summary = (
        f"{units:,.0f} AI units"
        if units is not None
        else (
            "AI units unavailable (insufficient usage checkpoints for requested interval)"
            if args.since
            else "AI units unavailable (no usable usage checkpoints in the event log)"
        )
    )
    print(
        f"cost: {format_duration(wall)} wall, {format_duration(active)} active, "
        f"{ai_unit_summary}, {runs:,} delegate runs, {compactions:,} compactions"
        f"{since_suffix}"
    )
    print_control_share(control)
    print_bookkeeping_share(control, args.role)
    if args.detail:
        print_detail(shutdown)
    return 0


if __name__ == "__main__":
    sys.exit(main())
