"""Read portable documentation evidence records and verification stamps.

This module has no security-catalogue, publication or deployment dependencies.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
import re

import yaml


_FRONTMATTER_PATTERN = re.compile(r"\A---\s*\r?\n(?P<yaml>.*?)\r?\n---(?:\s*\r?\n|\Z)", re.DOTALL)
_SOURCE_SETS_PATTERN = re.compile(r"(?m)^source_sets\s*:")
_FENCE_PATTERN = re.compile(r"^ {0,3}(?P<fence>`{3,}(?![^`\r\n]*`)|~{3,})(?P<info>[^\r\n]*)")
_MAP_RECORD_ID = r"MAP-[A-Z]{2,3}-\d{3}"
_RECORD_ID = rf"(?:(?:code|data|configuration|environment|devops|security)-(?:\d+[a-z]?|[a-z][a-z0-9]*(?:-[a-z0-9]+)*)|{_MAP_RECORD_ID})"
_MARKDOWN_HEADING_PATTERN = re.compile(r"(?m)^(?P<level>#{1,6})[ \t]+")
_RECORD_HEADING_PATTERN = re.compile(
    rf"(?m)^#{{2,5}}[ \t]+(?P<quote>`?)(?P<id>{_RECORD_ID})(?P=quote)"
    r"(?=[ \t]|\r?$)(?P<title>[^\r\n]*)"
)
_RECORD_ROW_PATTERN = re.compile(
    rf"(?m)^\|[ \t]*(?=(`|{_MAP_RECORD_ID}))`?(?P<id>{_RECORD_ID})`?[ \t]*\|"
)
_STAMP_PATTERN = re.compile(r"(?ms)verification_stamp:\s*\n(?P<body>.*?)(?=\n-->)")
_GAP_RECORD_PATTERN = re.compile(
    r"(?:^gap-[A-Za-z0-9_-]+$|(?:^|[-_])gap-\d+[a-z]?$)",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class TextFile:
    text: str
    encoding: str


@dataclass(frozen=True)
class TableRow:
    indent: str
    cells: list[str]
    leading_pipe: bool
    trailing_pipe: bool
    ending: str

    def render(self) -> str:
        body = "|".join(self.cells)
        if self.leading_pipe:
            body = f"|{body}"
        if self.trailing_pipe:
            body = f"{body}|"
        return f"{self.indent}{body}{self.ending}"


@dataclass(frozen=True)
class DossierIndex:
    records: frozenset[str]
    retired: frozenset[str]
    manifest_state: str | None
    changed_records: frozenset[str]
    duplicate_records: frozenset[str] = frozenset()


@dataclass(frozen=True)
class StampInfo:
    present: bool
    dossiers: frozenset[str]
    open_gaps: int | None
    open_gaps_error: str | None


def _read_text(path: Path) -> TextFile:
    raw = path.read_bytes()
    if raw.startswith(b"\xef\xbb\xbf"):
        return TextFile(raw[3:].decode("utf-8"), "utf-8-sig")
    return TextFile(raw.decode("utf-8"), "utf-8")


def _is_generated_page(path: Path, text: str, docs_root: Path) -> bool:
    relative = path.relative_to(docs_root)
    if "_evidence" in relative.parts or "90.00-issues" in relative.parts:
        return False
    frontmatter = _FRONTMATTER_PATTERN.match(text)
    has_source_sets = bool(frontmatter and _SOURCE_SETS_PATTERN.search(frontmatter.group("yaml")))
    return has_source_sets or bool(_STAMP_PATTERN.search(text))


def generated_pages(docs_root: Path) -> list[Path]:
    pages: list[Path] = []
    for path in docs_root.rglob("*.md"):
        source = _read_text(path)
        if _is_generated_page(path, source.text, docs_root):
            pages.append(path)
    return sorted(pages)


def _split_table_row(line: str) -> TableRow | None:
    ending_match = re.search(r"(\r\n|\n|\r)\Z", line)
    ending = ending_match.group(1) if ending_match else ""
    content = line[: -len(ending)] if ending else line
    indent_match = re.match(r"\s*", content)
    indent = indent_match.group(0) if indent_match else ""
    body = content[len(indent) :]
    if "|" not in body:
        return None

    leading_pipe = body.startswith("|")
    trailing_pipe = body.endswith("|") and not body.endswith(r"\|")
    if leading_pipe:
        body = body[1:]
    if trailing_pipe:
        body = body[:-1]

    cells: list[str] = []
    cell: list[str] = []
    backtick_run = 0
    index = 0
    while index < len(body):
        char = body[index]
        if char == "\\" and index + 1 < len(body):
            cell.extend((char, body[index + 1]))
            index += 2
            continue
        if char == "`":
            run = 1
            while index + run < len(body) and body[index + run] == "`":
                run += 1
            if backtick_run == 0:
                backtick_run = run
            elif backtick_run == run:
                backtick_run = 0
            cell.append("`" * run)
            index += run
            continue
        if char == "|" and backtick_run == 0:
            cells.append("".join(cell))
            cell = []
            index += 1
            continue
        cell.append(char)
        index += 1
    cells.append("".join(cell))

    return TableRow(indent, cells, leading_pipe, trailing_pipe, ending)


def _frontmatter_yaml(text: str) -> str:
    match = _FRONTMATTER_PATTERN.match(text)
    return match.group("yaml") if match else ""


def _inline_list(value: str) -> set[str]:
    return {
        item.strip().strip("\"'")
        for item in value.strip().strip("[]").split(",")
        if item.strip().strip("\"'")
    }


def _record_definitions(text: str) -> list[re.Match[str]]:
    visible = _mask_fenced_code(text)
    return sorted(
        (match for pattern in (_RECORD_HEADING_PATTERN, _RECORD_ROW_PATTERN)
         for match in pattern.finditer(visible) if not _GAP_RECORD_PATTERN.search(match.group("id"))),
        key=lambda match: match.start(),
    )


def _dossier_index(path: Path) -> DossierIndex:
    if not path.is_file():
        return DossierIndex(frozenset(), frozenset(), None, frozenset())

    text = _read_text(path).text
    definitions = _record_definitions(text)
    counts: dict[str, int] = {}
    for match in definitions:
        counts[match.group("id")] = counts.get(match.group("id"), 0) + 1
    duplicates = frozenset(key for key, count in counts.items() if count > 1)
    records = set(counts) - duplicates
    table_records: set[str] = set()
    retired: set[str] = set()
    visible = _mask_fenced_code(text)
    headings = list(_RECORD_HEADING_PATTERN.finditer(visible))
    section_headings = list(_MARKDOWN_HEADING_PATTERN.finditer(visible))
    for match in headings:
        level = len(match.group(0)) - len(match.group(0).lstrip("#"))
        end = next(
            (
                heading.start() for heading in section_headings
                if heading.start() > match.start() and len(heading.group("level")) <= level
            ),
            len(text),
        )
        block = text[match.start() : end]
        if "retired" in match.group("title").casefold() or re.search(r"(?im)^\s*-\s+\*\*retired\*\*\s*:", block):
            retired.add(match.group("id"))
    for line in _mask_fenced_code(text).splitlines():
        row = _split_table_row(line)
        if row is None or len(row.cells) < 2:
            continue
        record_match = re.fullmatch(
            rf"\s*(?=(`|{_MAP_RECORD_ID}))`?(?P<id>{_RECORD_ID})`?\s*",
            row.cells[0],
        )
        if not record_match or _GAP_RECORD_PATTERN.search(record_match.group("id")):
            continue
        table_records.add(record_match.group("id"))
        disposition = re.sub(r"[*_`]", "", row.cells[1]).strip().casefold()
        if disposition == "retired":
            retired.add(record_match.group("id"))
    records.update(table_records - duplicates)

    frontmatter = _frontmatter_yaml(text)
    manifest_match = re.search(
        r"(?ms)^change_manifest:\s*\n(?P<body>(?:^[ \t]+[^\r\n]*(?:\r?\n|\Z))*)",
        frontmatter,
    )
    if not manifest_match:
        return DossierIndex(frozenset(records), frozenset(retired), None, frozenset(), duplicates)

    manifest = manifest_match.group("body")
    state_match = re.search(r"(?m)^\s+state:\s*[\"']?([^\"'\r\n]+)", manifest)
    state = state_match.group(1).strip() if state_match else None
    changed: set[str] = set()
    if state == "complete":
        for effect in ("restated", "retired"):
            effect_match = re.search(rf"(?m)^\s+{effect}:\s*(.+)$", manifest)
            if effect_match:
                changed.update(_inline_list(effect_match.group(1)))
    return DossierIndex(frozenset(records), frozenset(retired), state, frozenset(changed), duplicates)


def _stamp_mapping(stamp: str) -> yaml.MappingNode:
    root = yaml.compose(stamp[4:-3])
    if not isinstance(root, yaml.MappingNode):
        raise ValueError("verification stamp must be a mapping")
    records = [value for key, value in root.value if key.value == "verification_stamp"]
    if len(records) != 1 or not isinstance(records[0], yaml.MappingNode):
        raise ValueError("expected one verification_stamp mapping")
    names: set[str] = set()
    for key, _ in records[0].value:
        if not isinstance(key, yaml.ScalarNode) or key.tag != "tag:yaml.org,2002:str":
            raise ValueError("verification stamp field names must be strings")
        if key.value in names:
            raise ValueError(f"duplicate active verification stamp field: {key.value}")
        names.add(key.value)
    return records[0]


def _stamp(text: str) -> StampInfo:
    match = _STAMP_PATTERN.search(text)
    if not match:
        return StampInfo(False, frozenset(), None, "verification stamp is absent")
    body = "verification_stamp:\n" + match.group("body")
    try:
        _stamp_mapping("<!--\n" + body + "\n-->")
        active = yaml.safe_load(body)["verification_stamp"]
        evidence = active.get("evidence", [])
        if not isinstance(evidence, list) or any(
            not isinstance(item, dict)
            or ("dossier" in item and not isinstance(item["dossier"], str))
            for item in evidence
        ):
            raise ValueError("active evidence must list mappings with string dossier values when present")
        dossiers = {item["dossier"].strip() for item in evidence if "dossier" in item}
    except (ValueError, yaml.YAMLError) as error:
        return StampInfo(True, frozenset(), None, f"verification stamp is malformed: {error}")
    if "open_gaps" not in active:
        return StampInfo(True, frozenset(dossiers), None, "verification stamp omits open_gaps")
    value = str(active["open_gaps"]).strip()
    if not re.fullmatch(r"\d+", value):
        return StampInfo(True, frozenset(dossiers), None, f"verification stamp open_gaps is malformed: {value!r}")
    return StampInfo(True, frozenset(dossiers), int(value), None)


def _mask_fenced_code(text: str) -> str:
    lines = text.splitlines(keepends=True)
    visible_lines: list[str] = []
    fence: tuple[str, int] | None = None
    for line in lines:
        fence_match = _FENCE_PATTERN.match(line)
        if fence is None:
            if fence_match:
                marker = fence_match.group("fence")
                fence = (marker[0], len(marker))
                visible_lines.append(re.sub(r"[^\r\n]", " ", line))
                continue
            visible_lines.append(line)
            continue

        if fence_match:
            marker = fence_match.group("fence")
            if (
                marker[0] == fence[0]
                and len(marker) >= fence[1]
                and re.fullmatch(
                    r" {0,3}(?:`{3,}|~{3,})[ \t]*",
                    line.rstrip("\r\n"),
                )
            ):
                fence = None
        visible_lines.append(re.sub(r"[^\r\n]", " ", line))
    return "".join(visible_lines)
