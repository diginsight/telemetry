#!/usr/bin/env python3
"""Lint work-item plans and analyses without modifying their source files."""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import re
import sys
from dataclasses import dataclass
from datetime import datetime, timedelta
from functools import lru_cache
from pathlib import Path
from typing import Any, Iterable

import yaml

import metadata_layout
from repository_metadata import repository_path, repository_root as metadata_repository_root


# Parameter authority: .copilot/context/04.00-planning/10.50-system-parameters.md
LIMITS = {
    "analysis_body_words": {"target": 3000, "limit": 5000},
    "analysis_brief_words": 400,
    "plan_body_words": {"target": 2000, "limit": 3000},
    "work_item_frontmatter_lines": 120,
    "active_decisions": 8,
    "execution_entry_lines": {"limit": 16, "evidence_locators": 3},
    "dated_checkpoint_headings": 0,
    "session_minutes": {"default": 15},
    "session_delegate_runs": {"default": 5, "ceiling": 20},
    "session_ai_units": {"default": 200},
    "hard_cap_multiplier": 3,
    "estimate_headroom": 0.20,
    "estimate_overrun": 0.50,
    "unit_retries": 1,
    "planning_session": {
        "minutes": 45,
        "context_tier": "default",
        "max_effort": "high",
    },
    "owner_decisions_per_question": 3,
}
WORD_RE = re.compile(r"\b[\w]+(?:['’\-][\w]+)*\b", re.UNICODE)
DATE_RE = re.compile(r"\b\d{4}-\d{2}-\d{2}\b")
HASH_RE = re.compile(r"(?i)\b[0-9a-f]{64}\b")
FENCE_RE = re.compile(r"^\s*(`{3,}|~{3,})", re.MULTILINE)
# Numbers glued to words ("18launches", "and39") read as noise and once let compressed text pass
# the body budget as single words, so each glued run is counted separately and reported.
GLUED_TOKEN_RE = re.compile(
    r"(?<![\w.`\\])(?:[A-Za-z]*[a-z]{3,}\d+[A-Za-z]*|\d+(?:\.\d+)?[a-z]{3,}[A-Za-z]*|\d+AIU)"
    r"(?![\w`\\]|\.\w)"
)
GLUED_BOUNDARY_RE = re.compile(r"(?<=[A-Za-z])(?=\d)|(?<=\d)(?=[A-Za-z])|(?<=[a-z])(?=[A-Z])")
GLUED_ALLOWED = frozenset({
    "utf8", "utf16", "sha1", "sha256", "sha384", "sha512", "base64", "ipv4", "ipv6", "http2",
    "http3", "oauth2", "win32", "win64", "arm64", "amd64", "python3", "net8", "net9",
})
INLINE_CODE_RE = re.compile(r"`[^`\n]*`")
LINK_TARGET_RE = re.compile(r"\]\([^)\n]*\)")
OWNER_PLACEHOLDER_RE = re.compile(r"<[^<>\r\n]*\|[^<>\r\n]*>")
EVIDENCE_LOCATOR_RE = re.compile(
    r"(?:https?://\S+|(?:[\w.-]+/)+[\w.-]+\.(?:md|cs|py|json|yml|yaml)|"
    r"(?:#|PR\s*#|issue\s*#)\d+)",
    re.IGNORECASE,
)
EXCLUDED_EVIDENCE_KEYS = {"intake", "stop", "variance", "cost"}
STEP_ID_RE = re.compile(
    r"^(?:[A-Z]\d+(?:\.\d+)*-)?[a-z0-9]+(?:-[a-z0-9]+)*$"
)
STEP_REFERENCE_RE = re.compile(
    r"\b(?:[A-Z]\d+(?:\.\d+)*-)?[a-z0-9]+(?:-[a-z0-9]+)+\b",
    re.IGNORECASE,
)
BLOCKER_ID_RE = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")
CROSS_PLAN_NEEDS_RE = re.compile(
    r"(?P<path>[^\s,;|`]+\.plan\.md)#(?P<step>"
    r"(?:[A-Z]\d+(?:\.\d+)*-)?[a-z0-9]+(?:-[a-z0-9]+)*)",
    re.IGNORECASE,
)
BACKGROUND_RE = re.compile(r"\s*·\s*background\s*~\s*(\d+(?:\.\d+)?)\s*min\s*$", re.IGNORECASE)
SESSION_TABLE_HEADERS = {"Session", "Agent", "Model", "Minutes", "AI units", "Delegate runs"}
SESSION_REFERENCE_RE = re.compile(r"\bsession\s+(\d+)\b", re.IGNORECASE)
SESSION_NODE_RE = re.compile(r"\bS(\d+)\b")
SETUP_FIELDS = tuple(
    (
        key,
        re.compile(
            r"^\s*(?:[-*+]\s+)?(?:\*\*)?(?:" + label + r")(?:\*\*)?\s*:\s*(.+?)\s*$",
            re.IGNORECASE,
        ),
    )
    for key, label in (
        ("agent", "executor|agent"),
        ("model", "model"),
        ("effort", "reasoning effort"),
        ("tier", "context tier"),
    )
)
SETUP_LABELS = {
    "agent": "Executor",
    "model": "Model",
    "effort": "Reasoning effort",
    "tier": "Context tier",
}
READINESS_CRITERIA = {
    "goal fit",
    "clear",
    "unambiguous",
    "consistent",
    "executable",
    "efficient",
    "safe",
}
BLOCKER_HEADERS = {
    "blocker",
    "criterion · check",
    "why it blocks",
    "best resolution",
    "resolver and cost",
    "gates",
}
@dataclass(frozen=True)
class Finding:
    path: str
    line: int
    check_id: str
    message: str
    severity: str = "error"


def parse_args(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Lint work-item plan, analysis and processing-brief Markdown files."
    )
    parser.add_argument("paths", nargs="+", metavar="path")
    parser.add_argument("--kind", choices=("plan", "analysis", "brief"))
    return parser.parse_args(argv)


def kind_for(path: str, override: str | None) -> str:
    if override:
        return override
    if path.endswith(".plan.md"):
        return "plan"
    if path.endswith(".analysis.md"):
        return "analysis"
    if path.endswith(".brief.md"):
        return "brief"
    raise ValueError(
        f"{path}: expected a .plan.md, .analysis.md or .brief.md suffix (or --kind)"
    )


BRIEF_REQUIRED_FIELDS = {
    "goal and units",
    "frozen inputs",
    "write set",
    "authority",
    "method",
    "decided defaults",
    "checks",
    "stop conditions",
    "telemetry",
    "commands",
    "exemptions",
    "budget",
}


def lint_brief_text(path: str, text: str, *, severity: str = "error") -> list[Finding]:
    findings: list[Finding] = []

    def add(check_id: str, message: str, line: int = 1) -> None:
        findings.append(Finding(path, line, check_id, message, severity))

    tables = markdown_tables(text)
    field_tables = [
        (line, header, rows)
        for line, header, rows in tables
        if len(header) == 2
        and normalized_cell(header[0]) == "field"
        and normalized_cell(header[1]) in {"content", "value", "required content"}
    ]
    fields: dict[str, tuple[str, int]] = {}
    for line, header, rows in field_tables:
        headers = [normalized_cell(value).casefold() for value in header]
        field_column = headers.index("field")
        content_column = next(
            index
            for index, value in enumerate(headers)
            if value in {"content", "value", "required content"}
        )
        for row_line, cells in rows:
            if field_column >= len(cells) or content_column >= len(cells):
                continue
            name = re.sub(r"\s+", " ", normalized_cell(cells[field_column]).casefold())
            value = re.sub(r"\s+", " ", cells[content_column]).strip()
            if name:
                fields[name] = (value, row_line or line)

    aliases = {
        "goal and units": ("goal and units", "goal", "units", "units, in order"),
        "frozen inputs": ("frozen inputs",),
        "write set": ("write set",),
        "authority": ("authority",),
        "method": ("method", "tier · shape", "tier and shape"),
        "decided defaults": ("decided defaults",),
        "checks": ("checks",),
        "stop conditions": ("stop conditions", "stop"),
        "telemetry": ("telemetry",),
        "commands": ("commands",),
        "exemptions": ("exemptions",),
        "budget": ("budget",),
    }
    resolved: dict[str, tuple[str, int]] = {}
    for required, names in aliases.items():
        value = next((fields[name] for name in names if name in fields), None)
        if value is None or not value[0]:
            add("brief-completeness", f"missing or empty {required} field")
        else:
            resolved[required] = value

    if not field_tables:
        add("brief-completeness", "no Field/Content table")

    input_text = resolved.get("frozen inputs", ("", 1))[0]
    write_text = resolved.get("write set", ("", 1))[0]
    path_pattern = re.compile(r"`([^`]+)`")
    code_paths = {
        token.strip()
        for token in path_pattern.findall(input_text)
        if re.search(r"[\\/]", token) and not token.startswith(("http:", "https:"))
    }
    linked_paths = {
        target.strip()
        for target in re.findall(r"\]\(([^)]+)\)", input_text)
        if re.search(r"[\\/]", target)
        and not target.startswith(("http:", "https:", "#"))
    }
    input_paths = code_paths | linked_paths
    write_paths = {
        token.strip()
        for token in path_pattern.findall(write_text)
        if re.search(r"[\\/]", token) and not token.startswith(("http:", "https:"))
    }
    if not input_paths:
        add("brief-inputs", "frozen inputs must name at least one path")
    else:
        work_item_root = Path(path).resolve().parents[2]
        for relative in sorted(input_paths):
            candidate = Path(relative)
            if relative in linked_paths:
                base = Path(path).resolve().parent
            elif relative.startswith("./"):
                base = work_item_root
            else:
                base = repository_root()
            resolved_path = (base / candidate).resolve()
            if not resolved_path.is_file():
                add(
                    "brief-inputs",
                    f"frozen input does not exist: {relative}",
                    resolved["frozen inputs"][1],
                )
    if not write_paths:
        add("brief-write-set", "write set must name at least one path")
    normalized_writes = sorted(path.replace("\\", "/").rstrip("/").casefold() for path in write_paths)
    if len(normalized_writes) != len(set(normalized_writes)):
        add("brief-write-set", "write set contains duplicate paths")
    for index, left in enumerate(normalized_writes):
        for right in normalized_writes[index + 1 :]:
            if left.startswith(right + "/") or right.startswith(left + "/"):
                add("brief-write-set", f"write paths overlap: {left} and {right}")
    normalized_inputs = {
        item.replace("\\", "/").removeprefix("./").casefold()
        for item in input_paths
    }
    for write_path in normalized_writes:
        if write_path.removeprefix("./") in normalized_inputs:
            add("brief-write-set", f"write path is also a frozen input: {write_path}")
    for raw_path in sorted(write_paths):
        normalized_path = raw_path.replace("\\", "/")
        if (
            not normalized_path.endswith(".md")
            or normalized_path.startswith("./")
            or normalized_path.startswith(".metadata/")
        ):
            continue
        companion = (
            ".metadata/"
            + (normalized_path[1:] if normalized_path.startswith(".") else normalized_path)[:-3]
            + ".metadata.md"
        )
        normalized_companion = companion.casefold()
        if (
            (repository_root() / companion).is_file()
            and normalized_companion not in normalized_writes
        ):
            add(
                "brief-companions",
                f"write set omits existing metadata companion {companion} of {normalized_path}",
                resolved["write set"][1],
            )

    judgement, judgement_line = fields.get("judgement", ("", 1))
    open_points = re.search(r"\b(?:open judgement points?|open decisions?)\s*:\s*(\d+)\b", judgement, re.I)
    if open_points and int(open_points.group(1)) > 3:
        add("brief-judgement-limit", "more than three open judgement points", judgement_line)
    elif not open_points:
        numbered = re.findall(r"(?m)^\s*(?:[-*]\s+|\d+[.)]\s+)\S", judgement)
        if len(numbered) > 3:
            add("brief-judgement-limit", "more than three open judgement points", judgement_line)

    check_table = next(
        (
            (line, header, rows)
            for line, header, rows in tables
            if {"check", "when", "pass", "on failure"}.issubset(
                {normalized_cell(value).casefold() for value in header}
            )
        ),
        None,
    )
    if check_table is None or not check_table[2]:
        add("brief-checks", "checks must define at least one named check")
    else:
        headers = [normalized_cell(value).casefold() for value in check_table[1]]
        for row_line, cells in check_table[2]:
            values = {
                header: normalized_cell(cells[index]) if index < len(cells) else ""
                for index, header in enumerate(headers)
            }
            if any(not values.get(column) for column in ("check", "when", "pass", "on failure")):
                add("brief-checks", "check rows require Check, When, Pass and On failure", row_line)

    return findings


def frontmatter_parts(text: str) -> tuple[list[str] | None, str, int]:
    lines = text.splitlines()
    if not lines or lines[0].strip() != "---":
        return None, "", 0
    for index in range(1, len(lines)):
        if lines[index].strip() in ("---", "..."):
            return lines[1:index], "\n".join(lines[index + 1 :]), index + 2
    return None, "", 0


def line_for_node(node: yaml.Node | None, default: int = 1) -> int:
    return node.start_mark.line + 2 if node is not None else default


def mapping_value(node: yaml.Node | None, key: str) -> yaml.Node | None:
    if not isinstance(node, yaml.MappingNode):
        return None
    for key_node, value_node in node.value:
        if isinstance(key_node, yaml.ScalarNode) and key_node.value == key:
            return value_node
    return None


def mapping_value_data(data: Any, key: str) -> Any:
    return data.get(key) if isinstance(data, dict) else None


def merged_work_item_metadata(
    text: str,
    path: str,
    frontmatter: dict[str, Any],
    family: str = "plan",
    layouts: dict[str, metadata_layout.FamilyLayout] | None = None,
) -> tuple[dict[str, Any], yaml.Node | None, int]:
    layouts = layouts or metadata_layout.load_layout(root=repository_root())
    layout = layouts.get(family)
    if layout is None:
        return dict(frontmatter), None, 0
    closing, closing_node, closing_offset, _, _ = metadata_layout._closing_metadata(
        text, path
    )
    merged = dict(frontmatter)
    for key in layout.closing:
        if key in closing:
            merged.setdefault(key, closing[key])
    return merged, closing_node, closing_offset


def strip_non_body(text: str) -> str:
    lines = text.splitlines()
    result: list[str] = []
    fence_char: str | None = None
    fence_len = 0
    in_comment = False
    for line in lines:
        if fence_char is not None:
            close = re.match(r"^\s*(" + re.escape(fence_char) + r"{%d,})\s*$" % fence_len, line)
            if close:
                fence_char = None
                fence_len = 0
            continue
        if not in_comment:
            fence = FENCE_RE.match(line)
            if fence:
                marker = fence.group(1)
                fence_char, fence_len = marker[0], len(marker)
                continue

        cleaned: list[str] = []
        cursor = 0
        while cursor < len(line):
            if in_comment:
                end = line.find("-->", cursor)
                if end == -1:
                    cursor = len(line)
                    break
                cursor = end + 3
                in_comment = False
            else:
                start = line.find("<!--", cursor)
                if start == -1:
                    cleaned.append(line[cursor:])
                    break
                cleaned.append(line[cursor:start])
                cursor = start + 4
                in_comment = True
        result.append("".join(cleaned))
    return "\n".join(result)


def glued_runs(text: str) -> list[str]:
    """Return numbers glued to words in prose, skipping inline code and link targets."""
    prose = LINK_TARGET_RE.sub("](", INLINE_CODE_RE.sub(" ", text))
    return [
        token
        for token in GLUED_TOKEN_RE.findall(prose)
        if token.casefold() not in GLUED_ALLOWED and not re.fullmatch(r"[0-9a-fA-F]+", token)
    ]


def count_words(text: str) -> int:
    body = strip_non_body(text)
    return len(WORD_RE.findall(body)) + sum(
        len(GLUED_BOUNDARY_RE.findall(token)) for token in glued_runs(body)
    )


