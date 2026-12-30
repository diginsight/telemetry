#!/usr/bin/env python3
"""Check and normalize metadata layouts declared by the prompt-engineering contract."""

from __future__ import annotations

import argparse
import re
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml

from repository_metadata import (
    repository_path,
    repository_relative_path,
    repository_root,
)


REPOSITORY_ROOT = repository_root(__file__)
LAYOUT_PATH = repository_path("metadata_layout", REPOSITORY_ROOT)
STATE_FIELDS = ("status", "analysis_status")
MARKDOWN_LINE = re.compile(r"(?m)^---\s*$")
COMMENT_OPEN = "<!--"
COMMENT_CLOSE = "-->"


@dataclass(frozen=True)
class Finding:
    path: str
    line: int
    check_id: str
    message: str
    severity: str = "error"

    def __str__(self) -> str:
        return f"{self.path}:{self.line}: {self.check_id}: {self.message} [{self.severity}]"


@dataclass(frozen=True)
class FamilyLayout:
    top: tuple[str, ...]
    closing: tuple[str, ...]
    nested: dict[str, tuple[str, ...]]
    legacy_fields: tuple[str, ...] = ()
    shape_keys: bool = False
    shape_key_index: int | None = None

    @property
    def legacy_top(self) -> tuple[str, ...]:
        return self.legacy_fields

    @property
    def declared(self) -> frozenset[str]:
        return frozenset((*self.top, *self.closing))


def _field_order(value: Any) -> tuple[str, ...]:
    """Flatten ordered schema lists and mappings without inventing an order."""
    fields: list[str] = []

    def visit(item: Any) -> None:
        if isinstance(item, str):
            fields.append(item)
        elif isinstance(item, list):
            for child in item:
                visit(child)
        elif isinstance(item, dict):
            for child in item.values():
                visit(child)

    visit(value)
    return tuple(dict.fromkeys(fields))


def load_layout(
    path: str | Path | None = None, root: str | Path = REPOSITORY_ROOT
) -> dict[str, FamilyLayout]:
    """Load the single ordered schema from the named fenced YAML block."""
    path = Path(path) if path is not None else repository_path("metadata_layout", root)
    source = Path(path).read_text(encoding="utf-8")
    blocks = (
        [source]
        if Path(path).suffix.lower() in {".yaml", ".yml"}
        else re.findall(
            r"```ya?ml[^\n]*\n(.*?)```", source, re.DOTALL | re.IGNORECASE
        )
    )
    for block in blocks:
        try:
            document = yaml.safe_load(block)
        except yaml.YAMLError:
            continue
        if not isinstance(document, dict) or not isinstance(
            document.get("metadata_layout"), dict
        ):
            continue
        schema = document["metadata_layout"]
        work_item = schema.get("work_item")
        families = work_item.get("families") if isinstance(work_item, dict) else None
        bands = work_item.get("bands") if isinstance(work_item, dict) else None
        if not isinstance(families, dict) or not isinstance(bands, dict):
            raise ValueError(
                f"{path}: metadata_layout.work_item.bands and families must be mappings"
            )
        closing_schema = schema.get("work_item_closing")
        if not isinstance(closing_schema, dict):
            raise ValueError(f"{path}: metadata_layout.work_item_closing must be a mapping")
        global_closing = _field_order(closing_schema.get("order"))
        legacy_fields = _field_order(closing_schema.get("legacy_top_trace_fields"))
        global_nested_value = schema.get("nested_order")
        global_nested = (
            {
                str(name): _field_order(order)
                for name, order in global_nested_value.items()
                if _field_order(order)
            }
            if isinstance(global_nested_value, dict)
            else {}
        )
        result: dict[str, FamilyLayout] = {}
        for name, family_bands in families.items():
            if not isinstance(family_bands, list):
                raise ValueError(
                    f"{path}: metadata_layout.work_item.families.{name} must be a list"
                )
            top_fields: list[str] = []
            for band_name in family_bands:
                if band_name not in bands:
                    raise ValueError(
                        f"{path}: unknown work-item band {band_name!r} in {name}"
                    )
                top_fields.extend(_field_order(bands[band_name]))
            result[str(name)] = FamilyLayout(
                top=tuple(top_fields),
                closing=global_closing,
                nested=global_nested,
                legacy_fields=legacy_fields,
            )
        for schema_name in ("signals", "article", "generated_page"):
            ordered_fields = schema.get(schema_name)
            if ordered_fields is None:
                raise ValueError(f"{path}: metadata_layout.{schema_name} is missing")
            fields = _field_order(ordered_fields)
            family_name = (
                "generated-page" if schema_name == "generated_page" else schema_name
            )
            result[family_name] = FamilyLayout(
                top=tuple(field for field in fields if field != "$shape_keys"),
                closing=(),
                nested=global_nested,
                shape_keys="$shape_keys" in fields,
                shape_key_index=(
                    fields.index("$shape_keys") if "$shape_keys" in fields else None
                ),
            )
        if not result:
            raise ValueError(f"{path}: metadata_layout has no families")
        return result
    raise ValueError(f"{path}: fenced YAML schema named metadata_layout not found")


