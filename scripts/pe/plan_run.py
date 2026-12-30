#!/usr/bin/env python3
"""Check plan intake, concurrent writes, and the next ready steps."""

from __future__ import annotations

import argparse
import hashlib
import importlib.util
import json
import math
import os
import re
import subprocess
import sys
import tempfile
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from functools import lru_cache
from pathlib import Path
from typing import Any, Sequence

import yaml

from plan_lint import (
    BLOCKER_HEADERS,
    DELIVERABLE_HEADERS,
    LIMITS,
    _contract_items,
    _contract_path,
    concurrent_session_numbers,
    frontmatter_parts,
    host_delegate_limit,
    lint_file,
    matching_table,
    merged_work_item_metadata,
    needs_references,
    normalized_cell,
    plan_concurrency_lane_limit,
    plan_opportunities,
    plan_session_rows,
    repository_root as _repository_root,
    resource_envelope,
    subsection_after_heading,
    step_table_from_plan,
    table_column,
    writes_for_step,
    writes_overlap,
)
from size_budget import budget_for, measure


@lru_cache(maxsize=1)
def repository_root() -> Path:
    return _repository_root()


BACKGROUND_RE = re.compile(r"\s*·\s*background\s*~\s*(\d+(?:\.\d+)?)\s*min\s*$", re.IGNORECASE)
ESTIMATE_RE = re.compile(r"\s*(\d+(?:\.\d+)?)\s*min\s*·\s*(\d+(?:\.\d+)?)\s*AIU\s*", re.IGNORECASE)
PRIORITY_RE = re.compile(
    r"\s*(high|medium|low)\s*·\s*(low|medium|high)\s+risk\s*", re.IGNORECASE
)
LANE_LIMIT = 2
LEDGER_LINT_CHECKS = frozenset({"history-entry-size", "judgement-limit"})


@dataclass(frozen=True)
class PlanStep:
    step_id: str
    line: int
    mechanism: str
    needs: str
    done_when: str
    state: str
    session: str
    priority: str
    estimate_minutes: float | None
    background_minutes: float | None
    writes: frozenset[str]

    @property
    def is_background(self) -> bool:
        return self.background_minutes is not None

    @property
    def required_minutes(self) -> float:
        durations = [
            duration
            for duration in (self.estimate_minutes, self.background_minutes)
            if duration is not None
        ]
        return max(durations, default=0)


@dataclass(frozen=True)
class Plan:
    path: Path
    metadata: dict[str, Any]
    steps: tuple[PlanStep, ...]


WriterSnapshot = tuple[
    str, str, str, tuple[tuple[str, str | None], ...], set[str], set[str]
]


@dataclass(frozen=True)
class Deliverable:
    name: str
    session: int
    producers: tuple[str, ...]
    outputs: tuple[str, ...]
    acceptance: tuple[str, ...]
    evidence: tuple[str, ...]


BEACON_STATES = frozenset(
    {"started", "done", "blocked", "open-item", "decision", "ack", "end"}
)
BEACON_FIELDS = frozenset(
    {"at", "session", "unit", "state", "outputs", "check", "note", "ack_of"}
)


def _bounded_wait(value: str) -> int:
    seconds = int(value)
    if seconds < 0 or seconds > 600:
        raise argparse.ArgumentTypeError("wait must be between 0 and 600 seconds")
    return seconds


def read_beacon(path: Path) -> tuple[list[dict[str, Any]], list[str]]:
    events: list[dict[str, Any]] = []
    problems: list[str] = []
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except (OSError, UnicodeError) as error:
        return events, [f"cannot read beacon: {error}"]

    for line_number, line in enumerate(lines, start=1):
        try:
            event = json.loads(line)
        except (TypeError, ValueError):
            problems.append(f"line {line_number}: invalid JSON")
            continue
        if not isinstance(event, dict):
            problems.append(f"line {line_number}: event must be an object")
            continue
        missing = BEACON_FIELDS.difference(event)
        if missing:
            problems.append(
                f"line {line_number}: missing fields {', '.join(sorted(missing))}"
            )
            continue
        timestamp = event.get("at")
        if not isinstance(timestamp, str):
            problems.append(f"line {line_number}: at must be an ISO-8601 string")
            continue
        try:
            parsed_at = datetime.fromisoformat(timestamp.replace("Z", "+00:00"))
        except ValueError:
            parsed_at = None
        if parsed_at is None or parsed_at.tzinfo is None:
            problems.append(f"line {line_number}: at must include an ISO-8601 offset")
            continue
        if not isinstance(event.get("session"), int) or event["session"] < 0:
            problems.append(f"line {line_number}: session must be a non-negative integer")
            continue
        if not isinstance(event.get("unit"), str) or not event["unit"]:
            problems.append(f"line {line_number}: unit must be a non-empty string")
            continue
        if event.get("state") not in BEACON_STATES:
            problems.append(f"line {line_number}: invalid state {event.get('state')!r}")
            continue
        if not isinstance(event.get("outputs"), list) or not all(
            isinstance(output, str) for output in event["outputs"]
        ):
            problems.append(f"line {line_number}: outputs must be a string array")
            continue
        if event.get("check") is not None and not isinstance(event.get("check"), str):
            problems.append(f"line {line_number}: check must be a string or null")
            continue
        if event.get("note") is not None and not isinstance(event.get("note"), str):
            problems.append(f"line {line_number}: note must be a string or null")
            continue
        ack_of = event.get("ack_of")
        if ack_of is not None and not isinstance(ack_of, str):
            problems.append(f"line {line_number}: ack_of must be a string or null")
            continue
        if event["state"] == "ack":
            if not isinstance(ack_of, str) or not ack_of:
                problems.append(f"line {line_number}: ack events require ack_of")
                continue
        events.append(event)
    return events, problems


def _beacon_add(args: argparse.Namespace) -> int:
    event = {
        "at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "session": args.session,
        "unit": args.unit,
        "state": args.state,
        "outputs": args.outputs,
        "check": args.check,
        "note": args.note,
        "ack_of": args.ack_of,
    }
    if args.state == "ack" and not args.ack_of:
        print("beacon: ack events require --ack-of")
        return 2
    if args.state != "ack" and args.ack_of is not None:
        print("beacon: --ack-of is valid only with --state ack")
        return 2
    try:
        args.path.parent.mkdir(parents=True, exist_ok=True)
        with args.path.open("a", encoding="utf-8", newline="") as stream:
            stream.write(json.dumps(event, ensure_ascii=False) + "\n")
    except OSError as error:
        print(f"beacon: cannot append event — {error}")
        return 1
    print(f"beacon: appended {args.state} for session {args.session} ({args.unit})")
    return 0


def _beacon_check(path: Path) -> int:
    events, problems = read_beacon(path)
    for problem in problems:
        print(f"{path}: {problem}")
    if problems:
        print(f"beacon: fail — {len(problems)} invalid event(s)")
        return 1
    print(f"beacon: pass — {len(events)} valid event(s)")
    return 0


def _watch_snapshot(
    work_item: Path,
    *,
    now: datetime | None = None,
    stale_after_minutes: float = 20,
    expected_commands: Sequence[str] = (),
) -> tuple[list[str], int]:
    run_root = work_item / "asset" / "run"
    current_time = now or datetime.now(timezone.utc)
    lines: list[str] = []
    failures = 0
    acknowledged: set[str] = set()
    ended_sessions: list[bool] = []
    for path in sorted(run_root.glob("session-*.beacon.jsonl")):
        events, problems = read_beacon(path)
        if not events:
            invalid_note = f"; {len(problems)} invalid line(s)" if problems else ""
            lines.append(
                f"{path.name}: no valid events; unit unknown; staleness unknown{invalid_note}"
            )
            if problems:
                failures += 1
            continue
        latest = events[-1]
        stamp = datetime.fromisoformat(latest["at"].replace("Z", "+00:00")).astimezone(
            timezone.utc
        )
        age_minutes = max(0.0, (current_time - stamp).total_seconds() / 60)
        ended = latest["state"] == "end"
        stale = not ended and age_minutes > stale_after_minutes
        open_items = [
            event["unit"] for event in events if event["state"] == "open-item"
        ]
        acknowledged.update(
            event["ack_of"] for event in events if event["state"] == "ack"
        )
        staleness = (
            "n/a (ended)"
            if ended
            else f"{age_minutes:.1f}m ({'stale' if stale else 'fresh'})"
        )
        lines.append(
            f"session {latest['session']}: {'ended' if ended else latest['state']}; "
            f"unit {latest['unit']}; "
            f"staleness {staleness}; "
            f"open items {', '.join(open_items) if open_items else 'none'}"
            + (f"; {len(problems)} invalid line(s)" if problems else "")
        )
        if stale or problems:
            failures += 1
        ended_sessions.append(ended)
    missing = [command for command in expected_commands if command not in acknowledged]
    if missing and ended_sessions and all(ended_sessions):
        lines.append(
            f"late instructions after end (need a new brief revision, not acceptance): "
            f"{', '.join(missing)}"
        )
        failures += 1
    lines.append(f"missing acks: {', '.join(missing) if missing else 'none'}")
    return lines, failures


def _watch_command(args: argparse.Namespace) -> int:
    reports, failures = _watch_snapshot(
        args.work_item,
        stale_after_minutes=args.stale_after_minutes,
        expected_commands=args.command_id,
    )
    for report in reports:
        print(report)
    if args.wait:
        time.sleep(args.wait)
        reports, failures = _watch_snapshot(
            args.work_item,
            stale_after_minutes=args.stale_after_minutes,
            expected_commands=args.command_id,
        )
        for report in reports:
            print(report)
    return 1 if failures else 0