def glued_token_lines(text: str) -> list[tuple[int, str]]:
    """Return (line, token) for glued numbers outside code fences; plain-text fences are read."""
    found: list[tuple[int, str]] = []
    fence: str | None = None
    skip = False
    for number, line in enumerate(text.splitlines(), start=1):
        marker = FENCE_RE.match(line)
        if marker:
            if fence is None:
                fence = marker.group(1)
                skip = line.strip()[len(fence):].strip().casefold() not in ("", "text")
                continue
            if marker.group(1)[0] == fence[0] and len(marker.group(1)) >= len(fence):
                fence, skip = None, False
                continue
        if fence is not None and skip:
            continue
        found.extend((number, token) for token in glued_runs(line))
    return found


def session_state_findings(
    step_header: list[str],
    step_rows: list[tuple[int, list[str]]],
    session_header: list[str],
    session_rows: list[tuple[int, list[str]]],
    handoff_section: str,
) -> list[tuple[int, str]]:
    """Compare each session's table State and heading suffix with its Steps rows (plan-marking)."""
    state_column = table_column(step_header, "State")
    session_column = table_column(step_header, "Session")
    if state_column is None or session_column is None:
        return []
    rows_done: dict[int, list[bool]] = {}
    for _, cells in step_rows:
        if max(state_column, session_column) >= len(cells):
            continue
        number = re.match(r"\s*(\d+)", normalized_cell(cells[session_column]))
        if number:
            rows_done.setdefault(int(number.group(1)), []).append(
                cells[state_column].strip().startswith("✅")
            )
    headings = {
        int(match.group(1)): "(✅ done)" in match.group(2)
        for text_line in handoff_section.splitlines()
        if (match := re.match(r"^#{3,4}\s+Session\s+(\d+)\b(.*)$", text_line))
    }
    findings: list[tuple[int, str]] = []
    for row in session_table_rows(session_header, session_rows):
        states = rows_done.get(row["session"])
        if not states:
            continue
        done = all(states)
        open_rows = states.count(False)
        problems: list[str] = []
        if done and row["pending"]:
            problems.append("its sessions-table State is not ✅ done")
        if not done and not row["pending"]:
            problems.append("its sessions-table State says ✅ done")
        heading_done = headings.get(row["session"])
        if heading_done is not None and heading_done != done:
            problems.append("its heading says (✅ done)" if heading_done else "its heading lacks (✅ done)")
        if problems:
            summary = (
                f"all {len(states)} rows are ✅ done" if done
                else f"{open_rows} of {len(states)} rows remain open"
            )
            findings.append(
                (row["line"], f"session {row['session']}: {summary}, but {'; '.join(problems)} (plan-marking)")
            )
    return findings


def headings(text: str) -> list[tuple[int, int, str]]:
    return [
        (index + 1, len(match.group(1)), match.group(2).strip())
        for index, line in enumerate(text.splitlines())
        if (match := re.match(r"^\s*(#{1,6})\s+(.+?)\s*#*\s*$", line))
    ]


def first_heading_after_toc(text: str) -> tuple[int, str] | None:
    h2s = [(line, title) for line, level, title in headings(text) if level == 2]
    toc_index = next(
        (
            index
            for index, (_, title) in enumerate(h2s)
            if "table of contents" in title.casefold() or title.casefold() in ("contents", "toc")
        ),
        None,
    )
    if toc_index is None:
        return h2s[0] if h2s else None
    return h2s[toc_index + 1] if toc_index + 1 < len(h2s) else None


def normalized_heading(title: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"[^\w\s]", " ", title.casefold())).strip()


def is_exit_criteria_heading(title: str) -> bool:
    normalized = normalized_heading(title)
    return re.fullmatch(
        r"exit criteria(?:\s+(?:todo|done|blocked|pending|in progress))?",
        normalized,
    ) is not None


def section_after_heading(text: str, line_number: int) -> str:
    lines = text.splitlines()
    start = max(line_number, 1)
    for index in range(start, len(lines)):
        if re.match(r"^\s*##\s+", lines[index]):
            return "\n".join(lines[start:index])
    return "\n".join(lines[start:])


def subsection_after_heading(text: str, title: str) -> tuple[int, str] | None:
    lines = text.splitlines()
    target = normalized_heading(title)
    for index, line in enumerate(lines):
        match = re.match(r"^\s*(#{3,6})\s+(.+?)\s*#*\s*$", line)
        if not match or normalized_heading(match.group(2)) != target:
            continue
        end = len(lines)
        for next_index in range(index + 1, len(lines)):
            next_heading = re.match(r"^\s*(#{1,6})\s+", lines[next_index])
            if next_heading and len(next_heading.group(1)) <= len(match.group(1)):
                end = next_index
                break
        return index + 1, "\n".join(lines[index + 1 : end])
    return None


def headings_after_toc(text: str) -> list[tuple[int, str]]:
    h2s = [(line, title) for line, level, title in headings(text) if level == 2]
    toc_index = next(
        (
            index
            for index, (_, title) in enumerate(h2s)
            if "table of contents" in title.casefold()
            or title.casefold() in ("contents", "toc")
        ),
        None,
    )
    return h2s[toc_index + 1 :] if toc_index is not None else h2s


def markdown_cells(line: str) -> list[str]:
    return [cell.strip() for cell in line.strip().strip("|").split("|")]


def is_table_separator(line: str) -> bool:
    cells = markdown_cells(line)
    return bool(cells) and all(re.fullmatch(r":?-{3,}:?", cell) for cell in cells)


def markdown_tables(text: str) -> list[tuple[int, list[str], list[tuple[int, list[str]]]]]:
    lines = text.splitlines()
    tables: list[tuple[int, list[str], list[tuple[int, list[str]]]]] = []
    index = 0
    while index < len(lines):
        if not lines[index].lstrip().startswith("|"):
            index += 1
            continue
        start = index
        table_lines: list[tuple[int, str]] = []
        while index < len(lines) and lines[index].lstrip().startswith("|"):
            table_lines.append((index + 1, lines[index]))
            index += 1
        if len(table_lines) < 2 or not is_table_separator(table_lines[1][1]):
            continue
        header = markdown_cells(table_lines[0][1])
        rows = [
            (line_number, markdown_cells(line))
            for line_number, line in table_lines[2:]
        ]
        tables.append((start + 1, header, rows))
    return tables


def normalized_cell(value: str) -> str:
    value = re.sub(r"[*_`]", "", value)
    return re.sub(r"\s+", " ", value).strip().casefold()


def matching_table(
    text: str, required_headers: set[str]
) -> tuple[int, list[str], list[tuple[int, list[str]]]] | None:
    required = {header.casefold() for header in required_headers}
    return next(
        (
            table
            for table in markdown_tables(text)
            if required.issubset({normalized_cell(cell) for cell in table[1]})
        ),
        None,
    )


def matching_table_containing(
    text: str, required_headers: set[str]
) -> tuple[int, list[str], list[tuple[int, list[str]]]] | None:
    required = {header.casefold() for header in required_headers}
    return next(
        (
            table
            for table in markdown_tables(text)
            if all(
                any(header in normalized_cell(cell) for cell in table[1])
                for header in required
            )
        ),
        None,
    )


def fenced_blocks(text: str) -> list[tuple[int, str]]:
    blocks: list[tuple[int, str]] = []
    opening: re.Match[str] | None = None
    opening_line = 0
    content: list[str] = []
    for line_number, line in enumerate(text.splitlines(), start=1):
        fence = FENCE_RE.match(line)
        if opening is None:
            if fence:
                opening = fence
                opening_line = line_number
                content = []
        elif re.fullmatch(
            r"\s*"
            + re.escape(opening.group(1)[0])
            + r"{"
            + str(len(opening.group(1)))
            + r",}\s*",
            line,
        ):
            blocks.append((opening_line, "\n".join(content)))
            opening = None
        else:
            content.append(line)
    return blocks


def start_messages(text: str, plan_name: str) -> list[tuple[int, str]]:
    lines = text.splitlines()
    blocks = fenced_blocks(text)
    messages: list[tuple[int, str]] = []
    previous_end = 0
    for line_number, content in blocks:
        context = "\n".join(lines[max(previous_end, line_number - 5) : line_number - 1])
        if (
            re.search(r"\b(?:paste|start message)\b", context, re.IGNORECASE)
            or plan_name.casefold() in content.casefold()
        ):
            messages.append((line_number, content))
        previous_end = line_number
    return messages


def readiness_result_table(
    section: str,
) -> tuple[int, list[str], list[tuple[int, list[str]]]] | None:
    return matching_table(section, {"Result"})


def table_column(header: list[str], name: str) -> int | None:
    return next(
        (
            index
            for index, cell in enumerate(header)
            if normalized_cell(cell) == name.casefold()
        ),
        None,
    )


def table_column_containing(header: list[str], name: str) -> int | None:
    return next(
        (
            index
            for index, cell in enumerate(header)
            if name.casefold() in normalized_cell(cell)
        ),
        None,
    )


def empty_cell(value: str) -> bool:
    return normalized_cell(value) in ("", "-", "—", "none", "n/a", "not applicable")


def repository_root() -> Path:
    return metadata_repository_root(__file__)


def system_parameter_integer(name: str, root: Path | None = None) -> int | None:
    parameter_file = repository_path("system_parameters", root or repository_root())
    try:
        lines = parameter_file.read_text(encoding="utf-8").splitlines()
    except (OSError, UnicodeError):
        return None
    for line in lines:
        cells = [cell.strip() for cell in line.strip().strip("|").split("|")]
        if len(cells) < 2 or cells[0].strip("`* ").casefold() != name.casefold():
            continue
        match = re.search(r"\b(\d+)\b", cells[1])
        if match:
            return int(match.group(1))
    return None


def plan_concurrency_lane_limit(root: Path | None = None) -> int | None:
    return system_parameter_integer("plan_concurrency_lanes", root)


def judgement_call_limit(root: Path | None = None) -> int | None:
    return system_parameter_integer("judgement_calls_per_session", root)


def host_delegate_limit(root: Path | None = None) -> int | None:
    host_root = root or repository_root()
    parameter_file = host_root / "AGENTS.md"
    if not parameter_file.exists():
        parameter_file = host_root / ".github" / "copilot-instructions.md"
    try:
        lines = parameter_file.read_text(encoding="utf-8").splitlines()
    except (OSError, UnicodeError):
        return None
    for line in lines:
        cells = [cell.strip() for cell in line.strip().strip("|").split("|")]
        if len(cells) < 2 or "delegate concurrency budget" not in cells[0].casefold():
            continue
        match = re.search(r"\b(\d+)\b", cells[1])
        if match:
            return int(match.group(1))
    return None


def agent_identity(value: Any) -> str:
    """Return the agent a declaration or session cell selects, without its commentary."""
    text = normalized_cell(str(value or ""))
    text = re.split(r"\s+[—–-]\s+|\s*[(;,:]", text, maxsplit=1)[0].strip()
    return "default" if text in ("default", "default agent") else text


@lru_cache(maxsize=4)
def _agent_registry(agents_root: str) -> tuple[frozenset[str], dict[str, frozenset[str]]]:
    names: set[str] = set()
    allow_lists: dict[str, frozenset[str]] = {}
    for agent_file in sorted(Path(agents_root).rglob("*.agent.md")):
        try:
            fm_lines, _, _ = frontmatter_parts(agent_file.read_text(encoding="utf-8"))
            data = yaml.safe_load("\n".join(fm_lines)) if fm_lines is not None else None
        except (OSError, UnicodeError, yaml.YAMLError):
            continue
        declared_name = data.get("name") if isinstance(data, dict) else None
        name = (
            declared_name.strip() if isinstance(declared_name, str) and declared_name.strip()
            else agent_file.name[: -len(".agent.md")]
        ).casefold()
        names.add(name)
        allowed = data.get("agents") if isinstance(data, dict) else None
        if isinstance(allowed, list) and allowed:
            allow_lists[name] = frozenset(
                str(item).strip().casefold() for item in allowed if str(item).strip()
            )
    return frozenset(names), allow_lists


def agent_registry(root: Path | None = None) -> tuple[frozenset[str], dict[str, frozenset[str]]]:
    """Return known agent names and each orchestrator's `agents:` allow-list."""
    agents_root = repository_path("agents", root or repository_root(), section="roots")
    return _agent_registry(str(agents_root))


def declared_delegate_agents(delegates: Any, known: frozenset[str]) -> list[str]:
    """Return repository agents named at the start of executor.delegates entries."""
    found: list[str] = []
    for entry in delegates if isinstance(delegates, list) else []:
        name = agent_identity(entry).casefold()
        if name in known and name not in found:
            found.append(name)
    return found


def session_table_rows(
    header: list[str], rows: list[tuple[int, list[str]]]
) -> list[dict[str, Any]]:
    """Parse How to run session rows: number, agent, settings, state and Starts after."""
    session_col = table_column_containing(header, "session")
    agent_col = table_column(header, "agent")
    settings_col = table_column_containing(header, "model")
    state_col = table_column_containing(header, "state")
    after_col = table_column_containing(header, "starts after")
    parsed: list[dict[str, Any]] = []
    for line, cells in rows:
        def cell(column: int | None) -> str:
            return cells[column].strip() if column is not None and column < len(cells) else ""

        number = re.match(r"\s*(\d+)", normalized_cell(cell(session_col)))
        settings = [normalized_cell(part) for part in cell(settings_col).split("·")]
        parsed.append(
            {
                "line": line,
                "session": int(number.group(1)) if number else None,
                "agent": cell(agent_col),
                "settings": settings if len(settings) == 3 else None,
                "pending": not cell(state_col).startswith("✅"),
                "start_condition": cell(after_col),
                "starts_after": (
                    session_predecessors(cell(after_col))
                    if after_col is not None
                    else None
                ),
            }
        )
    return parsed


def session_predecessors(condition: str) -> set[int]:
    text = re.sub(r"`?[\w./-]+\.plan\.md`?|\bplan\s+\d+\b", "", condition, flags=re.I)
    return {int(value) for value in re.findall(r"\b(\d+)\b", text)}


PLAN_WAIT_RE = re.compile(
    r"\b(?:after|once|until)\s+(?:the\s+)?(?:plan\s+`?(?P<number>\d+)|"
    r"(?:plan\s+)?`?(?P<plan>[\w./-]+\.plan\.md))`?\s+"
    r"(?:(?:is|has been|has)\s+)?(?:done|complete[ds]?|finished)\b", re.I
)


def undeclared_launch_waits(
    message: str, starts_after: str, preconditions: Any, entry_rows: set[str]
) -> list[str]:
    declared = {
        Path(str(item["plan"])).name.casefold()
        for item in (preconditions if isinstance(preconditions, list) else [])
        if isinstance(item, dict) and item.get("kind") == "plan-status"
        and item.get("status") == "done" and item.get("plan")
        and isinstance(item.get("gates"), list) and entry_rows
        and entry_rows.issubset(str(row) for row in item["gates"])
    }
    missing = []
    for match in PLAN_WAIT_RE.finditer(message):
        targets = ({name for name in declared if re.match(re.escape(match["number"]) + r"[-.]", name)}
                   if match["number"] else {Path(match["plan"]).name.casefold()} & declared)
        if len(targets) != 1 or next(iter(targets)) not in starts_after.casefold():
            missing.append(match.group(0))
    return missing


def plan_session_rows(text: str) -> list[dict[str, Any]] | None:
    """Return the How to run session rows of a plan text, or None without a sessions table."""
    _, body, _ = frontmatter_parts(text)
    heading = next(
        (
            heading
            for heading in headings_after_toc(body)
            if normalized_heading(heading[1]) in ("how to run", "how to run this plan")
        ),
        None,
    )
    if heading is None:
        return None
    table = matching_table_containing(
        section_after_heading(body, heading[0]), SESSION_TABLE_HEADERS
    )
    return session_table_rows(table[1], table[2]) if table else None


OPPORTUNITY_HEADERS = {
    "step",
    "actor",
    "authority",
    "opens",
    "expires",
    "duration",
    "reserve",
    "delay loss",
    "fallback",
    "release",
}
MINUTES_RE = re.compile(r"(\d+(?:\.\d+)?)\s*(?:m|min|mins|minutes?)?")