def _normalized_yaml(text: str) -> str:
    return "\n".join(line.rstrip("\r\n") for line in text.splitlines(keepends=True))


def _frontmatter(text: str) -> tuple[str | None, str, int]:
    lines = text.splitlines(keepends=True)
    if not lines or lines[0].strip() != "---":
        return None, "", 0
    for index in range(1, len(lines)):
        if lines[index].strip() in ("---", "..."):
            return "".join(lines[1:index]), "".join(lines[index + 1 :]), index + 1
    return None, "", 0


def _scalar_key(node: yaml.Node) -> str | None:
    if isinstance(node, yaml.ScalarNode) and node.tag.endswith(":str"):
        return node.value
    return None


def _pairs(node: yaml.Node | None) -> list[tuple[str, yaml.Node, yaml.Node]]:
    if not isinstance(node, yaml.MappingNode):
        return []
    return [
        (key, key_node, value_node)
        for key_node, value_node in node.value
        if (key := _scalar_key(key_node)) is not None
    ]


def _line(node: yaml.Node | None, offset: int = 0) -> int:
    return (node.start_mark.line + offset + 1) if node is not None else 1


def _duplicate_findings(
    node: yaml.Node,
    path: str,
    findings: list[Finding],
    line_offset: int,
    prefix: str = "",
) -> None:
    if isinstance(node, yaml.MappingNode):
        seen: set[str] = set()
        for key_node, value_node in node.value:
            key = _scalar_key(key_node)
            if key is not None:
                if key in seen:
                    findings.append(
                        Finding(
                            path,
                            _line(key_node, line_offset),
                            "duplicate-field",
                            f"duplicate key {prefix}{key!r}",
                        )
                    )
                seen.add(key)
                _duplicate_findings(
                    value_node, path, findings, line_offset, f"{prefix}{key}."
                )
            else:
                _duplicate_findings(
                    value_node, path, findings, line_offset, prefix
                )
    elif isinstance(node, yaml.SequenceNode):
        for child in node.value:
            _duplicate_findings(child, path, findings, line_offset, prefix)


def _mapping_order_findings(
    node: yaml.MappingNode,
    expected: tuple[str, ...],
    path: str,
    findings: list[Finding],
    line_offset: int,
    check_id: str,
    description: str,
) -> None:
    actual = [key for key, _, _ in _pairs(node)]
    known = [key for key in actual if key in expected]
    expected_present = [key for key in expected if key in known]
    if known != expected_present:
        findings.append(
            Finding(
                path,
                _line(node, line_offset),
                check_id,
                f"{description} order is {', '.join(known)}; expected "
                f"{', '.join(expected_present)}",
            )
        )


def _walk_nested(
    node: yaml.Node,
    context: str | None,
    layout: FamilyLayout,
    path: str,
    findings: list[Finding],
    line_offset: int,
) -> None:
    if isinstance(node, yaml.MappingNode):
        if context in layout.nested:
            _mapping_order_findings(
                node,
                layout.nested[context],
                path,
                findings,
                line_offset,
                "nested-key-order",
                f"{context} keys",
            )
        for key, _, value in _pairs(node):
            _walk_nested(value, key, layout, path, findings, line_offset)
    elif isinstance(node, yaml.SequenceNode):
        for child in node.value:
            child_context = context
            if isinstance(child, yaml.MappingNode):
                child_context = {
                    "decisions": "decision",
                    "execution_history": "execution_entry",
                }.get(context, context)
            _walk_nested(child, child_context, layout, path, findings, line_offset)