def parse_args(argv: Sequence[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Check work-item plan intake, overlapping writes, and ready steps."
    )
    commands = parser.add_subparsers(dest="command", required=True)

    overlap = commands.add_parser("overlap", help="Find pending cross-plan write overlaps.")
    overlap.add_argument("plan", type=Path)
    overlap.add_argument("--root", type=Path, default=repository_root())

    dependents = commands.add_parser(
        "dependents", help="Report plans that depend on this plan; read-only."
    )
    dependents.add_argument("plan", type=Path)
    dependents.add_argument("--root", type=Path, default=repository_root())

    intake = commands.add_parser("intake", help="Run lint, overlap, and drift checks.")
    intake.add_argument("plan", type=Path)
    intake.add_argument("--session", type=int)

    preflight = commands.add_parser("preflight", help="Check plan preconditions and size.")
    preflight.add_argument("plan", type=Path)
    preflight_mode = preflight.add_mutually_exclusive_group(required=True)
    preflight_mode.add_argument("--session", type=int)
    preflight_mode.add_argument("--promote", action="store_true")

    board = commands.add_parser("board", help="Report every session's current launch state.")
    board.add_argument("work_item", type=Path)

    writers = commands.add_parser("writers", help="Check for concurrent repository writers.")
    writers.add_argument(
        "--seconds",
        type=float,
        help="Wait this long between snapshots instead of comparing with the session's previous snapshot.",
    )
    writers.add_argument("--plan", type=Path,
                         help="Plan whose concurrent sibling sessions' declared writes and ledger don't count.")
    writers.add_argument("--session", type=int, help="This session's number in --plan.")

    next_steps = commands.add_parser("next", help="List ready pending steps in rule order.")
    next_steps.add_argument("plan", type=Path)
    next_steps.add_argument("--minutes-left", type=float,
                            help="Dispatch headroom before the hard cap, after stabilization reserve; not target time left.")
    next_steps.add_argument("--session", type=int)
    next_steps.add_argument("--as-of", type=_zoned_clock, default=None,
                            help="Fixed zoned clock for declared opportunity windows (default: now).")
    resources = commands.add_parser("resources", help="Report cumulative target/cap headroom without executing work.")
    resources.add_argument("plan", type=Path)
    resources.add_argument("--elapsed-minutes", type=float, required=True,
                           help="Cumulative observed session minutes.")
    resources.add_argument("--used-ai-units", type=lambda s: None if s.casefold() == "unknown" else float(s),
                           required=True, help="Cumulative observed session AI units, or unknown.")
    resources.add_argument("--next-unit-minutes", type=float)
    resources.add_argument("--next-unit-ai-units", type=float)
    resources.add_argument("--stabilization-minutes", type=float,
                           help="Measured cost to stabilize safely, when known.")
    resources.add_argument("--stabilization-ai-units", type=float,
                           help="Measured AI-unit cost to stabilize safely, when known.")
    resources.add_argument("--forecast-minutes", type=float,
                           help="Expected cumulative session minutes, including remaining work.")
    resources.add_argument("--forecast-ai-units", type=float,
                           help="Expected cumulative session AI units, including remaining work.")
    resources.add_argument("--estimated-minutes", type=float,
                           help="Estimated cumulative minutes for completed/in-flight work.")
    resources.add_argument("--estimated-ai-units", type=float,
                           help="Estimated cumulative AI units for completed/in-flight work.")
    outputs = commands.add_parser("outputs", help="Report or record this session's changed outputs.")
    outputs.add_argument("plan", type=Path)
    outputs.add_argument("--session", type=int, required=True)
    outputs.add_argument("--write", type=Path, help="Write the hash-bound output manifest.")

    handoff = commands.add_parser("handoff", help="Check outputs and the next session's intake.")
    handoff.add_argument("plan", type=Path)
    handoff.add_argument("--session", type=int, required=True)

    beacon = commands.add_parser("beacon", help="Append or validate processing-session events.")
    beacon_commands = beacon.add_subparsers(dest="beacon_command", required=True)
    beacon_add = beacon_commands.add_parser("add", help="Append one JSONL beacon event.")
    beacon_add.add_argument("path", type=Path)
    beacon_add.add_argument("--session", type=int, required=True)
    beacon_add.add_argument("--unit", required=True)
    beacon_add.add_argument("--state", choices=sorted(BEACON_STATES), required=True)
    beacon_add.add_argument("--outputs", nargs="*", default=[])
    beacon_add.add_argument("--check", default="")
    beacon_add.add_argument("--note", default="")
    beacon_add.add_argument("--ack-of")
    beacon_check = beacon_commands.add_parser("check", help="Validate a JSONL beacon.")
    beacon_check.add_argument("path", type=Path)

    watch = commands.add_parser("watch", help="Display processing-session beacon status.")
    watch.add_argument("work_item", type=Path)
    watch.add_argument("--wait", type=_bounded_wait, default=0)
    watch.add_argument("--stale-after-minutes", type=float, default=20)
    watch.add_argument("--command-id", action="append", default=[])
    return parser.parse_args(list(argv))


def _cell(value: str) -> str:
    return re.sub(r"[*_`]", "", value).strip()


def _state(value: str) -> str:
    folded = _cell(value).casefold()
    if "todo" in folded or "pending" in folded:
        return "pending"
    if "done" in folded or "complete" in folded or "completed" in folded:
        return "done"
    if "progress" in folded:
        return "active"
    return folded


def load_plan(path: Path) -> Plan:
    path = path.resolve(strict=False)
    text = path.read_text(encoding="utf-8")
    fm_lines, _, _ = frontmatter_parts(text)
    if fm_lines is None:
        raise ValueError(f"{path}: missing or unclosed YAML frontmatter")
    frontmatter = yaml.safe_load("\n".join(fm_lines))
    if not isinstance(frontmatter, dict):
        raise ValueError(f"{path}: frontmatter must be a YAML mapping")
    metadata, _, _ = merged_work_item_metadata(text, str(path), frontmatter)

    table = step_table_from_plan(path)
    if table is None:
        raise ValueError(f"{path}: no Steps table with the required columns")
    header, rows = table
    columns = {
        name: table_column(header, name)
        for name in (
            "Step",
            "Mechanism",
            "Needs",
            "Done when",
            "State",
            "Session",
            "Priority",
            "Estimate",
        )
    }
    steps: list[PlanStep] = []
    for line, cells in rows:
        value = lambda column: (
            cells[column].strip()
            if column is not None and column < len(cells)
            else ""
        )
        mechanism = _cell(value(columns["Mechanism"]))
        estimate = ESTIMATE_RE.fullmatch(value(columns["Estimate"]))
        background = BACKGROUND_RE.search(mechanism)
        steps.append(
            PlanStep(
                step_id=_cell(value(columns["Step"])).casefold(),
                line=line,
                mechanism=mechanism,
                needs=value(columns["Needs"]),
                done_when=value(columns["Done when"]),
                state=_state(value(columns["State"])),
                session=value(columns["Session"]).strip(),
                priority=value(columns["Priority"]),
                estimate_minutes=float(estimate.group(1)) if estimate else None,
                background_minutes=float(background.group(1)) if background else None,
                writes=frozenset(_step_writes(" ".join(cells), path)),
            )
        )
    return Plan(path, metadata, tuple(steps))


def _resolve_frontmatter_path(value: Any, plan_path: Path) -> str | None:
    if not isinstance(value, str) or not value.strip():
        return None
    token = value.strip().split("#", 1)[0].strip().strip("`'\"")
    if not token:
        return None
    candidate = Path(token)
    if token.startswith(("./", "../")) or "/" not in token:
        candidate = plan_path.parent / candidate
    else:
        candidate = repository_root() / candidate
    return str(candidate.resolve(strict=False)).casefold()


def _step_by_id(plan: Plan) -> dict[str, PlanStep]:
    return {step.step_id: step for step in plan.steps}


def _pending(step: PlanStep) -> bool:
    return step.state == "pending"


def _done(step: PlanStep) -> bool:
    return step.state == "done"


def _active(step: PlanStep) -> bool:
    return step.state == "active"


def _pending_writes(plan: Plan) -> set[str]:
    return {
        path
        for step in plan.steps
        if _pending(step)
        for path in step.writes
    }


def _step_writes(step_text: str, plan_path: Path) -> set[str]:
    """Use the shared predicate while applying its documented path anchors."""
    resolved: set[str] = set()
    for inline in re.findall(r"`([^`\n]+)`", step_text):
        for raw_token in inline.strip().split():
            token = raw_token.strip().strip(",;:()[]{}<>\"'")
            if (
                not token
                or not writes_for_step(f"`{token}`", plan_path)
            ):
                continue
            trailing_directory = token.endswith("/")
            candidate = Path(token)
            if not candidate.is_absolute() and (
                token.startswith(("./", "../")) or "/" not in token
            ):
                candidate = plan_path.parent / candidate
            elif not candidate.is_absolute():
                candidate = repository_root() / candidate
            path = str(candidate.resolve(strict=False)).casefold()
            resolved.add(path + ("/" if trailing_directory else ""))
    return resolved


def _cross_needs_name(plan: Plan, other_path: Path) -> bool:
    for step in plan.steps:
        if not _pending(step):
            continue
        _, references = needs_references(step.needs, plan.path)
        if any(path.resolve(strict=False) == other_path.resolve(strict=False) for path, _ in references):
            return True
    return False


def _overlap_decision(plan: Plan, other_path: Path) -> tuple[bool, set[str]]:
    entries = plan.metadata.get("decisions")
    if not isinstance(entries, list):
        entries = plan.metadata.get("decision_log", plan.metadata.get("decision_register", []))
    if not isinstance(entries, list):
        return False, set()

    names = {
        other_path.name.casefold(),
        other_path.stem.casefold(),
        str(other_path.resolve(strict=False)).replace("\\", "/").casefold(),
    }
    try:
        names.add(other_path.resolve(strict=False).relative_to(repository_root()).as_posix().casefold())
    except ValueError:
        pass
    coordinated_rows: set[str] = set()
    for entry in entries:
        if not isinstance(entry, dict):
            continue
        status = str(entry.get("status", entry.get("state", ""))).casefold()
        if status != "active":
            continue
        text = str(entry.get("decision", "")).replace("\\", "/").casefold()
        if any(name and name in text for name in names):
            if "overlap_rows" not in entry:
                return True, set()
            rows = entry["overlap_rows"]
            if not isinstance(rows, list) or not rows or not all(
                isinstance(row, str) and row in _step_by_id(plan) for row in rows
            ):
                raise ValueError("overlap_rows must list existing step ids")
            coordinated_rows.update(rows)
    return False, coordinated_rows


def _is_actionable(plan: Plan) -> bool:
    return str(plan.metadata.get("status", "")).strip().casefold().replace("_", "-") in {
        "actionable",
        "in-progress",
    }


def _plans_under(root: Path) -> list[Path]:
    root = root.resolve(strict=False)
    found: list[Path] = []
    for current, directories, files in os.walk(root):
        directories[:] = sorted(
            directory
            for directory in directories
            if directory.casefold() not in {
                ".git", ".venv", "asset", "bin", "obj", "node_modules"
            }
        )
        found.extend(Path(current) / name for name in files if name.endswith(".plan.md"))
    return sorted(found, key=lambda path: str(path).casefold())


def _overlaps(plan: Plan, root: Path) -> list[tuple[Path, str, str, bool]]:
    reconciled = _reconciled_inputs(plan)
    conflicts: set[tuple[Path, str, str, bool]] = set()
    for other_path in _plans_under(root):
        if other_path.resolve(strict=False) == plan.path:
            continue
        try:
            other = load_plan(other_path)
        except (OSError, UnicodeError, ValueError, yaml.YAMLError):
            continue
        if not _is_actionable(other):
            continue
        ordered, coordinated_rows = _overlap_decision(plan, other.path)
        if _cross_needs_name(plan, other.path) or ordered:
            continue
        other_writes = _pending_writes(other)
        for step in plan.steps:
            if not _pending(step):
                continue
            for left in step.writes:
                for right in other_writes:
                    if writes_overlap(left, right):
                        path = max((left, right), key=lambda p: len(p.rstrip("/")))
                        coordinated = (step.step_id in coordinated_rows and not path.endswith("/")
                                       and reconciled.get(path) == step.step_id)
                        conflicts.add((other.path, path, step.step_id, coordinated))
    return sorted(conflicts)


def _git(root: Path, *arguments: str) -> str:
    result = subprocess.run(
        ["git", *arguments],
        cwd=root,
        text=True,
        encoding="utf-8",
        errors="replace",
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        check=False,
    )
    if result.returncode:
        detail = result.stderr.strip() or result.stdout.strip() or f"exit {result.returncode}"
        raise RuntimeError(f"git {' '.join(arguments)} failed: {detail}")
    return result.stdout


def _git_root(plan_path: Path) -> Path:
    output = _git(plan_path.parent, "rev-parse", "--show-toplevel").strip()
    if not output:
        raise RuntimeError(f"{plan_path}: git returned no worktree root")
    return Path(output).resolve(strict=False)


def _verified_commit(plan: Plan) -> str:
    verified_commit = plan.metadata.get("verified_commit")
    if not isinstance(verified_commit, str) or not verified_commit.strip():
        raise ValueError(f"{plan.path}: frontmatter verified_commit is missing")
    baseline = verified_commit.strip()
    if baseline.endswith("+dirty"):
        baseline = baseline.removesuffix("+dirty").strip()
    if not baseline:
        raise ValueError(f"{plan.path}: frontmatter verified_commit has no commit")
    return baseline


def _changed_paths(plan: Plan, git_root: Path) -> set[str]:
    baseline = _verified_commit(plan)
    tracked = _git(git_root, "diff", "--name-only", baseline)
    untracked = _git(git_root, "ls-files", "--others", "--exclude-standard")
    changed: set[str] = set()
    for relative in (*tracked.splitlines(), *untracked.splitlines()):
        if relative.strip():
            changed.add(str((git_root / relative).resolve(strict=False)).casefold())
    return changed


def _fingerprinted_paths(plan: Plan, git_root: Path) -> set[str]:
    """Recognize exact reviewed dirty inputs, never a blanket dirty-tree exemption."""
    fingerprint = plan.metadata.get("verification_fingerprint")
    if fingerprint is None or isinstance(fingerprint, str):
        return set()
    if not isinstance(fingerprint, dict) or set(fingerprint) != {"manifest", "sha256"}:
        raise ValueError("verification_fingerprint requires manifest and sha256")
    if not isinstance(fingerprint["manifest"], str) or not isinstance(fingerprint["sha256"], str):
        raise ValueError("verification fingerprint manifest and sha256 must be strings")
    manifest = (plan.path.parent / fingerprint["manifest"]).resolve()
    manifest.relative_to(git_root.resolve())
    data = manifest.read_bytes()
    if hashlib.sha256(data).hexdigest() != fingerprint["sha256"]:
        raise ValueError("verification fingerprint manifest digest mismatch")
    entries = json.loads(data)
    if not isinstance(entries, dict):
        raise ValueError("verification fingerprint manifest must map paths to SHA-256 digests")
    verified = set()
    for relative, expected in entries.items():
        path = (git_root / relative).resolve()
        path.relative_to(git_root.resolve())
        if expected is None:
            if not path.exists():
                verified.add(str(path).casefold())
            continue
        if not isinstance(expected, str) or not re.fullmatch(r"[0-9a-f]{64}", expected):
            raise ValueError(f"invalid baseline digest: {relative}")
        if path.is_file() and hashlib.sha256(path.read_bytes()).hexdigest() == expected:
            verified.add(str(path).casefold())
    return verified


def _reconciled_inputs(plan: Plan) -> dict[str, str]:
    """Map shared multi-writer inputs to the row that merges their external changes."""
    entries = plan.metadata.get("reconciled_inputs")
    if entries is None:
        return {}
    if not isinstance(entries, list):
        raise ValueError("reconciled_inputs must be a list of path and row mappings")
    steps = _step_by_id(plan)
    reconciled: dict[str, str] = {}
    for entry in entries:
        if (
            not isinstance(entry, dict)
            or set(entry) != {"path", "row"}
            or not all(isinstance(entry[key], str) and entry[key].strip() for key in ("path", "row"))
        ):
            raise ValueError("reconciled_inputs entries require path and row")
        row = entry["row"].strip().strip("`").casefold()
        step = steps.get(row)
        if step is None:
            raise ValueError(f"reconciled_inputs row is not a plan step: {entry['row']}")
        path = _resolve_frontmatter_path(entry["path"], plan.path)
        if path is None or not _changed_overlap(set(step.writes), path):
            raise ValueError(
                f"reconciled_inputs path is not written by {row}: {entry['path']}"
            )
        reconciled[path] = row
    return reconciled


def _own_paths(plan: Plan, session: int | None) -> set[str]:
    own = {str(plan.path.resolve(strict=False)).casefold()}
    for key in ("source_analysis", "request"):
        path = _resolve_frontmatter_path(plan.metadata.get(key), plan.path)
        if path:
            own.add(path)
    for step in plan.steps:
        if _done(step):
            own.update(step.writes)
        elif (
            session is not None
            and _pending(step)
            and _session_number(step.session) < session
        ):
            own.update(step.writes)

    history = plan.metadata.get("execution_history")
    carried_work = session is not None and isinstance(history, list) and any(
        isinstance(entry, dict)
        and str(entry.get("session", "")) == str(session)
        and str(entry.get("outcome", "")).casefold() in {"interrupted", "blocked"}
        for entry in history
    )
    if carried_work:
        own.update(
            path
            for step in plan.steps
            if _pending(step) and step.session == str(session)
            for path in step.writes
        )
    return own


def _session_number(value: str) -> int:
    try:
        return int(value.strip())
    except (TypeError, ValueError):
        return 0


def _recorded_own_paths(plan: Plan, git_root: Path) -> set[str]:
    verified_commit = plan.metadata.get("verified_commit")
    history = plan.metadata.get("execution_history")
    if not isinstance(verified_commit, str) or not isinstance(history, list):
        return set()

    evidence: list[str] = []

    def collect(value: Any) -> None:
        if isinstance(value, str):
            evidence.append(value)
        elif isinstance(value, list):
            for item in value:
                collect(item)
        elif isinstance(value, dict):
            for item in value.values():
                collect(item)

    for entry in history:
        if isinstance(entry, dict):
            collect(entry.get("evidence"))

    if not evidence:
        return set()

    baseline = _verified_commit(plan)
    changed_paths = _changed_paths(plan, git_root)
    if not changed_paths:
        return set()

    dirty_paths = set(
        _writer_status_entries(
            _git(git_root, "status", "--porcelain", "-z", "--untracked-files=all")
        )
    )
    commits_by_path: dict[str, list[str]] = {}
    current_commit: str | None = None
    log = _git(
        git_root,
        "log",
        "--format=%H",
        "--name-only",
        f"{baseline}..HEAD",
    )
    for line in log.splitlines():
        if re.fullmatch(r"[0-9a-f]{40,64}", line):
            current_commit = line
        elif line and current_commit is not None:
            commits_by_path.setdefault(line, []).append(current_commit)

    recorded: set[str] = set()
    for changed_path in changed_paths:
        try:
            relative = Path(changed_path).resolve(strict=False).relative_to(git_root)
        except ValueError:
            continue
        relative_text = relative.as_posix()
        if relative_text.casefold() in dirty_paths:
            continue
        commits = commits_by_path.get(relative_text, [])
        if not commits:
            continue
        if all(_evidence_names_commit(evidence, commit) for commit in commits):
            recorded.add(changed_path)
    return recorded


def _recorded_output_paths(
    plan: Plan,
    git_root: Path,
    session: int | None,
) -> tuple[set[str], set[str]]:
    history = plan.metadata.get("execution_history")
    if not isinstance(history, list):
        return set(), set()

    recorded: set[str] = set()
    changed_after_recording: set[str] = set()
    latest_expected = _latest_recorded_outputs(plan, git_root, session)
    for entry in history:
        if not isinstance(entry, dict):
            continue
        if session is not None and _session_number(str(entry.get("session", ""))) > session:
            continue
        output_record = entry.get("outputs")
        if (
            isinstance(output_record, dict)
            and isinstance(output_record.get("manifest"), str)
        ):
            manifest_path = (plan.path.parent / output_record["manifest"]).resolve()
            recorded.add(str(manifest_path).casefold())

    for normalized, (path, expected) in latest_expected.items():
        if expected is None:
            if path.exists():
                changed_after_recording.add(normalized)
            else:
                recorded.add(normalized)
            continue
        if path.is_file() and hashlib.sha256(path.read_bytes()).hexdigest() == expected:
            recorded.add(normalized)
        else:
            changed_after_recording.add(normalized)
    return recorded, changed_after_recording


def _latest_recorded_outputs(
    plan: Plan,
    git_root: Path,
    session: int | None,
) -> dict[str, tuple[Path, str | None]]:
    history = plan.metadata.get("execution_history")
    if not isinstance(history, list):
        return {}

    latest_expected: dict[str, tuple[Path, str | None]] = {}
    for entry in history:
        if not isinstance(entry, dict):
            continue
        if session is not None and _session_number(str(entry.get("session", ""))) > session:
            continue
        output_record = entry.get("outputs")
        if output_record is None or output_record == {"manifest": None, "sha256": None}:
            continue
        if (
            not isinstance(output_record, dict)
            or set(output_record) != {"manifest", "sha256"}
            or not isinstance(output_record.get("manifest"), str)
            or not isinstance(output_record.get("sha256"), str)
            or not re.fullmatch(r"[0-9a-f]{64}", output_record["sha256"])
        ):
            raise ValueError("execution_history outputs requires manifest and SHA-256 digest")

        manifest_path = (plan.path.parent / output_record["manifest"]).resolve()
        manifest_path.relative_to(git_root.resolve())
        manifest_data = manifest_path.read_bytes()
        if hashlib.sha256(manifest_data).hexdigest() != output_record["sha256"]:
            raise ValueError(
                f"session output manifest digest mismatch: "
                f"{_display(str(manifest_path), git_root)}"
            )
        entries = json.loads(manifest_data)
        if not isinstance(entries, dict):
            raise ValueError(
                "session output manifest must map repository-relative paths to digests"
            )

        for relative, expected in entries.items():
            if (
                not isinstance(relative, str)
                or not relative.strip()
                or Path(relative).is_absolute()
            ):
                raise ValueError(f"invalid session output path: {relative!r}")
            path = (git_root / relative).resolve()
            path.relative_to(git_root.resolve())
            if expected is not None and (
                not isinstance(expected, str) or not re.fullmatch(r"[0-9a-f]{64}", expected)
            ):
                raise ValueError(f"invalid session output digest: {relative}")
            latest_expected[str(path).casefold()] = (path, expected)
    return latest_expected


def _changed_overlap(changed: set[str], path: str) -> bool:
    return any(writes_overlap(change, path) for change in changed)


def _with_dependents(plan: Plan, gated: set[str]) -> set[str]:
    closure = set(gated)
    pending = [step for step in plan.steps if _pending(step)]
    changed = True
    while changed:
        changed = False
        for step in pending:
            if step.step_id in closure:
                continue
            local_needs, _ = needs_references(step.needs, plan.path)
            if any(reference in closure for reference in local_needs):
                closure.add(step.step_id)
                changed = True
    return closure


def _display(path: str, root: Path) -> str:
    value = Path(path.rstrip("/"))
    try:
        text = value.relative_to(root.resolve(strict=False)).as_posix()
    except ValueError:
        text = str(value)
    return text + ("/" if path.endswith("/") else "")


def _intake(plan_path: Path, session: int | None) -> tuple[int, str]:
    try:
        plan = load_plan(plan_path)
        session_steps = (
            [
                step
                for step in plan.steps
                if _session_number(step.session) == session
            ]
            if session is not None
            else []
        )
        if session is not None and session_steps and not any(
            _pending(step) for step in session_steps
        ):
            done = sum(1 for step in session_steps if _done(step))
            later_sessions = sorted(
                {
                    _session_number(step.session)
                    for step in plan.steps
                    if _pending(step) and _session_number(step.session) > session
                }
            )
            next_session = (
                f"session {later_sessions[0]}" if later_sessions else "session none"
            )
            return (
                0,
                f"intake: complete — session {session} {done}/{len(session_steps)} "
                f"row(s) done; next {next_session}",
            )

        findings = lint_file(str(plan.path), "plan")
        errors = [finding for finding in findings if finding.severity == "error"]
        warnings = [finding for finding in findings if finding.severity != "error"]
        git_root = _git_root(plan.path)
        changed = _changed_paths(plan, git_root)
        changed.difference_update(_fingerprinted_paths(plan, git_root))
        steps_by_id = _step_by_id(plan)
        reconciling = {
            path: row
            for path, row in _reconciled_inputs(plan).items()
            if _pending(steps_by_id[row])
            and (session is None or _session_number(steps_by_id[row].session) <= session)
        }
        recorded_outputs, changed_after_recording = _recorded_output_paths(
            plan, git_root, session
        )
        if session is not None and changed_after_recording:
            for prior in range(1, session):
                entry = _latest_session_entry(plan, prior) or {}
                if entry.get("outcome") == "completed" and isinstance(entry.get("outputs"), dict):
                    accepted = _revalidated_outputs(plan, git_root, session, entry["outputs"],
                                                    changed_after_recording)
                    recorded_outputs.update(accepted)
                    changed_after_recording.difference_update(accepted)
        reconciled_changes = {
            path: row
            for path in changed
            if path not in changed_after_recording
            for reconciled_path, row in reconciling.items()
            if writes_overlap(path, reconciled_path)
        }
        changed.difference_update(reconciled_changes)
        pending_writes = _pending_writes(plan)
        own_paths = _own_paths(plan, session)
        own_paths.update(_recorded_own_paths(plan, git_root))
        own_paths.update(recorded_outputs)
        own_changes = sorted(
            _display(path, git_root)
            for path in changed
            if _changed_overlap(own_paths, path)
        )
        current_or_earlier_paths = {
            path
            for step in plan.steps
            if _pending(step)
            and session is not None
            and _session_number(step.session) <= session
            for path in step.writes
        }
        deferred_paths = {
            path
            for step in plan.steps
            if _pending(step)
            and session is not None
            and _session_number(step.session) > session
            for path in step.writes
            if not _changed_overlap(current_or_earlier_paths, path)
        }
        deferred_drift = sorted(
            _display(path, git_root)
            for path in changed
            if _changed_overlap(deferred_paths, path)
            and not _changed_overlap(own_paths, path)
        )
        unexpected_paths = {
            path
            for path in changed
            if _changed_overlap(pending_writes, path)
            and not _changed_overlap(own_paths, path)
            and not _changed_overlap(deferred_paths, path)
        }
        unexpected_paths.update(changed_after_recording)
        unexpected = sorted(_display(path, git_root) for path in unexpected_paths)
        all_overlaps = _overlaps(plan, git_root)
        current_overlaps = [item for item in all_overlaps if session is None
                            or _session_number(steps_by_id[item[2]].session) <= session]
        overlaps = [item for item in current_overlaps if not item[3]]
        gated_rows = _with_dependents(
            plan,
            {row for _, _, row, _ in overlaps} | {
                step.step_id
                for step in plan.steps
                if _pending(step)
                and (session is None or _session_number(step.session) <= session)
                and any(_changed_overlap(unexpected_paths, write) for write in step.writes)
            },
        ) if unexpected_paths or overlaps else set()
        error_ids = sorted({finding.check_id for finding in errors})
        ledger_only = bool(error_ids) and set(error_ids) <= LEDGER_LINT_CHECKS
        problems: list[str] = []
        if errors:
            problems.append(f"lint {len(errors)} error(s)")
        if overlaps:
            problems.append(f"overlap {len(overlaps)}")
        if unexpected:
            problems.append(f"drift {len(unexpected)}")
        status = "fail" if problems else "pass"
        details = [
            f"lint {len(errors)} error(s) [{', '.join(error_ids)}], {len(warnings)} warning(s)",
            f"overlap {len(overlaps)}",
            f"drift {len(unexpected)}",
            f"own {len(own_changes)} file(s)",
        ]
        if unexpected:
            details.append(f"unexpected: {', '.join(unexpected)}")
        for peer, path, row, coordinated in current_overlaps:
            label = "serialized write" if coordinated else "overlap"
            details.append(f"{label}: {_display(path, git_root)} with {peer.name} at {row}; "
                           "obtain an uncontested window and reread before writing")
        if len(all_overlaps) > len(current_overlaps):
            details.append(f"deferred overlap {len(all_overlaps) - len(current_overlaps)}: recheck at the owning session")
        if unexpected_paths or overlaps:
            details.append(
                "gated rows: "
                + (
                    ", ".join(step.step_id for step in plan.steps if step.step_id in gated_rows)
                    or "none"
                )
            )
            independent = [
                step.step_id
                for step in plan.steps
                if _pending(step)
                and step.step_id not in gated_rows
                and (session is None or _session_number(step.session) == session)
            ]
            details.append(f"independent rows: {', '.join(independent) or 'none'}")
        if reconciled_changes:
            details.append(
                "reconcile: "
                + ", ".join(
                    f"{_display(path, git_root)} at {row}"
                    for path, row in sorted(reconciled_changes.items())
                )
            )
        if ledger_only:
            details.append(
                f"ledger lint: {', '.join(error_ids)} — affects no row; "
                "compact the execution entry, then rerun intake"
            )
        if own_changes:
            details.append(f"own changes: {', '.join(own_changes)}")
        if changed_after_recording:
            details.append(
                "changed after recording: "
                + ", ".join(
                    _display(path, git_root)
                    for path in sorted(changed_after_recording)
                )
            )
        if deferred_drift:
            details.append(f"deferred drift {len(deferred_drift)}: {', '.join(deferred_drift)}")
        if problems:
            details.append(f"failed: {'; '.join(problems)}")
        line = (
            f"intake: {status} — {details[0]}; {details[1]}; {details[2]}; "
            f"{details[3]}"
        )
        return (1 if problems else 0), "\n".join([line, *details[4:]])
    except (OSError, UnicodeError, ValueError, RuntimeError, yaml.YAMLError) as error:
        return 1, f"intake: fail — {error}"


def _latest_session_entry(plan: Plan, session: int) -> dict[str, Any] | None:
    history = plan.metadata.get("execution_history")
    return next(
        (
            item
            for item in reversed(history)
            if isinstance(item, dict)
            and str(item.get("session", "")) == str(session)
        ),
        None,
    ) if isinstance(history, list) else None


def _pinning_entry(plan: Plan, session: int, manifest_text: str) -> str | None:
    current = _latest_session_entry(plan, session)
    history = plan.metadata.get("execution_history")
    for entry in history if isinstance(history, list) else []:
        if entry is current or not isinstance(entry, dict):
            continue
        record = entry.get("outputs")
        if not isinstance(record, dict) or not isinstance(record.get("manifest"), str):
            continue
        pinned = (plan.path.parent / record["manifest"]).resolve(strict=False)
        if str(pinned).casefold() == manifest_text:
            return str(entry.get("execution_id") or "unnamed")
    return None


def _session_start_timestamp(plan: Plan, session: int) -> tuple[str, float]:
    entry = _latest_session_entry(plan, session)
    started_at = entry.get("started_at") if isinstance(entry, dict) else None
    if not isinstance(started_at, str) or not started_at.strip():
        raise ValueError(f"session {session} execution entry needs started_at")
    try:
        parsed = datetime.fromisoformat(started_at)
    except ValueError as error:
        raise ValueError(f"session {session} started_at is not ISO-8601: {started_at}") from error
    if parsed.tzinfo is None:
        raise ValueError(f"session {session} started_at must include a timezone")
    return started_at, parsed.timestamp()


def _sibling_plan_paths(plan: Plan, work_item_root: Path) -> set[str]:
    """Return files another plan in the work item owns: its plan, analysis and declared writes."""
    plan_path_text = str(plan.path.resolve(strict=False)).casefold()
    own_inputs = {
        path
        for key in ("source_analysis", "request")
        if (path := _resolve_frontmatter_path(plan.metadata.get(key), plan.path))
    }
    sibling_paths: set[str] = set()
    for other_path in _plans_under(work_item_root):
        other_text = str(other_path.resolve(strict=False)).casefold()
        if other_text == plan_path_text:
            continue
        sibling_paths.add(other_text)
        try:
            other = load_plan(other_path)
        except (OSError, UnicodeError, ValueError, yaml.YAMLError):
            continue
        analysis = _resolve_frontmatter_path(other.metadata.get("source_analysis"), other.path)
        if analysis:
            sibling_paths.add(analysis)
        sibling_paths.update(
            write
            for step in other.steps
            for write in step.writes
            if not writes_overlap(write, plan_path_text)
        )
    return sibling_paths - own_inputs


def _outputs_report(
    plan_path: Path,
    session: int,
    write_manifest: Path | None = None,
) -> tuple[int, str]:
    try:
        plan = load_plan(plan_path)
        git_root = _git_root(plan.path)
        started_at, start_timestamp = _session_start_timestamp(plan, session)
        session_steps = [
            step for step in plan.steps if _session_number(step.session) == session
        ]
        if not session_steps:
            raise ValueError(f"session {session} has no plan rows")
        declared_writes = {
            path for step in session_steps for path in step.writes
        }
        plan_path_text = str(plan.path.resolve(strict=False)).casefold()
        work_item_root = plan.path.parent.resolve(strict=False)
        work_item_prefix = str(work_item_root).casefold() + os.sep
        candidates: set[str] = set()
        changed_paths = _changed_paths(plan, git_root)
        scan_roots = [work_item_root]
        scan_roots.extend(
            Path(write)
            for write in declared_writes
            if Path(write).is_dir()
        )
        for root in scan_roots:
            changed_paths.update(
                str(path.resolve(strict=False)).casefold()
                for path in root.rglob("*")
                if path.is_file()
                and not any(part.casefold() == ".git" for part in path.parts)
            )
        changed_paths.update(
            str(path.resolve(strict=False)).casefold()
            for write in declared_writes
            if (path := Path(write)).is_file()
        )
        for changed_path in changed_paths:
            in_work_item = changed_path.startswith(work_item_prefix)
            declared = changed_path == plan_path_text or any(
                writes_overlap(changed_path, write) for write in declared_writes
            )
            if not (in_work_item or declared):
                continue
            path = Path(changed_path)
            time_source = path if path.exists() else path.parent
            if time_source.exists() and time_source.stat().st_mtime >= start_timestamp:
                candidates.add(changed_path)
        sibling_paths = _sibling_plan_paths(plan, work_item_root)
        other_plans = {
            path
            for path in candidates
            if path != plan_path_text
            and not any(writes_overlap(path, write) for write in declared_writes)
            and _changed_overlap(sibling_paths, path)
        }
        candidates.difference_update(other_plans)

        manifest_path: Path | None = None
        manifest_digest: str | None = None
        if write_manifest is not None:
            manifest_path = write_manifest
            if not manifest_path.is_absolute():
                manifest_path = plan.path.parent / manifest_path
            manifest_path = manifest_path.resolve(strict=False)
            manifest_path.relative_to(git_root.resolve())
            manifest_text = str(manifest_path).casefold()
            if not any(writes_overlap(manifest_text, write) for write in declared_writes):
                raise ValueError(
                    f"output manifest is not declared in a session {session} row: "
                    f"{_display(manifest_text, git_root)}"
                )
            pinning = _pinning_entry(plan, session, manifest_text)
            if pinning is not None:
                raise ValueError(
                    f"output manifest is pinned by execution entry {pinning}: "
                    f"{_display(manifest_text, git_root)}; declare and write a new "
                    "manifest for this segment"
                )
            entries: dict[str, str | None] = {}
            for changed_path in sorted(candidates):
                if changed_path in {manifest_text, plan_path_text} or not any(
                    writes_overlap(changed_path, write) for write in declared_writes
                ):
                    continue
                path = Path(changed_path).resolve(strict=False)
                relative = path.relative_to(git_root.resolve()).as_posix()
                entries[relative] = (
                    hashlib.sha256(path.read_bytes()).hexdigest()
                    if path.is_file()
                    else None
                )
            manifest_data = (
                json.dumps(entries, indent=2, sort_keys=True) + "\n"
            ).encode("utf-8")
            manifest_path.parent.mkdir(parents=True, exist_ok=True)
            manifest_path.write_bytes(manifest_data)
            manifest_digest = hashlib.sha256(manifest_data).hexdigest()
            candidates.add(manifest_text)

        undeclared = sorted(
            _display(path, git_root)
            for path in candidates
            if path != plan_path_text
            and not any(writes_overlap(path, write) for write in declared_writes)
        )
        changed = sorted(_display(path, git_root) for path in candidates)
        lines = [
            f"outputs: {len(candidates)} changed since {started_at}; "
            f"undeclared {len(undeclared)}"
            + (f"; other plans {len(other_plans)}" if other_plans else "")
        ]
        if changed:
            lines.append(f"changed: {', '.join(changed)}")
        if undeclared:
            lines.append(f"undeclared: {', '.join(undeclared)}")
        if other_plans:
            lines.append(
                "other plans: "
                + ", ".join(sorted(_display(path, git_root) for path in other_plans))
            )
        if manifest_path is not None and manifest_digest is not None:
            lines.append(
                f"manifest: {_display(str(manifest_path), git_root)} "
                f"sha256 {manifest_digest}"
            )
        return (1 if undeclared else 0), "\n".join(lines)
    except (OSError, UnicodeError, ValueError, RuntimeError, yaml.YAMLError) as error:
        return 1, f"outputs: fail — {error}"


def _handoff_command(plan_path: Path, session: int) -> int:
    output_code, output_report = _outputs_report(plan_path, session)
    print(output_report)
    if output_report.startswith("outputs: fail"):
        return 1
    try:
        plan = load_plan(plan_path)
        next_sessions = sorted(
            {
                _session_number(step.session)
                for step in plan.steps
                if _pending(step) and _session_number(step.session) > session
            }
        )
    except (OSError, UnicodeError, ValueError, yaml.YAMLError) as error:
        print(f"handoff: fail — cannot load next session: {error}")
        return 1
    if not next_sessions:
        print("next intake: none — no later pending session")
        print(
            "dependent plans: run plan_run.py dependents <plan> and record each "
            "disposition before marking this plan done"
        )
        return output_code

    next_session = next_sessions[0]
    findings, gated = _preflight_analysis(plan, next_session)
    pending = [s for s in plan.steps if _pending(s) and _session_number(s.session) == next_session]
    state = _session_execution_state(plan, next_session, findings, gated, pending)
    print(f"handoff {plan.path.name} session {next_session}: {state}")
    for finding in findings:
        print(finding)
    intake_code, intake_report = _intake(plan_path, next_session)
    print(
        f"next intake (session {next_session}): "
        + intake_report.replace("\n", "\n  ")
    )
    return int(bool(output_code or intake_code or state in {"waiting", "owner-gated"}))


def _dependents_command(plan_path: Path, root: Path) -> int:
    try:
        producer = load_plan(plan_path)
    except (OSError, UnicodeError, ValueError, yaml.YAMLError) as error:
        print(f"dependents: unreadable {plan_path} — {error}")
        return 1

    root = root.resolve(strict=False)
    producer_status = str(producer.metadata.get("status", "")).strip().casefold()
    producer_name = producer.path.name
    edges: list[tuple[str, str, str]] = []
    linked_only: list[tuple[str, str]] = []
    unreadable: list[tuple[str, str]] = []

    for consumer_path in _plans_under(root):
        if consumer_path.resolve(strict=False) == producer.path:
            continue
        try:
            candidate_text = consumer_path.read_text(
                encoding="utf-8",
                errors="replace",
            )
            if producer_name.casefold() not in candidate_text.casefold():
                continue
            consumer = load_plan(consumer_path)
        except (OSError, UnicodeError, ValueError, yaml.YAMLError) as error:
            relative = _display(str(consumer_path), root)
            unreadable.append((relative, f"dependents: unreadable {relative} — {error}"))
            continue

        consumer_status = str(consumer.metadata.get("status", "")).strip().casefold()
        typed_edges: list[tuple[str, list[str], str | None]] = []
        preconditions = consumer.metadata.get("preconditions")
        for entry in preconditions if isinstance(preconditions, list) else []:
            if not isinstance(entry, dict):
                continue
            kind = str(entry.get("kind", "")).strip().casefold()
            if kind not in {"plan-status", "plan-runnable"}:
                continue
            prerequisite = _precondition_path(entry.get("plan"), consumer.path)
            if prerequisite != producer.path:
                continue
            raw_rows = entry.get("gates")
            rows = (
                [str(row).strip() for row in raw_rows if str(row).strip()]
                if isinstance(raw_rows, list)
                else []
            )
            label = f"precondition {entry.get('id', 'missing')}"
            try:
                proof = _precondition_failure(entry, consumer)
            except (OSError, UnicodeError, ValueError, yaml.YAMLError) as error:
                proof = f"cannot evaluate precondition: {error}"
            typed_edges.append((label, rows, proof))

        for step in consumer.steps:
            _, references = needs_references(step.needs, consumer.path)
            for prerequisite, producer_step in references:
                if prerequisite != producer.path:
                    continue
                proof = _plan_runnable_failure(producer.path)
                typed_edges.append(
                    (f"needs {step.step_id} → {producer_step}", [step.step_id], proof)
                )

        relative = _display(str(consumer.path), root)
        receiving_owner = (
            f"Session 0 of {consumer.path.name}"
            if str(consumer.metadata.get("topology", "")).strip().casefold()
            == "coordinated"
            else f"standalone executor of {consumer.path.name}"
        )
        edge_rows = {row for _, rows, _ in typed_edges for row in rows}
        consumer_text = consumer.path.read_text(encoding="utf-8")
        for label, rows, proof in typed_edges:
            if consumer_status in {"done", "superseded"}:
                disposition = "terminal (history; no edit)"
                owner = "none (terminal)"
            elif producer_status == "superseded":
                successor = producer.metadata.get("superseded_by")
                successor_path = _precondition_path(successor, producer.path)
                disposition = (
                    f"superseded → {successor}"
                    if successor_path is not None and successor_path.exists()
                    else "unresolved (no successor)"
                )
                owner = receiving_owner
            elif proof is not None and (
                proof.startswith("cannot validate plan:")
                or "cannot load plan:" in proof
                or proof.startswith("cannot evaluate precondition:")
            ):
                disposition = "unresolved"
                owner = receiving_owner
            elif proof is not None:
                disposition = "gated"
                owner = receiving_owner
            else:
                blocker_section = subsection_after_heading(
                    consumer_text, "Readiness blockers"
                )
                blocker_table = (
                    matching_table(blocker_section[1], BLOCKER_HEADERS)
                    if blocker_section
                    else None
                )
                stale_gate = False
                if blocker_table:
                    _, headers, rows_in_table = blocker_table
                    normalized_headers = [normalized_cell(header) for header in headers]
                    for _, cells in rows_in_table:
                        row = dict(zip(normalized_headers, cells))
                        if not row.get("status", "").lstrip().startswith("🟡"):
                            continue
                        blocker_text = " ".join(
                            normalized_cell(value) for value in cells
                        ).casefold()
                        if producer_name.casefold() in blocker_text or any(
                            re.search(
                                rf"(?<![\w-]){re.escape(row_id)}(?![\w-])",
                                blocker_text,
                                re.I,
                            )
                            for row_id in edge_rows
                        ):
                            stale_gate = True
                            break
                disposition = "stale-gate-candidate" if stale_gate else "satisfied"
                owner = receiving_owner

            proof_text = "pass" if proof is None else proof
            row_text = ", ".join(rows) if rows else "none"
            line = (
                f"consumer {relative} | gate {label} | rows {row_text} | "
                f"proof {proof_text} | disposition {disposition} | owner {owner}"
            )
            edges.append((relative, label, line))

        if not typed_edges and producer_name.casefold() in consumer_text.casefold():
            linked_only.append(
                (relative, f"consumer {relative} | linked-only | navigation only")
            )

    print(
        f"dependents: {producer_name} status {producer_status}; "
        f"{len(edges)} edge(s), {len(linked_only)} linked-only"
    )
    results = [
        (relative, label.casefold(), line)
        for relative, label, line in edges
    ]
    results.extend((relative, "linked-only", line) for relative, line in linked_only)
    results.extend((relative, "unreadable", line) for relative, line in unreadable)
    for _, _, line in sorted(results, key=lambda item: (item[0].casefold(), item[1])):
        print(line)
    return 1 if unreadable else 0


def _precondition_path(value: Any, plan_path: Path) -> Path | None:
    if not isinstance(value, str) or not value.strip():
        return None
    path = Path(value.strip().strip("`'\""))
    if not path.is_absolute():
        path = plan_path.parent / path
    return path.resolve(strict=False)


def _evidence_values(value: Any) -> list[str]:
    if isinstance(value, str):
        return [value]
    if isinstance(value, list):
        return [text for item in value for text in _evidence_values(item)]
    if isinstance(value, dict):
        return [text for item in value.values() for text in _evidence_values(item)]
    return []


def _evidence_names_commit(evidence: list[str], commit: str) -> bool:
    for item in evidence:
        tokens = re.findall(r"(?i)(?<![0-9a-f])[0-9a-f]{7,40}(?![0-9a-f])", item)
        if any(commit.casefold().startswith(token.casefold()) for token in tokens):
            return True
    return False


def _precondition_failure(
    entry: dict[str, Any],
    plan: Plan,
) -> str | None:
    kind = str(entry.get("kind", "")).strip().casefold()
    if kind == "git-commit":
        repo = _precondition_path(entry.get("repo"), plan.path)
        commit = str(entry.get("commit", "")).strip()
        if repo is None or not commit:
            return "repo and commit are required"
        if not repo.is_dir():
            return f"repository does not exist: {repo}"
        result = subprocess.run(
            ["git", "rev-parse", "--verify", "--quiet", f"{commit}^{{commit}}"],
            cwd=repo,
            text=True,
            encoding="utf-8",
            errors="replace",
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            check=False,
        )
        return None if result.returncode == 0 else f"commit is absent: {commit}"
    if kind == "plan-status":
        path = _precondition_path(entry.get("plan"), plan.path)
        if path is None:
            return "plan path is required"
        try:
            actual = str(load_plan(path).metadata.get("status", "")).strip().casefold()
        except (OSError, UnicodeError, ValueError, yaml.YAMLError) as error:
            return f"cannot load plan: {error}"
        expected = entry.get("status")
        expected_values = (
            {str(value).strip().casefold() for value in expected}
            if isinstance(expected, list)
            else {str(expected).strip().casefold()}
        )
        expected_values.discard("")
        if not expected_values:
            return "status is required"
        return None if actual in expected_values else (
            f"{path.name} status is {actual or 'missing'}; expected {', '.join(sorted(expected_values))}. "
            "Verify the consumed output or explicit hold; if still required, list the gated rows, "
            "resolver and release proof in Readiness blockers"
        )
    if kind == "plan-runnable":
        path = _precondition_path(entry.get("plan"), plan.path)
        if path is None:
            return "plan path is required"
        return _plan_runnable_failure(path)
    if kind == "python-module":
        module = str(entry.get("module", "")).strip()
        if not module:
            return "module is required"
        try:
            return None if importlib.util.find_spec(module) is not None else f"module is unavailable: {module}"
        except (ImportError, ModuleNotFoundError, ValueError) as error:
            return f"module is unavailable: {module} ({error})"
    if kind == "path":
        path = _precondition_path(entry.get("path"), plan.path)
        if path is None:
            return "path is required"
        return None if path.exists() else f"path does not exist: {path}"
    if kind == "owner-decision":
        decision_id = str(entry.get("decision", "")).strip()
        if not decision_id:
            return "decision id is required"
        decisions = plan.metadata.get("decisions")
        if not isinstance(decisions, list):
            decisions = plan.metadata.get(
                "decision_log", plan.metadata.get("decision_register", [])
            )
        matching = [
            item
            for item in decisions
            if isinstance(item, dict) and str(item.get("id", "")).casefold() == decision_id.casefold()
        ] if isinstance(decisions, list) else []
        if not matching:
            return f"owner decision is not recorded: {decision_id}"
        state = str(matching[-1].get("state", matching[-1].get("status", ""))).casefold()
        return (
            f"owner decision is unresolved: {decision_id}"
            if state in {"pending", "unresolved", "open"}
            else None
        )
    return f"unknown precondition kind: {kind or 'missing'}"


def _plan_runnable_failure(path: Path) -> str | None:
    try:
        findings = lint_file(str(path), "plan")
        errors = [item for item in findings if item.severity == "error"]
        if errors:
            ids = ", ".join(sorted({item.check_id for item in errors}))
            return f"lint has {len(errors)} error(s) [{ids}]"
        plan = load_plan(path)
        if str(plan.metadata.get("status", "")).strip().casefold() == "done":
            git_root = _git_root(path)
            missing = sorted(
                _display(str(output_path), git_root)
                for output_path, expected in _latest_recorded_outputs(
                    plan, git_root, None
                ).values()
                if expected is not None and not output_path.exists()
            )
            if missing:
                return "done plan's recorded output is missing: " + ", ".join(missing)
            return None
        code, output = _intake(path, None)
        return None if code == 0 else output.replace("\n", " / ")
    except (OSError, UnicodeError, ValueError, RuntimeError, yaml.YAMLError) as error:
        return f"cannot validate plan: {error}"


def _repository_binding(root: Path) -> tuple[str, str, str | None]:
    path = root / "metadata.yml"
    if not path.is_file():
        raw_visibility = "unknown"
        internal_peer = None
    else:
        metadata = yaml.safe_load(path.read_text(encoding="utf-8"))
        if not isinstance(metadata, dict) or metadata.get("schema") != "smartdocs-metadata/v1":
            raise ValueError(f"{path}: expected schema smartdocs-metadata/v1")
        repository = metadata.get("repository")
        if not isinstance(repository, dict):
            raise ValueError(f"{path}: repository must be a mapping")
        raw_visibility = str(repository.get("visibility", "unknown")).strip().casefold()
        peer = repository.get("internal_peer", {})
        if not isinstance(peer, dict):
            raise ValueError(f"{path}: repository.internal_peer must be a mapping")
        peer_id = peer.get("id")
        internal_peer = peer_id.strip() if isinstance(peer_id, str) and peer_id.strip() else None
    if raw_visibility not in {"public", "private"}:
        raw_visibility = "unknown"
        effective = "public-safe"
    else:
        effective = raw_visibility
    return raw_visibility, effective, internal_peer


def _revalidated_outputs(plan: Plan, root: Path, consumer: int, predecessor: dict,
                         changed: set[str]) -> set[str]:
    """A later writer can attest only its own accepted replacement, never the old receipt."""
    later = _latest_session_entry(plan, consumer) or {}
    binding = later.get("receipt_revalidation")
    if binding is None:
        return set()
    if (not isinstance(binding, dict) or set(binding) != {"manifest", "sha256"}
            or not all(isinstance(v, str) for v in binding.values())):
        raise ValueError("invalid receipt revalidation binding")
    def read_bound(record: dict) -> dict:
        path = (plan.path.parent / record["manifest"]).resolve()
        path.relative_to(root.resolve())
        raw = path.read_bytes()
        if hashlib.sha256(raw).hexdigest() != record["sha256"]:
            raise ValueError("revalidation manifest digest mismatch")
        result = json.loads(raw)
        if not isinstance(result, dict):
            raise ValueError("expected a revalidation mapping")
        return result
    report = read_bound(binding)
    if report.get("predecessor_sha256") != predecessor["sha256"]:
        return set()
    originals = read_bound(predecessor)
    deliverables, error = _deliverables(plan)
    if error:
        return set()
    accepted: set[str] = set()
    files = report.get("files")
    if not isinstance(files, dict):
        raise ValueError("revalidation requires a files mapping")
    for relative, item in files.items():
        path = (root / relative).resolve()
        path.relative_to(root.resolve())
        key = str(path).casefold()
        if key not in changed or not isinstance(item, dict) or not path.is_file():
            continue
        row_name = item.get("row")
        step = _step_by_id(plan).get(row_name) if isinstance(row_name, str) else None
        checks = {check for d in deliverables if step and d.session == consumer
                  and step.step_id in d.producers for check in d.acceptance}
        if (step and _session_number(step.session) == consumer and _done(step)
                and any(writes_overlap(key, write) for write in step.writes)
                and checks and isinstance(item.get("checks"), dict)
                and all(item["checks"].get(c) == "pass" for c in checks)
                and relative in originals and item.get("before") == originals[relative]
                and item.get("after") == hashlib.sha256(path.read_bytes()).hexdigest()):
            accepted.add(key)
    return accepted


def _session_manifest(plan: Plan, root: Path, session: int) -> dict[str, tuple[Path, str | None]]:
    """Paths and digests from a session's latest hash-bound output receipt."""
    entry = _latest_session_entry(plan, session) or {}
    record = entry.get("outputs")
    if (not isinstance(record, dict) or set(record) != {"manifest", "sha256"}
            or not all(isinstance(value, str) for value in record.values())):
        return {}
    path = (plan.path.parent / record["manifest"]).resolve()
    path.relative_to(root.resolve())
    raw = path.read_bytes()
    if hashlib.sha256(raw).hexdigest() != record["sha256"]:
        raise ValueError(f"session {session} output manifest digest mismatch")
    data = json.loads(raw)
    if not isinstance(data, dict):
        raise ValueError(f"session {session} output manifest must map paths to digests")
    manifest: dict[str, tuple[Path, str | None]] = {}
    for relative, digest in data.items():
        resolved = (root / relative).resolve()
        resolved.relative_to(root.resolve())
        manifest[str(resolved).casefold()] = (resolved, digest)
    return manifest


def _writer_chain_handoffs(
    plan: Plan, root: Path, producer: int, consumer: int, changed: set[str]
) -> set[str] | str:
    """Changed producer outputs that an ordered, accepted later writer hands to the consumer.

    Returns the accepted paths, or a refusal naming competing writers. Without a session
    table the legacy rule applies and nothing is handed off.
    """
    order = _session_ancestors(plan)
    ancestors, _ = order
    if ancestors is None:
        return set()
    upstream = (ancestors.get(consumer, set()) | {producer}) - {consumer}
    manifests = {writer: _session_manifest(plan, root, writer) for writer in upstream}
    accepted: set[str] = set()
    for key in sorted(changed):
        writers = sorted(w for w in upstream if w == producer or key in manifests[w])
        for index, left in enumerate(writers):
            for right in writers[index + 1:]:
                if not (_ordered_before(order, left, right) or _ordered_before(order, right, left)):
                    return (
                        f"competing writers for {_display(key, root)}: sessions {left} and {right} "
                        "are not ordered by Starts after"
                    )
        last = next(
            (w for w in writers if all(o == w or _ordered_before(order, o, w) for o in writers)),
            producer,
        )
        if last == producer:
            continue
        failure = _session_receipt_failure(plan, last, consumer)
        if failure:
            return f"writer chain for {_display(key, root)}: {failure}"
        path, expected = manifests[last][key]
        if expected is None:
            if not path.exists():
                accepted.add(key)
        elif path.is_file() and hashlib.sha256(path.read_bytes()).hexdigest() == expected:
            accepted.add(key)
    return accepted


def _session_receipt_failure(plan: Plan, session: int, consumer: int | None = None) -> str | None:
    entry = _latest_session_entry(plan, session)
    if entry is None or str(entry.get("outcome", "")).casefold() != "completed":
        return f"session {session} has no completed execution entry"
    steps = [
        step for step in plan.steps if _session_number(step.session) == session
    ]
    if not steps or any(not _done(step) for step in steps):
        return f"session {session} does not have every row marked done"
    output_record = entry.get("outputs")
    if (
        not isinstance(output_record, dict)
        or set(output_record) != {"manifest", "sha256"}
        or not isinstance(output_record.get("manifest"), str)
        or not isinstance(output_record.get("sha256"), str)
    ):
        return f"session {session} has no hash-bound output receipt"
    try:
        root = _git_root(plan.path)
        recorded, changed = _recorded_output_paths(plan, root, session)
        manifest_path = (plan.path.parent / output_record["manifest"]).resolve()
        if str(manifest_path).casefold() not in recorded:
            return f"session {session} output receipt is not verified"
        if changed and consumer is not None and consumer > session:
            accepted = _revalidated_outputs(plan, root, consumer, output_record, changed)
            recorded.update(accepted)
            changed.difference_update(accepted)
        if changed and consumer is not None:
            handed = _writer_chain_handoffs(plan, root, session, consumer, changed)
            if isinstance(handed, str):
                return f"session {session} {handed}"
            recorded.update(handed)
            changed.difference_update(handed)
        if changed:
            names = ", ".join(sorted(_display(path, root) for path in changed))
            return f"session {session} output receipt is stale: {names}"
        deliverables, contract_error = _deliverables(plan)
        if contract_error not in {None, "minimum-deliverable table is missing"}:
            return f"session {session} deliverable contract cannot be verified: {contract_error}"
        session_deliverables = [
            item for item in deliverables if item.session == session
        ]
        if session_deliverables:
            for item in session_deliverables:
                for output in item.outputs:
                    resolved = _contract_path(output, plan.path, root)
                    if resolved is None:
                        return f"session {session} has an invalid declared output: {output}"
                    normalized = str(resolved).casefold()
                    prefix = normalized.rstrip("\\/") + os.sep.casefold()
                    covered = normalized in recorded or (
                        output.endswith(("/", "\\")) or resolved.is_dir()
                    ) and any(path.startswith(prefix) for path in recorded)
                    if not covered:
                        return (
                            f"session {session} receipt omits deliverable output "
                            f"{_display(str(resolved), root)}"
                        )
    except (OSError, UnicodeError, ValueError, RuntimeError, yaml.YAMLError) as error:
        return f"session {session} output receipt cannot be verified: {error}"
    return None


def _deliverables(plan: Plan) -> tuple[list[Deliverable], str | None]:
    text = plan.path.read_text(encoding="utf-8")
    _, body, _ = frontmatter_parts(text)
    table = matching_table(body, DELIVERABLE_HEADERS)
    if table is None:
        return [], "minimum-deliverable table is missing"
    headers, rows = table[1], table[2]
    columns = {name: table_column(headers, name) for name in DELIVERABLE_HEADERS}
    result: list[Deliverable] = []
    for line, cells in rows:
        def value(name: str) -> str:
            column = columns[name]
            return cells[column].strip() if column is not None and column < len(cells) else ""

        match = re.match(r"\s*(\d+)", value("session"))
        if not match:
            return [], f"deliverable row {line} has no numeric session"
        result.append(
            Deliverable(
                name=normalized_cell(value("deliverable")),
                session=int(match.group(1)),
                producers=tuple(item.casefold() for item in _contract_items(value("producer steps"))),
                outputs=tuple(_contract_items(value("outputs"))),
                acceptance=tuple(
                    normalized_cell(item) for item in _contract_items(value("acceptance checks"))
                ),
                evidence=tuple(_contract_items(value("external evidence"))),
            )
        )
    return result, None


def _deliverable_path_analysis(
    plan: Plan,
    session: int,
    binding: tuple[str, str, str | None],
    prospective: bool = False,
) -> tuple[list[str], set[str]]:
    """Planning (prospective) accepts declared, ordered earlier producers; dispatch requires done ones."""
    findings: list[str] = []
    gated: set[str] = set()
    session_order = _session_ancestors(plan) if prospective else (None, set())
    session_steps = [
        step for step in plan.steps
        if _pending(step) and _session_number(step.session) == session
    ]
    fallback_rows = {step.step_id for step in session_steps}

    def fail(name: str, reason: str, rows: set[str], release: str) -> None:
        affected = rows or fallback_rows
        gated.update(affected)
        findings.append(
            f"deliverable {name}: {reason} → gates {', '.join(sorted(affected)) or 'none'}; "
            f"release proof: {release}"
        )

    try:
        deliverables, table_error = _deliverables(plan)
    except (OSError, UnicodeError, ValueError) as error:
        deliverables, table_error = [], f"cannot read minimum-deliverable contract: {error}"
    if table_error:
        if table_error == "minimum-deliverable table is missing":
            return findings, gated
        fail("(minimum)", table_error, fallback_rows, "restore a valid deliverable table and rerun preflight")
        return findings, gated

    selected = [item for item in deliverables if item.session == session]
    if not selected and fallback_rows:
        fail(
            "(minimum)",
            f"session {session} has no minimum deliverable",
            fallback_rows,
            "declare a deliverable whose producer and acceptance path belongs to this session",
        )
        return findings, gated

    root = repository_root()
    steps = _step_by_id(plan)
    text = plan.path.read_text(encoding="utf-8")
    _, body, _ = frontmatter_parts(text)
    checks_table = matching_table(body, {"Check", "When", "Pass", "On failure"})
    check_rows: dict[str, set[str]] = {}
    if checks_table is not None:
        headers, rows = checks_table[1], checks_table[2]
        check_column = table_column(headers, "Check")
        when_column = table_column(headers, "When")
        for _, cells in rows:
            if check_column is None or when_column is None or max(check_column, when_column) >= len(cells):
                continue
            check_id = normalized_cell(cells[check_column])
            check_rows[check_id] = {
                item.casefold() for item in _contract_items(cells[when_column])
            }

    _, effective_visibility, internal_peer = binding
    for item in selected:
        producer_rows = set(item.producers)
        producer_steps = [steps[row] for row in item.producers if row in steps]
        if not item.name or not producer_steps or len(producer_steps) != len(item.producers):
            fail(
                item.name or "(unnamed)",
                "producer steps do not resolve",
                producer_rows,
                "bind every named producer to an existing step",
            )
            continue
        if any(_session_number(step.session) != session for step in producer_steps):
            fail(
                item.name,
                "producer steps are outside the declared session",
                producer_rows,
                "move each producer into this session or correct the deliverable binding",
            )
        closure: set[str] = set()
        visiting: set[str] = set()
        dependency_errors: list[str] = []

        def visit(step_id: str) -> None:
            if step_id in visiting:
                dependency_errors.append(f"cycle at {step_id}")
                return
            if step_id in closure:
                return
            step = steps.get(step_id)
            if step is None:
                dependency_errors.append(f"missing step {step_id}")
                return
            visiting.add(step_id)
            closure.add(step_id)
            local_needs, cross_needs = needs_references(step.needs, plan.path)
            for dependency_id in local_needs:
                dependency = steps.get(dependency_id)
                if dependency is None:
                    dependency_errors.append(f"missing dependency {dependency_id}")
                elif _session_number(dependency.session) > session:
                    dependency_errors.append(
                        f"later-session dependency {dependency_id}"
                    )
                elif _session_number(dependency.session) < session and not _done(dependency):
                    if not prospective:
                        dependency_errors.append(
                            f"prior-session dependency {dependency_id} is not done"
                        )
                    elif _ordered_before(session_order, _session_number(dependency.session), session):
                        visit(dependency_id)
                    else:
                        dependency_errors.append(
                            f"prior-session dependency {dependency_id} has no acyclic "
                            f"Starts after path to session {session}"
                        )
                else:
                    visit(dependency_id)
            for other_path, other_id in cross_needs:
                try:
                    other = load_plan(other_path)
                except (OSError, UnicodeError, ValueError, yaml.YAMLError) as error:
                    dependency_errors.append(f"unavailable dependency {other_path.name}: {error}")
                    continue
                dependency = _step_by_id(other).get(other_id)
                if dependency is None or not _done(dependency):
                    dependency_errors.append(
                        f"external dependency {other_path.name}#{other_id} is not done"
                    )
            visiting.remove(step_id)

        for producer in producer_steps:
            visit(producer.step_id)
        if dependency_errors:
            fail(
                item.name,
                "; ".join(sorted(set(dependency_errors))),
                producer_rows,
                "complete and verify every dependency on the path",
            )

        for output in item.outputs:
            resolved = _contract_path(output, plan.path, root)
            if resolved is None:
                fail(
                    item.name,
                    f"output path is invalid or escapes the repository: {output}",
                    producer_rows,
                    "bind the output to a repository-contained producer write",
                )
                continue
            output_path = str(resolved).casefold()
            if not any(
                writes_overlap(output_path, declared)
                for producer in producer_steps
                for declared in producer.writes
            ):
                fail(
                    item.name,
                    f"output {output} has no declared producer write",
                    producer_rows,
                    "bind the output to a declared producer write",
                )
            if (
                output.casefold().endswith(".internal.md")
                and effective_visibility != "private"
                and internal_peer is None
            ):
                fail(
                    item.name,
                    f"required companion {output} has no declared internal storage route",
                    producer_rows,
                    "declare an authorized internal companion destination; visibility alone does not provide one",
                )

        for check in item.acceptance:
            check_steps = check_rows.get(check)
            if not check_steps:
                fail(
                    item.name,
                    f"acceptance check {check or '(unnamed)'} has no executable Checks binding",
                    producer_rows,
                    "bind the acceptance check to its executable plan step",
                )
                continue
            if not check_steps.issubset(closure):
                fail(
                    item.name,
                    f"acceptance check {check} is not on the producer dependency path",
                    producer_rows | check_steps,
                    "include the acceptance step in the producer path and its declared dependencies",
                )

        for evidence in item.evidence:
            path = _contract_path(evidence, plan.path, root)
            if path is None or not path.is_file():
                fail(
                    item.name,
                    f"external evidence is unavailable: {evidence}",
                    producer_rows,
                    "restore the exact evidence input or bind a current earlier-session receipt",
                )

    return findings, gated


def _preflight_analysis(
    plan: Plan,
    session: int | None = None,
    *,
    prospective: bool = False,
) -> tuple[list[str], set[str]]:
    scope = [
        step
        for step in plan.steps
        if _pending(step)
        and (session is None or _session_number(step.session) == session)
    ]
    pending_by_id = {step.step_id: step for step in plan.steps if _pending(step)}
    gated: set[str] = set()
    findings: list[str] = []
    scope_ids = {step.step_id for step in scope}
    text = plan.path.read_text(encoding="utf-8")
    section = subsection_after_heading(text, "Readiness blockers")
    table = matching_table(section[1], BLOCKER_HEADERS) if section else None
    open_rows: dict[str, set[str]] = {}
    if table:
        headers = [normalized_cell(h) for h in table[1]]
        for _, cells in table[2]:
            row = dict(zip(headers, cells))
            if not row.get("status", "").lstrip().startswith("🟡"):
                continue
            name = normalized_cell(row["blocker"])
            targets = {i for i in pending_by_id if re.search(
                rf"(?<![\w-]){re.escape(i)}(?![\w-])", row["gates"], re.I)}
            open_rows[name] = targets
            if not targets:
                findings.append(f"blocker-table parity: {name} has no pending affected row; "
                                "sole writer must resolve or scope it")
            if scope_ids & targets:
                gated.update(targets)
                findings.append(f"blocker {name}: gates {', '.join(sorted(targets & scope_ids))}; "
                                f"release proof: {row['best resolution']}")

    def gates_for(value: Any) -> list[str]:
        raw = value if isinstance(value, list) else []
        return [
            str(step_id).strip().casefold()
            for step_id in raw
            if str(step_id).strip()
        ]

    def record_failure(label: str, reason: str, step_ids: list[str]) -> None:
        valid = [step_id for step_id in step_ids if step_id in pending_by_id]
        gated.update(valid)
        named = ", ".join(step_ids) if step_ids else "none"
        findings.append(
            f"{label}: {reason} → gates {named}; "
            "release proof: satisfy the stated condition and rerun preflight"
        )
        uncovered = scope_ids.intersection(valid).difference(
            step_id for targets in open_rows.values() for step_id in targets)
        if uncovered:
            findings.append(f"blocker-table parity: missing open gate for {label} "
                            f"({', '.join(sorted(uncovered))}); sole writer must reconcile")

    if session is not None and session > 0 and plan.metadata.get("topology") == "coordinated":
        brief_path = plan.path.parent / "asset" / "run" / f"session-{session}.brief.md"
        if scope and not brief_path.is_file():
            record_failure(
                f"processing brief for session {session}",
                f"missing {brief_path}; Session 0 must freeze it after accepting its inputs",
                [step.step_id for step in scope],
            )

    raw_preconditions = plan.metadata.get("preconditions", [])
    if not isinstance(raw_preconditions, list):
        findings.append("preconditions: expected a list")
        raw_preconditions = []
    for entry in raw_preconditions:
        if not isinstance(entry, dict):
            findings.append("precondition unknown: entry must be a mapping → gates none")
            continue
        precondition_id = str(entry.get("id", "unknown")).strip() or "unknown"
        step_ids = gates_for(entry.get("gates"))
        if not scope_ids.intersection(step_ids):
            continue
        failure = _precondition_failure(entry, plan)
        if failure:
            record_failure(f"precondition {precondition_id}", failure, step_ids)

    prerequisite_checks: dict[Path, tuple[str | None, list[str]]] = {}
    for step in scope:
        _, references = needs_references(step.needs, plan.path)
        for prerequisite_path, _ in references:
            resolved = prerequisite_path.resolve(strict=False)
            reason, row_ids = prerequisite_checks.get(resolved, (None, []))
            if resolved not in prerequisite_checks:
                reason = _plan_runnable_failure(resolved)
            prerequisite_checks[resolved] = (reason, [*row_ids, step.step_id])
    for prerequisite_path, (reason, row_ids) in prerequisite_checks.items():
        if reason:
            record_failure(
                f"prerequisite {prerequisite_path}",
                reason,
                sorted(set(row_ids)),
            )

    for entry in raw_preconditions:
        if not isinstance(entry, dict) or str(entry.get("kind", "")).casefold() != "plan-runnable":
            continue
        if not scope_ids.intersection(gates_for(entry.get("gates"))):
            continue
        prerequisite_path = _precondition_path(entry.get("plan"), plan.path)
        if prerequisite_path is None:
            continue
        reason = _plan_runnable_failure(prerequisite_path)
        if reason:
            record_failure(
                f"prerequisite {prerequisite_path}",
                reason,
                gates_for(entry.get("gates")),
            )

    try:
        _, contract_error = _deliverables(plan)
    except (OSError, UnicodeError, ValueError):
        contract_error = "minimum-deliverable table is unreadable"
    has_deliverable_contract = contract_error is None

    session_rows = plan_session_rows(plan.path.read_text(encoding="utf-8")) or []
    session_row = next(
        (row for row in session_rows if row["session"] == session),
        None,
    ) if session is not None else None
    if session_row is not None and session in _session_ancestors(plan)[1]:
        record_failure(
            "session order",
            f"Starts after has a cycle through session {session}",
            [step.step_id for step in scope],
        )
    if session_row is not None and has_deliverable_contract:
        for predecessor in sorted(session_row.get("starts_after") or ()):
            failure = _session_receipt_failure(plan, predecessor, session)
            if failure:
                record_failure(
                    f"session prerequisite {predecessor}",
                    failure,
                    [step.step_id for step in scope],
                )
    if session is not None and not scope and session_row is not None:
        failure = _session_receipt_failure(plan, session)
        if failure:
            findings.append(
                f"session {session}: {failure}; "
                "release proof: restore the current receipt and rerun preflight"
            )

    try:
        binding = _repository_binding(repository_root())
        deliverable_findings, deliverable_gates = _deliverable_path_analysis(
            plan, session, binding
        ) if session is not None else ([], set())
        findings.extend(deliverable_findings)
        gated.update(deliverable_gates)
    except (OSError, UnicodeError, ValueError, RuntimeError, yaml.YAMLError) as error:
        findings.append(
            f"repository binding: cannot evaluate deliverables ({error}); "
            "release proof: restore readable repository facts and rerun preflight"
        )
        gated.update(step.step_id for step in scope)

    for step in scope:
        if re.search(r"\bno larger than\b", step.done_when, re.IGNORECASE):
            continue
        for raw_path in step.writes:
            path = Path(raw_path.rstrip("/"))
            try:
                budget = budget_for(path)
                if budget is None:
                    continue
                measurement = measure(path, content=path.read_text(encoding="utf-8") if path.is_file() else "")
            except (OSError, UnicodeError, ValueError) as error:
                findings.append(f"size {path}: cannot measure ({error})")
                gated.add(step.step_id)
                continue
            if measurement.count > budget:
                findings.append(
                    f"size {path}: {measurement.count}, budget {budget} "
                    f"→ Done-when must say \"no larger than {measurement.count}\""
                )
                gated.add(step.step_id)

    lint_findings = (lint_file(str(plan.path), "plan", prospective=True) if prospective
                     else lint_file(str(plan.path), "plan"))
    for finding in lint_findings:
        findings.append(
            f"lint {finding.check_id}: {finding.severity} — {finding.message}"
        )
    if session is not None and any(
        finding.severity == "error"
        and finding.check_id in {"deliverable-path", "output-binding", "delegate-fit"}
        for finding in lint_findings
    ):
        record_failure(
            "minimum deliverables",
            "static deliverable-path or output-binding contract has errors",
            [step.step_id for step in scope],
        )

    gated = _with_dependents(plan, {step_id for step_id in gated if step_id in pending_by_id})

    return findings, gated.intersection(step.step_id for step in scope)


def _preflight_command(plan_path: Path, session: int | None, promote: bool) -> int:
    try:
        plan = load_plan(plan_path)
        coordinator = session == 0
        analysis_session = None if coordinator else session
        pending = [
            step
            for step in plan.steps
            if _pending(step)
            and (analysis_session is None or _session_number(step.session) == analysis_session)
        ]
        findings, gated = _preflight_analysis(
            plan, analysis_session, prospective=promote
        )
        if promote:
            source_analysis = _resolve_frontmatter_path(
                plan.metadata.get("source_analysis"), plan.path
            )
            if source_analysis and Path(source_analysis).is_file():
                layout_checks = {
                    "duplicate-field",
                    "family-unknown",
                    "field-order",
                    "field-placement",
                    "nested-key-order",
                    "undeclared-field",
                    "unsafe-closing-value",
                }
                for finding in lint_file(source_analysis, "analysis"):
                    if finding.check_id in layout_checks:
                        findings.append(
                            f"source_analysis {finding.check_id}: "
                            f"{finding.severity} — {finding.message}"
                        )
            try:
                binding = _repository_binding(repository_root())
                plan_text = plan.path.read_text(encoding="utf-8")
                session_rows = plan_session_rows(plan_text) or []
                for row in session_rows:
                    row_session = row.get("session")
                    if (
                        not isinstance(row_session, int)
                        or row_session <= 0
                        or not row.get("pending")
                        or not any(
                            _pending(step)
                            and _session_number(step.session) == row_session
                            for step in plan.steps
                        )
                    ):
                        continue
                    prospective_findings, _ = _deliverable_path_analysis(
                        plan, row_session, binding, prospective=True
                    )
                    findings.extend(
                        f"session {row_session} (prospective): {finding}"
                        for finding in prospective_findings
                    )
            except (OSError, UnicodeError, ValueError, RuntimeError, yaml.YAMLError) as error:
                findings.append(
                    f"repository binding: cannot evaluate deliverables: {error}"
                )
    except (OSError, UnicodeError, ValueError, RuntimeError, yaml.YAMLError) as error:
        print(f"preflight: fail — {error}")
        return 1

    blocking = [f for f in findings if promote or not re.match(r"^lint [\w-]+: warning —", f)]
    print(
        f"preflight: {'fail' if blocking else 'pass'} — {len(findings)} finding(s); "
        f"gated {len(gated)} of {len(pending)} pending step(s)"
    )
    try:
        raw_visibility, effective_visibility, internal_peer = _repository_binding(repository_root())
        print(
            f"repository binding: raw {raw_visibility}; effective {effective_visibility}; "
            f"internal companion route {'declared' if internal_peer else 'not declared'}; "
            "publication permission not inferred"
        )
    except (OSError, UnicodeError, ValueError, yaml.YAMLError) as error:
        print(f"repository binding: fail — {error}")
    for finding in findings:
        print(finding)
    if coordinator:
        print("session 0 state: coordinator")
    elif session is not None:
        state = _session_execution_state(plan, session, findings, gated, pending)
        print(f"session {session} state: {state}" + (
            "; open ledger entry is not host proof of activity" if state == "running" else ""))
        if state == "waiting" and pending and not gated and not promote:
            return 1
    if promote:
        return 1 if findings else 0
    deliverable_blocked = any(
        finding.startswith(("deliverable ", "session prerequisite ", "session "))
        for finding in findings
    )
    return 1 if deliverable_blocked or pending and len(gated) == len(pending) else 0


def _session_execution_state(
    plan: Plan,
    session: int,
    findings: list[str],
    gated: set[str],
    pending: list[PlanStep],
) -> str:
    entry = _latest_session_entry(plan, session)
    outcome = str(entry.get("outcome", "")).casefold() if entry else ""
    if str(plan.metadata.get("status", "")).casefold() == "draft":
        return "waiting"
    if outcome == "in-progress":
        return "running"
    if outcome == "completed":
        return "done" if _session_receipt_failure(plan, session) is None else "waiting"
    if not pending and any(_session_number(step.session) == session for step in plan.steps):
        return "done" if _session_receipt_failure(plan, session) is None else "waiting"
    pending_ids = {step.step_id for step in pending}
    preconditions = plan.metadata.get("preconditions")
    for entry in preconditions if isinstance(preconditions, list) else []:
        if not isinstance(entry, dict) or str(entry.get("kind", "")).casefold() != "owner-decision":
            continue
        raw_gates = entry.get("gates")
        gates = {
            str(step_id).strip().casefold()
            for step_id in raw_gates
            if str(step_id).strip()
        } if isinstance(raw_gates, list) else set()
        if pending_ids.intersection(gates) and _precondition_failure(entry, plan):
            return "owner-gated"
    if gated or any(not re.match(r"^lint [\w-]+: warning —", finding) for finding in findings):
        return "waiting"
    return "launchable"


def _board_command(work_item_path: Path) -> int:
    try:
        root = repository_root()
        work_item = work_item_path if work_item_path.is_absolute() else root / work_item_path
        if not work_item.is_dir():
            raise ValueError(f"work-item directory does not exist: {work_item}")
        plans = _plans_under(work_item)
        if not plans:
            raise ValueError(f"no active plan files found under {work_item}")
        raw_visibility, effective_visibility, internal_peer = _repository_binding(root)
        print(
            f"repository binding: raw {raw_visibility}; effective {effective_visibility}; "
            f"internal companion route {'declared' if internal_peer else 'not declared'}; "
            "publication permission not inferred"
        )
        result = 0
        for path in plans:
            plan = load_plan(path)
            rows = plan_session_rows(path.read_text(encoding="utf-8")) or []
            print(f"plan: {path}")
            active_pending_decided = False
            for row in rows:
                session = row["session"]
                if session is None:
                    continue
                session_steps = [
                    step for step in plan.steps if _session_number(step.session) == session
                ]
                pending = [step for step in session_steps if _pending(step)]
                if not pending and session_steps:
                    failure = _session_receipt_failure(plan, session)
                    if failure:
                        print(f"session {session}: waiting — {failure}")
                        print(
                            f"release proof: restore the current session-{session} receipt "
                            "and rerun board"
                        )
                    else:
                        print(
                            f"session {session}: done — {len(session_steps)}/{len(session_steps)} "
                            "rows done; current output receipt verified"
                        )
                    continue
                findings, gated = _preflight_analysis(plan, session)
                state = _session_execution_state(plan, session, findings, gated, pending)
                if state == "running":
                    state_message = (
                        "open in-progress entry; host activity is not independently verified"
                    )
                else:
                    state_message = (
                        f"{len(session_steps) - len(pending)}/{len(session_steps)} rows done; "
                        f"gated {len(gated)} of {len(pending)} pending rows"
                    )
                print(
                    f"session {session}: {state} — {state_message}"
                )
                if findings:
                    for finding in findings:
                        print(finding)
                if state == "waiting" and not findings:
                    print(
                        "release proof: resolve every gated producer or dependency and rerun board"
                    )
                if not active_pending_decided:
                    result |= int(state in {"waiting", "owner-gated"})
                    active_pending_decided = True
        return result
    except (OSError, UnicodeError, ValueError, RuntimeError, yaml.YAMLError) as error:
        print(f"board: fail — {error}")
        return 1


def _writer_status_entries(status: str) -> dict[str, str]:
    entries = status.split("\0")
    states: dict[str, str] = {}
    index = 0
    while index < len(entries):
        entry = entries[index]
        index += 1
        if not entry:
            continue
        path_text, state = entry[3:], entry[:2]
        if "R" in state or "C" in state:
            original = entries[index]
            index += 1
            states[original] = f"{state} source"
            state = f"{state} from {original!r}"
        states[path_text] = state
    return states


def _writer_snapshot(
    root: Path,
    protected: set[str] | None = None,
    unreadable: set[str] | None = None,
    noise: set[str] | None = None,
) -> WriterSnapshot:
    status = _git(root, "status", "--porcelain", "-z", "--untracked-files=all")
    diff_stat = _git(root, "diff", "--stat")
    head = _git(root, "rev-parse", "HEAD").strip()
    paths = set(_writer_status_entries(status))
    hashes: list[tuple[str, str | None]] = []
    noise = noise if noise is not None else set()
    for relative in sorted(paths):
        target = root / relative
        absolute = str(target.resolve(strict=False)).casefold()
        if _known_editor_lock(relative) and not _changed_overlap(protected or set(), absolute):
            noise.add(relative)
            hashes.append((relative, None))
            continue
        try:
            digest = hashlib.sha256(target.read_bytes()).hexdigest() if target.is_file() else None
        except PermissionError:
            if protected is None or unreadable is None or _changed_overlap(
                protected, absolute
            ):
                raise
            unreadable.add(relative)
            digest = "unreadable"
        hashes.append((relative, digest))
    return status, diff_stat, head, tuple(hashes), paths, noise


def _writer_snapshot_state_path(root: Path, plan: Plan, session: int) -> Path:
    entry = _latest_session_entry(plan, session) or {}
    execution_id = entry.get("execution_id")
    identity = "\0".join(
        (
            str(root.resolve(strict=False)),
            str(plan.path.resolve(strict=False)),
            str(session),
            execution_id if isinstance(execution_id, str) else "",
        )
    )
    key = hashlib.sha256(identity.encode("utf-8")).hexdigest()
    return Path(tempfile.gettempdir()) / "copilot-plan-run-writers" / f"{key}.json"


def _read_writer_snapshot(path: Path) -> WriterSnapshot | None:
    if not path.exists():
        return None

    record = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(record, dict) or record.get("version") != 1:
        raise ValueError(f"{path}: invalid writer snapshot")
    status = record.get("status")
    diff_stat = record.get("diff_stat")
    head = record.get("head")
    hashes = record.get("hashes")
    paths = record.get("paths")
    noise = record.get("noise")
    if (
        not isinstance(status, str)
        or not isinstance(diff_stat, str)
        or not isinstance(head, str)
        or not isinstance(hashes, list)
        or not isinstance(paths, list)
        or not isinstance(noise, list)
    ):
        raise ValueError(f"{path}: invalid writer snapshot fields")

    parsed_hashes: list[tuple[str, str | None]] = []
    for item in hashes:
        if (
            not isinstance(item, list)
            or len(item) != 2
            or not isinstance(item[0], str)
            or (item[1] is not None and not isinstance(item[1], str))
        ):
            raise ValueError(f"{path}: invalid writer snapshot hashes")
        parsed_hashes.append((item[0], item[1]))
    if (
        not all(isinstance(item, str) for item in paths)
        or not all(isinstance(item, str) for item in noise)
    ):
        raise ValueError(f"{path}: invalid writer snapshot paths")

    return status, diff_stat, head, tuple(parsed_hashes), set(paths), set(noise)


def _write_writer_snapshot(path: Path, snapshot: WriterSnapshot) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    record = {
        "version": 1,
        "status": snapshot[0],
        "diff_stat": snapshot[1],
        "head": snapshot[2],
        "hashes": list(snapshot[3]),
        "paths": sorted(snapshot[4]),
        "noise": sorted(snapshot[5]),
    }
    temporary_path: Path | None = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            newline="\n",
            dir=path.parent,
            delete=False,
        ) as stream:
            temporary_path = Path(stream.name)
            json.dump(record, stream, ensure_ascii=False, sort_keys=True)
        if temporary_path is None:
            raise RuntimeError("writer snapshot temporary file was not created")
        os.replace(temporary_path, path)
    finally:
        if temporary_path is not None:
            temporary_path.unlink(missing_ok=True)