@dataclass(frozen=True)
class Opportunity:
    """One declared expiring prerequisite; ``expires`` is None only for an explicit ``unknown``."""

    line: int
    step_id: str
    authority: str
    opens: datetime | None
    expires: datetime | None
    duration: float
    reserve: float
    fallback: str | None

    @property
    def granted(self) -> bool:
        return self.authority.startswith("granted:")

    @property
    def latest_safe_start(self) -> datetime | None:
        if self.expires is None:
            return None
        return self.expires - timedelta(minutes=self.duration + self.reserve)


def _zoned_time(value: str) -> datetime | None:
    try:
        moment = datetime.fromisoformat(value.strip().strip("`").replace("Z", "+00:00"))
    except ValueError:
        return None
    return moment if moment.utcoffset() is not None else None


def _minutes(value: str) -> float | None:
    match = MINUTES_RE.fullmatch(normalized_cell(value))
    return float(match.group(1)) if match else None


def plan_opportunities(text: str) -> tuple[list[Opportunity], list[tuple[int, str]]]:
    """Parse the optional Opportunities table; a plan without one yields no rows and no problems."""
    _, body, body_start_line = frontmatter_parts(text)
    table = matching_table(body, OPPORTUNITY_HEADERS)
    if table is None:
        return [], []
    headers, rows = table[1], table[2]
    columns = {name: table_column(headers, name) for name in OPPORTUNITY_HEADERS}
    opportunities: list[Opportunity] = []
    problems: list[tuple[int, str]] = []
    for row_line, cells in rows:
        line = body_start_line + row_line - 1

        def value(name: str) -> str:
            column = columns[name]
            return cells[column].strip() if column is not None and column < len(cells) else ""

        step_id = normalized_cell(value("step"))
        label = f"opportunity {step_id or '(unnamed)'}"
        before = len(problems)
        if not step_id:
            problems.append((line, f"{label}: step is required"))
        authority = normalized_cell(value("authority"))
        if authority not in ("pending", "owner-only") and not re.fullmatch(r"granted:\s*\S.*", authority):
            problems.append((line, f"{label}: authority must be `granted: <decision>`, `pending` or `owner-only`; timing never implies a grant"))
        opens: datetime | None = None
        if not empty_cell(value("opens")):
            opens = _zoned_time(value("opens"))
            if opens is None:
                problems.append((line, f"{label}: opens must be a zoned ISO-8601 time"))
        unknown = normalized_cell(value("expires")) == "unknown"
        expires = None if unknown else _zoned_time(value("expires"))
        if not unknown and expires is None:
            problems.append((line, f"{label}: expires must be a zoned ISO-8601 time or `unknown`"))
        duration = _minutes(value("duration"))
        reserve = _minutes(value("reserve"))
        if duration is None or duration <= 0:
            problems.append((line, f"{label}: duration must be positive minutes"))
        if reserve is None:
            problems.append((line, f"{label}: reserve must be nonnegative minutes"))
        if opens is not None and expires is not None and duration and reserve is not None:
            if expires <= opens:
                problems.append((line, f"{label}: interval ends before it opens"))
            elif opens + timedelta(minutes=duration + reserve) > expires:
                problems.append((line, f"{label}: duration plus reserve cannot fit the interval"))
        fallback = None if empty_cell(value("fallback")) else normalized_cell(value("fallback"))
        if len(problems) == before:
            opportunities.append(
                Opportunity(line, step_id, authority, opens, expires, duration, reserve, fallback)
            )
    return opportunities, problems


def opportunity_findings(
    text: str, step_ids: set[str]
) -> list[tuple[int, str]]:
    """Validate declared opportunities against Steps: unique, existing, approved fallback, no cycle."""
    opportunities, problems = plan_opportunities(text)
    findings = list(problems)
    seen: dict[str, int] = {}
    fallbacks: dict[str, str] = {}
    for item in opportunities:
        label = f"opportunity {item.step_id}"
        if item.step_id in seen:
            findings.append((item.line, f"{label}: duplicate row (first at line {seen[item.step_id]})"))
            continue
        seen[item.step_id] = item.line
        if item.step_id not in step_ids:
            findings.append((item.line, f"{label}: orphan row; no Steps row has this id"))
        if item.fallback is not None:
            if item.fallback == item.step_id or item.fallback not in step_ids:
                findings.append((item.line, f"{label}: fallback must name another existing step or `none`"))
            else:
                fallbacks[item.step_id] = item.fallback
    for start in sorted(fallbacks):
        current, path = start, [start]
        while current in fallbacks:
            current = fallbacks[current]
            if current == start:
                findings.append((seen[start], f"opportunity {start}: fallback cycle {' → '.join(path + [start])}"))
                break
            if current in path:
                break
            path.append(current)
    return findings


DELIVERABLE_HEADERS = {
    "deliverable",
    "session",
    "producer steps",
    "outputs",
    "acceptance checks",
    "external evidence",
}
DISPATCH_HEADERS = {
    "step",
    "agent",
    "targets",
    "template family",
    "handoff fields",
    "handoff sources",
    "capabilities",
}
TARGET_COUNT_WORDS = {
    "one": 1,
    "two": 2,
    "three": 3,
    "four": 4,
    "five": 5,
    "six": 6,
    "seven": 7,
    "eight": 8,
    "nine": 9,
    "ten": 10,
}


def _contract_items(value: str) -> list[str]:
    inline_items = [item.strip().strip("`") for item in INLINE_CODE_RE.findall(value)]
    if inline_items:
        return inline_items
    return [
        item.strip().strip("*_` ")
        for item in re.split(r"[,;\n]", value)
        if item.strip().strip("*_` ")
    ]


def _contract_path(value: str, plan_file: Path, root: Path) -> Path | None:
    locator = value.partition("#")[0].strip()
    if not locator:
        return None
    candidate = Path(locator)
    if candidate.is_absolute():
        return None
    if locator.startswith(("./", "../")) or "/" not in locator:
        candidate = plan_file.parent / candidate
    else:
        candidate = root / candidate
    resolved = candidate.resolve(strict=False)
    try:
        resolved.relative_to(root.resolve(strict=False))
    except ValueError:
        return None
    return resolved


def _source_locator_exists(value: str, plan_file: Path, root: Path) -> bool:
    path_text, separator, anchor = value.partition("#")
    path = _contract_path(path_text, plan_file, root)
    if path is None or not path.is_file():
        return False
    if not separator:
        return True
    try:
        source_text = path.read_text(encoding="utf-8")
    except (OSError, UnicodeError):
        return False
    expected = anchor.casefold().strip()
    return any(
        re.sub(r"[^a-z0-9]+", "-", title.casefold()).strip("-") == expected
        for _, _, title in headings(source_text)
    )


def _declared_target_cap(source_text: str, metadata: dict[str, Any]) -> tuple[int, str] | None:
    scope = metadata.get("scope")
    covered = scope.get("covers") if isinstance(scope, dict) else None
    source = " ".join(str(item) for item in covered) if isinstance(covered, list) else ""
    source += "\n" + source_text
    pattern = re.compile(
        r"\b(?:up to|at most)\s+(\d+|one|two|three|four|five|six|seven|eight|nine|ten)"
        r"\s+(?:compatible\s+)?(pages?|targets?)\b",
        re.IGNORECASE,
    )
    for match in pattern.finditer(source):
        raw_count = match.group(1).casefold()
        count = int(raw_count) if raw_count.isdigit() else TARGET_COUNT_WORDS[raw_count]
        return count, match.group(2).casefold()
    return None


def _dispatch_profiles(
    root: Path,
    plan_file: Path,
    line: int,
) -> tuple[dict[str, dict[str, Any]], list[Finding]]:
    findings: list[Finding] = []
    register_path = root / ".copilot" / "config" / "guidance" / "dispatch-register.yml"
    if not register_path.is_file():
        return {}, findings
    try:
        register = yaml.safe_load(register_path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, yaml.YAMLError) as error:
        findings.append(Finding(str(plan_file), line, "dispatch-register", f"cannot read dispatch register: {error}"))
        return {}, findings
    if (
        not isinstance(register, dict)
        or isinstance(register.get("schema_version"), bool)
        or register.get("schema_version") != 1
    ):
        findings.append(Finding(str(plan_file), line, "dispatch-register", "dispatch register must declare schema_version: 1"))
        return {}, findings
    entries = register.get("agents")
    if not isinstance(entries, dict):
        findings.append(Finding(str(plan_file), line, "dispatch-register", "dispatch register agents must be a mapping"))
        return {}, findings

    profiles: dict[str, dict[str, Any]] = {}
    for name, entry in entries.items():
        if not isinstance(name, str) or not name.strip() or not isinstance(entry, dict):
            findings.append(Finding(str(plan_file), line, "dispatch-register", "each dispatch agent requires a named mapping"))
            continue
        key = name.strip().casefold()
        source_value = entry.get("source")
        source = _contract_path(str(source_value or ""), plan_file, root)
        if source is None or not source.is_file():
            findings.append(Finding(str(plan_file), line, "dispatch-register", f"{name}: source does not resolve to a repository file"))
            continue
        try:
            source_bytes = source.read_bytes()
            source_text = source_bytes.decode("utf-8")
            fm_lines, _, _ = frontmatter_parts(source_text)
            metadata = yaml.safe_load("\n".join(fm_lines)) if fm_lines is not None else None
        except (OSError, UnicodeError, yaml.YAMLError) as error:
            findings.append(Finding(str(plan_file), line, "dispatch-register", f"{name}: cannot read declared agent source: {error}"))
            continue
        if not isinstance(metadata, dict):
            findings.append(Finding(str(plan_file), line, "dispatch-register", f"{name}: agent source has no YAML frontmatter"))
            continue
        declared_name = metadata.get("name")
        if not isinstance(declared_name, str) or declared_name.strip().casefold() != key:
            findings.append(Finding(str(plan_file), line, "dispatch-register", f"{name}: registered name does not match the agent declaration"))
        expected_hash = entry.get("source_sha256")
        actual_hash = hashlib.sha256(source_bytes).hexdigest()
        if not isinstance(expected_hash, str) or expected_hash.casefold() != actual_hash:
            findings.append(Finding(str(plan_file), line, "dispatch-register", f"{name}: agent source fingerprint is stale"))
        declared_tools = {
            str(item).casefold()
            for item in metadata.get("tools", [])
        } if isinstance(metadata.get("tools"), list) else set()
        registered_tools = entry.get("tools")
        if not isinstance(registered_tools, list) or not registered_tools or not {
            str(item).casefold() for item in registered_tools
        }.issubset(declared_tools):
            findings.append(Finding(str(plan_file), line, "dispatch-register", f"{name}: registered tools are not declared by the agent"))
        declared_capabilities = metadata.get("capabilities")
        registered_capabilities = entry.get("capabilities")
        capability_set = {
            str(item).strip().casefold()
            for item in declared_capabilities
        } if isinstance(declared_capabilities, list) else set()
        if not isinstance(registered_capabilities, list) or not {
            str(item).strip().casefold() for item in registered_capabilities
        }.issubset(capability_set):
            findings.append(Finding(str(plan_file), line, "dispatch-register", f"{name}: registered capabilities are not declared by the agent"))
        required_fields = entry.get("required_handoff_fields")
        if not isinstance(required_fields, list) or not required_fields or any(
            not isinstance(field, str) or field.casefold() not in source_text.casefold()
            for field in required_fields
        ):
            findings.append(Finding(str(plan_file), line, "dispatch-register", f"{name}: required handoff fields are missing from the agent source"))
        required_sources = entry.get("required_handoff_sources")
        if not isinstance(required_sources, list) or not required_sources or any(
            not isinstance(locator, str) or not _source_locator_exists(locator, plan_file, root)
            for locator in required_sources
        ):
            findings.append(Finding(str(plan_file), line, "dispatch-register", f"{name}: required handoff sources do not resolve"))
        model_tier = entry.get("model_tier")
        if not isinstance(model_tier, str) or model_tier.casefold() != str(metadata.get("model_tier", "")).casefold():
            findings.append(Finding(str(plan_file), line, "dispatch-register", f"{name}: registered model tier does not match the agent declaration"))
        target_cap = entry.get("target_cap")
        target_unit = entry.get("target_unit")
        declared_cap = _declared_target_cap(source_text, metadata)
        if target_cap is None:
            if declared_cap is not None or not isinstance(target_unit, str):
                findings.append(Finding(str(plan_file), line, "dispatch-register", f"{name}: unbounded target scope does not match the agent declaration"))
        elif (
            isinstance(target_cap, bool)
            or not isinstance(target_cap, int)
            or target_cap <= 0
            or not isinstance(target_unit, str)
            or declared_cap != (target_cap, target_unit.casefold())
        ):
            findings.append(Finding(str(plan_file), line, "dispatch-register", f"{name}: target cap does not match an explicit agent scope limit"))
        profiles[key] = {
            "target_cap": target_cap,
            "read_only": bool(declared_tools) and declared_tools <= {"read", "search", "grep", "glob"},
            "required_handoff_fields": required_fields if isinstance(required_fields, list) else [],
            "required_handoff_sources": required_sources if isinstance(required_sources, list) else [],
            "capabilities": registered_capabilities if isinstance(registered_capabilities, list) else [],
        }
    return profiles, findings