def _yaml_root(fragment: str, path: str, line_offset: int) -> tuple[yaml.Node | None, Finding | None]:
    try:
        node = yaml.compose(_normalized_yaml(fragment), Loader=yaml.SafeLoader)
    except yaml.YAMLError as error:
        mark = getattr(error, "problem_mark", None)
        line = mark.line + line_offset + 1 if mark else line_offset + 1
        return None, Finding(
            path,
            line,
            "yaml-parses",
            f"invalid metadata YAML: {getattr(error, 'problem', str(error))}",
        )
    if not isinstance(node, yaml.MappingNode):
        return node, Finding(
            path,
            line_offset + 1,
            "yaml-parses",
            "metadata block must contain a YAML mapping",
        )
    return node, None


def _closing_metadata(text: str, path: str) -> tuple[dict[str, Any], yaml.Node | None, int, tuple[int, int] | None, list[Finding]]:
    """Return metadata parsed from the final declared work_item_metadata comment."""
    lines = text.splitlines(keepends=True)
    fenced = [False] * len(lines)
    fence_char: str | None = None
    fence_length = 0
    for line_index, line in enumerate(lines):
        match = re.match(r"^\s{0,3}(`{3,}|~{3,})", line)
        if match:
            marker = match.group(1)
            if fence_char is None:
                fence_char = marker[0]
                fence_length = len(marker)
            elif marker[0] == fence_char and len(marker) >= fence_length:
                fence_char = None
                fence_length = 0
            fenced[line_index] = True
        elif fence_char is not None:
            fenced[line_index] = True

    starts: list[int] = []
    index = 0
    while index < len(lines):
        if COMMENT_OPEN in lines[index] and not fenced[index]:
            starts.append(index)
        index += 1

    findings: list[Finding] = []
    matches: list[tuple[dict[str, Any], yaml.Node, int, tuple[int, int]]] = []
    for start in starts:
        open_column = lines[start].find(COMMENT_OPEN)
        next_open = next(
            (item for item in starts if item > start),
            len(lines),
        )
        first_closing_line = next(
            (
                end
                for end in range(start, next_open)
                if COMMENT_CLOSE in lines[end]
            ),
            None,
        )
        first_end_column = (
            lines[first_closing_line].find(COMMENT_CLOSE)
            if first_closing_line is not None
            else len(lines[start].rstrip("\r\n"))
        )
        if start == first_closing_line:
            initial_body = lines[start][open_column + len(COMMENT_OPEN) : first_end_column]
        else:
            last_initial_line = (
                first_closing_line if first_closing_line is not None else next_open
            )
            initial_body = lines[start][open_column + len(COMMENT_OPEN) :] + "".join(
                lines[start + 1 : last_initial_line]
            )
            if first_closing_line is not None:
                initial_body += lines[first_closing_line][:first_end_column]
        has_metadata_key = re.search(
            r"(?m)^[ \t]*work_item_metadata[ \t]*:", initial_body
        )
        if not has_metadata_key:
            continue
        if first_closing_line is None:
            if has_metadata_key:
                findings.append(
                    Finding(path, start + 1, "closing-block", "unclosed HTML metadata comment")
                )
            continue
        closing_lines = [
            end
            for end in range(first_closing_line, next_open)
            if COMMENT_CLOSE in lines[end]
        ]

        def comment_body(end_line: int) -> str:
            end_column = lines[end_line].find(COMMENT_CLOSE)
            if start == end_line:
                return lines[start][open_column + len(COMMENT_OPEN) : end_column]
            return (
                lines[start][open_column + len(COMMENT_OPEN) :]
                + "".join(lines[start + 1 : end_line])
                + lines[end_line][:end_column]
            )

        closing_line = first_closing_line
        # If --> occurs on a metadata-value line, it may be an unsafe value
        # rather than the real comment terminator. Extend only to the first
        # subsequent terminator that makes the declared block parse as YAML.
        if (
            start != first_closing_line
            and lines[first_closing_line].strip() != COMMENT_CLOSE
        ):
            for candidate in closing_lines[1:]:
                candidate_body = comment_body(candidate)
                try:
                    candidate_data = yaml.safe_load(_normalized_yaml(candidate_body))
                except yaml.YAMLError:
                    continue
                if isinstance(candidate_data, dict) and "work_item_metadata" in candidate_data:
                    closing_line = candidate
                    break
        body = comment_body(closing_line)
        node, parse_finding = _yaml_root(body, path, start)
        if parse_finding is not None:
            findings.append(
                Finding(
                    path,
                    parse_finding.line,
                    "closing-yaml",
                    parse_finding.message,
                )
            )
            continue
        data = yaml.safe_load(_normalized_yaml(body))
        if not isinstance(data, dict) or "work_item_metadata" not in data:
            continue
        metadata = data.get("work_item_metadata")
        metadata_node = next(
            (value for key, _, value in _pairs(node) if key == "work_item_metadata"),
            None,
        )
        if not isinstance(metadata, dict):
            findings.append(
                Finding(
                    path,
                    _line(metadata_node, start),
                    "closing-block",
                    "work_item_metadata must be a mapping",
                )
            )
            continue
        matches.append(
            (
                metadata,
                metadata_node,
                start,
                (start, closing_line),
            )
        )

    if not matches:
        return {}, None, 0, None, findings
    metadata, node, offset, span = matches[-1]
    if len(matches) > 1:
        findings.append(
            Finding(path, span[0] + 1, "duplicate-field", "multiple work_item_metadata blocks")
        )
    return metadata, node, offset, span, findings