def _sibling_writes(
    plan_path: Path, session: int, plan: Plan | None = None
) -> tuple[set[str], set[str], list[int]]:
    """Return concurrent siblings' declared writes plus the plan ledger, own writes and siblings."""
    if plan is None:
        plan = load_plan(plan_path)
    rows = plan_session_rows(plan.path.read_text(encoding="utf-8")) or []
    siblings = sorted(concurrent_session_numbers(rows, session))
    tolerated = {
        path
        for step in plan.steps
        if _pending(step) and _session_number(step.session) in siblings
        for path in step.writes
    }
    own = {
        path
        for step in plan.steps
        if _pending(step) and _session_number(step.session) == session
        for path in step.writes
    }
    own.add(str(plan.path).casefold())
    return tolerated, own, siblings


def _declared_inputs(plan: Plan) -> set[str]:
    inputs = {
        path
        for key in ("request", "source_analysis")
        if (path := _resolve_frontmatter_path(plan.metadata.get(key), plan.path))
    }
    raw_preconditions = plan.metadata.get("preconditions")
    for entry in raw_preconditions if isinstance(raw_preconditions, list) else []:
        if not isinstance(entry, dict):
            continue
        kind = str(entry.get("kind", "")).casefold()
        key = "plan" if kind == "plan-runnable" else "path" if kind == "path" else None
        if key and (path := _precondition_path(entry.get(key), plan.path)):
            inputs.add(str(path).casefold())
    for step in plan.steps:
        _, references = needs_references(step.needs, plan.path)
        inputs.update(str(path.resolve(strict=False)).casefold() for path, _ in references)
    deliverables, _ = _deliverables(plan)
    root = repository_root()
    inputs.update(
        str(path).casefold()
        for deliverable in deliverables
        for evidence in deliverable.evidence
        if (path := _contract_path(evidence, plan.path, root)) is not None
    )
    reconciled = plan.metadata.get("reconciled_inputs")
    for entry in reconciled if isinstance(reconciled, list) else []:
        if isinstance(entry, dict) and (path := _precondition_path(entry.get("path"), plan.path)):
            inputs.add(str(path).casefold())
    history = plan.metadata.get("execution_history")
    for entry in history if isinstance(history, list) else []:
        outputs = entry.get("outputs") if isinstance(entry, dict) else None
        if isinstance(outputs, dict) and isinstance(outputs.get("manifest"), str):
            inputs.add(
                str((plan.path.parent / outputs["manifest"]).resolve(strict=False)).casefold()
            )
    return inputs