def _static_contract_findings(
    text: str,
    body: str,
    body_start_line: int,
    plan_file: Path,
    steps: list[dict[str, Any]],
    dependencies: dict[str, list[str]],
    executor: Any,
    status: str,
) -> list[Finding]:
    findings: list[Finding] = []

    def add(line: int, check_id: str, message: str) -> None:
        findings.append(Finding(str(plan_file), max(1, line), check_id, message))

    root = repository_root()
    step_by_id = {step["id"]: step for step in steps}
    checks_heading = next(
        (
            line
            for line, title in headings_after_toc(body)
            if normalized_heading(title) == "checks"
        ),
        None,
    )
    checks_table = (
        matching_table(section_after_heading(body, checks_heading), {"Check", "When", "Pass", "On failure"})
        if checks_heading is not None
        else None
    )
    check_column = table_column(checks_table[1], "Check") if checks_table else None
    check_ids = {
        normalized_cell(cells[check_column])
        for _, cells in checks_table[2]
        if check_column is not None and check_column < len(cells)
    } if checks_table else set()

    deliverables = matching_table(body, DELIVERABLE_HEADERS)
    if deliverables is None:
        if status in ("actionable", "in-progress"):
            add(body_start_line, "deliverable-path", "an actionable plan must bind every session to minimum deliverables and acceptance checks")
    else:
        headers, rows = deliverables[1], deliverables[2]
        columns = {name: table_column(headers, name) for name in DELIVERABLE_HEADERS}
        session_rows = plan_session_rows(text) or []
        declared_sessions = {row["session"] for row in session_rows if row["session"] is not None}
        prior_outputs: list[tuple[int, set[str]]] = []
        for _, cells in rows:
            session_column = columns["session"]
            output_column = columns["outputs"]
            session_value = cells[session_column] if session_column is not None and session_column < len(cells) else ""
            session_match = re.match(r"\s*(\d+)", session_value)
            output_value = cells[output_column] if output_column is not None and output_column < len(cells) else ""
            if session_match:
                paths = {
                    str(resolved).casefold()
                    for item in _contract_items(output_value)
                    if (resolved := _contract_path(item, plan_file, root)) is not None
                }
                prior_outputs.append((int(session_match.group(1)), paths))
        covered_sessions: set[int] = set()
        for row_line, cells in rows:
            line = body_start_line + row_line - 1

            def value(name: str) -> str:
                column = columns[name]
                return cells[column].strip() if column is not None and column < len(cells) else ""

            deliverable = normalized_cell(value("deliverable"))
            session_match = re.match(r"\s*(\d+)", value("session"))
            session_number = int(session_match.group(1)) if session_match else None
            producer_ids = [item.casefold() for item in _contract_items(value("producer steps"))]
            output_items = _contract_items(value("outputs"))
            acceptance_ids = [normalized_cell(item) for item in _contract_items(value("acceptance checks"))]
            if not deliverable or session_number is None or session_number not in declared_sessions:
                add(line, "deliverable-path", f"{deliverable or '(unnamed)'}: session must resolve to a declared session")
            elif session_number is not None:
                covered_sessions.add(session_number)
            if not producer_ids:
                add(line, "deliverable-path", f"{deliverable or '(unnamed)'}: at least one producer step is required")
            valid_producers = [step_by_id[item] for item in producer_ids if item in step_by_id]
            missing_producers = [item for item in producer_ids if item not in step_by_id]
            if missing_producers:
                add(line, "deliverable-path", f"{deliverable}: unknown producer step(s): {', '.join(missing_producers)}")
            if session_number is not None:
                for producer in valid_producers:
                    producer_session = _session_number(producer["session"])
                    if producer_session != session_number:
                        add(line, "deliverable-path", f"{deliverable}: producer {producer['id']} is in session {producer_session}, not session {session_number}")
                    visiting: set[str] = set()
                    visited: set[str] = set()

                    def has_cycle(step_id: str) -> bool:
                        if step_id in visiting:
                            return True
                        if step_id in visited:
                            return False
                        visiting.add(step_id)
                        if any(has_cycle(dependency) for dependency in dependencies.get(step_id, [])):
                            return True
                        visiting.remove(step_id)
                        visited.add(step_id)
                        return False

                    if has_cycle(producer["id"]):
                        add(line, "deliverable-path", f"{deliverable}: producer {producer['id']} has a cyclic dependency path")
                    pending: list[str] = []
                    visited: set[str] = set()
                    stack = list(dependencies.get(producer["id"], []))
                    while stack:
                        dependency = stack.pop()
                        if dependency in visited:
                            continue
                        visited.add(dependency)
                        dependency_step = step_by_id.get(dependency)
                        if dependency_step is None:
                            continue
                        if _session_number(dependency_step["session"]) > session_number:
                            pending.append(dependency)
                        stack.extend(dependencies.get(dependency, []))
                    if pending:
                        add(line, "deliverable-path", f"{deliverable}: producer {producer['id']} depends on later-session step(s): {', '.join(sorted(set(pending)))}")
            if not output_items or any(not re.search(r"[./]", item) for item in output_items):
                add(line, "output-binding", f"{deliverable}: outputs must name exact paths")
            for output in output_items:
                resolved = _contract_path(output, plan_file, root)
                if resolved is None:
                    add(line, "output-binding", f"{deliverable}: output path is invalid or escapes the repository: {output}")
                    continue
                normalized = str(resolved).casefold()
                if not any(
                    writes_overlap(normalized, declared)
                    for producer in valid_producers
                    for declared in writes_for_step(producer["text"], plan_file)
                ):
                    add(line, "output-binding", f"{deliverable}: output is not written by a declared producer: {output}")
            if not acceptance_ids or any(check_id not in check_ids for check_id in acceptance_ids):
                missing_checks = [item for item in acceptance_ids if item not in check_ids]
                detail = ", ".join(missing_checks) if missing_checks else "(none declared)"
                add(line, "deliverable-path", f"{deliverable}: acceptance check(s) do not resolve in Checks: {detail}")
            evidence_items = _contract_items(value("external evidence"))
            if not evidence_items or any(
                (evidence_path := _contract_path(item, plan_file, root)) is None
                or not (
                    evidence_path.is_file()
                    or (
                        session_number is not None
                        and any(
                            output_session < session_number
                            and str(evidence_path).casefold() in outputs
                            for output_session, outputs in prior_outputs
                        )
                    )
                )
                for item in evidence_items
            ):
                add(line, "deliverable-path", f"{deliverable}: external evidence must name existing files or earlier-session outputs")
        if status in ("actionable", "in-progress"):
            for session_number in sorted(declared_sessions - covered_sessions):
                add(body_start_line + deliverables[0] - 1, "deliverable-path", f"session {session_number} has no minimum deliverable")

    profiles, register_findings = _dispatch_profiles(root, plan_file, body_start_line)
    findings.extend(register_findings)
    for line, message in opportunity_findings(text, set(step_by_id)):
        add(line, "opportunity", message)
    dispatches = matching_table(body, DISPATCH_HEADERS)
    declared_delegates = {
        agent.casefold()
        for agent in declared_delegate_agents(
            executor.get("delegates") if isinstance(executor, dict) else [],
            agent_registry(root)[0],
        )
    }
    delegated_steps = {
        step["id"]
        for step in steps
        if re.search(r"\bdelegate\b", str(step.get("mechanism", "")), re.IGNORECASE)
    }
    if dispatches is None:
        if declared_delegates or delegated_steps:
            add(body_start_line, "delegate-fit", "declared delegates require a dispatch table binding targets, templates, handoff sources, and capabilities")
        return findings

    columns = {name: table_column(dispatches[1], name) for name in DISPATCH_HEADERS}
    dispatched_steps: set[str] = set()
    for row_line, cells in dispatches[2]:
        line = body_start_line + row_line - 1

        def dispatch_value(name: str) -> str:
            column = columns[name]
            return cells[column].strip() if column is not None and column < len(cells) else ""

        step_id = normalized_cell(dispatch_value("step"))
        agent = agent_identity(dispatch_value("agent")).casefold()
        targets = _contract_items(dispatch_value("targets"))
        template_items = _contract_items(dispatch_value("template family"))
        raw_handoff_fields = _contract_items(dispatch_value("handoff fields"))
        handoff_sources = _contract_items(dispatch_value("handoff sources"))
        capabilities = [item.casefold() for item in _contract_items(dispatch_value("capabilities"))]
        if step_id not in step_by_id:
            add(line, "delegate-fit", f"dispatch references unknown step: {step_id or '(empty)'}")
        if step_id in dispatched_steps:
            add(line, "delegate-fit", f"step {step_id} has more than one dispatch row")
        dispatched_steps.add(step_id)
        if step_id not in delegated_steps:
            add(line, "delegate-fit", f"dispatch step {step_id or '(empty)'} is not declared as a delegate step")
        profile = profiles.get(agent)
        if profile is None:
            add(line, "delegate-fit", f"dispatch agent is not registered: {agent or '(empty)'}")
            continue
        if agent not in declared_delegates:
            add(line, "delegate-fit", f"dispatch agent is absent from executor.delegates: {agent}")
        if not targets:
            add(line, "delegate-fit", f"{step_id}: dispatch must name at least one target")
        handoff_fields: dict[str, str] = {}
        for binding in raw_handoff_fields:
            field_name, separator, field_value = binding.partition(":")
            if not separator or not field_name.strip() or not field_value.strip():
                add(line, "delegate-fit", f"{step_id}: handoff fields must bind each field name to a non-empty value")
                continue
            handoff_fields[field_name.strip().casefold()] = field_value.strip()
        target_cap = profile["target_cap"]
        local_cap = handoff_fields.get("target cap")
        if local_cap is not None:
            if not re.fullmatch(r"[1-9][0-9]*", local_cap):
                add(line, "delegate-fit", f"{step_id}: target cap must be a positive integer")
            elif target_cap is not None and int(local_cap) > target_cap:
                add(line, "delegate-fit", f"{step_id}: target cap exceeds {agent}'s cap of {target_cap}")
            else:
                target_cap = int(local_cap)
        if target_cap is None:
            add(line, "delegate-fit", f"{step_id}: {agent} needs an explicit handoff target cap")
        elif len(targets) > target_cap:
            add(line, "delegate-fit", f"{step_id}: {len(targets)} targets exceed {agent}'s cap of {target_cap}")
        read_only = handoff_fields.get("mode", "").casefold() == "read-only"
        if read_only and not profile["read_only"]:
            add(line, "delegate-fit", f"{step_id}: read-only dispatch requires an agent declaring only read-only tools")
        required_fields = {
            str(field).casefold()
            for field in profile["required_handoff_fields"]
        }
        missing_fields = sorted(required_fields - set(handoff_fields))
        if not raw_handoff_fields or missing_fields:
            detail = ", ".join(missing_fields) if missing_fields else "no fields declared"
            add(line, "delegate-fit", f"{step_id}: dispatch omits required handoff field(s): {detail}")
        target_field = handoff_fields.get("target page paths")
        if target_field is not None:
            bound_targets = {
                item.strip().strip("` ").casefold()
                for item in re.split(r"[,;\n]", target_field)
                if item.strip().strip("` ")
            }
            if bound_targets != {target.casefold() for target in targets}:
                add(line, "delegate-fit", f"{step_id}: handoff target page paths do not match the dispatch targets")
        step = step_by_id.get(step_id)
        if step is not None:
            declared_writes = writes_for_step(step["text"], plan_file)
            ancestors: set[str] = set()
            pending = list(dependencies.get(step_id, []))
            while pending:
                ancestor = pending.pop()
                if ancestor not in ancestors:
                    ancestors.add(ancestor)
                    pending.extend(dependencies.get(ancestor, []))
            if read_only and declared_writes:
                add(line, "output-binding", f"{step_id}: read-only dispatch cannot declare writes")
            for target in targets:
                target_path = _contract_path(target, plan_file, root)
                if read_only:
                    produced = target_path is not None and any(
                        _session_number(producer["session"]) <= _session_number(step["session"])
                        and str(target_path).casefold() in writes_for_step(producer["text"], plan_file)
                        for ancestor in ancestors
                        if ancestor != step_id and (producer := step_by_id.get(ancestor)) is not None
                    )
                    if target_path is None or not (target_path.is_file() or produced):
                        add(line, "output-binding", f"{step_id}: read-only target must exist or have a prerequisite producer: {target}")
                elif target_path is None or str(target_path).casefold() not in declared_writes:
                    add(line, "output-binding", f"{step_id}: target is not an exact declared step output: {target}")
        if read_only:
            if template_items != ["none"]:
                add(line, "output-binding", f"{step_id}: read-only dispatch must select template family `none`")
        elif len(template_items) != 1:
            add(line, "output-binding", f"{step_id}: dispatch must select exactly one template family")
        else:
            template_path = _contract_path(template_items[0], plan_file, root)
            template_root = (root / ".github" / "templates").resolve(strict=False)
            try:
                template_path.relative_to(template_root) if template_path is not None else None
                template_in_root = template_path is not None
            except ValueError:
                template_in_root = False
            if not template_in_root or not _source_locator_exists(template_items[0], plan_file, root):
                add(line, "output-binding", f"{step_id}: template selector must resolve under .github/templates: {template_items[0]}")
        if not handoff_sources or not all(
            _source_locator_exists(source, plan_file, root) for source in handoff_sources
        ):
            add(line, "delegate-fit", f"{step_id}: handoff sources must resolve to repository files and sections")
        required_sources = {
            str(source).casefold()
            for source in profile["required_handoff_sources"]
        }
        if not required_sources.issubset({source.casefold() for source in handoff_sources}):
            add(line, "delegate-fit", f"{step_id}: dispatch omits registered handoff source(s)")
        registered_capabilities = {
            str(capability).casefold()
            for capability in profile["capabilities"]
        }
        if not capabilities or not set(capabilities).issubset(registered_capabilities):
            add(line, "delegate-fit", f"{step_id}: dispatch capabilities are empty or not registered for {agent}")
    missing_dispatches = sorted(delegated_steps - dispatched_steps)
    for step_id in missing_dispatches:
        add(body_start_line, "delegate-fit", f"delegate step {step_id} has no dispatch row")
    return findings


def session_ancestors(rows: list[dict[str, Any]]) -> dict[int, set[int]]:
    """Return every session each session transitively starts after."""
    predecessors = {
        row["session"]: set(row["starts_after"] or ())
        for row in rows
        if row["session"] is not None
    }
    ancestors: dict[int, set[int]] = {}
    for session, direct in predecessors.items():
        seen: set[int] = set()
        stack = list(direct)
        while stack:
            current = stack.pop()
            if current not in seen:
                seen.add(current)
                stack.extend(predecessors.get(current, ()))
        ancestors[session] = seen
    return ancestors


def concurrent_session_numbers(rows: list[dict[str, Any]], session: int) -> set[int]:
    """Return pending sessions declared to run beside ``session`` through Starts after."""
    if not any(row["starts_after"] is not None for row in rows):
        return set()
    ancestors = session_ancestors(rows)
    return {
        row["session"]
        for row in rows
        if row["pending"]
        and row["session"] not in (None, session)
        and row["session"] not in ancestors.get(session, set())
        and session not in ancestors.get(row["session"], set())
    }


def start_message_setups(
    section: str, plan_name: str
) -> list[tuple[int, str, dict[str, str]]]:
    """Return each start message's line, text and the setup fields written directly above it."""
    lines = section.splitlines()
    results: list[tuple[int, str, dict[str, str]]] = []
    preamble_start = 0
    index = 0
    while index < len(lines):
        opening = FENCE_RE.match(lines[index])
        if opening is None:
            if lines[index].lstrip().startswith("#"):
                preamble_start = index + 1
            index += 1
            continue
        closing = re.compile(
            r"\s*" + re.escape(opening.group(1)[0]) + "{" + str(len(opening.group(1))) + r",}\s*"
        )
        close = index + 1
        while close < len(lines) and not closing.fullmatch(lines[close]):
            close += 1
        content = "\n".join(lines[index + 1 : close])
        context = "\n".join(lines[max(preamble_start, index - 5) : index])
        if (
            re.search(r"\b(?:paste|start message)\b", context, re.IGNORECASE)
            or plan_name.casefold() in content.casefold()
        ):
            fields: dict[str, str] = {}
            for line in lines[preamble_start:index]:
                for key, pattern in SETUP_FIELDS:
                    match = pattern.match(line)
                    if match and key not in fields:
                        fields[key] = match.group(1)
            results.append((index + 1, content, fields))
        index = close + 1
        preamble_start = index
    return results


def resource_envelope(budget: Any) -> dict[str, float]:
    """Resolve session targets and explicit, default, or uncapped limits."""
    if not isinstance(budget, dict):
        raise ValueError("budget must be a mapping")
    result: dict[str, float] = {}
    for resource in ("minutes", "ai_units"):
        target_key = f"{resource}_per_session"
        cap_key = f"{resource}_hard_cap_per_session"
        target = budget.get(target_key)
        if isinstance(target, bool) or not isinstance(target, (int, float)):
            raise ValueError(f"budget.{target_key} must be a finite positive number")
        if not math.isfinite(target) or target <= 0:
            raise ValueError(f"budget.{target_key} must be a finite positive number")
        cap = budget.get(cap_key, target * LIMITS["hard_cap_multiplier"])
        if cap is None:
            result[target_key] = float(target)
            result[cap_key] = math.inf
            continue
        if isinstance(cap, bool) or not isinstance(cap, (int, float)):
            raise ValueError(f"budget.{cap_key} must be a finite positive number")
        if not math.isfinite(cap) or cap <= 0:
            raise ValueError(f"budget.{cap_key} must be a finite positive number")
        result[target_key] = float(target)
        result[cap_key] = float(cap)
    return result


def _write_path_token(token: str) -> bool:
    token = token.strip().strip(".,;:()[]{}<>\"'")
    if not token or re.match(r"^[a-z][a-z0-9+.-]*://", token, re.IGNORECASE):
        return False
    return "/" in token or bool(re.search(r"\.[A-Za-z0-9]+$", token))


def writes_for_step(step_text: str, plan_path: Path) -> set[str]:
    """Return normalized paths written by a step, using the 05.11 Writes predicate."""
    writes: set[str] = set()
    for inline in re.findall(r"`([^`\n]+)`", step_text):
        for raw_token in re.split(r"\s+", inline.strip()):
            token = raw_token.strip().strip(",;:()[]{}<>\"'")
            if not _write_path_token(token):
                continue
            trailing_directory = token.endswith("/")
            if token.startswith(("./", "../")):
                candidate = plan_path.parent.joinpath(*token.split("/"))
            elif "/" not in token:
                candidate = plan_path.parent / Path(token)
            else:
                candidate = repository_root().joinpath(*token.split("/"))
            resolved = str(candidate.resolve(strict=False)).casefold()
            writes.add(resolved + ("/" if trailing_directory else ""))
    return writes


def writes_overlap(left: str, right: str) -> bool:
    left_dir = left.endswith("/")
    right_dir = right.endswith("/")
    left_path = left.rstrip("/")
    right_path = right.rstrip("/")
    if left_path == right_path:
        return True
    return (left_dir and right_path.startswith(left_path + os_sep())) or (
        right_dir and left_path.startswith(right_path + os_sep())
    )