def infer_family(
    path: str | Path,
    metadata: dict[str, Any],
    layouts: dict[str, FamilyLayout],
    root: str | Path = REPOSITORY_ROOT,
) -> str | None:
    root_path = Path(root).resolve()
    source_path = Path(path)
    if source_path.is_absolute():
        try:
            source_path = source_path.resolve(strict=False).relative_to(root_path)
        except ValueError:
            pass
    path_parts = tuple(part.casefold() for part in source_path.parts)
    name = Path(path).name.casefold()
    work_item_template = tuple(
        part.casefold()
        for part in repository_relative_path(
            "work_item_plan_template", root_path, section="guidance_paths"
        ).parts
    )
    article_template_root = tuple(
        part.casefold()
        for part in repository_relative_path(
            "article_template_root", root_path, section="guidance_paths"
        ).parts
    )
    work_item_plan_template = (
        len(path_parts) >= len(work_item_template)
        and path_parts[-len(work_item_template) :] == work_item_template
    )
    in_article_templates = any(
        path_parts[index : index + len(article_template_root)]
        == article_template_root
        for index in range(len(path_parts) - len(article_template_root) + 1)
    )
    if work_item_plan_template and "plan" in layouts:
        return "plan"
    if in_article_templates and name == "10.30-issue.template.md" and "analysis" in layouts:
        return "analysis"
    if in_article_templates and name == "20.20-signals.template.md" and "signals" in layouts:
        return "signals"
    if name.endswith(".plan.md") and "plan" in layouts:
        return "plan"
    if name.endswith((".analysis.md", ".analisys.md")) and "analysis" in layouts:
        return "analysis"
    indicators = {
        "generated-page": ("legacy_mode", "source_sets"),
        "supporting": ("north_star",),
        "signals": ("contract",),
        "article": ("draft",),
    }
    for family, fields in indicators.items():
        if family in layouts and any(field in metadata for field in fields):
            return family
    if in_article_templates and name.endswith(".template.md") and "article" in layouts:
        return "article"
    return None


def _shape_fields(layout: FamilyLayout, actual: list[str]) -> tuple[str, ...]:
    """Keep generated-page shape fields in the schema's reserved position."""
    if not layout.shape_keys or layout.shape_key_index is None:
        return ()
    positions = {key: index for index, key in enumerate(actual)}
    preceding = layout.top[layout.shape_key_index - 1]
    following = layout.top[layout.shape_key_index]
    if preceding not in positions or following not in positions:
        return ()
    lower, upper = positions[preceding], positions[following]
    return tuple(
        key
        for index, key in enumerate(actual)
        if lower < index < upper and key not in layout.top
    )


def _top_order(layout: FamilyLayout, actual: list[str]) -> tuple[str, ...]:
    if not layout.shape_keys or layout.shape_key_index is None:
        return layout.top
    shape_fields = _shape_fields(layout, actual)
    index = layout.shape_key_index
    return (*layout.top[:index], *shape_fields, *layout.top[index:])