def _known_editor_lock(relative: str) -> bool:
    name = Path(relative).name
    return (
        name.startswith(".#")
        or name.startswith("~$")
        or re.search(r"\.sw[ponx]$", name, re.IGNORECASE) is not None
    )


def _writers_command(
    seconds: float | None, plan_path: Path | None = None, session: int | None = None
) -> int:
    if seconds is not None and seconds < 0:
        print("writers: fail — seconds must be non-negative")
        return 1
    tolerated: set[str] = set()
    own: set[str] = set()
    siblings: list[int] = []
    plan: Plan | None = None
    if (plan_path is None) != (session is None):
        print("writers: fail — --plan and --session must be given together")
        return 1
    if plan_path is not None and session is not None:
        try:
            plan = load_plan(plan_path)
            tolerated, own, siblings = _sibling_writes(plan_path, session, plan)
            protected = tolerated | own | _declared_inputs(plan)
        except (OSError, UnicodeError, ValueError, yaml.YAMLError) as error:
            print(f"writers: fail — {error}")
            return 1
    else:
        protected = None
        if seconds is None:
            seconds = 60
    try:
        root_text = _git(repository_root(), "rev-parse", "--show-toplevel").strip()
        if not root_text:
            raise RuntimeError("git returned no worktree root")
        root = Path(root_text).resolve(strict=False)
        unreadable: set[str] = set()
        noise: set[str] = set()
        baseline = False
        if seconds is None and plan is not None and session is not None:
            after = _writer_snapshot(root, protected, unreadable, noise)
            snapshot_path = _writer_snapshot_state_path(root, plan, session)
            before = _read_writer_snapshot(snapshot_path)
            _write_writer_snapshot(snapshot_path, after)
            if before is None:
                baseline = True
        else:
            before = _writer_snapshot(root, protected, unreadable, noise)
            time.sleep(seconds)
            after = _writer_snapshot(root, protected, unreadable, noise)
    except (OSError, RuntimeError, ValueError) as error:
        print(f"writers: fail — {error}")
        return 1
    if unreadable:
        print("writers: content not observed outside declared writes: " + ", ".join(sorted(unreadable)))
    if noise:
        print(
            "writers: known editor lock(s) reported without content hashing: "
            + ", ".join(sorted(noise))
        )
    if baseline:
        print("writers: baseline — no previous session snapshot")
        return 0
    if before is None:
        print("writers: fail — previous snapshot is unavailable")
        return 1
    if before[0] != after[0] or before[2] != after[2] or before[3] != after[3]:
        before_states, after_states = map(_writer_status_entries, (before[0], after[0]))
        before_hashes, after_hashes = dict(before[3]), dict(after[3])
        changed_paths = {
            path
            for path in before[4] | after[4]
            if before_states.get(path) != after_states.get(path)
            or before_hashes.get(path, "absent") != after_hashes.get(path, "absent")
        }
        if before[2] != after[2]:
            committed_paths = _git(root, "diff", "--name-only", before[2], after[2]).splitlines()
            changed_paths.update(committed_paths)
        moving = sorted(changed_paths)
        if siblings and before[2] == after[2] and moving and all(
            _changed_overlap(tolerated, absolute)
            and not _changed_overlap(own, absolute)
            for absolute in (str((root / path).resolve(strict=False)).casefold() for path in moving)
        ):
            print(
                f"writers: stable — concurrent session(s) {', '.join(map(str, siblings))} "
                f"writing declared paths: {', '.join(moving)}"
            )
            return 0
        details = "; ".join(
            f"{path!r}: status {before_states.get(path, 'clean')!r} -> "
            f"{after_states.get(path, 'clean')!r}, "
            f"sha256 {before_hashes.get(path, 'not captured')} -> "
            f"{after_hashes.get(path, 'not captured')}"
            for path in moving
        ) or "diff summary changed without a captured per-path delta; recheck required"
        print(
            f"writers: changed — {details}; "
            f"HEAD {before[2]} -> {after[2]}; "
            "observed during this window, not proof of an active writer or ownership"
        )
        return 1
    print("writers: stable on observed paths" if unreadable else "writers: stable")
    return 0


