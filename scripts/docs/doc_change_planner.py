"""Plan documentation work from a Git change range, or from a baseline to the working tree,
and the declared facet catalogue."""

from __future__ import annotations

import argparse
from dataclasses import dataclass, field, replace
from datetime import date
import hashlib
import json
from pathlib import Path
import re
import subprocess
import sys
from typing import Any, Iterable, Sequence

import yaml

try:
    from scripts.docs import figure_evidence, traceability_records
except ImportError:  # Running this file directly puts scripts/docs, not the repo root, on sys.path.
    import figure_evidence
    import traceability_records


_RECORD_HEADING = traceability_records._RECORD_HEADING_PATTERN
_SOURCE_PATH = re.compile(r"(?<![\w.-])(?:src|tests|pipelines|build|docs)/[^\s`|)\]]+")
_TEMPLATE_ORDINAL_PREFIX = re.compile(r"^\d{2}\.\d{2}-")
_SEMVER = re.compile(r"^v?(?P<major>\d+)\.(?P<minor>\d+)\.(?P<patch>\d+)(?:[-+][0-9A-Za-z.+-]*)?$")
_VERIFICATION_STAMP = re.compile(r"(?ms)verification_stamp:[ \t]*\n(?P<body>.*?)(?=\n-->|\Z)")
# Page selection actions, weakest first; a stronger action wins when a page is selected twice.
_ACTION_RANK = {"mechanical": 0, "rewrite": 1, "review": 2}


@dataclass(frozen=True)
class Facet:
    key: str
    axis: str
    chapters: dict[str, tuple[str, ...]]
    detect: str = ""
    required: dict[str, tuple[str, ...]] = field(default_factory=dict)
    shapes: dict[str, str] = field(default_factory=dict)
    conditions: dict[str, str] = field(default_factory=dict)


@dataclass
class Component:
    key: str
    root: str = ""
    facets: set[str] = field(default_factory=set)
    explicit_unmatched: set[str] = field(default_factory=set)
    display_name: str = ""
    group: str = ""
    priority: str = ""
    component_type: str = ""


@dataclass(frozen=True)
class Record:
    key: str
    dossier: Path
    where: tuple[str, ...]
    component: str = ""


def _read(path: Path) -> str:
    return path.read_text(encoding="utf-8-sig")


def _normalize_path(value: str) -> str:
    return value.strip().strip("`\"'").replace("\\", "/").removeprefix("./").lstrip("/")


def _cells(line: str) -> list[str]:
    line = line.strip()
    if not line.startswith("|"):
        return []
    cells = [cell.strip() for cell in line.strip("|").split("|")]
    if cells and all(re.fullmatch(r":?-{3,}:?", cell.replace(" ", "")) for cell in cells):
        return []
    return cells