def check_text(
    text: str,
    path: str | Path,
    layouts: dict[str, FamilyLayout] | None = None,
    root: str | Path = REPOSITORY_ROOT,
) -> list[Finding]:
    path_text = str(path)
    layouts = layouts or load_layout(root=root)
    fm, _, body_line = _frontmatter(text)
    if fm is None:
        return [Finding(path_text, 1, "yaml-parses", "missing or unclosed YAML frontmatter")]
    front_node, parse_finding = _yaml_root(fm, path_text, 1)
    if parse_finding is not None or not isinstance(front_node, yaml.MappingNode):
        return [parse_finding] if parse_finding is not None else []
    metadata = yaml.safe_load(_normalized_yaml(fm))
    if not isinstance(metadata, dict):
        return [Finding(path_text, 2, "yaml-parses", "frontmatter must be a YAML mapping")]

    family = infer_family(path, metadata, layouts, root)
    if family is None:
        return [Finding(path_text, 2, "family-unknown", "metadata family is not declared in the layout")]
    layout = layouts[family]
    findings: list[Finding] = []
    _duplicate_findings(front_node, path_text, findings, 1)
    actual = [key for key, _, _ in _pairs(front_node)]
    legacy = layout.legacy_top
    legacy_actual = [key for key in actual if key in legacy]
    legacy_expected = [key for key in legacy if key in legacy_actual]
    legacy_is_suffix = not legacy_actual or actual[-len(legacy_actual) :] == legacy_expected
    if not legacy_is_suffix or legacy_actual != legacy_expected:
        offending = legacy_actual[0] if legacy_actual else "trace metadata"
        key_node = next(
            (key_node for key, key_node, _ in _pairs(front_node) if key == offending),
            front_node,
        )
        findings.append(
            Finding(
                path_text,
                _line(key_node, 1),
                "field-placement",
                "trace fields in frontmatter must remain together, in declared order, at the end",
            )
        )

    shape_fields = set(_shape_fields(layout, actual))
    allowed_top = set(layout.top) | set(legacy) | shape_fields
    for key, key_node, _ in _pairs(front_node):
        if key not in allowed_top:
            closing_only = key in layout.closing
            findings.append(
                Finding(
                    path_text,
                    _line(key_node, 1),
                    "field-placement" if closing_only else "undeclared-field",
                    f"field {key!r} belongs in the closing work_item_metadata block"
                    if closing_only
                    else f"field {key!r} is not declared for the {family} family",
                )
            )

    expected_top = _top_order(layout, actual)
    ordered_actual = [key for key in actual if key in expected_top and key not in legacy]
    ordered_expected = [key for key in expected_top if key in ordered_actual]
    if ordered_actual != ordered_expected:
        findings.append(
            Finding(
                path_text,
                _line(front_node, 1),
                "field-order",
                f"{family} top fields are {', '.join(ordered_actual)}; expected "
                f"{', '.join(ordered_expected)}",
            )
        )

    closing_data, closing_node, closing_offset, closing_span, closing_findings = _closing_metadata(
        text, path_text
    )
    findings.extend(closing_findings)
    closing_keys = list(closing_data)
    for key in closing_keys:
        if key not in layout.closing:
            findings.append(
                Finding(
                    path_text,
                    _line(
                        next(
                            (
                                value
                                for name, _, value in _pairs(closing_node)
                                if name == key
                            ),
                            None,
                        ),
                        closing_offset,
                    ),
                    "undeclared-field",
                    f"closing field {key!r} is not declared",
                )
            )
    if closing_node is not None:
        _mapping_order_findings(
            closing_node,
            layout.closing,
            path_text,
            findings,
            closing_offset,
            "field-order",
            "work_item_metadata fields",
        )
        _duplicate_findings(closing_node, path_text, findings, closing_offset)
        unsafe_nodes: list[tuple[str, yaml.Node]] = []

        def collect_unsafe(node: yaml.Node, prefix: str = "") -> None:
            if isinstance(node, yaml.ScalarNode):
                if COMMENT_CLOSE in node.value:
                    unsafe_nodes.append((prefix.rstrip("."), node))
            elif isinstance(node, yaml.MappingNode):
                for key_node, value_node in node.value:
                    key = _scalar_key(key_node)
                    collect_unsafe(value_node, f"{prefix}{key or '?'}." )
            elif isinstance(node, yaml.SequenceNode):
                for child in node.value:
                    collect_unsafe(child, prefix)

        collect_unsafe(closing_node)
        for value_path, value_node in unsafe_nodes:
            findings.append(
                Finding(
                    path_text,
                    _line(value_node, closing_offset),
                    "unsafe-closing-value",
                    f"closing value {value_path!r} contains the HTML comment terminator '-->'",
                )
            )

    front_keys = set(actual)
    for key in closing_keys:
        if key in front_keys:
            findings.append(
                Finding(
                    path_text,
                    _line(
                        next(
                            (
                                key_node
                                for name, key_node, _ in _pairs(front_node)
                                if name == key
                            ),
                            front_node,
                        ),
                        1,
                    ),
                    "duplicate-field",
                    f"field {key!r} appears in both frontmatter and work_item_metadata",
                )
            )

    _walk_nested(front_node, None, layout, path_text, findings, 1)
    if closing_node is not None:
        _walk_nested(closing_node, "work_item_metadata", layout, path_text, findings, closing_offset)

    return sorted(
        findings,
        key=lambda finding: (finding.line, finding.check_id, finding.message),
    )