def _configure_utf8_output() -> None:
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is not None:
            reconfigure(encoding="utf-8")


def _overlap_command(plan_path: Path, root: Path) -> int:
    try:
        plan = load_plan(plan_path)
        conflicts = _overlaps(plan, root)
    except (OSError, UnicodeError, ValueError, RuntimeError, yaml.YAMLError) as error:
        print(f"overlap: fail — {error}")
        return 1
    if not conflicts:
        print("overlap: none")
        return 0
    for other, write_path, row, coordinated in conflicts:
        label = "serialized write" if coordinated else "overlap"
        print(f"{label}: {other} — {_display(write_path, root)} at {row}")
    return int(any(not coordinated for _, _, _, coordinated in conflicts))


def _lane_limit() -> int:
    root = repository_root()
    limit = plan_concurrency_lane_limit(root)
    host_limit = host_delegate_limit(root)
    return min(
        limit if limit is not None else LANE_LIMIT,
        host_limit if host_limit is not None else LANE_LIMIT,
    )


def _ready_steps(plan: Plan) -> list[PlanStep]:
    local = _step_by_id(plan)
    loaded: dict[Path, Plan | None] = {}
    ready: list[PlanStep] = []
    for step in plan.steps:
        if not _pending(step):
            continue
        local_needs, cross_needs = needs_references(step.needs, plan.path)
        if any(reference not in local or not _done(local[reference]) for reference in local_needs):
            continue
        satisfied = True
        for other_path, other_id in cross_needs:
            resolved = other_path.resolve(strict=False)
            if resolved not in loaded:
                try:
                    loaded[resolved] = load_plan(resolved)
                except (OSError, UnicodeError, ValueError, yaml.YAMLError):
                    loaded[resolved] = None
            other = loaded[resolved]
            external_step = _step_by_id(other).get(other_id) if other else None
            if external_step is None or not _done(external_step):
                satisfied = False
                break
        if satisfied:
            ready.append(step)
    return ready


