#!/usr/bin/env python3
"""Measure files against the token and line budgets in 10.50-system-parameters.md."""

from __future__ import annotations

import argparse
import math
import re
import subprocess
import sys
from pathlib import Path
from typing import NamedTuple

from repository_metadata import repository_path, repository_root


REPOSITORY_ROOT = repository_root(__file__)
BUDGET_TABLE = repository_path("system_parameters", REPOSITORY_ROOT)

try:
    import tiktoken
except ImportError:  # tiktoken is optional for environments that only need the fallback.
    tiktoken = None


class Measurement(NamedTuple):
    count: int
    unit: str
    method: str


class Budget(NamedTuple):
    count: int
    unit: str


_BUDGET_ROW = re.compile(r"^\|\s*([^|]+?)\s*\|\s*([^|]+?)\s*\|")
_BUDGET_VALUE = re.compile(r"([\d,]+)\s*(tokens?|lines?)", re.IGNORECASE)


def _token_encoding():
    if tiktoken is None:
        return None
    try:
        return tiktoken.get_encoding("cl100k_base")
    except (KeyError, ValueError):
        return None


def measure(path: str | Path, content: str | None = None) -> Measurement:
    """Measure a file's content; templates use lines and other files use tokens."""
    file_path = Path(path)
    if content is None:
        content = file_path.read_text(encoding="utf-8")

    normalized_path = file_path.as_posix().lower()
    if "/.github/templates/" in f"/{normalized_path.strip('/')}/":
        return Measurement(len(content.splitlines()), "lines", "lines")

    encoding = _token_encoding()
    if encoding is not None:
        return Measurement(len(encoding.encode(content)), "tokens", "tiktoken")
    return Measurement(math.ceil(len(content) / 4), "tokens", "approx")


def _parse_budget_table(
    path: str | Path | None = None, root: str | Path = REPOSITORY_ROOT
) -> dict[str, Budget]:
    """Parse budget rows from the Token Budgets section of the authority file."""
    parameter_file = Path(path) if path is not None else repository_path("system_parameters", root)
    text = parameter_file.read_text(encoding="utf-8")
    section = re.search(
        r"^##\s+Token Budgets\s*$([\s\S]*?)(?=^##\s|\Z)", text, re.MULTILINE
    )
    if section is None:
        raise ValueError(f"Token Budgets table not found in {path}")

    budgets: dict[str, Budget] = {}
    for line in section.group(1).splitlines():
        row = _BUDGET_ROW.match(line)
        if row is None or row.group(1).strip().lower() == "parameter":
            continue
        value = _BUDGET_VALUE.search(row.group(2))
        if value is None:
            continue
        budgets[row.group(1).strip()] = Budget(
            int(value.group(1).replace(",", "")),
            "lines" if value.group(2).lower().startswith("line") else "tokens",
        )
    return budgets


def _budget_row_for(path: str | Path) -> str | None:
    normalized_path = Path(path).as_posix().lower()
    padded_path = f"/{normalized_path.strip('/')}/"
    if "/.github/templates/" in padded_path:
        return "Template file max"
    if Path(path).name.lower() == "skill.md":
        return "SKILL.md body max"
    if normalized_path.endswith(".instructions.md"):
        return "Instruction file max"
    if normalized_path.endswith(".agent.md"):
        return "Agent file max"
    if normalized_path.endswith(".prompt.md"):
        return "Simple prompt max"
    if "/.copilot/context/" in padded_path:
        return "Context file max"
    return None


def budget_for(
    path: str | Path,
    type_override: str | None = None,
    budget_file: str | Path | None = None,
    root: str | Path = REPOSITORY_ROOT,
) -> int | None:
    """Return the parsed budget for a file, or None when it has no mapped type."""
    budgets = _parse_budget_table(budget_file, root)
    row_name = type_override if type_override is not None else _budget_row_for(path)
    if row_name is None:
        return None
    for name, budget in budgets.items():
        if name.casefold() == row_name.casefold():
            return budget.count
    raise ValueError(f"Unknown budget row: {row_name}")


def classify(size: int, budget: int | None, baseline: int | None = None) -> str:
    """Classify the current size relative to its budget and optional baseline size."""
    if budget is None:
        return "unbudgeted"
    if size <= budget:
        return "within"
    if baseline is None or baseline <= budget:
        return "over-new"
    if size > baseline:
        return "over-grown"
    return "over-held"


def _validate_commit(commit: str) -> None:
    result = subprocess.run(
        ["git", "rev-parse", "--verify", "--quiet", f"{commit}^{{commit}}"],
        cwd=REPOSITORY_ROOT,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        check=False,
    )
    if result.returncode:
        raise ValueError(f"baseline commit does not exist: {commit}")


def _baseline_content(commit: str, path: str | Path) -> str | None:
    absolute_path = Path(path).resolve()
    try:
        relative_path = absolute_path.relative_to(REPOSITORY_ROOT).as_posix()
    except ValueError as error:
        raise ValueError(f"baseline path is outside the repository: {path}") from error

    result = subprocess.run(
        ["git", "show", f"{commit}:{relative_path}"],
        cwd=REPOSITORY_ROOT,
        capture_output=True,
        check=False,
    )
    if result.returncode:
        return None
    return result.stdout.decode("utf-8", errors="replace")


def _configure_utf8_output() -> None:
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is not None:
            reconfigure(encoding="utf-8")


def main(argv: list[str] | None = None) -> int:
    _configure_utf8_output()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("paths", nargs="+", help="files to measure")
    parser.add_argument("--baseline", help="commit to compare against")
    parser.add_argument("--type", dest="budget_type", help="budget table row to apply")
    args = parser.parse_args(argv)

    try:
        if args.baseline:
            _validate_commit(args.baseline)
        budgets = _parse_budget_table()
        override = args.budget_type
        if override is not None and not any(
            row.casefold() == override.casefold() for row in budgets
        ):
            raise ValueError(f"Unknown budget row: {override}")

        totals = {"over-new": 0, "over-grown": 0, "over-held": 0}
        for path_text in args.paths:
            path = Path(path_text)
            current = measure(path)
            row_name = override if override is not None else _budget_row_for(path)
            row = next(
                (
                    budget
                    for name, budget in budgets.items()
                    if row_name is not None and name.casefold() == row_name.casefold()
                ),
                None,
            )
            if row_name is not None and row is None:
                raise ValueError(f"Unknown budget row: {row_name}")

            baseline_measurement = None
            if args.baseline:
                old_content = _baseline_content(args.baseline, path)
                if old_content is not None:
                    baseline_measurement = measure(path, old_content)

            status = classify(
                current.count,
                row.count if row else None,
                baseline_measurement.count if baseline_measurement else None,
            )
            if status in totals:
                totals[status] += 1

            budget_text = str(row.count) if row is not None else "n/a"
            line = (
                f"{path_text}: {current.count} {current.unit} ({current.method}), "
                f"budget {budget_text}, {status}"
            )
            if baseline_measurement is not None:
                line += f", baseline {baseline_measurement.count}"
            print(line)

        failed = totals["over-new"] + totals["over-grown"]
        result = "fail" if failed else "pass"
        print(
            f"size: {result} — {totals['over-new']} over-new, "
            f"{totals['over-grown']} over-grown, {totals['over-held']} over-held"
        )
        return 1 if failed else 0
    except (OSError, UnicodeError, ValueError) as error:
        print(f"size: error — {error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