def _entry_chunks(lines: list[str], node: yaml.MappingNode, end_line: int) -> tuple[list[str], dict[str, list[str]], list[str]]:
    entries = _pairs(node)
    if not entries:
        return lines, {}, []
    starts = [key_node.start_mark.line for _, key_node, _ in entries]
    first = starts[0]
    prefix = lines[:first]
    chunks: dict[str, list[str]] = {}
    order: list[str] = []
    for index, (key, _, _) in enumerate(entries):
        start = starts[index]
        end = starts[index + 1] if index + 1 < len(starts) else end_line
        chunks[key] = lines[start:end]
        order.append(key)
    return prefix, chunks, order


def _reorder_mapping_operations(
    fragment: str,
    root_order: tuple[str, ...],
    nested_orders: dict[str, tuple[str, ...]],
) -> str:
    """Reorder mapping key blocks in-place while retaining their original YAML text."""
    lines = fragment.splitlines(keepends=True)
    node, _ = _yaml_root(fragment, "<fix>", 0)
    if not isinstance(node, yaml.MappingNode):
        return fragment
    operations: list[tuple[int, int, tuple[str, ...], yaml.MappingNode, bool]] = []

    def visit(current: yaml.Node, context: str | None, end_line: int, sequence_item: bool = False) -> None:
        if isinstance(current, yaml.MappingNode):
            expected = root_order if context is None else nested_orders.get(context, ())
            entries = _pairs(current)
            if expected and entries and not current.flow_style:
                operations.append(
                    (
                        min(key_node.start_mark.line for _, key_node, _ in entries),
                        end_line,
                        expected,
                        current,
                        sequence_item,
                    )
                )
            for index, (key, _, value) in enumerate(entries):
                child_end = (
                    entries[index + 1][1].start_mark.line
                    if index + 1 < len(entries)
                    else end_line
                )
                visit(value, key, child_end)
        elif isinstance(current, yaml.SequenceNode):
            for index, child in enumerate(current.value):
                child_end = (
                    current.value[index + 1].start_mark.line
                    if index + 1 < len(current.value)
                    else end_line
                )
                child_context = context
                if isinstance(child, yaml.MappingNode):
                    child_context = {
                        "decisions": "decision",
                        "execution_history": "execution_entry",
                    }.get(context, context)
                visit(child, child_context, child_end, isinstance(child, yaml.MappingNode))

    visit(node, None, len(lines))
    # Reordering preserves line count, so child edits do not invalidate parent ranges.
    for start, end, expected, mapping_node, sequence_item in sorted(
        operations, key=lambda operation: (operation[1] - operation[0], -operation[0])
    ):
        entries = _pairs(mapping_node)
        starts = [key_node.start_mark.line for _, key_node, _ in entries]
        if not starts:
            continue
        start = starts[0]
        end = min(end, len(lines))
        prefix = lines[:start]
        chunk_map: dict[str, list[str]] = {}
        original: list[str] = []
        for index, (key, key_node, _) in enumerate(entries):
            chunk_end = starts[index + 1] if index + 1 < len(starts) else end
            chunk_map[key] = lines[starts[index] : chunk_end]
            original.append(key)

        dash_prefix = ""
        first_key = entries[0][0]
        first_line = chunk_map[first_key][0]
        first_col = entries[0][1].start_mark.column
        potential_prefix = first_line[:first_col]
        if sequence_item and "-" in potential_prefix:
            dash_prefix = potential_prefix
            chunk_map[first_key][0] = (" " * first_col) + first_line[first_col:]

        ordered = sorted(
            original,
            key=lambda key: expected.index(key) if key in expected else len(expected) + original.index(key),
        )
        output: list[str] = []
        for index, key in enumerate(ordered):
            chunk = chunk_map[key]
            if index == 0 and dash_prefix:
                chunk = [dash_prefix + chunk[0][first_col:], *chunk[1:]]
            output.extend(chunk)
        lines = [*prefix, *output, *lines[end:]]
    return "".join(lines)