def _priority(step: PlanStep) -> tuple[int, int]:
    match = PRIORITY_RE.fullmatch(step.priority)
    if not match:
        return 0, 2
    relevance = {"high": 3, "medium": 2, "low": 1}[match.group(1).casefold()]
    risk = {"low": 0, "medium": 1, "high": 2}[match.group(2).casefold()]
    return relevance, risk


def _zoned_clock(value: str) -> datetime:
    try:
        moment = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as error:
        raise argparse.ArgumentTypeError(f"--as-of must be an ISO-8601 time: {error}") from error
    if moment.utcoffset() is None:
        raise argparse.ArgumentTypeError("--as-of must carry a time zone offset")
    return moment


def _legacy_order(ready: list[PlanStep], critical_steps: set[str]) -> list[PlanStep]:
    return sorted(
        ready,
        key=lambda step: (
            step.step_id not in critical_steps,
            -_priority(step)[0],
            _priority(step)[1],
            step.required_minutes,
            step.line,
        ),
    )


def _opportunity_order(
    plan: Plan,
    ready: list[PlanStep],
    critical_steps: set[str],
    now: datetime,
) -> tuple[list[PlanStep], list[str]]:
    """Keep the legacy order unless running its head first would pass a declared window.

    Without an Opportunities table the result and notes equal the legacy behavior.
    """
    ordered = _legacy_order(ready, critical_steps)
    opportunities, problems = plan_opportunities(plan.path.read_text(encoding="utf-8"))
    if not opportunities and not problems:
        return ordered, []
    notes = [f"opportunity table: {message}" for _, message in problems]
    by_step = {item.step_id: item for item in opportunities}
    pool: list[PlanStep] = []
    candidates: list[tuple[datetime, PlanStep]] = []
    for step in ordered:
        item = by_step.get(step.step_id)
        if item is None:
            pool.append(step)
            continue
        if not item.granted:
            notes.append(f"{step.step_id}: waits for authority ({item.authority}); timing grants nothing")
            continue
        if item.opens is not None and item.opens > now:
            notes.append(f"{step.step_id}: waits for its window to open at {item.opens.isoformat()}")
            continue
        if item.expires is not None and item.expires <= now:
            notes.append(
                f"{step.step_id}: window expired at {item.expires.isoformat()}; parked until its release; "
                f"fallback {item.fallback or 'none'}"
            )
            continue
        pool.append(step)
        latest = item.latest_safe_start
        if latest is None:
            notes.append(f"{step.step_id}: expiry unknown; kept in legacy order, never urgent")
        elif latest < now:
            notes.append(
                f"{step.step_id}: latest safe start {latest.isoformat()} has passed; reserve is at risk"
            )
        else:
            candidates.append((latest, step))
    urgent: list[PlanStep] = []
    for latest, step in sorted(candidates, key=lambda pair: (pair[0], pair[1].line)):
        head = next((other for other in pool if other not in urgent), None)
        if head is None or head is step:
            continue
        elapsed = sum(other.required_minutes for other in urgent) + head.required_minutes
        if now.timestamp() + elapsed * 60 > latest.timestamp():
            urgent.append(step)
            slack = (latest - now).total_seconds() / 60
            notes.append(
                f"{step.step_id}: latest safe start {latest.isoformat()} ({slack:g} min slack); "
                f"ranked before {head.step_id}"
            )
    return urgent + [step for step in pool if step not in urgent], notes