def _slug(value: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", value.casefold()).strip("_")


def _normalized_words(value: str) -> set[str]:
    words = re.findall(r"[a-z0-9]+", value.casefold())
    return {
        word[:-3] + "y" if word.endswith("ies") else word[:-1] if word.endswith("s") and len(word) > 3 else word
        for word in words
        if word not in {"and", "of", "the"}
    }


def _priority_value(value: str) -> str:
    lowered = value.casefold()
    return next(
        (priority for priority in ("core", "supporting", "tooling", "peripheral") if priority in lowered),
        "",
    )


def _priority_at(lines: list[str], index: int) -> str:
    for line in reversed(lines[:index]):
        if not line.lstrip().startswith("#"):
            continue
        priority = _priority_value(line)
        if priority:
            return priority
    return ""


def _number_in_text(value: str) -> int | None:
    numbers = {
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
    for token in re.findall(r"[a-z0-9]+", value.casefold()):
        if token.isdigit():
            return int(token)
        if token in numbers:
            return numbers[token]
    return None


def _selected_components(selector: str, components: Iterable[Component]) -> set[str]:
    component_list = list(components)
    selector_words = _normalized_words(selector)
    selected = {
        component.key
        for component in component_list
        if _normalized_words(component.key) <= selector_words
        or (component.display_name and _normalized_words(component.display_name) <= selector_words)
        or (
            "library" in selector_words
            and "library" in _normalized_words(component.component_type)
            and "service" in selector_words & _normalized_words(component.display_name)
        )
    }
    grouped: dict[str, list[Component]] = {}
    for component in component_list:
        if component.group:
            grouped.setdefault(component.group, []).append(component)
    selected_count = _number_in_text(selector)
    for group, members in grouped.items():
        group_words = _normalized_words(group)
        shared_words = group_words & selector_words
        if group_words <= selector_words or (
            selected_count == len(members) and shared_words
        ):
            selected.update(component.key for component in members)
    return selected


def _split_values(value: str) -> set[str]:
    value = value.strip().strip("[]{}")
    return {
        item.strip().strip("`\"'")
        for item in re.split(r"[,;]", value)
        if item.strip().strip("`\"'")
    }


def _catalogue_yaml(path: Path) -> str:
    text = _read(path)
    match = re.search(
        r"(?ms)^```(?:yaml|yml)\s*\r?\n(?P<body>.*?)^```\s*$",
        text,
    )
    return match.group("body") if match else ""


def _string_tuple(value: Any) -> tuple[str, ...]:
    if value is None:
        return ()
    if isinstance(value, str):
        return tuple(sorted(_split_values(value)))
    return tuple(str(item).strip() for item in value if str(item).strip())


class _CatalogueLoader(yaml.SafeLoader):
    def construct_mapping(self, node, deep=False):
        keys = [self.construct_object(key, deep=deep) for key, _ in node.value]
        if any(not isinstance(key, str) for key in keys) or len(set(keys)) != len(keys):
            raise ValueError("facet catalogue mapping keys must be unique strings")
        return super().construct_mapping(node, deep=deep)


def _catalogue_facets(path: Path) -> dict[str, Facet]:
    """Read the facet catalogue YAML: capture slots, required elements and shapes per chapter."""
    try:
        data = yaml.load(_catalogue_yaml(path), Loader=_CatalogueLoader)
    except yaml.YAMLError as error:
        raise ValueError(f"facet catalogue YAML is invalid: {error}") from error
    catalogue = data.get("facet_catalogue") if isinstance(data, dict) else None
    if not isinstance(catalogue, dict):
        raise ValueError("facet catalogue must contain a facet_catalogue mapping")
    composition = catalogue.get("composition", {})
    bodies = catalogue.get("facets")
    if not isinstance(composition, dict) or not isinstance(bodies, dict) or not bodies:
        raise ValueError("facet catalogue needs a composition mapping and nonempty facets mapping")
    if composition.get("baseline", "baseline") != "baseline" or "baseline" not in bodies:
        raise ValueError("facet catalogue must declare the baseline facet")
    default_axis = str(composition.get("default_axis") or "")
    default_shapes = composition.get("default_shapes", {})
    if not isinstance(default_shapes, dict):
        raise ValueError("facet catalogue default_shapes must be a mapping")
    facets: dict[str, Facet] = {}
    for key, body in bodies.items():
        if not isinstance(body, dict) or not isinstance(body.get("chapters"), dict) or not body["chapters"]:
            raise ValueError(f"facet {key!r} needs a nonempty chapters mapping")
        if "when" in body:
            raise ValueError(f"facet {key!r}: conditions must be declared per chapter")
        slots: dict[str, tuple[str, ...]] = {}
        required: dict[str, tuple[str, ...]] = {}
        shapes: dict[str, str] = {}
        conditions: dict[str, str] = {}
        for chapter, entry in body["chapters"].items():
            if _slug(chapter) not in _FACET_CHAPTER_KEYS or not isinstance(entry, dict):
                raise ValueError(f"facet {key!r}: unknown chapter or invalid chapter mapping {chapter!r}")
            for name in ("required", "capture_slots"):
                values = entry.get(name, [])
                if not isinstance(values, (str, list)) or (
                    isinstance(values, list) and any(not isinstance(item, str) or not item.strip() for item in values)
                ):
                    raise ValueError(f"facet {key!r}/{chapter}: {name} must contain nonempty strings")
            if "when" in entry:
                condition = entry["when"]
                if condition != "the binding declares security inputs":
                    raise ValueError(f"facet {key!r}/{chapter}: unsupported condition {condition!r}")
                conditions[chapter] = condition
            slots[chapter] = tuple(sorted(_string_tuple(entry.get("capture_slots"))))
            required[chapter] = _string_tuple(entry.get("required"))
            shape = entry.get("shape") or default_shapes.get(chapter)
            if shape:
                shapes[chapter] = str(shape)
        facets[str(key)] = Facet(
            str(key),
            str(body.get("axis") or default_axis),
            slots,
            str(body.get("detect") or ""),
            required,
            shapes,
            conditions,
        )
    return facets


def _conditioned_facets(facets: dict[str, Facet], bindings: Path) -> dict[str, Facet]:
    """Apply declared security-input absence; an unknown binding never removes an obligation."""
    if not any(facet.conditions for facet in facets.values()):
        return facets
    table = _markdown_table_after(_read(bindings), "Input")
    declarations = [
        cells[1].strip("` ").casefold()
        for cells in table[1] if len(cells) == 2
        and _slug(cells[0]) in {"security_inputs", "security_requirement_sources", "requirement_sources"}
    ] if table else []
    if len(declarations) != 1 or declarations[0] in {"", "-", "unknown", "unbound", "unavailable"}:
        raise ValueError("conditional security coverage needs one explicit security-input binding (or 'none')")
    if not re.match(r"^(?:none|absent|not applicable)(?:$|[;,:]|\s+[—-])", declarations[0]):
        return facets
    return {
        key: replace(
            facet,
            chapters={chapter: value for chapter, value in facet.chapters.items() if chapter not in facet.conditions},
            required={chapter: value for chapter, value in facet.required.items() if chapter not in facet.conditions},
            shapes={chapter: value for chapter, value in facet.shapes.items() if chapter not in facet.conditions},
            conditions={},
        )
        for key, facet in facets.items()
    }


def _local_facets(paths: Iterable[Path]) -> dict[str, Facet]:
    """Read binding-declared local facets from tables or simple YAML entries."""
    found: dict[str, Facet] = {}
    for path in paths:
        if not path.is_file():
            continue
        text = _read(path)
        for table in re.finditer(r"(?m)^\|[^\r\n]+\n(?:\|[^\r\n]+\n)+", text):
            rows = [_cells(line) for line in table.group(0).splitlines()]
            rows = [row for row in rows if row]
            if len(rows) < 2:
                continue
            headers = [_slug(cell) for cell in rows[0]]
            key_index = next((i for i, name in enumerate(headers) if name in {"key", "facet", "facet_key"}), None)
            if key_index is None:
                continue
            indexes = {name: headers.index(name) for name in headers}
            for row in rows[1:]:
                if len(row) <= key_index:
                    continue
                key = row[key_index].strip("`")
                axis = row[indexes["axis"]] if "axis" in indexes and len(row) > indexes["axis"] else "surface"
                detect = row[indexes["detect"]] if "detect" in indexes and len(row) > indexes["detect"] else ""
                chapters_value = row[indexes["chapters"]] if "chapters" in indexes and len(row) > indexes["chapters"] else ""
                chapters = {name: () for name in _split_values(chapters_value)}
                if key:
                    found[key] = Facet(key, axis.strip(), chapters, detect.strip())

        yaml = _catalogue_yaml(path)
        local_match = re.search(r"(?m)^(?P<indent> +)local_facets:\s*$", yaml)
        if local_match:
            tail = yaml[local_match.end():]
            base_indent = len(local_match.group("indent"))
            for block in re.finditer(
                rf"(?ms)^ {{{base_indent + 2}}}(?P<key>[A-Za-z0-9_-]+):\s*\n"
                rf"(?P<body>(?:(?: {{{base_indent + 4},}}[^\r\n]*)(?:\r?\n|\Z))*)",
                tail,
            ):
                body = block.group("body")
                axis_match = re.search(r"(?m)^\s+axis:\s*[\"']?([^\"'\r\n]+)", body)
                detect_match = re.search(r"(?m)^\s+detect:\s*[\"']?([^\"'\r\n]+)", body)
                chapter_match = re.search(r"(?m)^\s+chapters:\s*\[([^\]]*)\]", body)
                chapters = {name: () for name in _split_values(chapter_match.group(1))} if chapter_match else {}
                key = block.group("key")
                # The catalogue's composition.local_facets.fields entry is a schema,
                # not a local-facet declaration.
                if key in {"fields", "requirement", "chapters"}:
                    continue
                found[key] = Facet(
                    key,
                    axis_match.group(1).strip() if axis_match else "surface",
                    chapters,
                    detect_match.group(1).strip() if detect_match else "",
                )
    return found


def _component_from_table(text: str, facet_keys: set[str]) -> list[Component]:
    components_by_key: dict[str, Component] = {}
    selections: list[tuple[str, set[str]]] = []
    lines = text.splitlines()
    for index, line in enumerate(lines[:-1]):
        headers = _cells(line)
        if not headers:
            continue
        normalized = [_slug(cell.strip("`")) for cell in headers]
        key_index = next(
            (i for i, cell in enumerate(normalized) if cell in {"component", "components", "component_id", "component_key", "id"}),
            None,
        )
        root_index = next((i for i, cell in enumerate(normalized) if cell in {"root", "component_root", "path", "source_root"}), None)
        facet_index = next((i for i, cell in enumerate(normalized) if "facet" in cell), None)
        display_name_index = next((i for i, cell in enumerate(normalized) if cell in {"display_name", "component_name"}), None)
        group_index = next((i for i, cell in enumerate(normalized) if cell == "group"), None)
        priority_index = next((i for i, cell in enumerate(normalized) if cell == "priority"), None)
        component_type_index = next((i for i, cell in enumerate(normalized) if cell in {"class", "type", "component_type"}), None)
        if key_index is None:
            continue
        for row_line in lines[index + 1:]:
            row = _cells(row_line)
            if not row:
                if row_line.lstrip().startswith("|"):
                    continue
                break
            if len(row) <= key_index:
                continue
            key = re.sub(r"^\[?([^\]`(]+).*", r"\1", row[key_index]).strip("` ")
            raw_root = row[root_index] if root_index is not None and root_index < len(row) else ""
            root_match = _SOURCE_PATH.search(raw_root)
            root = _normalize_path(root_match.group(0)) if root_match else _normalize_path(raw_root)
            raw_facets = row[facet_index] if facet_index is not None and facet_index < len(row) else ""
            quoted_facets = set(re.findall(r"`([^`]+)`", raw_facets))
            facets = quoted_facets or _split_values(raw_facets)
            if not root and facet_index is not None and facets & facet_keys:
                selections.append((key, facets))
                continue
            if not root and not (facets & facet_keys):
                continue
            if key.casefold().startswith("gap-") and not root:
                continue
            if key:
                component = components_by_key.setdefault(key, Component(key))
                if root:
                    component.root = root
                component.facets.update(facets)
                if display_name_index is not None and display_name_index < len(row):
                    component.display_name = row[display_name_index].strip("` ")
                if group_index is not None and group_index < len(row):
                    component.group = row[group_index].strip("` ")
                if priority_index is not None and priority_index < len(row):
                    component.priority = _priority_value(row[priority_index])
                if component_type_index is not None and component_type_index < len(row):
                    component.component_type = row[component_type_index].split("(", 1)[0].strip("` ")
                if not component.priority:
                    component.priority = _priority_at(lines, index)
    for selector, facets in selections:
        for key in _selected_components(selector, components_by_key.values()):
            components_by_key[key].facets.update(facets)
    return list(components_by_key.values())


def _components(docs_root: Path, facet_keys: set[str]) -> list[Component]:
    registry = docs_root / "_evidence" / "_discovery.md"
    if not registry.is_file():
        return []
    text = _read(registry)
    found = _component_from_table(text, facet_keys)
    if found:
        return found

    # Accept record-style registries as well as the table form.
    for match in re.finditer(r"(?ms)^#{2,5}\s+(?P<title>[^\r\n]+)\r?\n(?P<body>.*?)(?=^#{2,5}\s+|\Z)", text):
        body = match.group("body")
        key_match = re.search(r"(?m)^\s*(?:component(?:_id|_key)?|id):\s*[\"'`]?([^\"'`\r\n]+)", body, re.I)
        root_match = re.search(r"(?m)^\s*(?:component_)?root:\s*[\"'`]?([^\"'`\r\n]+)", body, re.I)
        if not root_match:
            root_match = re.search(r"(?m)^\s*(?:source_)?path:\s*[\"'`]?((?:src|tests|build|pipelines)/[^\"'`\r\n]+)", body, re.I)
        facets_match = re.search(r"(?m)^\s*(?:selected_)?facets:\s*(.+)", body, re.I)
        key = key_match.group(1).strip() if key_match else match.group("title").strip(" `")
        root = _normalize_path(root_match.group(1)) if root_match else ""
        facets = _split_values(facets_match.group(1)) if facets_match else set()
        if root and key and not key.casefold().startswith("gap-"):
            found.append(Component(key, root, facets))
    # Record only declared facet keys; retaining unknown keys allows coverage to report them.
    for component in found:
        component.explicit_unmatched = component.facets - facet_keys
    return found


def _records(docs_root: Path) -> list[Record]:
    records: list[Record] = []
    evidence = docs_root / "_evidence"
    if not evidence.is_dir():
        return records
    for path in sorted(evidence.rglob("*.md")):
        if path.name.startswith("_"):
            continue
        text = _read(path)
        headings = traceability_records._record_definitions(text)
        for index, heading in enumerate(headings):
            end = headings[index + 1].start() if index + 1 < len(headings) else len(text)
            block = text[heading.start():end]
            table_row = block.startswith("|")
            if table_row:
                block = block.splitlines()[0]
            where_match = re.search(
                r"(?ims)^\s*(?:-\s*)?(?:\*\*)?where(?:\*\*)?:\s*"
                r"(?P<value>.*?)(?=^\s*(?:-\s*)?(?:\*\*)?[A-Za-z_][A-Za-z0-9_-]*(?:\*\*)?:\s*|\Z)",
                block,
            )
            where_text = block if table_row else where_match.group("value") if where_match else ""
            where = tuple(sorted({_normalize_path(item) for item in _SOURCE_PATH.findall(where_text)}))
            component_match = re.search(r"(?m)^\s*component(?:_id|_key)?:\s*[\"'`]?([^\"'`\r\n]+)", block, re.I)
            records.append(Record(heading.group("id"), path, where, component_match.group(1).strip() if component_match else ""))
    return records


def _git(repo_root: Path, *args: str) -> str:
    result = subprocess.run(
        ["git", *args],
        cwd=repo_root,
        check=True,
        capture_output=True,
        text=True,
        encoding="utf-8",
    )
    return result.stdout


def _changed_paths(repo_root: Path, base: str, head: str | None) -> list[str]:
    """Return paths changed from ``base`` to ``head``, or to the working tree when ``head`` is None.

    Working-tree mode compares the baseline with the files on disk, so staged and unstaged
    edits both count, and reports untracked files that Git does not ignore as added (``A``).
    """
    if head:
        output = _git(repo_root, "-c", "core.quotepath=false", "diff", "--name-status", "--find-renames", f"{base}..{head}", "--")
    else:
        output = _git(repo_root, "-c", "core.quotepath=false", "diff", "--name-status", "--find-renames", base, "--")
        untracked = _git(repo_root, "-c", "core.quotepath=false", "ls-files", "--others", "--exclude-standard")
        output += "".join(f"A\t{path}\n" for path in untracked.splitlines() if path.strip())
    changed: set[str] = set()
    for line in output.splitlines():
        fields = line.split("\t")
        if len(fields) == 3 and fields[0].startswith("R"):
            changed.update((_normalize_path(fields[1]), _normalize_path(fields[2])))
        elif len(fields) >= 2:
            changed.add(_normalize_path(fields[-1]))
    return sorted(changed)


def _dirty_fingerprint(repo_root: Path, changed: Iterable[str]) -> dict[str, str]:
    """Map each changed path that exists on disk to the SHA-256 of its bytes; deleted paths are omitted."""
    fingerprint: dict[str, str] = {}
    for path in changed:
        candidate = repo_root / path
        if candidate.is_file():
            fingerprint[path] = hashlib.sha256(candidate.read_bytes()).hexdigest()
    return dict(sorted(fingerprint.items()))


def _path_matches(path: str, root: str) -> bool:
    normalized_root = _normalize_path(root).rstrip("/")
    return bool(normalized_root) and (path == normalized_root or path.startswith(normalized_root + "/"))


def _component_for(path: str, components: list[Component], records: list[Record]) -> str | None:
    matches = [item for item in components if _path_matches(path, item.root)]
    if matches:
        return max(matches, key=lambda item: len(item.root)).key
    record_components = {
        record.component or record.dossier.stem
        for record in records
        if any(_path_matches(path, where) or _path_matches(where, path) for where in record.where)
    }
    return next(iter(record_components)) if len(record_components) == 1 else None


def _page_sources(page: Path, text: str, docs_root: Path) -> set[str]:
    sources: set[str] = set()
    stamp = traceability_records._stamp(text)
    sources.update(stamp.dossiers)
    frontmatter = traceability_records._frontmatter_yaml(text)
    in_sources = False
    for line in frontmatter.splitlines():
        if re.match(r"^\s*source_sets\s*:", line):
            in_sources = True
            continue
        if in_sources and re.match(r"^\S", line):
            in_sources = False
        if in_sources:
            for first, second in re.findall(r"`([^`]+)`|([A-Za-z0-9_./-]+-\d+[a-z]?)", line):
                sources.add(first or second)
    sources.update(match.group("id") for match in _RECORD_HEADING.finditer(text))
    sources.update(re.findall(r"(?m)^\s*-\s+dossier:\s*[\"']?([^\"'\r\n]+)", text))
    return sources


def _page_refs(page: Path, text: str, docs_root: Path) -> set[str]:
    return {_normalize_path(source) for source in _page_sources(page, text, docs_root)}


def _page_cites_records(
    page: Path, text: str, records: list[Record], docs_root: Path, refs: set[str] | None = None
) -> bool:
    if refs is None:
        refs = _page_refs(page, text, docs_root)
    for record in records:
        dossier = record.dossier.relative_to(docs_root).as_posix()
        if record.key in refs or dossier in refs or record.dossier.name in refs:
            return True
    return False


def _page_related(page: Path, text: str, component: Component, records: list[Record], docs_root: Path) -> bool:
    if component.key in text or (component.root and component.root in text):
        return True
    page_sources = _page_sources(page, text, docs_root)
    component_records = {
        record.key for record in records
        if (record.component or record.dossier.stem) == component.key
    }
    component_dossiers = {
        record.dossier.relative_to(docs_root).as_posix()
        for record in records
        if (record.component or record.dossier.stem) == component.key
    }
    return bool(component_records & page_sources or component_dossiers & page_sources)


def _template_version(text: str) -> str | None:
    metadata = re.search(
        r"(?m)^[ \t]*template_metadata[ \t]*:[ \t]*\r?\n(?P<body>(?:[ \t]+[^\r\n]*(?:\r?\n|\Z)|[ \t]*\r?\n)*)",
        text,
    )
    if metadata:
        match = re.search(r"(?m)^[ \t]+version[ \t]*:[ \t]*[\"']?([^\"'\s#]+)", metadata.group("body"))
        if match:
            return match.group(1).strip()
    match = re.search(r"(?im)^\s*(?:template_version|template-version)\s*:\s*[\"']?([^\"'\r\n]+)", text)
    if match:
        return match.group(1).strip()
    match = re.search(r"(?im)^\s*version\s*:\s*[\"']?([0-9]+(?:\.[0-9A-Za-z_-]+)+)", text)
    return match.group(1).strip() if match else None


def _template_name_key(value: str) -> str:
    """Normalize a template reference by dropping its directory and any ``NN.NN-`` ordinal prefix."""
    name = _normalize_path(value).rsplit("/", 1)[-1]
    return _TEMPLATE_ORDINAL_PREFIX.sub("", name).casefold()


def _split_template_stamp(value: str) -> tuple[str, str | None]:
    """Split a ``<file>@<version>`` stamp value, quoted or not; the version is None when absent."""
    value = value.strip().strip("\"'`").strip()
    name, separator, version = value.rpartition("@")
    if not separator:
        return value, None
    return name.strip(), version.strip() or None


def _declared_template(block: str, indent: str) -> tuple[str, str | None] | None:
    fields: dict[str, str] = {}
    for match in re.finditer(
        rf"(?m)^{indent}(?P<key>template|template_path|template_name|template_version|template-version)"
        r"[ \t]*:[ \t]*(?P<value>\"[^\"\r\n]*\"|'[^'\r\n]*'|[^#\r\n]*)",
        block,
    ):
        fields.setdefault(match.group("key").replace("-", "_"), match.group("value").strip().strip("\"'").strip())
    reference = fields.get("template") or fields.get("template_path") or fields.get("template_name")
    if not reference:
        return None
    name, version = _split_template_stamp(reference)
    return name, version or fields.get("template_version") or None


def _page_template_stamp(text: str) -> tuple[str, str | None] | None:
    """Return the page's active template stamp as ``(file, version)``, or None when it has none.

    The active ``verification_stamp`` fields are authoritative; nested history such as
    ``previous_stamp`` is ignored. Front matter ``template``/``template_version`` is the fallback.
    """
    text = text.replace("\r\n", "\n")
    match = _VERIFICATION_STAMP.search(text)
    if match:
        body = match.group("body")
        first = next((line for line in body.split("\n") if line.strip()), "")
        found = _declared_template(body, re.escape(first[: len(first) - len(first.lstrip(" \t"))]))
        if found:
            return found
    return _declared_template(traceability_records._frontmatter_yaml(text), "")


def _semver(value: str | None) -> tuple[int, int, int] | None:
    match = _SEMVER.match(value.strip()) if value else None
    return (int(match["major"]), int(match["minor"]), int(match["patch"])) if match else None


def classify_template_drift(page_version: str | None, current_version: str | None) -> tuple[str | None, str]:
    """Classify a page's stamped template version against the current template version.

    Returns ``(None, "")`` when they are equal. By convention a patch-only bump never changes
    output shape, so it is a ``mechanical`` stamp refresh; a minor or major difference, or an
    unparsable or missing version, is a ``rewrite``.
    """
    old, new = page_version or "missing", current_version or "missing"
    if page_version and current_version and page_version.strip() == current_version.strip():
        return None, ""
    page_semver, current_semver = _semver(page_version), _semver(current_version)
    if page_semver is None or current_semver is None:
        return "rewrite", f"template version {old}→{new} is unparsable or missing: rewrite from the template"
    if page_semver[:2] == current_semver[:2]:
        return "mechanical", f"template patch bump {old}→{new}: stamp refresh only"
    level = "major" if page_semver[0] != current_semver[0] else "minor"
    return "rewrite", f"template {level} version change {old}→{new}: output shape may differ"


def _read_template(repo_root: Path, template: str, head: str | None) -> str | None:
    """Read a template at ``head``, or from disk in working-tree mode; None when it does not exist."""
    if head:
        try:
            return _git(repo_root, "show", f"{head}:{template}")
        except subprocess.CalledProcessError:
            return None
    path = repo_root / template
    return _read(path) if path.is_file() else None


def _template_inventory(repo_root: Path, head: str | None) -> list[str]:
    if head:
        try:
            output = _git(repo_root, "-c", "core.quotepath=false", "ls-tree", "-r", "--name-only", head, "--", ".github/templates")
        except subprocess.CalledProcessError:
            return []
        return sorted(_normalize_path(line) for line in output.splitlines() if line.strip())
    root = repo_root / ".github" / "templates"
    if not root.is_dir():
        return []
    return sorted(path.relative_to(repo_root).as_posix() for path in root.rglob("*") if path.is_file())


def _template_stale_pages(repo_root: Path, docs_root: Path, changed: list[str], head: str | None = None) -> list[dict[str, Any]]:
    """Classify generated pages whose active template stamp names a changed template.

    Names match after normalization, so a stamp written before a template gained its ordinal
    prefix still finds it. Templates are read at ``head``, or from disk when ``head`` is None.
    Each entry carries ``action`` (``mechanical`` or ``rewrite``) and a ``reason``.
    """
    changed_by_key: dict[str, list[str]] = {}
    for path in changed:
        if ".github/templates/" in path and path.endswith((".md", ".yml", ".yaml")):
            changed_by_key.setdefault(_template_name_key(path), []).append(path)
    if not changed_by_key:
        return []
    resolved: dict[str, tuple[str, str | None, bool]] = {}
    inventory: list[str] | None = None

    def resolve(key: str) -> tuple[str, str | None, bool]:
        # A rename lists both the removed and the added path; the one that still exists is current.
        nonlocal inventory
        if key not in resolved:
            candidates = sorted(changed_by_key[key])
            for template in candidates:
                text = _read_template(repo_root, template, head)
                if text is not None:
                    resolved[key] = (template, _template_version(text), True)
                    break
            else:
                if inventory is None:
                    inventory = _template_inventory(repo_root, head)
                elsewhere = [path for path in inventory if _template_name_key(path) == key]
                text = _read_template(repo_root, elsewhere[0], head) if elsewhere else None
                resolved[key] = (
                    (elsewhere[0], _template_version(text), True) if text is not None else (candidates[0], None, False)
                )
        return resolved[key]

    stale: list[dict[str, Any]] = []
    for page in traceability_records.generated_pages(docs_root):
        stamp = _page_template_stamp(_read(page))
        if stamp is None:
            continue
        stamped_template, page_version = stamp
        key = _template_name_key(stamped_template)
        if key not in changed_by_key:
            continue
        template, current_version, exists = resolve(key)
        action, reason = classify_template_drift(page_version, current_version) if exists else ("rewrite", "template not found")
        if action is None:
            continue
        stale.append({
            "page": page.relative_to(docs_root).as_posix(),
            "template": template,
            "page_template": stamped_template,
            "page_template_version": page_version,
            "current_template_version": current_version,
            "action": action,
            "reason": reason,
        })
    return stale


def _review_prefix(prefix: str, repo_root: Path, docs_root: Path) -> str:
    """Normalize a review scope to a docs-relative prefix; ``.`` or empty means the whole root."""
    normalized = _normalize_path(prefix).rstrip("/")
    if normalized in {"", "."}:
        return "."
    try:
        docs_prefix = docs_root.relative_to(repo_root).as_posix()
    except ValueError:
        docs_prefix = ""
    if docs_prefix and docs_prefix != "." and (normalized == docs_prefix or normalized.startswith(docs_prefix + "/")):
        normalized = normalized[len(docs_prefix):].lstrip("/") or "."
    return normalized


def _in_review_scope(page: str, prefix: str) -> bool:
    return prefix == "." or page == prefix or page.startswith(prefix + "/")


def build_plan(
    repo_root: Path,
    base: str,
    head: str | None,
    docs_root: Path,
    facets_path: Path,
    bindings_path: Path,
    review_scopes: Sequence[str] | None = None,
) -> dict[str, Any]:
    """Map changes to documentation work.

    With ``head`` the range is ``base..head``; without it the baseline is compared with the
    working tree, templates are read from disk, and the result carries a ``dirty_fingerprint``.
    Every generated page under a ``review_scopes`` prefix is selected for in-depth ``review``,
    which overrides its template classification.
    """
    working_tree = not head
    changed = _changed_paths(repo_root, base, head)
    catalogue = _catalogue_facets(facets_path)
    local = _local_facets((bindings_path,))
    components = _components(docs_root, set(catalogue) | set(local))
    records = _records(docs_root)
    pages = traceability_records.generated_pages(docs_root) if docs_root.is_dir() else []
    page_texts: dict[Path, str] = {}
    page_refs: dict[Path, set[str]] = {}
    file_entries = []
    triggers: set[str] = set()
    for changed_path in changed:
        component = _component_for(changed_path, components, records)
        matching_records = [
            record for record in records
            if any(_path_matches(changed_path, where) or _path_matches(where, changed_path) for where in record.where)
        ]
        record_keys = sorted(record.key for record in matching_records)
        cited_pages = []
        # A page can only cite a matching record, so skip the page scan when there is none.
        for page in pages if matching_records else []:
            if page not in page_texts:
                page_texts[page] = _read(page)
            if page not in page_refs:
                page_refs[page] = _page_refs(page, page_texts[page], docs_root)
            if _page_cites_records(page, page_texts[page], matching_records, docs_root, page_refs[page]):
                cited_pages.append(page.relative_to(docs_root).as_posix())
        file_entries.append({
            "path": changed_path,
            "component": component,
            "records": record_keys,
            "pages": sorted(cited_pages),
        })
        if component is None:
            triggers.add(f"Unmatched changed path requires discovery: {changed_path}")
        if not matching_records:
            triggers.add(f"No dossier record cites the changed path; refresh discovery/evidence: {changed_path}")
        for dossier in sorted({record.dossier for record in matching_records}):
            manifest = traceability_records._dossier_index(dossier)
            dossier_records = [record for record in matching_records if record.dossier == dossier]
            if manifest.manifest_state != "complete":
                triggers.add(f"Complete the change manifest in {dossier.relative_to(docs_root).as_posix()} for changed evidence.")
            else:
                for record in dossier_records:
                    if record.key not in manifest.changed_records:
                        triggers.add(
                            f"Refresh record {record.key} in {dossier.relative_to(docs_root).as_posix()}; "
                            "the complete change manifest does not list it as restated or retired."
                        )
    if any(path.endswith(("_discovery.md", "10.20-component-facets.md", "10.50-documentation-bindings.md")) for path in changed):
        triggers.add("Component registry, facet catalogue, or bindings changed; re-run component and facet discovery.")
    stale_pages = _template_stale_pages(repo_root, docs_root, changed, None if working_tree else head)

    review_reasons: dict[str, str] = {}
    review_summary: list[dict[str, Any]] = []
    for scope in review_scopes or []:
        prefix = _review_prefix(scope, repo_root, docs_root)
        scoped = [
            relative for relative in (page.relative_to(docs_root).as_posix() for page in pages)
            if _in_review_scope(relative, prefix)
        ]
        for relative in scoped:
            review_reasons.setdefault(relative, f"in-depth review requested for {prefix}")
        review_summary.append({"prefix": prefix, "pages": len(scoped)})
        triggers.add(
            f"In-depth review requested for {prefix}: re-verify evidence and rewrite "
            f"{len(scoped)} generated page(s) regardless of stamps."
        )

    selected: dict[str, dict[str, Any]] = {}
    for item in stale_pages:
        if item["page"] in review_reasons:
            item["action"], item["reason"] = "review", review_reasons[item["page"]]
        elif item["action"] == "mechanical":
            triggers.add(
                f"Refresh the template stamp on page {item['page']} to "
                f"{Path(item['template']).name}@{item['current_template_version']}: {item['reason']}."
            )
        else:
            triggers.add(f"Re-render page {item['page']} from changed template {item['template']}: {item['reason']}.")
        current = selected.get(item["page"])
        if current is None or _ACTION_RANK[item["action"]] > _ACTION_RANK[current["action"]]:
            selected[item["page"]] = {
                "page": item["page"],
                "action": item["action"],
                "reason": item["reason"],
                "template": item["template"],
            }
    for relative, reason in review_reasons.items():
        entry = selected.setdefault(relative, {"page": relative, "template": None})
        entry["action"], entry["reason"] = "review", reason
    consumers = _changed_consumers(repo_root, docs_root, changed, pages, records, page_texts, page_refs)
    for item in consumers:
        action = "rewrite" if item["kind"] == "record" else "review"
        reason = f"consumer of changed {item['kind']} {item['input']}" + (" (conservative fallback)" if item["fallback"] else "")
        for relative in item["pages"]:
            current = selected.get(relative)
            if current is None or _ACTION_RANK[action] > _ACTION_RANK[current["action"]]:
                selected[relative] = {"page": relative, "action": action, "reason": reason, "template": None}

    summary = {action: 0 for action in _ACTION_RANK}
    for entry in selected.values():
        summary[entry["action"]] += 1
    summary["total"] = len(selected)
    result: dict[str, Any] = {
        "command": "plan",
        "base": base,
        "head": head,
        "working_tree": working_tree,
        "changes": file_entries,
        "template_stale_pages": stale_pages,
        "selected_pages": [selected[page] for page in sorted(selected)],
        "selection_summary": summary,
        "review_scopes": review_summary,
        "discovery_triggers": sorted(triggers),
        "consumers": consumers,
    }
    if working_tree:
        result["dirty_fingerprint"] = _dirty_fingerprint(repo_root, changed)
    return result


def _changed_consumers(
    repo_root: Path,
    docs_root: Path,
    changed: Iterable[str],
    pages: list[Path],
    records: list[Record],
    page_texts: dict[Path, str],
    page_refs: dict[Path, set[str]],
) -> list[dict[str, Any]]:
    """Select exactly the pages that consume each changed dossier record or figure asset.

    A complete dossier change manifest selects only pages citing its restated or retired record keys.
    An incomplete manifest or a deleted dossier falls back to every page citing that dossier, and the
    entry says so. A changed asset or provenance sidecar selects the pages that embed it.
    """
    evidence_root = (docs_root / "_evidence").resolve()
    assets: dict[Path, set[str]] | None = None
    result: list[dict[str, Any]] = []

    def refs(page: Path) -> set[str]:
        if page not in page_texts:
            page_texts[page] = _read(page)
        if page not in page_refs:
            page_refs[page] = _page_refs(page, page_texts[page], docs_root)
        return page_refs[page]

    for changed_path in changed:
        absolute = (repo_root / changed_path).resolve()
        if absolute.suffix == ".md" and evidence_root in absolute.parents:
            if absolute.name.startswith("_"):
                continue
            dossier = absolute.relative_to(docs_root.resolve()).as_posix()
            manifest = traceability_records._dossier_index(absolute) if absolute.is_file() else None
            exact = manifest is not None and manifest.manifest_state == "complete"
            if exact:
                keys = set(manifest.changed_records)
                selected = [page for page in pages if keys & refs(page)]
            else:
                keys = {record.key for record in records if record.dossier.resolve() == absolute}
                selected = [page for page in pages if (keys | {dossier, absolute.name}) & refs(page)]
            result.append({
                "input": changed_path,
                "kind": "record",
                "records": sorted(keys),
                "pages": sorted(page.relative_to(docs_root).as_posix() for page in selected),
                "fallback": not exact,
            })
        elif absolute.suffix.casefold() in figure_evidence.ASSET_SUFFIXES or changed_path.endswith(figure_evidence.PROVENANCE_SUFFIX):
            if assets is None:
                for page in pages:
                    refs(page)
                evidence = figure_evidence.evaluate_pages(docs_root, pages, texts=page_texts)
                assets = {
                    page: figure_evidence.page_assets(evidence[page.relative_to(docs_root).as_posix()], repo_root)
                    for page in pages
                }
            selected = [page for page in pages if changed_path in assets[page]]
            result.append({
                "input": changed_path,
                "kind": "asset",
                "records": [],
                "pages": sorted(page.relative_to(docs_root).as_posix() for page in selected),
                "fallback": False,
            })
    return result


def _page_component_related(page: Path, component: Component, records: list[Record], docs_root: Path) -> tuple[bool, str]:
    text = _read(page)
    return _page_related(page, text, component, records, docs_root), text


def build_coverage(
    docs_root: Path,
    facets_path: Path,
    bindings_path: Path,
    *,
    repo_root: Path | None = None,
    structure_path: Path | None = None,
    shapes_path: Path | None = None,
    as_of: date | None = None,
) -> dict[str, Any]:
    """The single coverage gate: facet profiling, capture slots, chapter routes and placement obligations.

    Capture slots are keyed: only a ``capture:`` marker whose figure resolves counts as observed, a
    dated ``capture-gap`` accounts for a slot without observing it, and nearby keywords never count.
    Legacy ``capture_ok``/``missing_captures`` keep their accounted meaning; ``capture_slots`` and
    ``slot_summary`` separate the classes, and figure and navigation diagnostics are added beside them.
    """
    catalogue_findings: list[dict[str, Any]] = []
    try:
        catalogue = _conditioned_facets(_catalogue_facets(facets_path), bindings_path)
    except (OSError, ValueError) as error:
        catalogue = {}
        catalogue_findings.append({"component": None, "facets": [], "reason": str(error)})
    local = _local_facets((bindings_path,))
    effective_facets = dict(catalogue)
    effective_facets.update(local)
    components = _components(docs_root, set(effective_facets))
    records = _records(docs_root)
    pages = traceability_records.generated_pages(docs_root) if docs_root.is_dir() else []
    texts = {page: _read(page) for page in pages}
    evidence = figure_evidence.evaluate_pages(docs_root, pages, as_of=as_of, texts=texts)
    missing_captures: list[dict[str, Any]] = []
    capture_slots: list[dict[str, Any]] = []
    unprofiled: list[dict[str, Any]] = []
    unmatched: list[dict[str, Any]] = catalogue_findings
    if not components:
        unmatched.append({
            "component": None,
            "facets": [],
            "reason": "component registry is missing or contains no declared component roots",
        })
    for component in components:
        declared = sorted(component.facets)
        unknown = sorted(set(declared) - set(effective_facets))
        if unknown:
            unmatched.append({"component": component.key, "facets": unknown, "reason": "facet is not declared in the catalogue or bindings"})
        selected = [effective_facets[key] for key in declared if key in effective_facets]
        if not any(facet.axis == "surface" for facet in selected):
            unprofiled.append({"component": component.key, "root": component.root, "facets": declared})
        applicable = [effective_facets[key] for key in declared if key in effective_facets]
        expected: set[str] = set()
        for facet in applicable:
            for slots in facet.chapters.values():
                expected.update(slots)
        related: list[tuple[Path, str]] = []
        for page in pages:
            is_related, text = _page_component_related(page, component, records, docs_root)
            if is_related:
                related.append((page, text))
        for slot in sorted(expected):
            placeholder_page: str | None = None
            best: tuple[str, str, str] | None = None
            for page, text in related:
                relative = page.relative_to(docs_root).as_posix()
                page_evidence = evidence[relative]
                if any(slot.casefold() in body.casefold() for _, body in page_evidence.placeholders):
                    missing_captures.append({
                        "component": component.key,
                        "slot": slot,
                        "page": relative,
                        "reason": "capture-slot marker remains; replace it with a dossier-recorded asset or dated gap",
                        "state": "unresolved",
                    })
                    placeholder_page = placeholder_page or relative
                    continue
                state, detail = figure_evidence.slot_state(page_evidence, slot)
                if state is not None and (
                    best is None or figure_evidence.SLOT_STATES.index(state) > figure_evidence.SLOT_STATES.index(best[0])
                ):
                    best = (state, relative, detail)
            if best is None or best[0] == "unresolved":
                keyword_only = any(
                    re.search(rf"(?is)(?:capture|asset|image).{{0,100}}{re.escape(slot)}|{re.escape(slot)}.{{0,100}}(?:capture|asset|image)", text)
                    for _, text in related
                )
                detail = best[2] if best else ("keyword proximity is not evidence" if keyword_only else "no keyed capture or dated gap")
                if placeholder_page is None:
                    missing_captures.append({
                        "component": component.key,
                        "slot": slot,
                        "page": best[1] if best else related[0][0].relative_to(docs_root).as_posix() if related else None,
                        "reason": "required capture slot has no completed asset or dated gap",
                        "state": "unresolved",
                        "detail": detail,
                    })
                best = ("unresolved", best[1] if best else placeholder_page, detail)
            capture_slots.append({"component": component.key, "slot": slot, "page": best[1], "state": best[0], "detail": best[2]})
    reported_slots = {(item["page"], item["slot"]) for item in missing_captures}
    for page in pages:
        page_path = page.relative_to(docs_root).as_posix()
        for _, body in evidence[page_path].placeholders:
            surface = re.search(r"(?:^|;)\s*surface\s*=\s*([^;]+)", body, re.IGNORECASE)
            slot = surface.group(1).strip(" `") if surface else "unspecified"
            if (page_path, slot) in reported_slots:
                continue
            related = [
                component.key
                for component in components
                if _page_component_related(page, component, records, docs_root)[0]
            ]
            missing_captures.append({
                "component": related[0] if len(related) == 1 else None,
                "slot": slot,
                "page": page_path,
                "reason": "capture-slot marker remains; replace it with a dossier-recorded asset or dated gap",
            })
            reported_slots.add((page_path, slot))
    product_components = [
        component
        for component in components
        if component.priority not in {"tooling", "peripheral"}
    ]
    product_components_profiled = sum(
        any(
            effective_facets[key].axis == "surface"
            for key in component.facets
            if key in effective_facets
        )
        for component in product_components
    )
    repo_root = repo_root or _repository_root(docs_root)
    structure_path = structure_path or facets_path.parent / "10.60-documentation-structure.md"
    shapes_path = shapes_path or facets_path.parent / "20.30-page-shape-catalogue.md"
    placement = build_placement(
        repo_root,
        docs_root,
        components,
        effective_facets,
        records,
        {
            "discovery": docs_root / "_evidence" / "_discovery.md",
            "bindings": bindings_path,
            "facets": facets_path,
            "structure": structure_path,
            "shapes": shapes_path,
        },
        structure_path,
        shapes_path,
    )
    capture_ok = not (
        missing_captures
        or unmatched
        or (product_components and product_components_profiled == 0)
    )
    figure_diagnostics = [item.as_dict() for relative in sorted(evidence) for item in evidence[relative].diagnostics]
    page_diagnostics = _page_diagnostics(docs_root, pages, texts, records, as_of or date.today())
    pages_ok = not any(item["severity"] == figure_evidence.STRUCTURAL for item in page_diagnostics)
    navigation = [item.as_dict() for item in figure_evidence.navigation_findings(docs_root, evidence)]
    figures_ok = not any(item["severity"] == figure_evidence.STRUCTURAL for item in figure_diagnostics)
    navigation_ok = not any(item["severity"] == figure_evidence.STRUCTURAL for item in navigation)
    return {
        "command": "coverage",
        "capture_ok": capture_ok,
        "placement": placement,
        "components_profiled": len(components) - len(unprofiled),
        "components_total": len(components),
        "product_components_profiled": product_components_profiled,
        "product_components_total": len(product_components),
        "missing_captures": missing_captures,
        "unmatched_components_or_facets": unmatched,
        "unprofiled_components": unprofiled,
        "binding_declared_local_facets": sorted(local),
        "capture_slots": capture_slots,
        "slot_summary": figure_evidence.slot_summary(item["state"] for item in capture_slots),
        "figure_diagnostics": figure_diagnostics,
        "figures_ok": figures_ok,
        "navigation": navigation,
        "navigation_ok": navigation_ok,
        "page_diagnostics": page_diagnostics,
        "pages_ok": pages_ok,
        "ok": capture_ok and placement["ok"] and figures_ok and navigation_ok and pages_ok,
    }


CANONICAL_CHAPTERS = (
    "Home",
    "Getting started",
    "Architecture",
    "Use cases",
    "Infrastructure",
    "Reference",
    "Other components",
    "Validation",
    "Security",
    "DevOps",
    "Appendix",
)
_FACET_CHAPTER_KEYS = {_slug(name): name for name in CANONICAL_CHAPTERS}
COVERAGE_SCHEMA_VERSION = 1
LAYOUT_COLUMNS = ("Chapter", "Axis", "Relevant components", "Relevant groups", "Mode", "Evidence")
LAYOUT_OPTIONAL_COLUMNS = ("Sub-layout", "Page order", "Deciding record")
OBLIGATION_COLUMNS = (
    "Component", "Chapter", "Facet", "Element", "Path", "Fragment", "Shape", "Disposition", "Evidence", "Blocking reason",
)
LAYOUT_MODES = {
    "flat", "component", "grouped", "audience", "goal-group", "environment", "tooling-kind",
    "test-surface", "assessed-scope", "delivery", "record-type",
}
DISPOSITIONS = {"planned", "covered", "inapplicable", "evidence-gap", "blocked"}
_ACCEPTANCE_HEADINGS = ("checks", "reader truth and essential limits")
_TEMPLATE_DIR = Path(".github") / "templates" / "10.20-app-documentation"
_TEMPLATE_DIRS = (
    _TEMPLATE_DIR,
    _TEMPLATE_DIR.with_name("10.21-app-documentation-chapters"),
    _TEMPLATE_DIR.with_name("10.22-app-documentation-security"),
)
_STRUCTURAL_TEMPLATES = {
    "10.70-doc-documentation-structure.template.md",
    "10.80-doc-evidence-dossier.template.md",
    "20.50-doc-mermaid-patterns.template.md",
}
_INVENTORY = Path("_evidence") / "_page-inventory.md"


@dataclass
class Route:
    chapter: str
    axis: str
    modes: set[str]
    contracts: list[Path]
    shapes: dict[str, str] = field(default_factory=dict)


def _finding(reason: str, **fields: Any) -> dict[str, Any]:
    item = {key: fields.pop(key, None) for key in ("component", "chapter", "facet", "element", "expected_home", "disposition")}
    item.update(fields)
    item["reason"] = reason
    return item


def _markdown_table_after(
    text: str, header_first_cell: str, heading: str | None = None,
) -> tuple[list[str], list[list[str]], list[int]] | None:
    """Return the header, raw row cells and line numbers of the first matching table, after a heading when given."""
    lines = text.splitlines()
    start = 0
    if heading is not None:
        found = next(
            (index for index, line in enumerate(lines) if re.fullmatch(rf"#{{2,4}}\s+{re.escape(heading)}", line.strip(), re.I)),
            None,
        )
        if found is None:
            return None
        start = found + 1
    for index in range(start, len(lines) - 1):
        if heading is not None and lines[index].startswith("#"):
            return None
        header = _cells(lines[index])
        if not header or header[0].strip("` ").casefold() != header_first_cell.casefold():
            continue
        if not re.fullmatch(r"\|?\s*:?-{3,}.*", lines[index + 1].strip()):
            continue
        rows: list[list[str]] = []
        numbers: list[int] = []
        for row_index in range(index + 2, len(lines)):
            line = lines[row_index]
            if not line.strip().startswith("|"):
                break
            rows.append([cell.strip() for cell in line.strip().strip("|").split("|")])
            numbers.append(row_index + 1)
        return header, rows, numbers
    return None


def _chapter_set(value: str) -> set[str]:
    text = value.strip()
    if text.casefold().startswith(("all", "any relevant")):
        return set(CANONICAL_CHAPTERS)
    names = {part.strip().casefold() for part in re.split(r",| and ", text) if part.strip()}
    return {chapter for chapter in CANONICAL_CHAPTERS if chapter.casefold() in names}


def resolve_routing(repo_root: Path, structure_path: Path, shapes_path: Path) -> tuple[dict[str, Route], list[dict[str, Any]]]:
    """Resolve each canonical chapter's contract, modes and bound shapes; every gap fails closed."""
    findings: list[dict[str, Any]] = []
    routes: dict[str, Route] = {}
    structure = _markdown_table_after(_read(structure_path), "Chapter") if structure_path.is_file() else None
    header = [_slug(cell) for cell in structure[0]] if structure else []
    if not {"chapter", "pivot_axis", "modes", "contract"} <= set(header):
        findings.append(_finding("structure contract has no chapter routing table", expected_home=str(structure_path)))
    else:
        for cells in structure[1]:
            if len(cells) != len(header):
                findings.append(_finding("routing row has the wrong number of cells", chapter=cells[0] if cells else None))
                continue
            row = dict(zip(header, cells))
            if row["chapter"] not in CANONICAL_CHAPTERS:
                continue
            contracts = [structure_path.parent / name for name in re.findall(r"`([^`]+)`", row["contract"])]
            modes = {"flat", *(mode.strip() for mode in row["modes"].split(",") if mode.strip())}
            routes[row["chapter"]] = Route(row["chapter"], row["pivot_axis"], modes, contracts)
    shapes = _markdown_table_after(_read(shapes_path), "Page shape") if shapes_path.is_file() else None
    bound_templates: set[Path] = set()
    if shapes is None:
        findings.append(_finding("page-shape catalogue has no shape-binding table", expected_home=str(shapes_path)))
    else:
        for cells in shapes[1]:
            if len(cells) < 3:
                findings.append(_finding("shape-binding row has too few cells"))
                continue
            template = cells[1].strip("` ")
            target = (repo_root / _TEMPLATE_DIR / template).resolve()
            bound_templates.add(target)
            if not target.is_relative_to((repo_root / ".github" / "templates").resolve()):
                findings.append(_finding("bound template is outside the template root", element=cells[0], expected_home=template))
            elif not target.is_file():
                findings.append(_finding("bound template does not exist", element=cells[0], expected_home=template))
            chapters = _chapter_set(cells[2])
            if not chapters:
                findings.append(_finding("shape binding names no canonical chapter", element=cells[0]))
            for chapter in chapters:
                if chapter in routes:
                    shape = _slug(cells[0])
                    if shape in routes[chapter].shapes:
                        findings.append(_finding("duplicate shape binding for chapter", chapter=chapter, element=cells[0]))
                    routes[chapter].shapes[shape] = template
    for template in _template_inventory(repo_root, None):
        relative = Path(template)
        if not relative.name.endswith(".template.md") or not any(relative.is_relative_to(root) for root in _TEMPLATE_DIRS):
            continue
        if relative.name not in _STRUCTURAL_TEMPLATES and (repo_root / relative).resolve() not in bound_templates:
            findings.append(_finding("page template has no shape binding", expected_home=template))
    for chapter in CANONICAL_CHAPTERS:
        route = routes.get(chapter)
        if route is None:
            findings.append(_finding("chapter has no route; a generic fallback is not permitted", chapter=chapter))
            continue
        if not route.contracts or not all(contract.is_file() for contract in route.contracts):
            findings.append(_finding("routed chapter contract is missing", chapter=chapter))
        elif not any(
            re.search(rf"(?im)^##\s+(?:\S+\s+)?{re.escape(heading)}\s*$", _read(contract))
            for contract in route.contracts
            for heading in _ACCEPTANCE_HEADINGS
        ):
            findings.append(_finding("routed contract has no acceptance section", chapter=chapter))
        if not route.shapes:
            findings.append(_finding("chapter has no bound page shape", chapter=chapter))
        if route.modes - LAYOUT_MODES:
            findings.append(_finding(f"route declares unknown modes {sorted(route.modes - LAYOUT_MODES)}", chapter=chapter))
    return routes, findings


def _chapter_folders(docs_root: Path) -> dict[str, Path]:
    """Map canonical chapters to top-level folders by metadata.yml order, never by folder name."""
    folders: dict[str, Path] = {}
    if not docs_root.is_dir():
        return folders
    for folder in sorted(path for path in docs_root.iterdir() if path.is_dir()):
        metadata = folder / "metadata.yml"
        if folder.name.startswith(("_", ".")) or not metadata.is_file():
            continue
        try:
            data = yaml.safe_load(_read(metadata)) or {}
        except yaml.YAMLError:
            continue
        order = data.get("order") if isinstance(data, dict) else None
        if isinstance(order, bool):
            continue
        if isinstance(order, str):
            if not re.fullmatch(r"\d+", order):
                continue
            order = int(order)
        if isinstance(order, int) and 1 <= order <= len(CANONICAL_CHAPTERS):
            folders.setdefault(CANONICAL_CHAPTERS[order - 1], folder)
    return folders


_HEADING = re.compile(r"(?m)^#{1,6}\s+(.+?)\s*#*\s*$")


def _heading_slug(heading: str) -> str:
    """Slug a heading as fragments resolve it; emoji and variation selectors (U+FE0F) are dropped."""
    heading = re.sub(r"<[^>]+>|\{#[^}]+\}", "", heading)
    return re.sub(r"[^\w\- ]", "", heading.casefold()).strip().replace(" ", "-")


def _page_fragments(page: Path) -> set[str]:
    text = _read(page)
    fragments = set(re.findall(r"""<a\s+(?:id|name)=["']([^"']+)["']""", text))
    fragments.update(re.findall(r"\{#([A-Za-z0-9_-]+)\}", text))
    fragments.update(_heading_slug(heading) for heading in _HEADING.findall(text))
    return {item.casefold() for item in fragments}


_ANCHOR = re.compile(r"<!--\s*\^\[(?P<id>[^\]\s]+)\]\s*-->(?P<after>[.,;:!?]?)")
_GATE_VALUES = frozenset({"pass", "pass-with-gaps", "fail"})


def _page_diagnostics(
    docs_root: Path, pages: list[Path], texts: dict[Path, str], records: list[Record], as_of: date,
) -> list[dict[str, Any]]:
    """Anchor, stamp-state, stamp-date and repeated-heading diagnostics from the record and page indexes."""
    known: set[str] = set()
    retired: set[str] = set()
    duplicates: set[str] = set()
    for dossier in sorted({record.dossier for record in records}):
        index = traceability_records._dossier_index(dossier)
        known |= index.records
        retired |= index.retired
        duplicates |= index.duplicate_records
    found: list[dict[str, Any]] = []

    def add(code: str, severity: str, page: str, line: int, detail: str) -> None:
        found.append({"code": code, "severity": severity, "page": page, "line": line, "slot": None, "detail": detail})

    structural, review = figure_evidence.STRUCTURAL, figure_evidence.REVIEW
    for page in pages:
        relative = page.relative_to(docs_root).as_posix()
        text = texts[page].replace("\r\n", "\n")
        visible = traceability_records._mask_fenced_code(text)
        bare_gaps = 0
        slugs: dict[str, int] = {}
        for number, line in enumerate(visible.split("\n"), start=1):
            for match in _ANCHOR.finditer(line):
                key = match.group("id")
                if match.group("after"):
                    add("anchor-before-punctuation", structural, relative, number, f"anchor {key} precedes punctuation")
                if key.casefold() == "gap":
                    bare_gaps += 1
                    if "not established" not in line.casefold():
                        add("anchor-gap-misplaced", structural, relative, number, "gap anchor is not beside **Not established**")
                elif ":" in key or traceability_records._GAP_RECORD_PATTERN.search(key):
                    continue
                elif key in retired or key in duplicates or key not in known:
                    state = "retired" if key in retired else "duplicated" if key in duplicates else "unknown"
                    add("anchor-unresolved", structural, relative, number, f"anchor {key} names a {state} record")
            heading = re.match(r"^#{1,6}\s+(.+?)\s*#*\s*$", line)
            if heading:
                slug = _heading_slug(heading.group(1))
                slugs[slug] = slugs.get(slug, 0) + 1
                if slugs[slug] == 2:
                    add("heading-repeated", review, relative, number, f"heading fragment #{slug} repeats; its links are ambiguous")
        stamp = traceability_records._STAMP_PATTERN.search(text)
        if stamp is None:
            continue
        stamp_line = text.count("\n", 0, stamp.start()) + 1
        info = traceability_records._stamp(text)
        if info.open_gaps_error:
            add("stamp-open-gaps-invalid", structural, relative, stamp_line, info.open_gaps_error)
        elif info.open_gaps is not None and info.open_gaps != bare_gaps:
            add("stamp-gap-count-mismatch", structural, relative, stamp_line,
                f"open_gaps is {info.open_gaps} but the page shows {bare_gaps} gap note(s)")
        try:
            active = yaml.safe_load("verification_stamp:\n" + stamp.group("body"))["verification_stamp"]
        except (yaml.YAMLError, TypeError, KeyError):
            continue
        if not isinstance(active, dict):
            continue
        gates = str(active.get("gates", "")).strip().casefold()
        if gates not in _GATE_VALUES:
            add("stamp-gates-invalid", structural, relative, stamp_line, f"gates {gates!r} is not pass, pass-with-gaps or fail")
        dates: dict[str, date] = {}
        for field_name in ("generated", "verified"):
            value = str(active.get(field_name) or "").strip()
            if not value:
                continue
            try:
                dates[field_name] = date.fromisoformat(value[:10])
            except ValueError:
                add("stamp-date-invalid", structural, relative, stamp_line, f"{field_name} {value!r} is not an ISO date")
                continue
            if dates[field_name] > as_of:
                add("stamp-date-invalid", structural, relative, stamp_line, f"{field_name} {value} is after {as_of.isoformat()}")
        if "generated" in dates and "verified" in dates and dates["verified"] < dates["generated"]:
            add("stamp-date-invalid", structural, relative, stamp_line, "verified precedes generated")
    return found


def _record_component(record: Record, docs_root: Path) -> str:
    if record.component:
        return record.component
    try:
        relative = record.dossier.relative_to(docs_root / "_evidence")
    except ValueError:
        return record.dossier.stem
    return relative.parts[0] if len(relative.parts) > 1 else record.dossier.stem


def _inventory_frontmatter(text: str) -> dict[str, Any]:
    match = re.match(r"(?s)\A---\r?\n(.*?)\r?\n---", text)
    if not match:
        return {}
    try:
        data = yaml.safe_load(match.group(1)) or {}
    except yaml.YAMLError:
        return {}
    return data if isinstance(data, dict) else {}


def _list_cell(value: str) -> list[str]:
    return [item.strip().strip("`") for item in value.split(";") if item.strip().strip("`") and item.strip() != "-"]


def _parse_inventory_table(
    text: str,
    heading: str,
    columns: tuple[str, ...],
    key_columns: tuple[str, ...],
    findings: list[dict[str, Any]],
    optional_columns: tuple[str, ...] = (),
) -> list[dict[str, str]] | None:
    table = _markdown_table_after(text, columns[0], heading)
    if table is None:
        findings.append(_finding(f"page inventory has no '{heading}' table", expected_home=_INVENTORY.as_posix()))
        return None
    header = [cell.strip("` ") for cell in table[0]]
    accepted_headers = [list(columns)]
    if optional_columns:
        accepted_headers.append([*columns, *optional_columns])
    if header not in accepted_headers:
        accepted = " or ".join(", ".join(item) for item in accepted_headers)
        findings.append(_finding(f"'{heading}' columns must be exactly: {accepted}", expected_home=_INVENTORY.as_posix()))
        return None
    rows: list[dict[str, str]] = []
    seen: set[tuple[str, ...]] = set()
    for cells, line in zip(table[1], table[2]):
        if len(cells) != len(header):
            findings.append(_finding(f"'{heading}' line {line} has {len(cells)} cells; embedded pipes are not allowed"))
            continue
        row = {column: cell.strip() for column, cell in zip(header, cells)}
        key = tuple(row[column].strip("` ") for column in key_columns)
        if any(not value or value == "-" for value in key):
            findings.append(_finding(f"'{heading}' line {line} leaves a key column empty or '-'"))
            continue
        if key in seen:
            findings.append(_finding(f"'{heading}' duplicates key {' / '.join(key)}; one canonical owner per row"))
            continue
        seen.add(key)
        rows.append(row)
    return rows


def _expected_obligations(
    components: list[Component], facets: dict[str, Facet],
) -> tuple[dict[tuple[str, str, str, str], str], set[tuple[str, str, str, str]]]:
    """Derive required (component, chapter, facet, element) keys before any page is scheduled."""
    expected: dict[tuple[str, str, str, str], str] = {}
    optional: set[tuple[str, str, str, str]] = set()
    for component in components:
        keys = ["baseline"] if "baseline" in facets else []
        keys += sorted(key for key in component.facets if key in facets and key not in keys)
        minor = component.priority in {"tooling", "peripheral"}
        for key in keys:
            facet = facets[key]
            for chapter_key in sorted(set(facet.required) | set(facet.chapters)):
                chapter = _FACET_CHAPTER_KEYS.get(_slug(chapter_key))
                if chapter is None or (minor and key == "baseline" and chapter not in {"Other components", "Appendix"}):
                    continue
                shape = facet.shapes.get(chapter_key, "")
                shared = (key, chapter) in {
                    ("infrastructure-definition", "Infrastructure"), ("test-system", "Validation"),
                }
                if minor and not shared:
                    chapter = "Other components" if component.priority == "tooling" else "Appendix"
                    shape = "minor-component"
                for element in facet.required.get(chapter_key, ()):
                    expected[(component.key, chapter, key, element)] = shape
                for slot in facet.chapters.get(chapter_key, ()):
                    optional.add((component.key, chapter, key, slot))
        if minor:
            chapter = "Other components" if component.priority == "tooling" else "Appendix"
            expected[(component.key, chapter, "baseline", "component-entry")] = "minor-component"
    return expected, optional


def _check_layouts(
    layouts: dict[str, dict[str, str]],
    routes: dict[str, Route],
    by_key: dict[str, Component],
    aggregates: set[str],
    findings: list[dict[str, Any]],
) -> None:
    for chapter, row in layouts.items():
        route = routes.get(chapter)
        mode = row["Mode"].strip("` ")
        names = _list_cell(row["Relevant components"])
        if mode not in LAYOUT_MODES:
            findings.append(_finding(f"unknown layout mode {mode!r}", chapter=chapter))
        elif route is not None and mode not in route.modes:
            findings.append(_finding(f"mode {mode!r} is not routed for this chapter", chapter=chapter))
        if row["Axis"].strip() in {"", "-"} or row["Evidence"].strip() in {"", "-"}:
            findings.append(_finding("layout decision needs an axis and evidence", chapter=chapter))
        for name in names:
            if name in aggregates:
                findings.append(_finding("an aggregate is not a relevant component", component=name, chapter=chapter))
            elif name not in by_key:
                findings.append(_finding("relevant component is not in the registry", component=name, chapter=chapter))
            elif route is not None and "component" in route.modes and by_key[name].priority in {"tooling", "peripheral"}:
                findings.append(_finding("a minor component cannot own a main-chapter application home", component=name, chapter=chapter))
        groups = {by_key[name].group or name for name in names if name in by_key}
        declared_groups = set(_list_cell(row["Relevant groups"]))
        if declared_groups and declared_groups != groups:
            findings.append(_finding(
                f"relevant groups {sorted(declared_groups)} disagree with registry groups {sorted(groups)}", chapter=chapter,
            ))
        if route is not None and "component" in route.modes and mode in {"flat", "component", "grouped"}:
            want = "flat" if len(names) <= 1 else "grouped" if len(groups) >= 2 else "component"
            if mode != want:
                reason = (
                    "collapsed multi-component coverage: two or more relevant components need separate homes"
                    if mode == "flat"
                    else f"layout mode {mode!r} disagrees with the relevant components and groups"
                )
                findings.append(_finding(reason, chapter=chapter, expected_home=want))


def _valid_page_path(value: str) -> bool:
    return bool(
        re.fullmatch(r"[^\\:]+\.md", value)
        and not value.startswith("/")
        and ".." not in value.split("/")
        and not Path(value).is_absolute()
    )


def _check_row(
    key: tuple[str, str, str, str],
    row: dict[str, str],
    optional: set[tuple[str, str, str, str]],
    routes: dict[str, Route],
    folders: dict[str, Path],
    records: list[Record],
    repo_root: Path,
    docs_root: Path,
    findings: list[dict[str, Any]],
) -> None:
    component, chapter, facet, element = key
    disposition = row["Disposition"].strip("` ")
    common = {"component": component, "chapter": chapter, "facet": facet, "element": element, "disposition": disposition}
    path_value = row["Path"].strip("` ")
    fragment = row["Fragment"].strip("` ").lstrip("#")
    evidence = _list_cell(row["Evidence"])
    reason = row["Blocking reason"].strip()
    if disposition in {"planned", "blocked", "covered"}:
        if not evidence:
            findings.append(_finding(f"{disposition} obligation needs component-addressed evidence", **common))
        for item in evidence:
            matches = [record for record in records if record.key == item]
            owned = [record for record in matches if _record_component(record, docs_root) == component]
            if not matches:
                findings.append(_finding(f"evidence {item!r} does not resolve to a dossier record", **common))
            elif not owned:
                owners = sorted({_record_component(record, docs_root) for record in matches})
                findings.append(_finding(
                    f"evidence {item!r} is addressed to {owners}; a mention or aggregate record does not discharge it",
                    **common,
                ))
            elif len(owned) > 1:
                findings.append(_finding(f"evidence {item!r} has duplicate component-addressed records", **common))
    folder = folders.get(chapter)
    page = docs_root / path_value
    in_chapter = (chapter == "Home" and path_value == "index.md") or (
        folder is not None and page.resolve().is_relative_to(folder.resolve())
    )
    if disposition in {"planned", "blocked", "covered"}:
        if not _valid_page_path(path_value) or not in_chapter:
            findings.append(_finding("page placement must be a documentation-root-relative POSIX Markdown path in the resolved chapter", expected_home=path_value, **common))
        route = routes.get(chapter)
        if route is not None and _slug(row["Shape"]) not in route.shapes:
            findings.append(_finding(f"shape {row['Shape']!r} is not bound for this chapter", **common))
    if disposition in {"planned", "blocked"}:
        findings.append(_finding(f"{disposition} obligations never pass: {reason or 'no reason given'}", **common))
        return
    if disposition == "evidence-gap" and key not in optional:
        findings.append(_finding("evidence-gap covers only an unavailable capture or observation, never structural content", **common))
        return
    if disposition in {"inapplicable", "evidence-gap"}:
        if reason in {"", "-"}:
            findings.append(_finding(f"{disposition} needs a reason", **common))
        if not evidence:
            findings.append(_finding(f"{disposition} needs source evidence", **common))
        for item in evidence:
            if not (repo_root / item).exists() and sum(
                record.key == item and _record_component(record, docs_root) == component for record in records
            ) != 1:
                findings.append(_finding(f"evidence {item!r} resolves to neither this component's record nor a source path", **common))
        return
    if path_value in {"", "-"} or not page.is_file():
        findings.append(_finding("covered obligation has no existing page", expected_home=path_value, **common))
        return
    if not in_chapter:
        findings.append(_finding("covered page is outside the chapter folder resolved by metadata order", expected_home=path_value, **common))
    if fragment not in {"", "-"} and fragment.casefold() not in _page_fragments(page):
        findings.append(_finding(f"fragment {fragment!r} does not resolve on the page", expected_home=path_value, **common))


def _check_homes(
    layouts: dict[str, dict[str, str]],
    routes: dict[str, Route],
    folders: dict[str, Path],
    by_key: dict[str, Component],
    expected: dict[tuple[str, str, str, str], str],
    rows_by_key: dict[tuple[str, str, str, str], dict[str, str]],
    docs_root: Path,
    findings: list[dict[str, Any]],
) -> None:
    for chapter, row in layouts.items():
        route = routes.get(chapter)
        folder = folders.get(chapter)
        if route is None or "component" not in route.modes or folder is None:
            continue
        mode = row["Mode"].strip("` ")
        names = [name for name in _list_cell(row["Relevant components"]) if name in by_key]
        represented = set(names) | {by_key[name].group or name for name in names}
        for component in sorted({key[0] for key in expected if key[1] == chapter and key[0] in by_key}):
            if component not in represented and (by_key[component].group or component) not in represented:
                findings.append(_finding("component has obligations here but neither it nor its group is relevant", component=component, chapter=chapter))
        if mode not in {"component", "grouped"}:
            continue
        root = folder.resolve()
        homes: dict[str, set[str]] = {}
        for name in names:
            owner = (by_key[name].group or name) if mode == "grouped" else name
            for key, item in rows_by_key.items():
                if key[0] != name or key[1] != chapter or item["Disposition"].strip("` ") not in {"covered", "planned"}:
                    continue
                path_value = item["Path"].strip("` ")
                page = (docs_root / path_value).resolve()
                if _valid_page_path(path_value) and page.is_relative_to(root) and len(page.relative_to(root).parts) >= 2:
                    homes.setdefault(page.relative_to(root).parts[0], set()).add(owner)
        owned = {owner for owners in homes.values() for owner in owners}
        for name in names:
            owner = (by_key[name].group or name) if mode == "grouped" else name
            if owner not in owned:
                findings.append(_finding(
                    "relevant component or group has no home folder in this chapter",
                    component=name, chapter=chapter, expected_home=folder.relative_to(docs_root).as_posix() + "/<home>/",
                ))
            elif sum(owner in owners for owners in homes.values()) > 1:
                findings.append(_finding(
                    "component or group has conflicting home folders in this chapter", component=name, chapter=chapter,
                ))
        for home, owners in sorted(homes.items()):
            if len(owners) > 1:
                findings.append(_finding(f"home folder {home!r} is shared by {sorted(owners)}", chapter=chapter))


def _check_inputs(
    recorded: Any,
    required_inputs: dict[str, Path],
    routes: dict[str, Route],
    rows_by_key: dict[tuple[str, str, str, str], dict[str, str]],
    repo_root: Path,
    docs_root: Path,
    findings: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    stale: list[dict[str, Any]] = []
    if not isinstance(recorded, dict) or not recorded:
        findings.append(_finding("coverage_inputs fingerprint map is missing", expected_home=_INVENTORY.as_posix()))
        return stale
    if list(recorded) != sorted(recorded):
        findings.append(_finding("coverage_inputs must be sorted by path"))
    root = repo_root.resolve()
    evidence_root = (docs_root / "_evidence").resolve()
    inventory = (docs_root / _INVENTORY).resolve()
    for relative in recorded:
        target = (repo_root / relative).resolve()
        if target == inventory:
            findings.append(_finding("coverage_inputs must not fingerprint the inventory itself"))
        elif target.is_relative_to(docs_root.resolve()) and not target.is_relative_to(evidence_root):
            findings.append(_finding(f"coverage_inputs must not fingerprint generated output: {relative}"))
    for label, path in sorted(required_inputs.items()):
        if not path.resolve().is_relative_to(root):
            findings.append(_finding(f"coverage input is outside the repository: {path}"))
            continue
        relative = path.resolve().relative_to(root).as_posix()
        kind, _, scope = label.partition(":")
        scope = scope.split(":", 1)[0] if kind == "contract" else scope
        if kind == "template":
            affected = sum(1 for key, row in rows_by_key.items() if key[1] in routes and routes[key[1]].shapes.get(_slug(row["Shape"])) == scope)
        elif kind == "contract":
            affected = sum(1 for key in rows_by_key if key[1] == scope)
        else:
            affected = len(rows_by_key)
        digest = recorded.get(relative)
        if digest is None:
            stale.append({"input": relative, "reason": "missing from coverage_inputs", "affected_rows": affected})
        elif not path.is_file():
            stale.append({"input": relative, "reason": "input file is missing", "affected_rows": affected})
        elif hashlib.sha256(path.read_bytes()).hexdigest() != digest:
            stale.append({"input": relative, "reason": "digest changed; dependent rows are invalid", "affected_rows": affected})
    return stale


def _required_inputs(
    input_paths: dict[str, Path], routes: dict[str, Route], used_shapes: set[str], chapters: Iterable[str], repo_root: Path,
) -> dict[str, Path]:
    required = dict(input_paths)
    for chapter in chapters:
        for contract in routes[chapter].contracts if chapter in routes else []:
            required[f"contract:{chapter}:{contract.name}"] = contract
    for route in routes.values():
        for shape, template in route.shapes.items():
            if shape in used_shapes:
                required[f"template:{template}"] = repo_root / _TEMPLATE_DIR / template
    return required


def build_placement(
    repo_root: Path,
    docs_root: Path,
    components: list[Component],
    facets: dict[str, Facet],
    records: list[Record],
    input_paths: dict[str, Path],
    structure_path: Path,
    shapes_path: Path,
) -> dict[str, Any]:
    """Check routes, layout decisions, expected obligations and input fingerprints from the page inventory."""
    routes, findings = resolve_routing(repo_root, structure_path, shapes_path)
    aggregates = {item.key for item in components if "aggregate" in item.component_type.casefold()}
    by_key = {item.key: item for item in components if item.key not in aggregates}
    expected, optional = _expected_obligations(list(by_key.values()), facets)
    result: dict[str, Any] = {"routes": len(routes), "expected_obligations": len(expected), "aggregate_components": sorted(aggregates)}
    if not by_key:
        findings.append(_finding("no counted component; an empty expected set is never inferred"))
    elif not expected:
        findings.append(_finding("facet catalogue produced no required coverage obligations"))
    folders = _chapter_folders(docs_root)
    for chapter in CANONICAL_CHAPTERS:
        if chapter not in folders and not (chapter == "Home" and (docs_root / "index.md").is_file()):
            findings.append(_finding("canonical chapter has no folder mapped by metadata.yml order", chapter=chapter))
    inventory_path = docs_root / _INVENTORY
    if not inventory_path.is_file():
        findings.append(_finding("page inventory is missing", expected_home=_INVENTORY.as_posix()))
        result.update({"rows": 0, "layout_decisions": 0, "findings": findings, "stale_inputs": [], "ok": False})
        return result
    text = _read(inventory_path)
    layout_rows = _parse_inventory_table(
        text,
        "Layout decisions",
        LAYOUT_COLUMNS,
        ("Chapter",),
        findings,
        optional_columns=LAYOUT_OPTIONAL_COLUMNS,
    )
    obligation_rows = _parse_inventory_table(
        text, "Coverage obligations", OBLIGATION_COLUMNS, ("Component", "Chapter", "Facet", "Element"), findings,
    )
    layouts: dict[str, dict[str, str]] = {}
    for row in layout_rows or []:
        chapter = row["Chapter"].strip("` ")
        if chapter in CANONICAL_CHAPTERS:
            layouts[chapter] = row
        else:
            findings.append(_finding("layout row names an unknown chapter", chapter=chapter))
    if layout_rows is not None:
        findings.extend(_finding("chapter has no layout decision", chapter=chapter) for chapter in CANONICAL_CHAPTERS if chapter not in layouts)
    _check_layouts(layouts, routes, by_key, aggregates, findings)

    rows_by_key: dict[tuple[str, str, str, str], dict[str, str]] = {}
    for row in obligation_rows or []:
        key = tuple(row[column].strip("` ") for column in ("Component", "Chapter", "Facet", "Element"))
        common = dict(zip(("component", "chapter", "facet", "element"), key), disposition=row["Disposition"].strip("` "))
        if key[0] in aggregates:
            findings.append(_finding("an aggregate cannot own a coverage obligation", **common))
        elif key[0] not in by_key:
            findings.append(_finding("obligation names a component outside the registry", **common))
        elif key[1] not in CANONICAL_CHAPTERS:
            findings.append(_finding("obligation names an unknown chapter", **common))
        elif key[2] not in facets:
            findings.append(_finding("obligation names an unknown facet", **common))
        elif common["disposition"] not in DISPOSITIONS:
            findings.append(_finding("unknown disposition", **common))
        elif key not in expected and key not in optional:
            findings.append(_finding("row is not derived from discovery and the facet catalogue", **common))
        else:
            rows_by_key[key] = row
            _check_row(key, row, optional, routes, folders, records, repo_root, docs_root, findings)
    if obligation_rows is not None:
        for key in sorted(set(expected) - set(rows_by_key)):
            folder = folders.get(key[1])
            findings.append(_finding(
                "expected obligation has no row; not yet written is not coverage",
                **dict(zip(("component", "chapter", "facet", "element"), key)),
                expected_home=(folder.relative_to(docs_root).as_posix() + "/") if folder else None,
                disposition="missing",
            ))
    _check_homes(layouts, routes, folders, by_key, expected, rows_by_key, docs_root, findings)

    frontmatter = _inventory_frontmatter(text)
    if frontmatter.get("coverage_schema_version") != COVERAGE_SCHEMA_VERSION:
        findings.append(_finding(f"coverage_schema_version must be {COVERAGE_SCHEMA_VERSION}", expected_home=_INVENTORY.as_posix()))
    used_shapes = {_slug(row["Shape"]) for row in rows_by_key.values()}
    required = _required_inputs(input_paths, routes, used_shapes, layouts, repo_root)
    stale = _check_inputs(frontmatter.get("coverage_inputs"), required, routes, rows_by_key, repo_root, docs_root, findings)
    result.update({
        "rows": len(rows_by_key),
        "layout_decisions": len(layouts),
        "findings": findings,
        "stale_inputs": stale,
        "ok": not findings and not stale,
    })
    return result


def coverage_inputs(
    repo_root: Path, docs_root: Path, facets_path: Path, bindings_path: Path, structure_path: Path, shapes_path: Path,
) -> dict[str, str]:
    """Return the sorted fingerprint map an inventory records for the current inputs."""
    routes, _ = resolve_routing(repo_root, structure_path, shapes_path)
    used_shapes: set[str] = set()
    chapters: list[str] = list(CANONICAL_CHAPTERS)
    inventory = docs_root / _INVENTORY
    if inventory.is_file():
        table = _markdown_table_after(_read(inventory), OBLIGATION_COLUMNS[0], "Coverage obligations")
        if table is not None and "Shape" in table[0]:
            index = table[0].index("Shape")
            used_shapes = {_slug(cells[index]) for cells in table[1] if len(cells) == len(table[0])}
    inputs = {
        "discovery": docs_root / "_evidence" / "_discovery.md",
        "bindings": bindings_path,
        "facets": facets_path,
        "structure": structure_path,
        "shapes": shapes_path,
    }
    required = _required_inputs(inputs, routes, used_shapes, chapters, repo_root)
    root = repo_root.resolve()
    digests = {
        path.resolve().relative_to(root).as_posix(): hashlib.sha256(path.read_bytes()).hexdigest()
        for path in required.values()
        if path.is_file() and path.resolve().is_relative_to(root)
    }
    return dict(sorted(digests.items()))


def _repository_root(docs_root: Path) -> Path:
    resolved = docs_root.resolve()
    return next(
        (parent for parent in (resolved, *resolved.parents) if (parent / ".git").exists()),
        resolved.parent,
    )


def _default_paths(repo_root: Path) -> tuple[Path, Path]:
    return (
        repo_root / ".copilot" / "context" / "10.20-app-documentation" / "10.20-component-facets.md",
        repo_root / ".copilot" / "context" / "10.20-app-documentation" / "10.50-documentation-bindings.md",
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    subparsers = parser.add_subparsers(dest="command", required=True)
    plan_parser = subparsers.add_parser(
        "plan",
        help="map a Git change range, or baseline-to-working-tree changes, to documentation work",
        description=(
            "Map changed paths to dossier records, citing pages, template-stale pages and discovery "
            "triggers. Pages whose template differs only by a patch version are 'mechanical' stamp "
            "refreshes; other template differences are 'rewrite'; --review-scope selects 'review'."
        ),
    )
    plan_parser.add_argument("--base", required=True, help="baseline commit or ref the change range starts from")
    plan_parser.add_argument(
        "--head",
        help=(
            "commit or ref the change range ends at; omit it to compare the baseline with the working "
            "tree (staged, unstaged and untracked files, templates read from disk) and emit "
            "working_tree: true with a dirty_fingerprint of changed files"
        ),
    )
    plan_parser.add_argument(
        "--review-scope",
        action="append",
        default=[],
        metavar="PREFIX",
        help=(
            "documentation-root-relative path prefix whose generated pages are all selected for "
            "in-depth review (action 'review') regardless of stamps; repeatable; '.' or '' selects "
            "the whole documentation root"
        ),
    )
    coverage_parser = subparsers.add_parser(
        "coverage",
        help="check facets, capture slots, chapter routes, layout decisions and placement obligations",
    )
    inputs_parser = subparsers.add_parser(
        "inputs",
        help="print the sorted coverage_inputs fingerprint map for the page inventory frontmatter",
    )
    for target in (coverage_parser, inputs_parser):
        target.add_argument(
            "--structure",
            type=Path,
            help="structure contract with the chapter routing table (default: beside the facet catalogue)",
        )
        target.add_argument(
            "--shapes",
            type=Path,
            help="page-shape catalogue (default: beside the facet catalogue)",
        )
    for target in (plan_parser, coverage_parser, inputs_parser):
        target.add_argument(
            "--repo-root",
            type=Path,
            default=Path.cwd(),
            help="repository root for Git commands and template paths (default: current directory)",
        )
        target.add_argument(
            "--docs-root",
            type=Path,
            required=True,
            help="documentation root holding generated pages and the _evidence/ dossiers",
        )
        target.add_argument(
            "--facets",
            type=Path,
            help="facet catalogue (default: <repo-root>/.copilot/context/10.20-app-documentation/10.20-component-facets.md)",
        )
        target.add_argument(
            "--bindings",
            type=Path,
            help="documentation bindings (default: <repo-root>/.copilot/context/10.20-app-documentation/10.50-documentation-bindings.md)",
        )
    args = parser.parse_args(argv)
    repo_root = args.repo_root.resolve()
    default_facets, default_bindings = _default_paths(repo_root)
    docs_root = args.docs_root.resolve()
    facets_path = (args.facets or default_facets).resolve()
    bindings_path = (args.bindings or default_bindings).resolve()
    if not facets_path.is_file():
        parser.error(f"facet catalogue does not exist: {facets_path}")
    if not bindings_path.is_file():
        parser.error(f"documentation bindings do not exist: {bindings_path}")
    structure_path = (getattr(args, "structure", None) or facets_path.parent / "10.60-documentation-structure.md").resolve()
    shapes_path = (getattr(args, "shapes", None) or facets_path.parent / "20.30-page-shape-catalogue.md").resolve()
    try:
        if args.command == "inputs":
            print(yaml.safe_dump(
                {"coverage_inputs": coverage_inputs(repo_root, docs_root, facets_path, bindings_path, structure_path, shapes_path)},
                sort_keys=False,
            ), end="")
            return 0
        result = (
            build_plan(repo_root, args.base, args.head, docs_root, facets_path, bindings_path, args.review_scope)
            if args.command == "plan"
            else build_coverage(
                docs_root,
                facets_path,
                bindings_path,
                repo_root=repo_root,
                structure_path=structure_path,
                shapes_path=shapes_path,
            )
        )
    except (OSError, ValueError, subprocess.CalledProcessError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2
    print(json.dumps(result, indent=2, sort_keys=True))
    return 0 if args.command == "plan" or result["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