def _line_ranges_for_keys(fragment: str, keys: set[str]) -> tuple[str, dict[str, str]]:
    lines = fragment.splitlines(keepends=True)
    node, _ = _yaml_root(fragment, "<fix>", 0)
    if not isinstance(node, yaml.MappingNode):
        return fragment, {}
    entries = _pairs(node)
    starts = [key_node.start_mark.line for _, key_node, _ in entries]
    chunks: dict[str, str] = {}
    removed: set[int] = set()
    for index, (key, _, _) in enumerate(entries):
        start = starts[index]
        end = starts[index + 1] if index + 1 < len(starts) else len(lines)
        if key in keys:
            chunks[key] = "".join(lines[start:end])
            removed.update(range(start, end))
    return "".join(line for index, line in enumerate(lines) if index not in removed), chunks


def _indent_chunk(chunk: str, amount: int = 2) -> str:
    prefix = " " * amount
    return "".join(
        prefix + line if line.strip() else line
        for line in chunk.splitlines(keepends=True)
    )


def _state_refusal(metadata: dict[str, Any]) -> str | None:
    for field in STATE_FIELDS:
        value = metadata.get(field)
        if isinstance(value, str) and value.strip().casefold() in {"done", "superseded"}:
            return f"{field} is {value!r}"
    return None


def fix_text(
    text: str,
    path: str | Path,
    layouts: dict[str, FamilyLayout] | None = None,
    root: str | Path = REPOSITORY_ROOT,
) -> tuple[str, list[Finding]]:
    """Normalize declared metadata ordering and move legacy trace fields to the closing block."""
    path_text = str(path)
    layouts = layouts or load_layout(root=root)
    fm, body, delimiter_line = _frontmatter(text)
    if fm is None:
        return text, [Finding(path_text, 1, "fix-refused", "missing or unclosed YAML frontmatter")]
    front_node, parse_finding = _yaml_root(fm, path_text, 1)
    if parse_finding is not None or not isinstance(front_node, yaml.MappingNode):
        return text, [
            Finding(
                path_text,
                parse_finding.line if parse_finding else 1,
                "fix-refused",
                f"cannot safely normalize invalid frontmatter ({parse_finding.message})"
                if parse_finding
                else "cannot safely normalize non-mapping frontmatter",
            )
        ]
    metadata = yaml.safe_load(_normalized_yaml(fm))
    if not isinstance(metadata, dict):
        return text, [Finding(path_text, 2, "fix-refused", "frontmatter must be a YAML mapping")]
    family = infer_family(path, metadata, layouts, root)
    if family is None:
        return text, [Finding(path_text, 2, "fix-refused", "metadata family is not declared in the layout")]
    layout = layouts[family]
    if family in {"plan", "analysis"}:
        refusal = _state_refusal(metadata)
        if refusal:
            return text, [
                Finding(path_text, 2, "fix-refused", f"refusing to edit a done or superseded document ({refusal})")
            ]
    findings = check_text(text, path_text, layouts, root)
    unsafe_or_ambiguous = {
        "yaml-parses",
        "closing-yaml",
        "closing-block",
        "duplicate-field",
        "unsafe-closing-value",
    }
    blocking = [finding for finding in findings if finding.check_id in unsafe_or_ambiguous]
    if blocking:
        return text, [
            Finding(
                path_text,
                blocking[0].line,
                "fix-refused",
                f"cannot safely normalize metadata while {blocking[0].check_id} is present",
            )
        ]

    original_lines = text.splitlines(keepends=True)
    top_order = tuple(
        field
        for field in _top_order(layout, list(metadata))
        if field not in layout.legacy_top
    )
    reordered_fm = _reorder_mapping_operations(fm, top_order, layout.nested)
    remaining_fm, moved = _line_ranges_for_keys(
        reordered_fm,
        set(layout.legacy_top),
    )

    # Add and order the declared closing metadata block without serializing its values.
    closing_data, _, _, closing_span, _ = _closing_metadata(text, path_text)
    moved_text = "".join(_indent_chunk(moved[key]) for key in layout.legacy_top if key in moved)
    updated_comment: str | None = None
    if closing_span is not None:
        start_line, end_line = closing_span
        prefix = "".join(original_lines[:start_line])
        comment_lines = original_lines[start_line : end_line + 1]
        comment = "".join(comment_lines)
        open_at = comment.find(COMMENT_OPEN) + len(COMMENT_OPEN)
        close_at = comment.rfind(COMMENT_CLOSE)
        inner = comment[open_at:close_at]
        if not closing_data and moved_text:
            inner = "\nwork_item_metadata:\n" + moved_text
        elif moved_text:
            inner_lines = inner.splitlines(keepends=True)
            if not inner_lines or not any("work_item_metadata:" in line for line in inner_lines):
                inner = "\nwork_item_metadata:\n" + moved_text
            else:
                # Existing closing fields are retained as-is; legacy values append before the terminator.
                separator = "" if inner.endswith(("\n", "\r")) else "\n"
                inner = inner + separator + moved_text
        if not inner.startswith(("\n", "\r")):
            inner = "\n" + inner
        inner = _reorder_mapping_operations(
            inner,
            (),
            {**layout.nested, "work_item_metadata": layout.closing},
        )
        updated_comment = comment[:open_at] + inner + comment[close_at:]

    # Keep the original frontmatter delimiters and body exactly; only YAML key blocks move.
    start_delimiter = original_lines[0]
    closing_delimiter_index = next(
        (
            index for index in range(1, len(original_lines))
            if original_lines[index].strip() in ("---", "...")
        ),
        None,
    )
    if closing_delimiter_index is None:
        return text, [Finding(path_text, 1, "fix-refused", "unclosed YAML frontmatter")]
    delimiter = original_lines[closing_delimiter_index]
    prefix = "".join(original_lines[:1])
    suffix_after_fm = "".join(original_lines[closing_delimiter_index + 1 :])
    output = prefix + remaining_fm + delimiter + suffix_after_fm

    # Re-locate the closing block after the frontmatter changes.
    if closing_span is not None and updated_comment is not None:
        old_comment = "".join(original_lines[closing_span[0] : closing_span[1] + 1])
        old_start = output.find(old_comment)
        if old_start >= 0:
            output = output[:old_start] + updated_comment + output[old_start + len(old_comment) :]
    elif moved_text:
        newline = "\r\n" if "\r\n" in text else "\n"
        if output and not output.endswith(("\n", "\r")):
            output += newline
        if output.strip():
            output += newline
        output += f"<!--{newline}work_item_metadata:{newline}{moved_text}-->{newline}"

    return output, check_text(output, path_text, layouts, root)


