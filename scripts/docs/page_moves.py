"""Move, retitle and relink documentation pages from a reviewed mapping, and declare their redirects.

A mapping is a YAML file with these keys, all docs-relative:

- ``moved_pages``: ``old.md: new.md`` renames; the same key the navigation hook's ``compare-nav --accepted``
  and its ``page_redirects`` declaration read.
- ``titles``: ``page.md: "Menu label"`` front-matter titles, keyed by the page's path after the moves.
- ``folders``: ``folder: {label: ..., order: ...}`` values written to each folder's ``metadata.yml``.
- ``accepted_differences``: menu differences the owner accepted, as ``compare-nav`` difference ids.

``draft`` derives a first mapping from a hand-maintained MkDocs ``nav:`` for review. ``plan`` is a dry run that
validates the mapping, lists every link it would rewrite, re-resolves all links in the post-move tree, and
reports links the moves would break (blocking) apart from links already broken today (reported only).
``apply`` performs the moves, rewrites links in every page, writes titles and folder metadata, and writes the
redirects file.
"""

from __future__ import annotations

import argparse
from dataclasses import dataclass, field
import importlib.util
import json
from pathlib import Path
import posixpath
import re
import sys
from typing import Any
from urllib.parse import quote, unquote

import yaml


_INLINE_LINK = re.compile(r"(?P<prefix>!?\[(?:[^\[\]]|\[[^\[\]]*\])*\]\()(?P<target><[^>\n]+>|[^)\s]+)(?P<suffix>(?:\s+\"[^\"]*\")?\))")
_REFERENCE_LINK = re.compile(r"^(?P<prefix>[ \t]{0,3}\[[^\]]+\]:[ \t]*)(?P<target><[^>\n]+>|\S+)(?P<suffix>.*)$")
_HTML_LINK = re.compile(r"(?P<prefix>\b(?:href|src)=\")(?P<target>[^\"]+)(?P<suffix>\")")
_SCHEME = re.compile(r"^[a-z][a-z0-9+.-]*:", re.IGNORECASE)
_CAMEL_BOUNDARY = re.compile(r"(?<=[a-z])(?=[A-Z])|(?<=[A-Z0-9])(?=[A-Z][a-z])")
_NUMBER_PREFIX = re.compile(r"^(?P<number>\d+(?:\.\d+)?)[-_\s]")


def _load_sibling(name: str) -> Any:
    path = Path(__file__).with_name(f"{name}.py")
    spec = importlib.util.spec_from_file_location(f"_page_moves_{name}", path)
    if spec is None or spec.loader is None:
        raise FileNotFoundError(f"{path} must sit beside this script")
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


_syntax = _load_sibling("portable_syntax")


@dataclass
class Mapping:
    moved_pages: dict[str, str] = field(default_factory=dict)
    titles: dict[str, str] = field(default_factory=dict)
    folders: dict[str, dict[str, Any]] = field(default_factory=dict)
    accepted_differences: list[str] = field(default_factory=list)


@dataclass(frozen=True)
class LinkIssue:
    page: str
    line: int
    kind: str
    target: str


@dataclass
class MovePlan:
    errors: list[str]
    contents: dict[str, str]
    rewritten_links: list[tuple[str, int, str, str]]
    issues: list[LinkIssue]
    title_edits: list[str]
    folder_edits: list[str]


def _normalize(path: str) -> str:
    return posixpath.normpath(path.replace("\\", "/").lstrip("/"))