def os_sep() -> str:
    return str(Path("/"))


def step_table_from_plan(path: Path) -> tuple[list[str], list[tuple[int, list[str]]]] | None:
    try:
        plan_text = path.read_text(encoding="utf-8")
    except (OSError, UnicodeError):
        return None
    table = matching_table(
        plan_text,
        {"Step", "Mechanism", "Needs", "Done when", "State", "Session", "Priority", "Estimate"},
    )
    return (table[1], table[2]) if table is not None else None


def needs_references(
    needs: str, plan_path: Path
) -> tuple[list[str], list[tuple[Path, str]]]:
    cross_plan: list[tuple[Path, str]] = []
    local_needs_text = needs
    for match in CROSS_PLAN_NEEDS_RE.finditer(needs):
        cross_path = (plan_path.parent / match.group("path")).resolve(strict=False)
        cross_plan.append((cross_path, match.group("step").casefold()))
        local_needs_text = local_needs_text.replace(match.group(0), " ")
    local_ids = [
        reference.casefold()
        for reference in STEP_REFERENCE_RE.findall(local_needs_text)
        if reference.casefold() != "none"
    ]
    return local_ids, cross_plan


def plan_step_ids(path: Path) -> set[str]:
    try:
        text = path.read_text(encoding="utf-8")
    except (OSError, UnicodeError):
        return set()
    table = step_table_from_plan(path)
    if table is None:
        plan_headings = headings(text)
        steps_heading = next(
            (
                (line, level)
                for line, level, title in plan_headings
                if level == 2 and normalized_heading(title) == "steps"
            ),
            None,
        )
        if steps_heading is None:
            return set()
        start_line, _ = steps_heading
        end_line = next(
            (
                line
                for line, level, _ in plan_headings
                if line > start_line and level <= 2
            ),
            len(text.splitlines()) + 1,
        )
        step_ids: set[str] = set()
        for line, level, title in plan_headings:
            if not start_line < line < end_line or level != 3:
                continue
            code_ids = re.findall(r"`([^`]+)`", title)
            candidate = code_ids[0] if code_ids else title.strip().split(maxsplit=1)[0]
            candidate = candidate.strip("`.,:;")
            if STEP_ID_RE.fullmatch(candidate):
                step_ids.add(candidate.casefold())
        return step_ids
    header, rows = table
    step_col = table_column(header, "Step")
    if step_col is None:
        return set()
    return {
        re.sub(r"[*_`]", "", cells[step_col]).strip().casefold()
        for _, cells in rows
        if step_col < len(cells)
    }


def frontmatter_line_count(root: yaml.Node | None, fm_lines: list[str]) -> int:
    history_range: tuple[int, int] | None = None
    if isinstance(root, yaml.MappingNode):
        for key_node, value_node in root.value:
            if isinstance(key_node, yaml.ScalarNode) and key_node.value == "execution_history":
                history_range = (key_node.start_mark.line, value_node.end_mark.line)
                break
    excluded = 0
    if history_range is not None:
        start, end = history_range
        excluded = max(0, min(len(fm_lines), end + 1) - max(0, start))
    return len(fm_lines) + 2 - excluded


def walk_mapping(node: yaml.Node | None) -> Iterable[tuple[str, yaml.Node]]:
    if isinstance(node, yaml.MappingNode):
        for key_node, value_node in node.value:
            if isinstance(key_node, yaml.ScalarNode):
                yield key_node.value, value_node
                yield from walk_mapping(value_node)
    elif isinstance(node, yaml.SequenceNode):
        for child in node.value:
            yield from walk_mapping(child)


def active_decisions(data: Any) -> list[tuple[str, str]]:
    decisions: Any = None
    if isinstance(data, dict):
        for key in ("decisions", "decision_log", "decision_register"):
            if isinstance(data.get(key), list):
                decisions = data[key]
                break
    if not isinstance(decisions, list):
        return []
    active: list[tuple[str, str]] = []
    for decision in decisions:
        if not isinstance(decision, dict) or str(
            decision.get("status", decision.get("state", ""))
        ).casefold() != "active":
            continue
        identifier = decision.get("id", decision.get("key", ""))
        title = decision.get("title", decision.get("name", ""))
        active.append((str(identifier), str(title)))
    return active


def named_active_decision(reason: Any, decisions: list[tuple[str, str]]) -> bool:
    if not isinstance(reason, str) or not reason.strip():
        return False
    folded = reason.casefold()
    return any(
        token and token.casefold() in folded
        for decision in decisions
        for token in decision
    )


def node_scalar(node: yaml.Node | None) -> Any:
    if isinstance(node, yaml.ScalarNode):
        try:
            return yaml.safe_load(node.value)
        except yaml.YAMLError:
            return node.value
    return None


def evidence_locator_count(entry: yaml.Node) -> int:
    evidence_node: yaml.Node | None = None
    if isinstance(entry, yaml.MappingNode):
        evidence_node = next(
            (
                value_node
                for key_node, value_node in entry.value
                if isinstance(key_node, yaml.ScalarNode)
                and key_node.value.casefold() == "evidence"
            ),
            None,
        )
    if evidence_node is not None:
        evidence_items: set[str] = set()

        def evidence_item_value(node: yaml.Node) -> str | None:
            if isinstance(node, yaml.ScalarNode):
                return node.value.strip() or None
            if isinstance(node, yaml.SequenceNode):
                values = [evidence_item_value(child) for child in node.value]
                meaningful = [value for value in values if value is not None]
                return yaml.serialize(node).strip() if meaningful else None
            if isinstance(node, yaml.MappingNode):
                values = [evidence_item_value(value) for _, value in node.value]
                meaningful = [value for value in values if value is not None]
                return yaml.serialize(node).strip() if meaningful else None
            return None

        if isinstance(evidence_node, yaml.SequenceNode):
            evidence_items.update(
                value
                for item in evidence_node.value
                if (value := evidence_item_value(item)) is not None
            )
        else:
            item = evidence_item_value(evidence_node)
            if item is not None:
                evidence_items.add(item)
        return len(evidence_items)

    locators: set[str] = set()

    def collect_locators(node: yaml.Node) -> None:
        if isinstance(node, yaml.ScalarNode):
            locators.update(EVIDENCE_LOCATOR_RE.findall(node.value))
        elif isinstance(node, yaml.SequenceNode):
            for child in node.value:
                collect_locators(child)
        elif isinstance(node, yaml.MappingNode):
            for key_node, value_node in node.value:
                if (
                    isinstance(key_node, yaml.ScalarNode)
                    and key_node.value.casefold() in EXCLUDED_EVIDENCE_KEYS
                ):
                    continue
                collect_locators(value_node)

    collect_locators(entry)
    return len(locators)


def _session_number(value: Any) -> int | None:
    match = re.match(r"\s*(\d+)", str(value or ""))
    return int(match.group(1)) if match else None


def _path_precondition(path_value: Any, plan_file: Path) -> Path | None:
    if not isinstance(path_value, str) or not path_value.strip():
        return None
    path = Path(path_value.strip().strip("`'\""))
    if not path.is_absolute():
        path = plan_file.parent / path
    return path.resolve(strict=False)


def _unproduced_path_preconditions(
    preconditions: Any,
    steps: list[dict[str, Any]],
    plan_file: Path,
) -> list[str]:
    if not isinstance(preconditions, list):
        return []
    findings: list[str] = []
    for precondition in preconditions:
        if (
            not isinstance(precondition, dict)
            or str(precondition.get("kind", "")).casefold() != "path"
        ):
            continue
        path = _path_precondition(precondition.get("path"), plan_file)
        if path is None or path.exists():
            continue
        raw_gates = precondition.get("gates")
        gate_ids = (
            {str(value).casefold() for value in raw_gates}
            if isinstance(raw_gates, list)
            else set()
        )
        gated_steps = (
            [step for step in steps if step["id"] in gate_ids]
            if gate_ids
            else steps
        )
        if gate_ids and not gated_steps:
            findings.append(
                f"path precondition {precondition.get('id', '(unnamed)')} gates "
                f"unknown steps: {', '.join(sorted(gate_ids))}"
            )
            continue
        gated_sessions = [
            session
            for step in gated_steps
            if (session := _session_number(step.get("session"))) is not None
        ]
        if not gated_sessions:
            continue
        first_consumer_session = min(gated_sessions)
        path_text = str(path).casefold()
        produced_earlier = any(
            (session := _session_number(step.get("session"))) is not None
            and session < first_consumer_session
            and any(
                writes_overlap(path_text, write)
                for write in writes_for_step(str(step.get("text", "")), plan_file)
            )
            for step in steps
        )
        if not produced_earlier:
            findings.append(
                f"path precondition {precondition.get('id', '(unnamed)')} is absent "
                f"and no earlier session row writes {path}"
            )
    return findings


def _evidence_values(value: Any) -> list[str]:
    if isinstance(value, str):
        return [value]
    if isinstance(value, list):
        return [text for item in value for text in _evidence_values(item)]
    if isinstance(value, dict):
        return [text for item in value.values() for text in _evidence_values(item)]
    return []


def _plan_git_root(plan_file: Path) -> Path | None:
    return next(
        (
            parent.resolve(strict=False)
            for parent in (plan_file.parent, *plan_file.parent.parents)
            if (parent / ".git").exists()
        ),
        None,
    )


def _work_item_evidence_paths(value: Any, plan_file: Path) -> set[str]:
    paths: set[str] = set()
    pattern = re.compile(r"(?<![\w])(?:\.\.?/)?[\w.-]+(?:/[\w.-]+)*\.[A-Za-z0-9]+")
    work_item = plan_file.parent.resolve(strict=False)
    git_root = _plan_git_root(plan_file)
    for text in _evidence_values(value):
        if "://" in text:
            continue
        for match in pattern.finditer(text):
            locator = match.group(0)
            candidate = Path(locator)
            if not candidate.is_absolute():
                plan_relative = plan_file.parent / candidate
                # A bare locator found only under the repository root is repository-relative.
                if (
                    git_root is not None
                    and not locator.startswith(("./", "../"))
                    and not plan_relative.exists()
                    and (git_root / candidate).exists()
                ):
                    candidate = git_root / candidate
                else:
                    candidate = plan_relative
            resolved = candidate.resolve(strict=False)
            try:
                resolved.relative_to(work_item)
            except ValueError:
                continue
            paths.add(str(resolved).casefold())
    return paths


def _recorded_manifest_evidence_paths(history: Any, plan_file: Path) -> set[str]:
    if not isinstance(history, list):
        return set()
    git_root = _plan_git_root(plan_file)
    if git_root is None:
        return set()

    recorded: set[str] = set()
    for entry in history:
        output_record = entry.get("outputs") if isinstance(entry, dict) else None
        if (
            not isinstance(output_record, dict)
            or set(output_record) != {"manifest", "sha256"}
            or not isinstance(output_record.get("manifest"), str)
            or not isinstance(output_record.get("sha256"), str)
            or not re.fullmatch(r"[0-9a-f]{64}", output_record["sha256"])
        ):
            continue
        manifest_path = (plan_file.parent / output_record["manifest"]).resolve(strict=False)
        try:
            manifest_path.relative_to(git_root)
            data = manifest_path.read_bytes()
        except (OSError, ValueError):
            continue
        if hashlib.sha256(data).hexdigest() != output_record["sha256"]:
            continue
        try:
            entries = json.loads(data)
        except (UnicodeError, json.JSONDecodeError):
            continue
        if not isinstance(entries, dict):
            continue
        recorded.add(str(manifest_path).casefold())
        for relative in entries:
            if not isinstance(relative, str) or not relative.strip():
                continue
            candidate = (git_root / relative).resolve(strict=False)
            try:
                candidate.relative_to(git_root)
            except ValueError:
                continue
            recorded.add(str(candidate).casefold())
    return recorded