def _paths(values: list[str], root: Path | None = None) -> list[Path]:
    paths: list[Path] = []
    for value in values:
        path = Path(value)
        if root is not None and not path.is_absolute():
            path = root / path
        if path.is_dir():
            paths.extend(sorted(path.rglob("*.md")))
        elif path.is_file():
            paths.append(path)
        else:
            raise ValueError(f"path does not exist: {path}")
    return paths


def parse_args(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Check or normalize document metadata layouts.")
    commands = parser.add_subparsers(dest="command", required=True)
    for name, help_text in (
        ("check", "Report metadata layout findings."),
        ("fix", "Normalize metadata fields without rewriting their values."),
    ):
        command = commands.add_parser(name, help=help_text)
        command.add_argument("paths", nargs="+", metavar="path")
        command.add_argument("--root", type=Path)
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(sys.argv[1:] if argv is None else argv)
    root = args.root.resolve() if args.root else REPOSITORY_ROOT
    try:
        layouts = load_layout(root=root)
        paths = _paths(args.paths, root=args.root.resolve() if args.root else None)
    except (OSError, UnicodeError, ValueError, yaml.YAMLError) as error:
        print(error, file=sys.stderr)
        return 2
    result: list[Finding] = []
    for path in paths:
        try:
            with path.open("r", encoding="utf-8", newline="") as stream:
                original = stream.read()
            if args.command == "check":
                result.extend(check_text(original, path, layouts, root))
            else:
                normalized, findings = fix_text(original, path, layouts, root)
                if normalized != original:
                    path.write_text(normalized, encoding="utf-8", newline="")
                    print(f"{path}: fixed")
                result.extend(findings)
        except (OSError, UnicodeError, ValueError, yaml.YAMLError) as error:
            result.append(Finding(str(path), 1, "metadata-layout", str(error)))
    for finding in result:
        print(finding)
    if args.command == "check":
        return 1 if result else 0
    return 1 if any(finding.check_id == "fix-refused" for finding in result) else 0


if __name__ == "__main__":
    raise SystemExit(main())