def read_mapping(path: Path) -> Mapping:
    data = yaml.safe_load(path.read_text(encoding="utf-8-sig")) or {}
    if not isinstance(data, dict):
        raise ValueError(f"mapping must be a YAML mapping: {path}")
    moved = data.get("moved_pages") or {}
    titles = data.get("titles") or {}
    folders = data.get("folders") or {}
    accepted = data.get("accepted_differences") or []
    if not isinstance(moved, dict) or not all(isinstance(k, str) and isinstance(v, str) for k, v in moved.items()):
        raise ValueError("moved_pages must map old docs-relative pages to new ones")
    if not isinstance(titles, dict) or not all(isinstance(k, str) and isinstance(v, str) and v.strip() for k, v in titles.items()):
        raise ValueError("titles must map docs-relative pages to non-empty titles")
    if not isinstance(folders, dict) or not all(isinstance(k, str) and isinstance(v, dict) for k, v in folders.items()):
        raise ValueError("folders must map docs-relative folders to metadata mappings")
    for folder, values in folders.items():
        unknown = set(values) - {"label", "order"}
        if unknown:
            raise ValueError(f"folders.{folder} has unknown key(s): {', '.join(sorted(unknown))}")
        order = values.get("order")
        if "order" in values:
            if isinstance(order, bool):
                raise ValueError(f"folders.{folder}.order must be a number")
            if isinstance(order, str):
                if not re.fullmatch(r"\d+(?:\.\d+)?", order):
                    raise ValueError(f"folders.{folder}.order must be a number")
            elif not isinstance(order, (int, float)):
                raise ValueError(f"folders.{folder}.order must be a number")
    if not isinstance(accepted, list) or not all(isinstance(item, str) for item in accepted):
        raise ValueError("accepted_differences must be a list of difference ids")
    return Mapping(
        {_normalize(k): _normalize(v) for k, v in moved.items()},
        {_normalize(k): v.strip() for k, v in titles.items()},
        {_normalize(k): dict(v) for k, v in folders.items()},
        list(accepted),
    )


def _tree(docs_dir: Path) -> tuple[set[str], set[str]]:
    files = {path.relative_to(docs_dir).as_posix() for path in docs_dir.rglob("*") if path.is_file()}
    folders = {path.relative_to(docs_dir).as_posix() for path in docs_dir.rglob("*") if path.is_dir()}
    return files, folders | {"."}


def _split_target(target: str) -> tuple[str, str, bool]:
    bracketed = target.startswith("<") and target.endswith(">")
    raw = target[1:-1] if bracketed else target
    cut = min((index for index in (raw.find("#"), raw.find("?")) if index >= 0), default=len(raw))
    return raw[:cut], raw[cut:], bracketed


def _rewrite_page_links(
    text: str,
    old_uri: str,
    new_uri: str,
    moved: dict[str, str],
    files: set[str],
    folders: set[str],
) -> tuple[str, list[tuple[int, str, str]], list[LinkIssue]]:
    """Rewrite one page's relative links for its new location and its targets' new locations."""
    old_dir = posixpath.dirname(old_uri) or "."
    new_dir = posixpath.dirname(new_uri) or "."
    lower_files = {item.casefold() for item in files}
    rewrites: list[tuple[int, str, str]] = []
    issues: list[LinkIssue] = []
    regions = _syntax._Regions(front_matter=True)
    output: list[str] = []

    for number, line in enumerate(text.split("\n"), start=1):
        if not regions.is_prose(line):
            output.append(line)
            continue

        def replace(match: re.Match[str]) -> str:
            target = match.group("target")
            path, rest, bracketed = _split_target(target)
            if not path or _SCHEME.match(path) or path.startswith("/"):
                return match.group(0)
            resolved = posixpath.normpath(posixpath.join(old_dir, unquote(path)))
            if resolved == ".." or resolved.startswith("../"):
                issues.append(LinkIssue(old_uri, number, "outside-root", target))
                return match.group(0)
            if resolved not in files and resolved not in folders:
                kind = "case-mismatch" if resolved.casefold() in lower_files else "already-broken"
                issues.append(LinkIssue(old_uri, number, kind, target))
                return match.group(0)
            new_target = moved.get(resolved, resolved)
            if new_target == resolved and new_dir == old_dir:
                return match.group(0)
            relative = posixpath.relpath(new_target, new_dir)
            if path.endswith("/") and not relative.endswith("/"):
                relative += "/"
            if path.startswith("./") and not relative.startswith("."):
                relative = f"./{relative}"
            encoded = relative if bracketed else quote(relative, safe="/:@!$&'()*+,;=-._~")
            replacement = f"<{encoded}{rest}>" if bracketed else f"{encoded}{rest}"
            if replacement == target:
                return match.group(0)
            rewrites.append((number, target, replacement))
            return f"{match.group('prefix')}{replacement}{match.group('suffix')}"

        code_spans = [(span.start(), span.end()) for span in _syntax._CODE_SPAN.finditer(line)]
        found = [
            match
            for pattern in ((_REFERENCE_LINK,) if _REFERENCE_LINK.match(line) else (_INLINE_LINK, _HTML_LINK))
            for match in pattern.finditer(line)
            if not any(start <= match.start() < end for start, end in code_spans)
        ]
        pieces: list[str] = []
        position = 0
        for match in sorted(found, key=lambda item: item.start()):
            if match.start() < position:
                continue
            pieces.append(line[position : match.start()])
            pieces.append(replace(match))
            position = match.end()
        pieces.append(line[position:])
        output.append("".join(pieces))
    return "\n".join(output), rewrites, issues