def _session_ancestors(plan: Plan) -> tuple[dict[int, set[int]] | None, set[int]]:
    """Transitive Starts after predecessors per session and sessions on a cycle; None without a table."""
    rows = plan_session_rows(plan.path.read_text(encoding="utf-8"))
    if not rows:
        return None, set()
    direct = {
        row["session"]: set(row.get("starts_after") or ())
        for row in rows
        if isinstance(row.get("session"), int)
    }
    ancestors: dict[int, set[int]] = {}
    cyclic: set[int] = set()
    for session in direct:
        seen: set[int] = set()
        stack = list(direct[session])
        while stack:
            current = stack.pop()
            if current == session:
                cyclic.add(session)
            if current in seen:
                continue
            seen.add(current)
            stack.extend(direct.get(current, ()))
        ancestors[session] = seen - {session}
    return ancestors, cyclic


def _ordered_before(
    order: tuple[dict[int, set[int]] | None, set[int]], earlier: int, later: int
) -> bool:
    ancestors, cyclic = order
    if ancestors is None:
        return earlier < later
    return earlier not in cyclic and later not in cyclic and earlier in ancestors.get(later, set())


def _critical_path_steps(plan: Plan) -> set[str]:
    pending = {step.step_id: step for step in plan.steps if _pending(step)}
    children: dict[str, list[str]] = {step_id: [] for step_id in pending}
    parents: dict[str, list[str]] = {step_id: [] for step_id in pending}
    for step in pending.values():
        needs, _ = needs_references(step.needs, plan.path)
        for dependency in needs:
            if dependency in children:
                children[dependency].append(step.step_id)
                parents[step.step_id].append(dependency)

    def duration(step_id: str) -> float:
        return pending[step_id].required_minutes

    def longest_to(
        step_id: str,
        links: dict[str, list[str]],
        memo: dict[str, float],
        visiting: set[str],
    ) -> float:
        if step_id in memo:
            return memo[step_id]
        if step_id in visiting:
            return duration(step_id)
        visiting.add(step_id)
        tail = max(
            (longest_to(link, links, memo, visiting) for link in links[step_id]),
            default=0,
        )
        visiting.remove(step_id)
        memo[step_id] = duration(step_id) + tail
        return memo[step_id]

    to_end: dict[str, float] = {}
    to_start: dict[str, float] = {}
    for step_id in pending:
        longest_to(step_id, children, to_end, set())
        longest_to(step_id, parents, to_start, set())
    critical_length = max(
        (
            to_start[step_id] + to_end[step_id] - duration(step_id)
            for step_id in pending
        ),
        default=0,
    )
    return {
        step_id
        for step_id in pending
        if to_start[step_id] + to_end[step_id] - duration(step_id) == critical_length
    }