def lint_file(path: str, kind: str, *, prospective: bool = False) -> list[Finding]:
    findings: list[Finding] = []

    def add(line: int, check_id: str, message: str, severity: str = "error") -> None:
        findings.append(Finding(path, max(1, line), check_id, message, severity))

    try:
        text = Path(path).read_text(encoding="utf-8")
    except (OSError, UnicodeError) as error:
        add(1, "yaml-parses", f"cannot read file: {error}")
        return findings

    if kind == "brief":
        severity = (
            "warning"
            if re.search(r"(?im)^\s*(?:state|status)\s*:\s*draft\s*$", text)
            else "error"
        )
        return lint_brief_text(path, text, severity=severity)

    fm_lines, body, body_start_line = frontmatter_parts(text)
    if fm_lines is None:
        add(1, "yaml-parses", "frontmatter is missing or has no closing delimiter")
        return findings

    fm_text = "\n".join(fm_lines)
    try:
        frontmatter = yaml.safe_load(fm_text)
        root = yaml.compose(fm_text, Loader=yaml.SafeLoader)
    except yaml.YAMLError as error:
        mark = getattr(error, "problem_mark", None)
        add((mark.line + 2) if mark else 2, "yaml-parses", f"invalid YAML: {getattr(error, 'problem', str(error))}")
        return findings

    if not isinstance(frontmatter, dict):
        add(2, "yaml-parses", "frontmatter must contain a YAML mapping")
        return findings

    if kind == "plan" and str(frontmatter.get("status", "")).casefold() in ("done", "superseded"):
        return findings
    if kind == "analysis" and str(frontmatter.get("analysis_status", "")).casefold() == "superseded":
        return findings

    layouts = metadata_layout.load_layout(root=repository_root())
    data, closing_node, closing_offset = merged_work_item_metadata(
        text, path, frontmatter, kind, layouts
    )
    for layout_finding in metadata_layout.check_text(
        text, path, layouts, repository_root()
    ):
        duplicate_across_blocks = (
            layout_finding.check_id == "duplicate-field"
            and "appears in both frontmatter and work_item_metadata"
            in layout_finding.message
        )
        severity = "error" if duplicate_across_blocks else "warning"
        add(
            layout_finding.line,
            layout_finding.check_id,
            layout_finding.message,
            severity,
        )

    frontmatter_lines = frontmatter_line_count(root, fm_lines)
    if frontmatter_lines > LIMITS["work_item_frontmatter_lines"]:
        add(LIMITS["work_item_frontmatter_lines"] + 1, "frontmatter-lines",
            f"frontmatter has {frontmatter_lines} lines; limit is {LIMITS['work_item_frontmatter_lines']}")

    body_words = count_words(body)
    word_limits = LIMITS[f"{kind}_body_words"]
    target = word_limits["target"]
    limit = word_limits["limit"]
    if body_words > limit:
        add(body_start_line, "body-words", f"body has {body_words} words; limit is {limit}")
    elif body_words > target:
        add(body_start_line, "body-words",
            f"body has {body_words} words; target is {target}", severity="warning")

    glued = glued_token_lines(text)
    if glued:
        examples = ", ".join(list(dict.fromkeys(token for _, token in glued))[:6])
        add(glued[0][0], "readable-text",
            f"{len(glued)} number(s) glued to words, e.g. {examples}; separate numbers from words "
            "so the text reads on one pass. Glued runs count as separate words toward body-words",
            severity="warning")

    decisions = active_decisions(data)
    if len(decisions) > LIMITS["active_decisions"]:
        add(2, "decisions-cap",
            f"{len(decisions)} active decisions; limit is {LIMITS['active_decisions']}")

    if kind == "plan":
        budget = data.get("budget")
        budget_node = mapping_value(root, "budget")
        reason = mapping_value_data(budget, "reason")
        budget_reason_node = mapping_value(budget_node, "reason")
        for parameter in (
            "sessions",
            "minutes_per_session",
            "delegate_runs_per_session",
            "ai_units_per_session",
        ):
            node = mapping_value(budget_node, parameter)
            value = mapping_value_data(budget, parameter)
            parameter_line = line_for_node(node, line_for_node(budget_node))
            if not isinstance(budget, dict) or parameter not in budget or value is None:
                add(parameter_line, "budget-declared", f"budget.{parameter} is missing or empty")
                continue
            # A plan that runs entirely in the main session truthfully declares zero delegates.
            minimum_exclusive = parameter != "delegate_runs_per_session"
            if (isinstance(value, bool) or not isinstance(value, (int, float))
                    or not math.isfinite(value) or value < 0
                    or (minimum_exclusive and value == 0)):
                add(parameter_line, "budget-declared", f"budget.{parameter} must be numeric")
                continue
            limit_key = {
                "minutes_per_session": "session_minutes",
                "delegate_runs_per_session": "session_delegate_runs",
                "ai_units_per_session": "session_ai_units",
            }.get(parameter)
            if limit_key is None:
                continue
            limits = LIMITS[limit_key]
            if "ceiling" in limits and value > limits["ceiling"]:
                add(parameter_line, "budget-declared",
                    f"budget.{parameter} is {value}; ceiling is {limits['ceiling']}")
            elif value > limits["default"] and not named_active_decision(reason, decisions):
                add(line_for_node(budget_reason_node, parameter_line), "budget-declared",
                    f"budget.{parameter} exceeds default {limits['default']} without budget.reason naming an active decision")

        try:
            envelope = resource_envelope(budget)
        except ValueError as error:
            add(line_for_node(budget_node), "budget-declared", str(error))
        else:
            for resource in ("minutes", "ai_units"):
                target = envelope[f"{resource}_per_session"]
                cap_key = f"{resource}_hard_cap_per_session"
                cap = envelope[cap_key]
                if cap < target:
                    add(line_for_node(budget_node), "budget-declared",
                        f"budget.{cap_key} is below the target; replan to honor the stricter cap")
                if (math.isfinite(cap) and cap > target * LIMITS["hard_cap_multiplier"]
                        and not named_active_decision(reason, decisions)):
                    add(line_for_node(budget_reason_node, line_for_node(budget_node)),
                        "budget-declared",
                        f"budget.{cap_key} exceeds 3x target without budget.reason naming an active decision")

        executor = data.get("executor")
        agent = mapping_value_data(executor, "agent")
        if isinstance(agent, list):
            add(line_for_node(mapping_value(mapping_value(root, "executor"), "agent")),
                "single-executor", "executor.agent must not be a list")
        elif not isinstance(executor, dict) or not isinstance(agent, str) or not agent.strip():
            add(line_for_node(mapping_value(mapping_value(root, "executor"), "agent"),
                              line_for_node(mapping_value(root, "executor"))),
                "single-executor", "executor.agent must be a non-empty string")
        if isinstance(executor, dict) and isinstance(agent, str) and agent.strip():
            known_agents, allow_lists = agent_registry()
            delegate_names = declared_delegate_agents(executor.get("delegates"), known_agents)
            executor_name = agent_identity(agent)
            executor_line = line_for_node(mapping_value(mapping_value(root, "executor"), "agent"))
            if delegate_names and executor_name in allow_lists:
                outside = [name for name in delegate_names if name not in allow_lists[executor_name]]
                if outside:
                    add(executor_line, "executor-owner",
                        f"delegates {', '.join(outside)} are not in {executor_name}'s agents: allow-list",
                        severity="warning")
            elif delegate_names:
                owners = sorted(
                    name for name, allowed in allow_lists.items() if set(delegate_names) <= allowed
                )
                owned = [
                    name for name in delegate_names
                    if any(name in allowed for allowed in allow_lists.values())
                ]
                if owners:
                    add(executor_line, "executor-owner",
                        f"delegates {', '.join(delegate_names)} belong to the agents: allow-list of "
                        f"{' or '.join(owners)}; name that orchestrator as executor.agent, not "
                        f"{executor_name} (10.40-plan-session-design.md)",
                        severity="warning")
                elif owned:
                    add(executor_line, "executor-owner",
                        f"delegates {', '.join(owned)} belong to orchestrators that share no allow-list; "
                        "split the work into one plan per orchestrator (10.40-plan-session-design.md)",
                        severity="warning")

        status = str(data.get("status", "")).casefold()
        candidate = prospective and status == "draft"
        if candidate:
            status = "actionable"
            data = {**data, "status": status}
        structural_severity = (
            "warning" if status == "in-progress" and not prospective else "error"
        )
        h2s = headings_after_toc(body)
        readiness_heading = h2s[0] if h2s else None
        readiness_ok = (
            readiness_heading is not None
            and normalized_heading(readiness_heading[1]) == "readiness"
        )
        readiness_section = (
            section_after_heading(body, readiness_heading[0])
            if readiness_ok and readiness_heading is not None
            else ""
        )
        if not readiness_ok:
            add(
                body_start_line + (readiness_heading[0] - 1 if readiness_heading else 0),
                "readiness-section",
                "first H2 after the table of contents must be Readiness",
            )

        actionable_line = next(
            (
                line.strip().lstrip("*").strip()
                for line in readiness_section.splitlines()
                if re.match(r"^\s*\*{0,2}Actionable:\s*(?:yes|no)\b", line, re.IGNORECASE)
            ),
            None,
        )
        legacy_ready_line = next(
            (
                line.strip().lstrip("*").strip()
                for line in readiness_section.splitlines()
                if re.match(r"^\s*\*{0,2}Ready to run:\s*(?:yes|no)\b", line, re.IGNORECASE)
            ),
            None,
        )
        ready_line = actionable_line or legacy_ready_line
        verdict_label = "Actionable" if actionable_line else "Ready to run"
        if legacy_ready_line is not None:
            add(
                body_start_line + readiness_heading[0] - 1,
                "legacy-verdict",
                "Ready to run is a legacy verdict; use Actionable: yes or Actionable: no",
                severity="warning",
            )
        if readiness_ok and ready_line is None:
            add(
                body_start_line + readiness_heading[0] - 1,
                "readiness-section",
                "Readiness must include a line starting Actionable: yes or Actionable: no",
            )

        if ready_line is not None:
            verdict_match = re.match(
                re.escape(verdict_label) + r":\s*(yes|no)\b",
                ready_line,
                re.IGNORECASE,
            )
            verdict = verdict_match.group(1).casefold() if verdict_match else None
            result_table = readiness_result_table(readiness_section)
            result_column = (
                table_column(result_table[1], "Result") if result_table else None
            )
            legacy_resolution_column = (
                table_column_containing(result_table[1], "Suggested resolution")
                if result_table
                else None
            )
            blocker_rows: list[tuple[int, str]] = []
            yellow_result_rows = []
            if result_table and result_column is not None:
                for row_line, cells in result_table[2]:
                    result = cells[result_column] if result_column < len(cells) else ""
                    marker = result.lstrip()[:1]
                    if marker == "🟡":
                        yellow_result_rows.append((row_line, result))
                        resolution = (
                            cells[legacy_resolution_column]
                            if legacy_resolution_column is not None
                            and legacy_resolution_column < len(cells)
                            else ""
                        )
                        if not empty_cell(resolution):
                            blocker_rows.append((row_line, result))

            blockers_subsection = subsection_after_heading(
                readiness_section, "Readiness blockers"
            )
            new_blockers_table = (
                matching_table(blockers_subsection[1], BLOCKER_HEADERS)
                if blockers_subsection is not None
                else None
            )
            valid_new_blockers = False
            if new_blockers_table is not None:
                blocker_header, blocker_table_rows = (
                    new_blockers_table[1],
                    new_blockers_table[2],
                )
                blocker_col = table_column(blocker_header, "Blocker")
                status_col = table_column(blocker_header, "Status")
                blocker_ids: set[str] = set()
                valid_ids = True
                for blocker_line, cells in blocker_table_rows:
                    blocker_id = (
                        re.sub(r"[*_`]", "", cells[blocker_col]).strip()
                        if blocker_col is not None and blocker_col < len(cells)
                        else ""
                    )
                    if not BLOCKER_ID_RE.fullmatch(blocker_id):
                        valid_ids = False
                        add(
                            body_start_line + readiness_heading[0] + blockers_subsection[0] - 2
                            + new_blockers_table[0] + blocker_line - 1,
                            "blockers-table",
                            f"Blocker id {blocker_id or '(empty)'} must be a kebab slug",
                        )
                    elif (status_col is not None and status_col < len(cells)
                          and cells[status_col].lstrip().startswith("🟡")):
                        blocker_ids.add(blocker_id.casefold())
                unreferenced = blocker_ids.copy()
                yellow_rows_name_blocker = True
                if result_table is not None and result_column is not None:
                    for row_line, cells in result_table[2]:
                        result = cells[result_column] if result_column < len(cells) else ""
                        if not result.lstrip().startswith("🟡"):
                            continue
                        row_text = " ".join(cells)
                        referenced = {
                            blocker_id for blocker_id in blocker_ids if re.search(
                                r"(?<![A-Za-z0-9-])" + re.escape(blocker_id)
                                + r"(?![A-Za-z0-9-])",
                                row_text,
                                re.IGNORECASE,
                            )
                        }
                        unreferenced.difference_update(referenced)
                        if not referenced:
                            yellow_rows_name_blocker = False
                            add(
                                body_start_line + readiness_heading[0] + row_line - 2,
                                "blockers-table",
                                "each yellow criterion row must name a Blocker id",
                            )
                if unreferenced:
                    add(body_start_line + readiness_heading[0] - 1, "blocker-table-parity",
                        "open blockers have no affected readiness criterion: "
                        + ", ".join(sorted(unreferenced)),
                        severity=structural_severity)
                valid_new_blockers = (
                    valid_ids
                    and yellow_rows_name_blocker
                    and bool(blocker_table_rows)
                    and bool(yellow_result_rows)
                )

            legacy_blockers = bool(yellow_result_rows) and len(blocker_rows) == len(
                yellow_result_rows
            )
            if status in ("draft", "in-progress") and verdict == "no":
                if valid_new_blockers:
                    pass
                elif legacy_blockers and new_blockers_table is None:
                    add(
                        body_start_line + readiness_heading[0] - 1,
                        "legacy-blockers",
                        "Suggested resolution is a legacy blocker shape; use the Readiness blockers table",
                        severity="warning",
                    )
                else:
                    add(
                        body_start_line + readiness_heading[0] - 1,
                        "blockers-table",
                        f"a {status} with Actionable: no needs a valid Readiness blockers table or legacy Suggested resolution for every yellow row",
                    )

            if (status == "actionable" and ((verdict == "no" and not candidate) or yellow_result_rows)) or (
                status == "in-progress" and verdict == "yes" and yellow_result_rows
            ):
                add(
                    body_start_line + readiness_heading[0] - 1,
                    "readiness-consistent",
                    "actionable plans must say yes; any plan saying yes must have no 🟡 Result rows",
                )
            elif status == "draft" and verdict == "yes":
                add(
                    body_start_line + readiness_heading[0] - 1,
                    "readiness-consistent",
                    "draft plans must say Actionable: no",
                )

        readiness_table_for_criteria = (
            readiness_result_table(readiness_section) if readiness_section else None
        )
        criteria_present: set[str] = set()
        if readiness_table_for_criteria is not None:
            criterion_column = table_column(readiness_table_for_criteria[1], "Criterion")
            if criterion_column is not None:
                criteria_present = {
                    normalized_cell(cells[criterion_column])
                    for _, cells in readiness_table_for_criteria[2]
                    if criterion_column < len(cells)
                }
        if not READINESS_CRITERIA.issubset(criteria_present):
            missing_criteria = sorted(
                READINESS_CRITERIA - criteria_present, key=str.casefold
            )
            add(
                body_start_line + (readiness_heading[0] - 1 if readiness_heading else 0),
                "readiness-criteria",
                "Readiness is missing criterion rows: " + ", ".join(missing_criteria),
                severity="warning",
            )

        declared_success_criteria = data.get("success_criteria", [])
        success_criteria_text = (
            [str(item) for item in declared_success_criteria]
            if isinstance(declared_success_criteria, list)
            else []
        )
        criterion_ids = sorted(
            {
                match.group(0)
                for item in success_criteria_text
                for match in re.finditer(r"\bSC-[a-z0-9]+(?:-[a-z0-9]+)*\b", item, re.IGNORECASE)
            },
            key=str.casefold,
        )
        check_sections = [
            section_after_heading(body, line)
            for line, title in headings_after_toc(body)
            if normalized_heading(title) == "checks" or is_exit_criteria_heading(title)
        ]
        check_text = "\n".join(check_sections).casefold()
        for criterion_id in criterion_ids:
            criterion_pattern = re.compile(
                rf"(?<![a-z0-9-]){re.escape(criterion_id.casefold())}(?![a-z0-9-])"
            )
            if not criterion_pattern.search(check_text):
                add(
                    2,
                    "criteria-mapped",
                    f"{criterion_id} must appear in Checks or Exit criteria",
                )

        references_heading = next(
            (
                line
                for line, title in headings_after_toc(body)
                if normalized_heading(title) == "references"
            ),
            None,
        )
        if references_heading is not None:
            references_section = strip_non_body(
                section_after_heading(body, references_heading)
            )
            unclassified = [
                line_number
                for line_number, line in enumerate(references_section.splitlines(), start=1)
                if re.match(r"^\s*[-*+]\s+", line)
                and not any(icon in line for icon in ("📘", "📗", "📒", "📕"))
            ]
            if unclassified:
                add(
                    body_start_line + references_heading - 1,
                    "references-classified",
                    "every References bullet must include 📘, 📗, 📒 or 📕",
                    severity="warning",
                )

        how_to_heading = h2s[1] if len(h2s) > 1 else None
        is_how_to_heading = (
            how_to_heading is not None
            and normalized_heading(how_to_heading[1])
            in ("how to run", "how to run this plan")
        )
        how_to_section = (
            section_after_heading(body, how_to_heading[0])
            if is_how_to_heading and how_to_heading is not None
            else ""
        )
        handoff_heading = next(
            (
                heading
                for heading in h2s
                if normalized_heading(heading[1])
                in ("how to run", "how to run this plan")
            ),
            None,
        )
        handoff_section = (
            section_after_heading(body, handoff_heading[0])
            if handoff_heading is not None
            else ""
        )
        message_blocks = start_messages(body, Path(path).name)
        how_to_messages = start_messages(handoff_section, Path(path).name)
        for message_line, message in message_blocks:
            for placeholder in OWNER_PLACEHOLDER_RE.findall(message):
                add(
                    body_start_line + message_line - 1,
                    "owner-placeholder",
                    f"start message contains owner placeholder {placeholder}",
                    severity="warning",
                )
        if status == "draft":
            if message_blocks:
                add(
                    body_start_line + message_blocks[0][0] - 1,
                    "how-to-run",
                    "draft plans must not contain a fenced start message",
                )
        else:
            if not is_how_to_heading:
                add(
                    body_start_line + (how_to_heading[0] - 1 if how_to_heading else 0),
                    "how-to-run",
                    "second H2 after the table of contents must be How to run this plan",
                )
            else:
                folded = how_to_section.casefold()
                missing = [
                    word
                    for word in ("model", "effort", "tier")
                    if not re.search(r"\b" + word + r"\b", folded)
                ]
                if missing:
                    add(
                        body_start_line + how_to_heading[0] - 1,
                        "how-to-run",
                        "section must include the words " + ", ".join(missing),
                    )

        handoff_problems: list[str] = []
        session_table = matching_table_containing(handoff_section, SESSION_TABLE_HEADERS)
        topology = str(data.get("topology", "")).casefold()
        topology_severity = "warning" if status == "draft" else "error"
        topology_enabled = bool(topology) or ".brief.md" in handoff_section.casefold()
        if topology_enabled:
            session_rows = (
                session_table_rows(session_table[1], session_table[2])
                if session_table
                else []
            )
            processing_sessions = [
                row["session"] for row in session_rows
                if isinstance(row["session"], int) and row["session"] > 0
            ]
            coordinator_rows = [
                row for row in session_rows if row["session"] == 0
            ]
            topology_problems: list[str] = []
            if topology not in {"standalone", "coordinated"}:
                topology_problems.append("topology must be standalone or coordinated")
            elif topology == "standalone":
                if len(processing_sessions) != 1 or coordinator_rows:
                    topology_problems.append(
                        "standalone topology requires one processing session and no Session 0 row"
                    )
            else:
                if len(coordinator_rows) != 1 or not processing_sessions:
                    topology_problems.append(
                        "coordinated topology requires one Session 0 coordinator and processing sessions"
                    )
                if len(processing_sessions) == 1 and not str(
                    data.get("topology_reason", "")
                ).strip():
                    topology_problems.append(
                        "a coordinated plan with one processing session needs topology_reason"
                    )
            if topology_problems:
                add(
                    body_start_line + (handoff_heading[0] - 1 if handoff_heading else 0),
                    "plan-topology",
                    "; ".join(topology_problems),
                    severity=topology_severity,
                )
            if topology == "coordinated" and any(
                not row["pending"] for row in coordinator_rows
            ):
                still_open = [
                    str(row["session"]) for row in session_rows
                    if isinstance(row["session"], int) and row["session"] > 0 and row["pending"]
                ]
                if still_open:
                    add(
                        body_start_line + (handoff_heading[0] - 1 if handoff_heading else 0),
                        "coordinator-active",
                        "Session 0 is marked done while processing sessions "
                        + ", ".join(still_open)
                        + " are pending; the coordinator stays active until every processing "
                        "session is accepted and closure passes (10.40-plan-session-design.md)",
                    )

            if session_table and handoff_heading:
                messages_by_session: dict[int, str] = {}
                for _, message, _ in start_message_setups(handoff_section, Path(path).name):
                    match = SESSION_REFERENCE_RE.search(message)
                    if match:
                        messages_by_session.setdefault(int(match.group(1)), message)
                work_item_root = Path(path).resolve().parent
                coordinator_writes: set[str] = set()
                producer_table = matching_table(
                    body, {"Step", "Mechanism", "Needs", "State", "Session"}
                )
                if topology == "coordinated" and producer_table is not None:
                    session_column = table_column(producer_table[1], "Session")
                    state_column = table_column(producer_table[1], "State")
                    if session_column is not None and state_column is not None:
                        for _, cells in producer_table[2]:
                            if max(session_column, state_column) >= len(cells):
                                continue
                            if (
                                normalized_cell(cells[session_column]) == "0"
                                and cells[state_column].lstrip().startswith("🟡")
                            ):
                                coordinator_writes.update(
                                    writes_for_step(" ".join(cells), Path(path))
                                )
                for session_number in processing_sessions:
                    relative_brief = f"asset/run/session-{session_number}.brief.md"
                    message = messages_by_session.get(session_number, "")
                    if relative_brief.casefold() not in message.replace("\\", "/").casefold():
                        add(
                            body_start_line + handoff_heading[0] - 1,
                            "brief-start-message",
                            f"session {session_number} start message must name {relative_brief}",
                            severity=topology_severity,
                        )
                        continue
                    brief_path = work_item_root / relative_brief
                    if not brief_path.is_file():
                        if str(brief_path.resolve()).casefold() in coordinator_writes:
                            continue
                        add(
                            body_start_line + handoff_heading[0] - 1,
                            "brief-completeness",
                            f"session {session_number} brief does not exist: {relative_brief}",
                            severity=topology_severity,
                        )
                        continue
                    try:
                        brief_text = brief_path.read_text(encoding="utf-8")
                    except (OSError, UnicodeError) as error:
                        add(
                            body_start_line + handoff_heading[0] - 1,
                            "brief-completeness",
                            f"cannot read session {session_number} brief: {error}",
                            severity=topology_severity,
                        )
                        continue
                    findings.extend(
                        lint_brief_text(
                            str(brief_path),
                            brief_text,
                            severity=topology_severity,
                        )
                    )
        if status != "draft":
            if session_table is None:
                handoff_problems.append(
                    "no sessions table contains Session, Agent, Model, Minutes, AI units and Delegate runs"
                )
            elif len(how_to_messages) < len(session_table[2]):
                handoff_problems.append(
                    f"{len(how_to_messages)} fenced start messages for {len(session_table[2])} sessions"
                )
            if any(
                Path(path).name.casefold() not in message.casefold()
                for _, message in how_to_messages
            ):
                handoff_problems.append("a fenced start message omits the plan's file name")
            if handoff_problems:
                add(
                    body_start_line
                    + (handoff_heading[0] - 1 if handoff_heading else 0),
                    "handoff-complete",
                    "; ".join(handoff_problems),
                )
        launch_wait_checks: list[tuple[int, int, str, str]] = []
        if status != "draft" and session_table is not None and handoff_heading is not None:
            section_line = lambda line: body_start_line + handoff_heading[0] + line - 1
            parsed_sessions = session_table_rows(session_table[1], session_table[2])
            executor_name = agent_identity(agent) if isinstance(agent, str) else ""
            coordinated_plan = str(data.get("topology", "")).casefold() == "coordinated"
            for row in parsed_sessions:
                row_agent = agent_identity(row["agent"])
                # Session 0 needs session launch/read/message tools, so it may run another agent.
                if coordinated_plan and row["session"] == 0:
                    continue
                if executor_name and row_agent and row_agent != executor_name:
                    add(section_line(row["line"]), "executor-owner",
                        f"session {row['session']} Agent {row_agent} differs from executor.agent {executor_name}",
                        severity="warning")
            setups: dict[int, tuple[int, dict[str, str]]] = {}
            for message_line, message, fields in start_message_setups(
                handoff_section, Path(path).name
            ):
                session_reference = SESSION_REFERENCE_RE.search(message)
                if session_reference:
                    number = int(session_reference.group(1))
                    setups.setdefault(number, (message_line, fields))
                    row = next((r for r in parsed_sessions if r["session"] == number), None)
                    if row and row["pending"]:
                        launch_wait_checks.append((section_line(message_line), number, message, row["start_condition"]))
            for row in parsed_sessions:
                found = setups.get(row["session"]) if row["pending"] and status == "actionable" else None
                if found is None:
                    continue
                message_line, fields = found
                problems = [
                    "lacks " + ", ".join(SETUP_LABELS[key] for key, _ in SETUP_FIELDS if key not in fields)
                ] if any(key not in fields for key, _ in SETUP_FIELDS) else []
                expected = {"agent": agent_identity(row["agent"])}
                if row["settings"]:
                    expected.update(zip(("model", "effort", "tier"), row["settings"]))
                for key, value in expected.items():
                    if key not in fields or not value:
                        continue
                    actual = agent_identity(fields[key]) if key == "agent" else normalized_cell(fields[key])
                    if actual != value:
                        problems.append(f"{SETUP_LABELS[key]} {actual} differs from its row's {value}")
                if problems:
                    add(section_line(message_line), "session-setup",
                        f"session {row['session']} start message setup {'; '.join(problems)}; "
                        "give each message its own Executor, Model, Reasoning effort and Context tier "
                        "block directly above its copyable text (10.40-plan-session-design.md)",
                        severity="warning")

        # Draft and actionable plans must show when each session may start (05.19).
        if (
            status in ("draft", "actionable")
            and session_table is not None
            and handoff_heading is not None
        ):
            order_line = body_start_line + handoff_heading[0] - 1
            order_rows = session_table_rows(session_table[1], session_table[2])
            session_numbers = sorted(
                {row["session"] for row in order_rows if row["session"] is not None}
            )
            if all(row["starts_after"] is None for row in order_rows):
                add(order_line, "session-order",
                    "sessions table needs a Starts after column naming the sessions each one "
                    "waits for, or — (10.40-plan-session-design.md)",
                    severity="warning")
            if len(session_numbers) > 1:
                message_lines = {line for line, _ in how_to_messages}
                named = {
                    int(number)
                    for line, content in fenced_blocks(handoff_section)
                    if line not in message_lines
                    for number in SESSION_NODE_RE.findall(content)
                }
                missing = [number for number in session_numbers if number not in named]
                if missing:
                    add(order_line, "session-order",
                        "How to run needs a session dependency diagram that names every session as "
                        f"S<n>; missing {', '.join(f'S{number}' for number in missing)} "
                        "(10.40-plan-session-design.md)",
                        severity="warning")

        steps_table = matching_table(
            body,
            {
                "Step",
                "Mechanism",
                "Needs",
                "Done when",
                "State",
                "Session",
                "Priority",
                "Estimate",
            },
        )
        if (
            status in ("actionable", "in-progress")
            and steps_table is not None
            and session_table is not None
            and handoff_heading is not None
        ):
            for state_line, message in session_state_findings(
                steps_table[1], steps_table[2], session_table[1], session_table[2], handoff_section
            ):
                add(body_start_line + handoff_heading[0] + state_line - 1,
                    "session-state", message, severity="warning")
        plan_file = Path(path).resolve(strict=False)
        dependency_graph: dict[str, list[str]] = {}
        step_details: list[dict[str, Any]] = []
        if steps_table is None:
            add(
                body_start_line,
                "steps-table",
                "no table header contains Step, Mechanism, Needs, Done when, State, Session, Priority and Estimate",
            )
        else:
            header, step_rows = steps_table[1], steps_table[2]
            step_column = table_column(header, "Step")
            needs_column = table_column(header, "Needs")
            state_column = table_column(header, "State")
            session_column = table_column(header, "Session")
            priority_column = table_column(header, "Priority")
            estimate_column = table_column(header, "Estimate")
            step_ids = {
                re.sub(r"[*_`]", "", cells[step_column].strip()).casefold()
                for _, cells in step_rows
                if step_column is not None and step_column < len(cells)
            }
            for row_line, cells in step_rows:
                cell_at = lambda column: (
                    cells[column].strip()
                    if column is not None and column < len(cells)
                    else ""
                )
                step_id = cell_at(step_column)
                normalized_step_id = re.sub(r"[*_`]", "", step_id)
                if not STEP_ID_RE.fullmatch(normalized_step_id):
                    add(
                        body_start_line + row_line - 1,
                        "ids-resolve",
                        f"Step id {step_id or '(empty)'} is not a kebab slug, optionally prefixed by an ordinal",
                    )
                needs = cell_at(needs_column)
                local_needs, cross_needs = needs_references(needs, plan_file)
                dependency_graph[normalized_step_id.casefold()] = local_needs
                for reference in local_needs:
                    if reference not in step_ids:
                        add(
                            body_start_line + row_line - 1,
                            "ids-resolve",
                            f"Needs references unknown Step id {reference}",
                        )
                for cross_path, cross_step in cross_needs:
                    if (
                        not cross_path.is_file()
                        or cross_step not in plan_step_ids(cross_path)
                    ):
                        add(
                            body_start_line + row_line - 1,
                            "ids-resolve",
                            f"Needs references unresolved cross-plan step {cross_path}#{cross_step}",
                        )
                mechanism = cell_at(table_column(header, "Mechanism"))
                estimate_text = cell_at(estimate_column)
                estimate_match = re.fullmatch(
                    r"\s*(\d+(?:\.\d+)?)\s*min\s*·\s*(\d+(?:\.\d+)?)\s*AIU\s*",
                    estimate_text,
                    re.IGNORECASE,
                )
                background_match = BACKGROUND_RE.search(mechanism)
                step_details.append(
                    {
                        "id": normalized_step_id.casefold(),
                        "line": row_line,
                        "session": cell_at(session_column).casefold(),
                        "state": cell_at(state_column),
                        "mechanism": mechanism,
                        "background": float(background_match.group(1))
                        if background_match
                        else None,
                        "estimate_minutes": float(estimate_match.group(1))
                        if estimate_match
                        else None,
                        "needs": local_needs,
                        "text": " ".join(cells),
                    }
                )
                if priority_column is not None:
                    priority = cell_at(priority_column)
                    if not re.fullmatch(
                        r"(?:high|medium|low)\s*·\s*(?:low|medium|high)\s+risk",
                        priority,
                        re.IGNORECASE,
                    ):
                        add(
                            body_start_line + row_line - 1,
                            "priority-values",
                            f"Priority must be <high/medium/low> · <low/medium/high> risk; found {priority or '(empty)'}",
                        )
                if state_column is not None and not cell_at(state_column).startswith(
                    ("✅", "🟡")
                ):
                    add(
                        body_start_line + row_line - 1,
                        "state-markers",
                        "State must use the done or todo marker; deferred follow-ups cannot mark plan steps",
                    )

            if status in ("actionable", "in-progress"):
                findings.extend(
                    _static_contract_findings(
                        text,
                        body,
                        body_start_line,
                        plan_file,
                        step_details,
                        dependency_graph,
                        executor,
                        status,
                    )
                )

            if status in ("actionable", "in-progress"):
                preconditions = data.get("preconditions", [])
                for line, number, message, start_condition in launch_wait_checks:
                    pending = {step["id"] for step in step_details if step["session"] == str(number)
                               and not step["state"].startswith("✅")}
                    entry_rows = {row for row in pending if not pending.intersection(dependency_graph[row])}
                    for wait in undeclared_launch_waits(message, start_condition, preconditions, entry_rows):
                        add(line, "undeclared-launch-wait",
                            f"session {number}: '{wait}' is not a declared start condition. Remove "
                            "an unnecessary wait; for a required one, name the exact plan in Starts "
                            "after and a plan-status precondition gating the entry rows, and show "
                            "the unresolved dependency in Readiness blockers.")
                for message in _unproduced_path_preconditions(
                    preconditions, step_details, plan_file
                ):
                    add(
                        line_for_node(mapping_value(root, "preconditions"), 2),
                        "unproduced-intake-input",
                        message,
                    )

                history = data.get("execution_history", [])
                history_node = mapping_value(root, "execution_history")
                if history_node is None:
                    history_node = mapping_value(closing_node, "execution_history")
                evidence = [
                    entry.get("evidence")
                    for entry in history
                    if isinstance(entry, dict)
                ] if isinstance(history, list) else []
                evidence_paths = _work_item_evidence_paths(evidence, plan_file)
                recorded_paths = _recorded_manifest_evidence_paths(history, plan_file)
                done_writes = {
                    write
                    for step in step_details
                    if step["state"].startswith("✅")
                    for write in writes_for_step(step["text"], plan_file)
                }
                for evidence_path in sorted(evidence_paths):
                    if evidence_path in recorded_paths or any(
                        writes_overlap(evidence_path, write) for write in done_writes
                    ):
                        continue
                    relative = Path(evidence_path).relative_to(
                        plan_file.parent.resolve(strict=False)
                    ).as_posix()
                    add(
                        line_for_node(history_node, 2),
                        "undeclared-evidence-output",
                        f"evidence path {relative} in the work-item folder is not covered "
                        "by a done row write or a valid output manifest",
                        severity="warning",
                    )

            critical_path_ids: set[str] = set()
            for line in body.splitlines():
                match = re.search(r"\bCritical path\s*:\s*(.*)", line, re.IGNORECASE)
                if match:
                    critical_path = match.group(1).split(". ", 1)[0]
                    critical_path_ids.update(STEP_REFERENCE_RE.findall(critical_path))
            for reference in sorted(critical_path_ids, key=str.casefold):
                if reference.casefold() != "none" and reference.casefold() not in step_ids:
                    add(
                        body_start_line,
                        "ids-resolve",
                        f"Critical path references unknown Step id {reference}",
                    )

            if readiness_table := (
                matching_table(readiness_section, {"Result"})
                if readiness_section
                else None
            ):
                result_col = table_column(readiness_table[1], "Result")
                for row_line, cells in readiness_table[2]:
                    result = (
                        cells[result_col].strip()
                        if result_col is not None and result_col < len(cells)
                        else ""
                    )
                    if not result.startswith(("✅", "🟡")):
                        add(
                            body_start_line + readiness_heading[0] + row_line - 2,
                            "state-markers",
                            "Readiness Result must use the done or todo marker; next steps cannot mark a readiness criterion",
                        )

            estimate_problems: list[tuple[int, str]] = []
            pending_estimates: dict[str, list[tuple[float, float]]] = {}
            for row_line, cells in step_rows:
                cell_at = lambda column: (
                    cells[column].strip()
                    if column is not None and column < len(cells)
                    else ""
                )
                state = cell_at(state_column)
                if state.startswith("✅"):
                    continue
                estimate = cell_at(estimate_column)
                not_set = re.fullmatch(
                    r"\s*\d+(?:\.\d+)?\s*min\s*·\s*not set\s*AIU\s*",
                    estimate,
                    re.IGNORECASE,
                )
                if not_set:
                    continue
                estimate_match = re.fullmatch(
                    r"\s*(\d+(?:\.\d+)?)\s*min\s*·\s*(\d+(?:\.\d+)?)\s*AIU\s*",
                    estimate,
                    re.IGNORECASE,
                )
                if estimate_match is None:
                    estimate_problems.append(
                        (
                            row_line,
                            f"pending Step {cell_at(step_column) or '(empty)'} needs Estimate <n> min · <n> AIU",
                        )
                    )
                    continue
                session = cell_at(session_column)
                pending_estimates.setdefault(session, []).append(
                    (
                        float(estimate_match.group(1)),
                        float(estimate_match.group(2)),
                    )
                )
            for row_line, message in estimate_problems:
                add(body_start_line + row_line - 1, "estimates-fit-budget", message)

            if session_table is not None:
                session_header, session_rows = session_table[1], session_table[2]
                session_col = table_column_containing(session_header, "session")
                minutes_col = table_column_containing(session_header, "minutes")
                ai_units_col = table_column_containing(session_header, "ai units")
                delegate_runs_col = table_column_containing(
                    session_header, "delegate runs"
                )
                session_budgets: dict[str, tuple[float, float, float, int]] = {}
                if (
                    isinstance(budget, dict)
                    and isinstance(budget.get("sessions"), (int, float))
                    and len(session_rows) != budget["sessions"]
                ):
                    add(
                        body_start_line + (handoff_heading[0] - 1 if handoff_heading else 0),
                        "budget-sessions-agree",
                        f"Sessions table has {len(session_rows)} row(s), but budget.sessions is {budget['sessions']}",
                    )
                for row_line, cells in session_rows:
                    session = (
                        cells[session_col].strip()
                        if session_col is not None and session_col < len(cells)
                        else ""
                    )
                    minutes_cell = (
                        cells[minutes_col].strip()
                        if minutes_col is not None and minutes_col < len(cells)
                        else ""
                    )
                    ai_units_cell = (
                        cells[ai_units_col].strip()
                        if ai_units_col is not None and ai_units_col < len(cells)
                        else ""
                    )
                    delegate_runs_cell = (
                        cells[delegate_runs_col].strip()
                        if delegate_runs_col is not None
                        and delegate_runs_col < len(cells)
                        else ""
                    )
                    delegate_runs_match = re.match(
                        r"\s*(\d+(?:\.\d+)?)", delegate_runs_cell
                    )
                    delegate_runs = (
                        float(delegate_runs_match.group(1))
                        if delegate_runs_match
                        else 0.0
                    )
                    delegate_steps = sum(
                        1
                        for step in step_details
                        if step["session"] == session.casefold()
                        and re.sub(
                            BACKGROUND_RE,
                            "",
                            step["mechanism"],
                        ).strip().casefold().startswith("delegate")
                    )
                    if delegate_steps > delegate_runs:
                        add(
                            body_start_line + handoff_heading[0] + row_line - 2,
                            "budget-sessions-agree",
                            f"session {session} has {delegate_steps} delegate step(s), exceeding {delegate_runs:g} delegate runs",
                        )
                    if re.search(r"\bnot set\b", ai_units_cell, re.IGNORECASE):
                        continue
                    minutes_match = re.match(r"\s*(\d+(?:\.\d+)?)", minutes_cell)
                    ai_units_match = re.match(r"\s*(\d+(?:\.\d+)?)", ai_units_cell)
                    if not minutes_match or not ai_units_match:
                        add(
                            body_start_line + handoff_heading[0] + row_line - 2,
                            "estimates-fit-budget",
                            f"session {session or '(empty)'} needs numeric Minutes and AI units",
                        )
                        continue
                    minutes = float(minutes_match.group(1))
                    ai_units = float(ai_units_match.group(1))
                    delegate_runs = (
                        float(delegate_runs_match.group(1))
                        if delegate_runs_match
                        else 0.0
                    )
                    session_budgets[session.casefold()] = (
                        minutes,
                        ai_units,
                        delegate_runs,
                        row_line,
                    )
                    if (
                        isinstance(budget, dict)
                        and isinstance(budget.get("minutes_per_session"), (int, float))
                        and minutes > budget["minutes_per_session"]
                    ) or (
                        isinstance(budget, dict)
                        and isinstance(budget.get("ai_units_per_session"), (int, float))
                        and ai_units > budget["ai_units_per_session"]
                    ):
                        add(
                            body_start_line + handoff_heading[0] + row_line - 2,
                            "estimates-fit-budget",
                            f"session {session} exceeds its declared minutes_per_session or ai_units_per_session",
                        )

                for session, estimates in pending_estimates.items():
                    session_budget = session_budgets.get(session.casefold())
                    if session_budget is None:
                        add(
                            body_start_line,
                            "estimates-fit-budget",
                            f"pending Steps reference session {session} absent from the sessions table",
                        )
                        continue
                    minutes, ai_units, _, row_line = session_budget
                    available_minutes = minutes * (
                        1 - LIMITS["estimate_headroom"]
                    )
                    available_ai_units = ai_units * (
                        1 - LIMITS["estimate_headroom"]
                    )
                    estimate_minutes = sum(item[0] for item in estimates)
                    estimate_ai_units = sum(item[1] for item in estimates)
                    if (
                        estimate_minutes > available_minutes
                        or estimate_ai_units > available_ai_units
                    ):
                        add(
                            body_start_line + handoff_heading[0] + row_line - 2,
                            "estimates-fit-budget",
                            f"session {session} pending estimates total {estimate_minutes:g} min · {estimate_ai_units:g} AIU; available after {LIMITS['estimate_headroom']:.0%} headroom is {available_minutes:g} min · {available_ai_units:g} AIU",
                        )

        if step_details:
            steps_by_id = {step["id"]: step for step in step_details}
            background_intervals: dict[
                str, list[tuple[float, float, dict[str, Any]]]
            ] = {}
            for step in step_details:
                if step["background"] is None or step["state"].startswith("✅"):
                    continue
                session = step["session"]
                needed_ids: set[str] = set()
                pending_needs = list(step["needs"])
                while pending_needs:
                    dependency_id = pending_needs.pop()
                    if dependency_id == step["id"] or dependency_id in needed_ids:
                        continue
                    needed_ids.add(dependency_id)
                    pending_needs.extend(dependency_graph.get(dependency_id, []))
                required_start = sum(
                    dependency["estimate_minutes"]
                    for dependency_id in needed_ids
                    if (dependency := steps_by_id.get(dependency_id)) is not None
                    and dependency["session"] == session
                    and dependency["estimate_minutes"] is not None
                )
                interval_end = required_start + step["background"]
                background_intervals.setdefault(session, []).append(
                    (required_start, interval_end, step)
                )
                session_budget = session_budgets.get(session) if session_table else None
                if session_budget is not None:
                    available_minutes = session_budget[0] * (
                        1 - LIMITS["estimate_headroom"]
                    )
                    if interval_end > available_minutes:
                        add(
                            body_start_line + step["line"] - 1,
                            "lanes-fit",
                            f"background Step {step['id']} ends at {interval_end:g} min; session has {available_minutes:g} min after headroom",
                        )

            lane_limit = plan_concurrency_lane_limit() if background_intervals else None
            if background_intervals and lane_limit is None:
                add(
                    body_start_line,
                    "lanes-limit",
                    "cannot read plan_concurrency_lanes default from 10.50-system-parameters.md",
                )
            for session, intervals in background_intervals.items():
                events = sorted(
                    [(start, 1) for start, _, _ in intervals]
                    + [(end, -1) for _, end, _ in intervals],
                    key=lambda event: (event[0], event[1]),
                )
                active = 0
                for _, delta in events:
                    active += delta
                    if lane_limit is not None and active > lane_limit:
                        add(
                            body_start_line
                            + min(step["line"] for _, _, step in intervals)
                            - 1,
                            "lanes-fit",
                            f"session {session} exceeds the {lane_limit} background-lane limit",
                        )
                        break

        pending_steps = [
            step for step in step_details if not step["state"].startswith("✅")
        ]

        def dependency_path_exists(source: str, target: str) -> bool:
            visited: set[str] = set()
            stack = list(dependency_graph.get(source, []))
            while stack:
                current = stack.pop()
                if current == target:
                    return True
                if current not in visited:
                    visited.add(current)
                    stack.extend(dependency_graph.get(current, []))
            return False

        for first in pending_steps:
            if first["background"] is None:
                continue
            first_writes = writes_for_step(first["text"], plan_file)
            for other in pending_steps:
                if (
                    first["id"] == other["id"]
                    or (
                        other["background"] is not None
                        and other["line"] < first["line"]
                    )
                    or first["session"] != other["session"]
                    or (
                        dependency_path_exists(first["id"], other["id"])
                        or dependency_path_exists(other["id"], first["id"])
                    )
                ):
                    continue
                other_writes = writes_for_step(other["text"], plan_file)
                if any(
                    writes_overlap(left, right)
                    for left in first_writes
                    for right in other_writes
                ):
                    add(
                        body_start_line + first["line"] - 1,
                        "same-file-writers",
                        f"background Step {first['id']} and pending Step {other['id']} write the same file without a Needs path joining them",
                    )

        ordered_sessions = (
            session_table_rows(session_table[1], session_table[2])
            if session_table is not None and handoff_heading is not None
            else []
        )
        if any(row["starts_after"] is not None for row in ordered_sessions):
            known_sessions = {row["session"] for row in ordered_sessions if row["session"] is not None}
            ancestors = session_ancestors(ordered_sessions)
            for row in ordered_sessions:
                row_line = body_start_line + handoff_heading[0] + row["line"] - 1
                unknown = sorted((row["starts_after"] or set()) - known_sessions)
                if unknown:
                    add(row_line, "concurrent-sessions",
                        f"session {row['session']} starts after unknown session(s) {', '.join(map(str, unknown))}")
                if row["session"] in ancestors.get(row["session"], set()):
                    add(row_line, "concurrent-sessions",
                        f"session {row['session']} starts after itself through Starts after")
            session_of = {
                step["id"]: int(match.group(1))
                for step in step_details
                if (match := re.match(r"\s*(\d+)", step["session"]))
            }
            for step in pending_steps:
                own = session_of.get(step["id"])
                for need in step["needs"]:
                    needed = session_of.get(need)
                    if (
                        own is not None
                        and needed is not None
                        and needed != own
                        and not (topology == "coordinated" and needed == 0)
                        and needed not in ancestors.get(own, set())
                    ):
                        add(body_start_line + step["line"] - 1, "concurrent-sessions",
                            f"Step {step['id']} (session {own}) needs Step {need} (session {needed}), "
                            f"but session {own} does not start after session {needed}")
            plan_ledger = str(plan_file).casefold()
            pending_numbers = sorted(
                row["session"] for row in ordered_sessions
                if row["pending"] and row["session"] is not None
            )
            for left in pending_numbers:
                for right in pending_numbers:
                    if (
                        right <= left
                        or left in ancestors.get(right, set())
                        or right in ancestors.get(left, set())
                    ):
                        continue
                    for left_step in (s for s in pending_steps if session_of.get(s["id"]) == left):
                        left_writes = writes_for_step(left_step["text"], plan_file) - {plan_ledger}
                        for right_step in (s for s in pending_steps if session_of.get(s["id"]) == right):
                            shared = sorted(
                                write
                                for write in left_writes
                                if any(
                                    writes_overlap(write, other)
                                    for other in writes_for_step(right_step["text"], plan_file) - {plan_ledger}
                                )
                            )
                            if shared:
                                shared_display = shared[0]
                                root_prefix = str(repository_root()).casefold() + os_sep()
                                if shared_display.startswith(root_prefix):
                                    shared_display = shared_display[len(root_prefix):].replace(os_sep(), "/")
                                add(body_start_line + left_step["line"] - 1, "concurrent-sessions",
                                    f"concurrent sessions {left} and {right} both write {shared_display} "
                                    f"(Steps {left_step['id']} and {right_step['id']})")

        history_node = mapping_value(root, "execution_history")
        history_in_frontmatter = history_node is not None
        if history_node is None:
            history_node = mapping_value(closing_node, "execution_history")
        if isinstance(history_node, yaml.SequenceNode):
            for entry in history_node.value:
                entry_lines = max(1, entry.end_mark.line - entry.start_mark.line)
                entry_line = (
                    line_for_node(entry)
                    if history_in_frontmatter
                    else entry.start_mark.line + closing_offset + 1
                )
                if entry_lines > LIMITS["execution_entry_lines"]["limit"]:
                    add(entry_line, "history-entry-size",
                        f"execution_history entry has {entry_lines} lines; limit is {LIMITS['execution_entry_lines']['limit']}")
                locators = evidence_locator_count(entry)
                if locators > LIMITS["execution_entry_lines"]["evidence_locators"]:
                    add(entry_line, "history-entry-size",
                        f"execution_history entry has {locators} evidence locators; limit is {LIMITS['execution_entry_lines']['evidence_locators']}")
                judgement_count = 0
                for key, value_node in walk_mapping(entry):
                    if key.casefold() != "judgement":
                        continue
                    if isinstance(value_node, yaml.SequenceNode):
                        judgement_count += sum(
                            isinstance(item, yaml.ScalarNode) and bool(item.value.strip())
                            for item in value_node.value
                        )
                    elif isinstance(value_node, yaml.ScalarNode) and value_node.value.strip():
                        judgement_count += 1
                if judgement_count:
                    limit = judgement_call_limit()
                    if limit is None:
                        add(entry_line, "judgement-limit",
                            "cannot read judgement_calls_per_session from 10.50-system-parameters.md")
                    elif judgement_count > limit:
                        add(entry_line, "judgement-limit",
                            f"execution_history entry has {judgement_count} judgement calls; limit is {limit}")
    else:
        first = first_heading_after_toc(body)
        if first is None or normalized_heading(first[1]) != "decision brief":
            add(body_start_line + (first[0] - 1 if first else 0), "decision-brief",
                "first H2 after the table of contents must be Decision brief")
        else:
            brief = section_after_heading(body, first[0])
            words = count_words(brief)
            if words > LIMITS["analysis_brief_words"]:
                add(body_start_line + first[0] - 1, "decision-brief",
                    f"Decision brief has {words} words; limit is {LIMITS['analysis_brief_words']}")

    dated_headings = [
        (line_number, title)
        for line_number, _, title in headings(body)
        if DATE_RE.search(title)
    ]
    if len(dated_headings) > LIMITS["dated_checkpoint_headings"]:
        for line_number, title in dated_headings:
            add(body_start_line + line_number - 1, "no-dated-checkpoints",
                "heading contains a YYYY-MM-DD date")
    hash_match = HASH_RE.search(re.sub(
        r"(?ms)^<!--\s*\nwork_item_metadata:.*?^-->\s*$",
        lambda match: "\n" * match.group().count("\n"), body,
    ))
    if hash_match:
        prefix = body[: hash_match.start()]
        line_number = body_start_line + prefix.count("\n")
        add(line_number, "no-content-hashes", "body contains a 64-character hexadecimal string")

    return findings


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if callable(reconfigure):
            reconfigure(encoding="utf-8")

    try:
        args = parse_args(sys.argv[1:] if argv is None else argv)
        file_kinds = [(path, kind_for(path, args.kind)) for path in args.paths]
    except ValueError as error:
        print(error, file=sys.stderr)
        return 2
    except SystemExit as error:
        return int(error.code)

    findings: list[Finding] = []
    for path, kind in file_kinds:
        findings.extend(lint_file(path, kind))
    for finding in findings:
        print(f"{finding.path}:{finding.line}: {finding.check_id}: {finding.message}")
    errors = sum(finding.severity == "error" for finding in findings)
    warnings = len(findings) - errors
    error_ids = sorted(
        {finding.check_id for finding in findings if finding.severity == "error"}
    )
    error_summary = f"{errors} finding(s)"
    if error_ids:
        error_summary += f" [{', '.join(error_ids)}]"
    print(f"{error_summary}, {warnings} warning(s)")
    return 1 if errors else 0


if __name__ == "__main__":
    raise SystemExit(main())