def _set_title(text: str, title: str) -> str:
    value = json.dumps(title, ensure_ascii=False)
    if text.startswith("---\n"):
        end = text.find("\n---", 4)
        if end >= 0:
            header = text[4:end]
            if re.search(r"^title:.*$", header, re.MULTILINE):
                header = re.sub(r"^title:.*$", lambda _: f"title: {value}", header, count=1, flags=re.MULTILINE)
            else:
                header = f"title: {value}\n{header}" if header else f"title: {value}"
            return f"---\n{header}{text[end:]}"
    return f"---\ntitle: {value}\n---\n{text}"


def _current_title(text: str) -> str | None:
    if text.startswith("---\n"):
        end = text.find("\n---", 4)
        if end >= 0:
            data = yaml.safe_load(text[4:end]) or {}
            if isinstance(data, dict) and isinstance(data.get("title"), str) and data["title"].strip():
                return data["title"].strip()
            text = text[end + 4 :]
    heading = re.search(r"^#\s+(?P<title>.+?)\s*$", text, re.MULTILINE)
    return heading.group("title").strip() if heading else None


def _folder_metadata_text(existing: str | None, values: dict[str, Any]) -> str:
    data = yaml.safe_load(existing) if existing else {}
    data = dict(data) if isinstance(data, dict) else {}
    data.update(values)
    return yaml.safe_dump(data, sort_keys=False, allow_unicode=True)


def _page_number(name: str) -> float | None:
    match = _NUMBER_PREFIX.match(name)
    return float(match.group("number")) if match else None


def plan_moves(docs_dir: Path, mapping: Mapping) -> MovePlan:
    files, folders = _tree(docs_dir)
    errors: list[str] = []
    moved = mapping.moved_pages
    targets = list(moved.values())
    for old, new in moved.items():
        if old not in files:
            errors.append(f"moved_pages: {old} does not exist")
        if not new.endswith(".md"):
            errors.append(f"moved_pages: {new} is not a Markdown page")
        if new in files and new not in moved:
            errors.append(f"moved_pages: {old} -> {new} would overwrite an existing page")
        if targets.count(new) > 1:
            errors.append(f"moved_pages: {new} is the target of more than one page")
    new_files = (files - set(moved)) | set(moved.values())
    for page in mapping.titles:
        if page not in new_files:
            errors.append(f"titles: {page} is not a page after the moves")
    for folder, values in mapping.folders.items():
        if folder not in folders:
            errors.append(f"folders: {folder} is not an existing folder; folder names stay unchanged")
            continue
        order = values.get("order")
        if order is None:
            continue
        parent = posixpath.dirname(folder) or "."
        siblings = [item for item in new_files if (posixpath.dirname(item) or ".") == parent]
        if any(_page_number(posixpath.basename(item)) == float(order) for item in siblings):
            errors.append(f"folders: {folder} order {order} repeats a sibling page number")
        clashes = [
            other for other, other_values in mapping.folders.items()
            if other != folder and (posixpath.dirname(other) or ".") == parent and other_values.get("order") == order
        ]
        if clashes:
            errors.append(f"folders: {folder} order {order} repeats sibling folder {clashes[0]}")

    contents: dict[str, str] = {}
    rewritten: list[tuple[str, int, str, str]] = []
    issues: list[LinkIssue] = []
    title_edits: list[str] = []
    for old_uri in sorted(item for item in files if item.casefold().endswith(".md")):
        new_uri = moved.get(old_uri, old_uri)
        text, _, _ = _syntax._read(docs_dir / old_uri)
        updated, rewrites, page_issues = _rewrite_page_links(text, old_uri, new_uri, moved, files, folders)
        rewritten.extend((old_uri, number, before, after) for number, before, after in rewrites)
        issues.extend(page_issues)
        title = mapping.titles.get(new_uri)
        if title is not None and _current_title(updated) != title:
            updated = _set_title(updated, title)
            title_edits.append(new_uri)
        if updated != text or new_uri != old_uri:
            contents[old_uri] = updated

    folder_edits = sorted(mapping.folders)

    # Re-resolve every link in the post-move tree: a break that was not there before the moves is the mapping's fault.
    before = {(moved.get(item.page, item.page), item.target) for item in issues if item.kind in {"already-broken", "case-mismatch"}}
    rewritten_targets = {(moved.get(page, page), after): before_target for page, _, before_target, after in rewritten}
    new_folders = folders | {posixpath.dirname(item) or "." for item in new_files}
    for old_uri in sorted(item for item in files if item.casefold().endswith(".md")):
        new_uri = moved.get(old_uri, old_uri)
        text = contents.get(old_uri)
        if text is None:
            text, _, _ = _syntax._read(docs_dir / old_uri)
        _, _, after_issues = _rewrite_page_links(text, new_uri, new_uri, {}, new_files, new_folders)
        for item in after_issues:
            if item.kind == "outside-root":
                continue
            original = rewritten_targets.get((new_uri, item.target), item.target)
            if (new_uri, original) not in before:
                issues.append(LinkIssue(new_uri, item.line, "move-broken", item.target))
    return MovePlan(errors, contents, rewritten, issues, title_edits, folder_edits)