def _lane_schedule(plan: Plan, ready: list[PlanStep]) -> tuple[dict[str, str], int, int]:
    lane_limit = _lane_limit()
    active_main = sum(1 for step in plan.steps if _active(step) and not step.is_background)
    active_background = sum(1 for step in plan.steps if _active(step) and step.is_background)
    main_free = max(0, 1 - active_main)
    background_free = max(0, lane_limit - active_background)
    remaining_main = main_free
    next_background = active_background + 1
    assigned = [step for step in plan.steps if _active(step)]
    placements: dict[str, str] = {}
    for step in ready:
        conflict = next(
            (
                other
                for other in assigned
                if any(
                    writes_overlap(left, right)
                    for left in step.writes
                    for right in other.writes
                )
            ),
            None,
        )
        if conflict is not None:
            placements[step.step_id] = f"queued after {conflict.step_id} (same-file writer)"
        elif step.is_background and next_background <= lane_limit:
            placements[step.step_id] = f"background-{next_background}"
            next_background += 1
            assigned.append(step)
        elif not step.is_background and remaining_main:
            placements[step.step_id] = "main"
            remaining_main -= 1
            assigned.append(step)
        elif step.is_background:
            placements[step.step_id] = "queued (no free background lane)"
        else:
            placements[step.step_id] = "queued (main lane occupied)"
    return placements, main_free, background_free


def _next_command(
    plan_path: Path,
    minutes_left: float | None,
    session: int | None = None,
    as_of: datetime | None = None,
) -> int:
    try:
        plan = load_plan(plan_path)
        findings, gated = _preflight_analysis(plan, session)
        ready = [step for step in _ready_steps(plan) if step.step_id not in gated]
        if session is not None:
            current_pending = [
                step
                for step in plan.steps
                if _pending(step) and _session_number(step.session) == session
            ]
            if current_pending:
                ready = [
                    step for step in ready if _session_number(step.session) <= session
                ]
            else:
                later_sessions = sorted(
                    {
                        _session_number(step.session)
                        for step in plan.steps
                        if _pending(step) and _session_number(step.session) > session
                    }
                )
                next_session = later_sessions[0] if later_sessions else None
                if next_session is not None:
                    findings, gated = _preflight_analysis(plan, next_session)
                ready = [
                    step for step in _ready_steps(plan)
                    if _session_number(step.session) == next_session and step.step_id not in gated
                ]
    except (OSError, UnicodeError, ValueError, yaml.YAMLError) as error:
        print(f"next: fail — {error}")
        return 1

    critical_steps = _critical_path_steps(plan)
    clock = as_of or datetime.now().astimezone()
    try:
        ready, opportunity_notes = _opportunity_order(plan, ready, critical_steps, clock)
    except (OSError, UnicodeError) as error:
        print(f"next: fail — {error}")
        return 1
    placements, main_free, background_free = _lane_schedule(plan, ready)
    if str(plan.metadata.get("status", "")).casefold() == "draft":
        print(
            "next: draft plan — candidates are dependency-ready, not execution approval; "
            "refresh Readiness and pass preflight --promote before execution"
        )
    if findings:
        print(f"next: pre-flight has {len(findings)} finding(s); dependency candidates do not waive them")
        for finding in findings:
            print(f"  {finding}")
    print(
        f"Free lanes: main {main_free}/1; background {background_free}/{_lane_limit()}"
    )
    if opportunity_notes:
        print(f"Opportunities as of {clock.isoformat()}:")
        for note in opportunity_notes:
            print(f"  {note}")
    if not ready:
        print("next: no ready pending steps")
        history = plan.metadata.get("execution_history")
        prior_block = (
            next(
                (
                    entry
                    for entry in reversed(history)
                    if isinstance(entry, dict)
                    and (session is None or str(entry.get("session", "")) == str(session))
                    and str(entry.get("outcome", "")).casefold() in {"blocked", "interrupted"}
                    and isinstance(entry.get("stop"), str)
                    and entry["stop"].strip()
                ),
                None,
            )
            if isinstance(history, list)
            else None
        )
        if prior_block is not None:
            print(f"last stop (recheck its exact resume condition): {prior_block['stop']}")
        return 0

    for index, step in enumerate(ready, start=1):
        if minutes_left is None:
            fit = "fit: not evaluated (pass --minutes-left)"
        elif step.required_minutes <= minutes_left:
            fit = f"fit: yes ({step.required_minutes:g} of {minutes_left:g} min)"
        else:
            fit = f"fit: no ({step.required_minutes:g} exceeds {minutes_left:g} min)"
        print(
            f"{index}. {step.step_id} — {placements[step.step_id]}; "
            f"{step.priority or 'priority unknown'}; "
            f"{step.required_minutes:g} min required; {fit}"
        )
    return 0


def _resources_command(args: argparse.Namespace) -> int:
    try:
        plan = load_plan(args.plan)
        limits = resource_envelope(plan.metadata.get("budget"))
        usage = {"minutes": args.elapsed_minutes, "ai_units": args.used_ai_units}
        estimates = {"minutes": args.stabilization_minutes, "ai_units": args.stabilization_ai_units}
        forecast = {"minutes": args.forecast_minutes, "ai_units": args.forecast_ai_units}
        estimated_usage = {"minutes": args.estimated_minutes, "ai_units": args.estimated_ai_units}
        next_unit = {"minutes": args.next_unit_minutes, "ai_units": args.next_unit_ai_units}
        for name, values in (("forecast", forecast), ("estimate", estimated_usage), ("next unit", next_unit)):
            if any(value is None for value in values.values()) and not all(
                value is None for value in values.values()
            ):
                raise ValueError(f"{name} minutes and AI units must be supplied together")
        supplied_values = (
            *(v for v in usage.values() if v is not None),
            *(v for v in estimates.values() if v is not None),
            *(v for v in next_unit.values() if v is not None),
            *(value for value in forecast.values() if value is not None),
            *(value for value in estimated_usage.values() if value is not None),
        )
        for value in supplied_values:
            if not math.isfinite(value) or value < 0:
                raise ValueError("usage, forecasts, and stabilization estimates must be finite non-negative numbers")
        if any(
            forecast[key] is not None and usage[key] is not None and forecast[key] < usage[key]
            for key in usage
        ):
            raise ValueError("a cumulative forecast cannot be below observed usage")
        state = "execute"
        fits: list[bool | None] = []
        for resource, used in usage.items():
            target = limits[f"{resource}_per_session"]
            cap = limits[f"{resource}_hard_cap_per_session"]
            reserve = estimates[resource] if estimates[resource] is not None else target
            if used is None:
                print(f"{resource}: target {target:g}; cap {cap:g}; used unknown; headroom unknown")
                fits.append(None if math.isfinite(cap) else True)
                if state == "execute":
                    state = "replan"
                continue
            headroom = max(0.0, cap - used - reserve)
            if next_unit[resource] is not None:
                fits.append(used < cap and used + reserve + next_unit[resource] <= cap)
            projected = forecast[resource]
            observed_estimate = estimated_usage[resource]
            estimate_overrun = (
                observed_estimate is not None
                and (
                    (observed_estimate == 0 and used > 0)
                    or (
                        observed_estimate > 0
                        and used > observed_estimate * (1 + LIMITS["estimate_overrun"])
                    )
                )
            )
            forecast_miss = projected is not None and projected > target
            forecast_exceeds_cap = projected is not None and projected + reserve > cap
            if used >= cap:
                state = "hard-cap"
            elif (headroom == 0 or forecast_exceeds_cap) and state != "hard-cap":
                state = "stabilize"
            elif (
                used >= target * 0.8 or forecast_miss or estimate_overrun
            ) and state == "execute":
                state = "replan"
            print(f"{resource}: target {target:g}; cap {cap:g}; used {used:g}; "
                  f"reserve {reserve:g}; dispatch headroom {headroom:g}; "
                  f"forecast {projected if projected is not None else 'not supplied'}; "
                  f"estimate overrun {'yes' if estimate_overrun else 'no' if observed_estimate is not None else 'not evaluated'}")
        if args.next_unit_minutes is not None:
            fit = "no" if False in fits else "unknown" if None in fits else "yes"
            if state == "stabilize" and fit == "yes":
                state = "replan"
            print(f"next accepted unit fits with reserve: {fit}; retain the whole goal")
        print(f"resources: {state}; forecasts are cumulative session totals; "
              "stricter external caps remain binding; never reset cumulative usage")
        return 0
    except (OSError, UnicodeError, ValueError, yaml.YAMLError) as error:
        print(f"resources: fail — {error}")
        return 1


def main(argv: Sequence[str] | None = None) -> int:
    _configure_utf8_output()
    try:
        args = parse_args(sys.argv[1:] if argv is None else argv)
    except SystemExit as error:
        return int(error.code)

    if args.command == "overlap":
        return _overlap_command(args.plan, args.root)
    if args.command == "dependents":
        return _dependents_command(args.plan, args.root)
    if args.command == "intake":
        code, line = _intake(args.plan, args.session)
        print(line)
        return code
    if args.command == "preflight":
        return _preflight_command(args.plan, args.session, args.promote)
    if args.command == "board":
        return _board_command(args.work_item)
    if args.command == "writers":
        return _writers_command(args.seconds, args.plan, args.session)
    if args.command == "next":
        return _next_command(args.plan, args.minutes_left, args.session, args.as_of)
    if args.command == "resources":
        return _resources_command(args)
    if args.command == "outputs":
        code, report = _outputs_report(args.plan, args.session, args.write)
        print(report)
        return code
    if args.command == "handoff":
        return _handoff_command(args.plan, args.session)
    if args.command == "beacon":
        if args.beacon_command == "add":
            return _beacon_add(args)
        return _beacon_check(args.path)
    if args.command == "watch":
        return _watch_command(args)
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