def apply_moves(docs_dir: Path, mapping: Mapping, plan: MovePlan) -> None:
    pending = []
    for old_uri, text in plan.contents.items():
        _, newline, bom = _syntax._read(docs_dir / old_uri)
        pending.append((docs_dir / old_uri, docs_dir / mapping.moved_pages.get(old_uri, old_uri), text, newline, bom))
    for source, target, text, newline, bom in pending:
        target.parent.mkdir(parents=True, exist_ok=True)
        if target != source:
            source.unlink()
        _syntax._write(target, text, newline, bom)
    for folder, values in mapping.folders.items():
        metadata = docs_dir / folder / "metadata.yml"
        existing = metadata.read_text(encoding="utf-8-sig") if metadata.is_file() else None
        metadata.write_text(_folder_metadata_text(existing, values), encoding="utf-8")


def write_redirects(path: Path, moved: dict[str, str]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    existing: dict[str, str] = {}
    if path.is_file():
        data = yaml.safe_load(path.read_text(encoding="utf-8-sig")) or {}
        if not isinstance(data, dict):
            raise ValueError(f"redirect register must be a YAML mapping: {path}")
        existing_pages = data.get("moved_pages") or {}
        if not isinstance(existing_pages, dict) or not all(
            isinstance(old, str) and isinstance(new, str)
            for old, new in existing_pages.items()
        ):
            raise ValueError(f"redirect register moved_pages must map paths to paths: {path}")
        existing = {
            old: moved.get(destination, destination)
            for old, destination in existing_pages.items()
        }
    existing.update(moved)
    body = yaml.safe_dump({"moved_pages": existing}, sort_keys=False, allow_unicode=True)
    path.write_text(
        f"# Maintained by page_moves.py apply, which merges each mapping into this register.\n{body}",
        encoding="utf-8",
    )


def _kebab(stem: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", _CAMEL_BOUNDARY.sub("-", stem).lower()).strip("-")


def _format_order(value: float) -> int | float:
    return int(value) if float(value).is_integer() else round(value, 2)


def draft_mapping(hand_nav: list[Any], docs_dir: Path) -> tuple[dict[str, Any], list[str]]:
    """Derive a reviewable mapping that makes the generated menu follow a hand nav's order and labels."""
    moved: dict[str, str] = {}
    titles: dict[str, str] = {}
    folders: dict[str, dict[str, Any]] = {}
    notes: list[str] = []
    files, existing_folders = _tree(docs_dir)

    def pages_of(entries: list[Any]) -> list[str]:
        found: list[str] = []
        for entry in entries:
            _, target = _entry(entry)
            if isinstance(target, list):
                found.extend(pages_of(target))
            elif isinstance(target, str) and not _SCHEME.match(target):
                found.append(_normalize(target))
        return found

    def folder_pages(folder: str) -> list[str]:
        return [item for item in files if item.casefold().endswith(".md") and (posixpath.dirname(item) or ".") == folder]

    def common_folder(entries: list[Any]) -> str:
        sources = pages_of(entries)
        if not sources:
            return "."
        return posixpath.commonpath([posixpath.dirname(item) or "." for item in sources]) or "."

    def walk(entries: list[Any], folder: str, trail: str) -> None:
        # Items of this folder in hand order: ("page", label, source) or ("folder", label, path, children).
        items: list[tuple[Any, ...]] = []
        for entry in entries:
            label, target = _entry(entry)
            if isinstance(target, list):
                child_folder = common_folder(target)
                if child_folder == folder or not child_folder.startswith("" if folder == "." else f"{folder}/"):
                    notes.append(f"{trail} > {label}: its pages share no folder below {folder}; group kept inline")
                    items.extend(("inline", label, child) for child in target)
                    continue
                if posixpath.dirname(child_folder) != ("" if folder == "." else folder):
                    notes.append(f"{trail} > {label}: section folder {child_folder} is not a direct child of {folder}")
                items.append(("folder", label, child_folder, target))
            elif isinstance(target, str) and not _SCHEME.match(target):
                source = _normalize(target)
                page_folder = posixpath.dirname(source) or "."
                if page_folder == folder:
                    items.append(("page", label, source))
                elif posixpath.dirname(page_folder) == ("" if folder == "." else folder) and len(folder_pages(page_folder)) == 1:
                    items.append(("single", label, page_folder, source))
                else:
                    notes.append(f"{trail} > {label}: page {source} sits outside its section folder {folder}")

        flattened: list[tuple[Any, ...]] = []
        for item in items:
            if item[0] == "inline":
                inner_label, inner_target = _entry(item[2])
                if isinstance(inner_target, list):
                    flattened.append(("folder", inner_label, common_folder(inner_target), inner_target))
                else:
                    source = _normalize(inner_target)
                    page_folder = posixpath.dirname(source) or "."
                    if page_folder == folder:
                        flattened.append(("page", inner_label, source))
                    else:
                        flattened.append(("single", inner_label, page_folder, source))
            else:
                flattened.append(item)

        number = 0
        pending_folders = 0
        page_seen = False
        for position, item in enumerate(flattened):
            kind = item[0]
            if kind == "page":
                label, source = item[1], item[2]
                name = posixpath.basename(source)
                if source == "index.md":
                    continue
                stem = _kebab(Path(name).stem)
                if folder != "." and not page_seen and stem == "overview":
                    new_name = "00-overview.md"
                else:
                    number += 1
                    new_name = f"{number:02d}-{stem}.md"
                page_seen = True
                pending_folders = 0
                new_source = posixpath.join(posixpath.dirname(source), new_name) if folder != "." else new_name
                if new_source != source:
                    moved[source] = new_source
                current = _current_title((docs_dir / source).read_text(encoding="utf-8-sig")) if (docs_dir / source).is_file() else None
                if label and label != current:
                    titles[new_source] = label
            else:
                label, path = item[1], item[2]
                later_pages = any(other[0] == "page" and other[2] != "index.md" for other in flattened[position + 1 :])
                pending_folders += 1
                run = pending_folders
                for other in flattened[position + 1 :]:
                    if other[0] == "page":
                        break
                    run += 1
                order = number + pending_folders / (run + 1) if later_pages else number + pending_folders
                values: dict[str, Any] = {"order": _format_order(order)}
                if label:
                    values["label"] = label
                if path not in existing_folders:
                    notes.append(f"{trail} > {label}: folder {path} does not exist")
                folders[path] = {key: values[key] for key in ("label", "order") if key in values}
                if kind == "folder":
                    walk(item[3], path, f"{trail} > {label}")

    walk(hand_nav, ".", "(top level)")
    nav_pages = set(pages_of(hand_nav))
    for item in sorted(files):
        if item.casefold().endswith(".md") and item not in nav_pages:
            notes.append(f"{item}: not in the hand nav; left in place")
    return (
        {
            "moved_pages": moved,
            "titles": titles,
            "folders": folders,
            "accepted_differences": [],
        },
        notes,
    )


def _entry(entry: Any) -> tuple[str | None, Any]:
    if isinstance(entry, dict) and len(entry) == 1:
        label, target = next(iter(entry.items()))
        return (str(label) if label is not None else None), target
    return None, entry


def _load_hand_nav(config_file: Path, hand_nav_file: Path | None) -> tuple[list[Any], Path]:
    hook = _load_sibling("mkdocs_smartdocs_nav")
    config = yaml.load(config_file.read_text(encoding="utf-8-sig"), Loader=hook._ConfigCheckLoader)
    docs_dir = Path(config.get("docs_dir", "docs"))
    if not docs_dir.is_absolute():
        docs_dir = (config_file.parent / docs_dir).resolve()
    source = config
    if hand_nav_file is not None:
        source = yaml.load(hand_nav_file.read_text(encoding="utf-8-sig"), Loader=hook._ConfigCheckLoader)
    nav = source.get("nav") if isinstance(source, dict) else source
    if not isinstance(nav, list) or not nav:
        raise ValueError("no hand nav: pass --hand-nav or a configuration that still has nav:")
    return nav, docs_dir


def _build_cli_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Move, retitle and relink pages from a reviewed mapping.")
    commands = parser.add_subparsers(dest="command", required=True)

    draft = commands.add_parser("draft", help="derive a mapping for review from a hand-maintained nav")
    draft.add_argument("--config-file", type=Path, required=True, help="the repository's mkdocs.yml")
    draft.add_argument("--hand-nav", type=Path, help="saved hand nav; defaults to the configuration's nav:")
    draft.add_argument("--output", type=Path, help="write the draft here instead of printing it")

    for name, help_text in (("plan", "dry run: validate the mapping and report link rewrites and broken links"),
                            ("apply", "move pages, rewrite links, write titles, folder metadata and redirects")):
        command = commands.add_parser(name, help=help_text)
        command.add_argument("--mapping", type=Path, required=True)
        command.add_argument("--docs-dir", type=Path, required=True)
        command.add_argument("--format", choices=("text", "json"), default="text")
        if name == "apply":
            command.add_argument("--redirects-file", type=Path, required=True, help="moved_pages file the hook declares")
    return parser


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if callable(reconfigure):
            reconfigure(encoding="utf-8", errors="backslashreplace")
    args = _build_cli_parser().parse_args(argv)
    try:
        if args.command == "draft":
            nav, docs_dir = _load_hand_nav(args.config_file.resolve(), args.hand_nav.resolve() if args.hand_nav else None)
            draft, notes = draft_mapping(nav, docs_dir)
            text = yaml.safe_dump(draft, sort_keys=False, allow_unicode=True, width=200)
            notes_text = "".join(f"# NOTE {note}\n" for note in notes)
            if args.output:
                args.output.parent.mkdir(parents=True, exist_ok=True)
                args.output.write_text(notes_text + text, encoding="utf-8")
                print(f"draft: {len(draft['moved_pages'])} move(s), {len(draft['titles'])} title(s), "
                      f"{len(draft['folders'])} folder(s), {len(notes)} note(s) -> {args.output}")
            else:
                print(notes_text + text, end="")
            return 0

        docs_dir = args.docs_dir.resolve()
        if not docs_dir.is_dir():
            raise FileNotFoundError(f"{docs_dir}: documentation root does not exist")
        mapping = read_mapping(args.mapping.resolve())
        plan = plan_moves(docs_dir, mapping)
    except (OSError, ValueError, yaml.YAMLError) as exc:
        print(f"ERROR [input] {exc}", file=sys.stderr)
        return 2

    broken = [item for item in plan.issues if item.kind in {"already-broken", "case-mismatch"}]
    move_broken = [item for item in plan.issues if item.kind == "move-broken"]
    outside = [item for item in plan.issues if item.kind == "outside-root"]
    applied = args.command == "apply" and not plan.errors and not move_broken
    if applied:
        apply_moves(docs_dir, mapping, plan)
        write_redirects(args.redirects_file.resolve(), mapping.moved_pages)

    if args.format == "json":
        print(json.dumps({
            "mode": args.command,
            "applied": applied,
            "errors": plan.errors,
            "moves": len(mapping.moved_pages),
            "titles": plan.title_edits,
            "folders": plan.folder_edits,
            "rewritten_links": [{"page": p, "line": n, "from": a, "to": b} for p, n, a, b in plan.rewritten_links],
            "issues": [item.__dict__ for item in plan.issues],
        }, indent=2, ensure_ascii=False))
    else:
        for error in plan.errors:
            print(f"ERROR {error}")
        for page, number, before, after in plan.rewritten_links:
            print(f"RELINK {page}:{number}: {before} -> {after}")
        for item in plan.issues:
            print(f"{item.kind.upper()} {item.page}:{item.line}: {item.target}")
        print(
            f"Summary ({'applied' if applied else args.command if args.command == 'plan' else 'not applied'}): "
            f"{len(mapping.moved_pages)} move(s), {len(plan.title_edits)} title(s), {len(plan.folder_edits)} folder(s), "
            f"{len(plan.rewritten_links)} link rewrite(s); {len(plan.errors)} error(s), "
            f"{len(move_broken)} link(s) broken by the moves, {len(broken)} already-broken link(s), "
            f"{len(outside)} outside-root link(s)."
        )
    return 1 if plan.errors or move_broken else 0


if __name__ == "__main__":
    raise SystemExit(main())
