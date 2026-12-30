"""Manage document-specific metadata companions."""

from __future__ import annotations

import argparse
import base64
from contextlib import contextmanager
from collections import defaultdict
from dataclasses import dataclass
from datetime import date
import json
import hashlib
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import uuid
from pathlib import PurePosixPath
from typing import Any

from repository_metadata import repository_relative_path, repository_root


REPOSITORY_ROOT = repository_root(__file__)
FAMILY_ROOT_KEYS = {
    "agents": "agents",
    "context": "context",
    "instructions": "instructions",
    "prompt-snippets": "prompt_snippets",
    "prompts": "prompts",
    "skills": "skills",
    "templates": "templates",
}
UUID_PATTERN = re.compile(
    r"^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$"
)
METADATA_KEY_PATTERN = re.compile(
    r"^(?P<indent>[ \t]*)(?P<comment>\#[ \t]*)?"
    r"(?P<key>[A-Za-z_][A-Za-z0-9_-]*)[ \t]*:[ \t]*(?P<value>.*?)"
    r"[ \t]*(?:\r?\n)?$"
)
HTML_METADATA_BLOCK = re.compile(
    r"(?ms)^[ \t]*<!--[ \t]*\r?\n(?P<body>.*?)^[ \t]*-->[ \t]*\r?$"
)
CODE_FENCE = re.compile(r"^[ \t]*(?P<fence>`{3,}|~{3,})")


@dataclass(frozen=True)
class MetadataRecord:
    path: str
    document_id: str
    companion: bool
    document_path: str | None = None


@dataclass(frozen=True)
class MigrationItem:
    changelog: Path
    document: Path | None
    companion: Path | None
    placement: str
    conflict: str | None = None


def _configured_roots(root: Path) -> dict[str, Any]:
    roots = {
        name: repository_relative_path(name, root)
        for name in (
            "github",
            "context",
            "instructions",
            "metadata",
            "changelogs",
        )
    }
    roots["families"] = {
        family: repository_relative_path(key, root)
        for family, key in FAMILY_ROOT_KEYS.items()
    }
    return roots


def _relative(path: Path, root: Path) -> str:
    resolved_root = root.resolve(strict=False)
    candidate = path if path.is_absolute() else resolved_root / path
    return candidate.resolve(strict=False).relative_to(resolved_root).as_posix()


def derive_companion_path(
    document_path: str | Path, root: Path = REPOSITORY_ROOT
) -> str:
    """Return the repository-relative companion path for a document."""
    metadata_root = _configured_roots(root)["metadata"]
    path = PurePosixPath(str(document_path).replace("\\", "/"))
    parts = list(path.parts)
    if path.is_absolute() or not parts or ".." in parts or ":" in str(path):
        raise ValueError(f"document path must be repository-relative: {document_path}")
    parts[0] = parts[0].removeprefix(".")
    if not parts[0]:
        raise ValueError(f"document path has no first directory: {document_path}")
    name = parts[-1]
    parts[-1] = name[:-3] + ".metadata.md" if name.endswith(".md") else name + ".metadata.md"
    return (metadata_root / Path(*parts)).as_posix()


def companion_path(
    document_path: str | Path, root: Path = REPOSITORY_ROOT
) -> str:
    """Import-compatible alias for the path derivation helper."""
    return derive_companion_path(document_path, root)

def _read_text(path: Path) -> tuple[str, bool]:
    data = path.read_bytes()
    has_bom = data.startswith(b"\xef\xbb\xbf")
    return data.decode("utf-8-sig"), has_bom


def _write_text(path: Path, text: str, has_bom: bool = False) -> None:
    data = text.encode("utf-8")
    if has_bom:
        data = b"\xef\xbb\xbf" + data
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists():
        with path.open("r+b") as stream:
            stream.write(data)
            stream.truncate()
    else:
        path.write_bytes(data)


def _contained(root: Path, relative: str) -> Path:
    path = Path(relative)
    if path.is_absolute() or ".." in path.parts or ":" in relative:
        raise ValueError(f"external metadata path: {relative}")
    candidate = root / path
    candidate.resolve().relative_to(root.resolve())
    for parent in (candidate, *candidate.parents):
        if parent == root:
            break
        if parent.is_symlink() or (hasattr(parent, "is_junction") and parent.is_junction()):
            raise ValueError(f"linked metadata path: {relative}")
    return candidate


def _snapshot(path: Path) -> str | None:
    return base64.b64encode(path.read_bytes()).decode("ascii") if path.exists() else None


def _atomic_bytes(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(f".{path.name}.{uuid.uuid4().hex}.tmp")
    try:
        with temporary.open("xb") as stream:
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        if path.exists():
            shutil.copymode(path, temporary)
        os.replace(temporary, path)
    finally:
        if temporary.exists():
            temporary.unlink()


def _state_directory(root: Path) -> Path:
    result = subprocess.run(
        ["git", "rev-parse", "--git-path", "doc-metadata"], cwd=root,
        capture_output=True, text=True, check=True,
    )
    path = Path(result.stdout.strip())
    return path if path.is_absolute() else root / path


def _remember_pairs(state: Path, pairs: dict[str, list[str]]) -> None:
    path = state / "pairs.json"
    known = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
    known.update(pairs)
    _atomic_bytes(path, json.dumps(known, indent=2).encode("utf-8"))


@contextmanager
def _metadata_lock(root: Path):
    state = _state_directory(root)
    state.mkdir(parents=True, exist_ok=True)
    lock = state / "writer.lock"
    try:
        stream = lock.open("x", encoding="ascii")
    except FileExistsError as error:
        raise RuntimeError(f"metadata writer lock exists: {lock}; verify its owner before removal") from error
    try:
        with stream:
            stream.write(str(os.getpid()))
            stream.flush()
            yield state
    finally:
        lock.unlink()


def _recover_transaction(root: Path, state: Path) -> None:
    journal = state / "pending.json"
    if not journal.exists():
        return
    transaction = json.loads(journal.read_text(encoding="utf-8"))
    if (not isinstance(transaction, dict) or set(transaction) != {"operations", "guards"}
            or not isinstance(transaction["operations"], list)
            or not isinstance(transaction["guards"], dict)):
        raise ValueError(f"invalid recovery journal: {journal}; retained for inspection")
    operations = transaction["operations"]
    for operation in operations:
        if (not isinstance(operation, dict) or set(operation) != {"path", "before", "after"}
                or not isinstance(operation["path"], str)
                or any(value is not None and not isinstance(value, str)
                       for value in (operation["before"], operation["after"]))):
            raise ValueError(f"invalid recovery operation: {journal}; retained for inspection")
    for relative, expected in transaction["guards"].items():
        if _snapshot(_contained(root, relative)) != expected:
            raise RuntimeError(f"concurrent mutation of guarded source: {relative}; journal retained at {journal}")
    paths = {}
    expected = {}
    for operation in operations:
        key = os.path.normcase(str(_contained(root, operation["path"])))
        paths[key] = operation["path"]
        expected.setdefault(key, operation["before"])
    states = [expected.copy()]
    for operation in operations:
        key = os.path.normcase(str(_contained(root, operation["path"])))
        expected[key] = operation["after"]
        states.append(expected.copy())
    current = {key: _snapshot(_contained(root, relative)) for key, relative in paths.items()}
    prefix = next((index for index in range(len(states) - 1, -1, -1)
                   if states[index] == current), None)
    if prefix is None:
        affected = ", ".join(paths.values())
        raise RuntimeError(f"concurrent mutation: {affected}; journal retained at {journal}")
    for operation in operations[prefix:]:
        path = _contained(root, operation["path"])
        current = _snapshot(path)
        if current != operation["before"]:
            raise RuntimeError(f"concurrent mutation: {operation['path']}; journal retained")
        for relative, expected in transaction["guards"].items():
            if _snapshot(_contained(root, relative)) != expected:
                raise RuntimeError(f"concurrent mutation of guarded source: {relative}; journal retained")
        if operation["after"] is None:
            path.unlink()
        else:
            _atomic_bytes(path, base64.b64decode(operation["after"], validate=True))
    for key, expected in states[-1].items():
        if _snapshot(_contained(root, paths[key])) != expected:
            raise RuntimeError(f"post-write mutation: {paths[key]}; journal retained")
    for relative, expected in transaction["guards"].items():
        if _snapshot(_contained(root, relative)) != expected:
            raise RuntimeError(f"post-write mutation of guarded source: {relative}; journal retained")
    journal.unlink()


def _transaction(
    root: Path, state: Path, changes: list[tuple[str, str | None, str | None]],
    guards: dict[str, str | None] | None = None,
) -> None:
    operations = [{"path": path, "before": before, "after": after}
                  for path, before, after in changes]
    seen = set()
    for operation in operations:
        key = os.path.normcase(str(_contained(root, operation["path"])))
        if key not in seen and _snapshot(_contained(root, operation["path"])) != operation["before"]:
            raise RuntimeError(f"stale manifest input: {operation['path']}")
        seen.add(key)
    journal = state / "pending.json"
    if journal.exists():
        raise RuntimeError(f"pending transaction must be recovered first: {journal}")
    _atomic_bytes(journal, json.dumps({"operations": operations, "guards": guards or {}}, indent=2).encode("utf-8"))
    _recover_transaction(root, state)


def _lines_with_metadata(text: str) -> list[tuple[int, int]]:
    lines = text.splitlines(keepends=True)
    spans: list[tuple[int, int]] = []
    if lines and lines[0].lstrip("\ufeff").strip() == "---":
        for end in range(1, len(lines)):
            if lines[end].strip() == "---":
                spans.append((1, end))
                break

    fenced_lines: set[int] = set()
    fence_character = None
    fence_length = 0
    for index, line in enumerate(lines):
        marker = CODE_FENCE.match(line)
        if fence_character is None:
            if marker:
                fence_character = marker.group("fence")[0]
                fence_length = len(marker.group("fence"))
                fenced_lines.add(index)
        else:
            fenced_lines.add(index)
            if marker:
                candidate = marker.group("fence")
                if candidate[0] == fence_character and len(candidate) >= fence_length:
                    fence_character = None
                    fence_length = 0

    for match in HTML_METADATA_BLOCK.finditer(text):
        body = match.group("body")
        opening_line = len(text[: match.start()].splitlines())
        if opening_line in fenced_lines:
            continue
        if not re.search(
            r"(?m)^[ \t]*(?:\#[ \t]*)?[A-Za-z_][A-Za-z0-9_-]*_metadata[ \t]*:",
            body,
        ):
            continue
        start_line = len(text[: match.start("body")].splitlines())
        body_lines = body.splitlines(keepends=True)
        spans.append((start_line, start_line + len(body_lines)))
    for index, line in enumerate(lines):
        if index in fenced_lines or not re.match(
            r"^[ \t]*\#[ \t]*[A-Za-z_][A-Za-z0-9_-]*_metadata[ \t]*:", line
        ):
            continue
        end = index + 1
        while end < len(lines) and (
            not lines[end].strip() or re.match(r"^[ \t]*\#", lines[end])
        ):
            end += 1
        spans.append((index, end))
    return spans


def _metadata_entries(text: str) -> list[tuple[int, re.Match[str]]]:
    lines = text.splitlines(keepends=True)
    entries: list[tuple[int, re.Match[str]]] = []
    for start, end in _lines_with_metadata(text):
        for index in range(start, min(end, len(lines))):
            match = METADATA_KEY_PATTERN.match(lines[index])
            if match:
                entries.append((index, match))
    return entries


def _key_values(text: str, key: str) -> list[str]:
    return [
        match.group("value").strip().strip("\"'")
        for _, match in _metadata_entries(text)
        if match.group("key") == key
    ]


def _replace_key(text: str, source: str, target: str, value: str) -> tuple[str, int]:
    lines = text.splitlines(keepends=True)
    matches = [
        (index, match)
        for index, match in _metadata_entries(text)
        if match.group("key") == source
    ]
    if len(matches) != 1:
        raise ValueError(f"expected one {source} metadata field, found {len(matches)}")
    index, match = matches[0]
    prefix = match.group("indent") + (match.group("comment") or "")
    ending = "\r\n" if lines[index].endswith("\r\n") else "\n" if lines[index].endswith("\n") else ""
    lines[index] = f'{prefix}{target}: "{value}"{ending}'
    return "".join(lines), index


def _insert_document_id(
    text: str,
    document_id: str,
    document_path: str,
    root: Path = REPOSITORY_ROOT,
) -> tuple[str, str]:
    fields = _key_values(text, "changelog")
    if fields:
        return _replace_key(text, "changelog", "document_id", document_id)[0], "pointer"

    lines = text.splitlines(keepends=True)
    for start, end in reversed(_lines_with_metadata(text)):
        block_name = None
        for index in range(start, min(end, len(lines))):
            match = METADATA_KEY_PATTERN.match(lines[index])
            if match and match.group("key").endswith("_metadata"):
                block_name = match.group("key")
                comment_prefix = match.group("comment") or ""
                break
        if block_name:
            indent = "  "
            ending = "\r\n" if any(line.endswith("\r\n") for line in lines) else "\n"
            lines.insert(
                end,
                f'{comment_prefix}{indent}document_id: "{document_id}"{ending}',
            )
            return "".join(lines), "closing"

    ending = "\r\n" if any(line.endswith("\r\n") for line in lines) else "\n"
    if lines and not lines[-1].endswith(("\n", "\r")):
        lines[-1] += ending
    if document_path.casefold().endswith(".ps1"):
        lines.extend([
            f"# script_metadata:{ending}",
            f'#   document_id: "{document_id}"{ending}',
        ])
        return "".join(lines), "new"
    family = _metadata_family(document_path, root)
    lines.extend(
        [
            f"<!--{ending}",
            f"{family}:{ending}",
            f'  document_id: "{document_id}"{ending}',
            f"-->{ending}",
        ]
    )
    return "".join(lines), "new"


def _metadata_family(document_path: str, root: Path = REPOSITORY_ROOT) -> str:
    configured = _configured_roots(root)
    path = document_path.replace("\\", "/")
    metadata_families = {
        "context": "context_metadata",
        "instructions": "instruction_metadata",
        "prompt-snippets": "snippet_metadata",
        "agents": "agent_metadata",
        "templates": "template_metadata",
        "prompts": "prompt_metadata",
        "skills": "skill_metadata",
    }
    for family, metadata_type in metadata_families.items():
        directory = configured["families"].get(family)
        if directory is not None and path.startswith(directory.as_posix().rstrip("/") + "/"):
            return metadata_type
    raise ValueError(f"no metadata family is defined for {document_path}")


def _closing_body(text: str) -> str:
    lines = text.splitlines(keepends=True)
    spans = _lines_with_metadata(text)
    for start, end in reversed(spans):
        if start == 1 and lines and lines[0].lstrip("\ufeff").strip() == "---":
            continue
        body = "".join(lines[start:end])
        if re.search(
            r"(?m)^[ \t]*(?:\#[ \t]*)?[A-Za-z_][A-Za-z0-9_-]*_metadata[ \t]*:",
            body,
        ):
            return body
    return ""


def _field_from_text(text: str, key: str) -> str | None:
    for _, match in _metadata_entries(text):
        if match.group("key") == key:
            return match.group("value").strip().strip("\"'")
    return None


def _frontmatter_body(text: str) -> str:
    lines = text.splitlines(keepends=True)
    if not lines or lines[0].lstrip("\ufeff").strip() != "---":
        raise ValueError("changelog has no top frontmatter")
    for index in range(1, len(lines)):
        if lines[index].strip() == "---":
            return "".join(lines[index + 1 :])
    raise ValueError("changelog frontmatter is not closed")


def _frontmatter_value(text: str, key: str) -> str | None:
    lines = text.splitlines()
    if not lines or lines[0].lstrip("\ufeff").strip() != "---":
        return None
    for line in lines[1:]:
        if line.strip() == "---":
            break
        match = METADATA_KEY_PATTERN.match(line)
        if match and match.group("key") == key:
            return match.group("value").strip().strip("\"'")
    return None


def _source_document_for_changelog(
    changelog: Path, root: Path = REPOSITORY_ROOT
) -> Path:
    configured = _configured_roots(root)
    changelog_root = configured["changelogs"]
    parts = changelog.parts
    if len(parts) < len(changelog_root.parts) + 2 or parts[: len(changelog_root.parts)] != changelog_root.parts:
        raise ValueError(f"unexpected changelog path: {changelog}")
    family = parts[len(changelog_root.parts)]
    target_root = configured["families"].get(family)
    if target_root is None:
        raise ValueError(f"unsupported changelog family: {family}")
    name = parts[-1]
    if not name.endswith(".changelog.md"):
        raise ValueError(f"unexpected changelog filename: {name}")
    document_name = name[: -len(".changelog.md")] + ".md"
    relative_parent = target_root.joinpath(*parts[len(changelog_root.parts) + 1 : -1])
    document = relative_parent / document_name
    for extension in (".yml", ".yaml"):
        alternate = relative_parent / (
            name[: -len(".changelog.md")] + extension
        )
        if (root / alternate).is_file():
            return alternate
    return document


def _git_paths(root: Path, *arguments: str) -> list[Path]:
    result = subprocess.run(
        ["git", *arguments],
        cwd=root,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        check=False,
    )
    if result.returncode:
        raise RuntimeError(result.stderr.decode("utf-8", errors="replace").strip() or "git command failed")
    return [
        root / item.decode("utf-8", errors="surrogateescape")
        for item in result.stdout.split(b"\0")
        if item
    ]


def _repository_paths(root: Path) -> list[Path]:
    return _git_paths(root, "ls-files", "--cached", "--others", "--exclude-standard", "-z")


def _changelog_paths(root: Path) -> list[Path]:
    changelog_root = _configured_roots(root)["changelogs"]
    return sorted(
        (
            path
            for path in _repository_paths(root)
            if path.relative_to(root).parts[: len(changelog_root.parts)] == changelog_root.parts
        ),
        key=lambda path: path.as_posix().casefold(),
    )


def _migration_items(root: Path) -> list[MigrationItem]:
    items = []
    for changelog in _changelog_paths(root):
        try:
            document = root / _source_document_for_changelog(
                changelog.relative_to(root), root
            )
            companion = Path(derive_companion_path(_relative(document, root), root))
            if not document.is_file():
                items.append(MigrationItem(changelog, document, companion, "conflict", "missing-document"))
                continue
            text, _ = _read_text(document)
            changelog_fields = _key_values(text, "changelog")
            if len(changelog_fields) > 1:
                placement = "conflict"
                conflict = "duplicate-changelog-field"
            elif changelog_fields:
                placement = "pointer"
                conflict = None
            elif _closing_body(text):
                placement = "closing"
                conflict = None
            else:
                placement = "new"
                conflict = None
            if companion.exists():
                conflict = "occupied-companion"
                placement = "conflict"
            items.append(MigrationItem(changelog, document, companion, placement, conflict))
        except (OSError, UnicodeError, ValueError) as error:
            items.append(MigrationItem(changelog, None, None, "conflict", str(error)))
    return items


def _migration_reference_changes(
    root: Path, items: list[MigrationItem]
) -> dict[Path, tuple[str, bool]]:
    configured = _configured_roots(root)
    changelog_root = configured["changelogs"]
    metadata_root = configured["metadata"]
    family_roots = configured["families"]
    replacements: dict[str, str] = {}
    source_documents = {
        item.document.resolve(strict=False)
        for item in items
        if item.document is not None
    }
    for item in items:
        if item.document is None or item.companion is None:
            continue
        replacements[_relative(item.changelog, root)] = item.companion.as_posix()
    prefix_replacements = {}
    for family, family_root in family_roots.items():
        companion_root = metadata_root / Path(
            family_root.parts[0].removeprefix("."), *family_root.parts[1:]
        )
        prefix_replacements[f"{(changelog_root / family).as_posix()}/"] = (
            f"{companion_root.as_posix()}/"
        )
    prefix_replacements[f"{changelog_root.as_posix()}/"] = f"{metadata_root.as_posix()}/"
    instructions_root = configured["instructions"]
    replacements[(instructions_root / "changelog-files.instructions.md").as_posix()] = (
        (instructions_root / "metadata-files.instructions.md").as_posix()
    )
    changes: dict[Path, tuple[str, bool]] = {}
    roots = (root / configured["github"], root / configured["context"])
    for base in roots:
        if not base.exists():
            continue
        for path in base.rglob("*"):
            if not path.is_file() or path.suffix.casefold() not in {".md", ".yml", ".yaml", ".json"}:
                continue
            if path.resolve(strict=False) in source_documents:
                continue
            try:
                text, bom = _read_text(path)
            except (OSError, UnicodeError):
                continue
            updated = text
            for old, new in replacements.items():
                updated = updated.replace(old, new)
            for old, new in prefix_replacements.items():
                updated = updated.replace(old, new)
            if updated != text:
                changes[path] = (updated, bom)
    return changes


def _dirty_paths(root: Path) -> set[str]:
    result = subprocess.run(
        ["git", "status", "--porcelain=v1", "-z", "--untracked-files=all"],
        cwd=root,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        check=False,
    )
    if result.returncode:
        raise RuntimeError(result.stderr.decode("utf-8", errors="replace").strip() or "git status failed")
    entries = result.stdout.split(b"\0")
    dirty = set()
    for entry in entries:
        if len(entry) < 4:
            continue
        dirty.add(entry[3:].decode("utf-8", errors="surrogateescape").replace("\\", "/"))
    return dirty


def migrate(root: Path = REPOSITORY_ROOT, apply: bool = False) -> tuple[int, list[str]]:
    root = root.resolve()
    items = _migration_items(root)
    conflicts = [
        f"{_relative(item.changelog, root)}: {item.conflict}"
        for item in items
        if item.conflict
    ]
    placement_counts = defaultdict(int)
    for item in items:
        placement_counts[item.placement] += 1
    reference_changes = _migration_reference_changes(root, items)
    print(
        "migrate: "
        f"{len(items)} changelogs to {sum(item.document is not None for item in items)} documents; "
        "placements "
        f"{placement_counts['pointer']}, {placement_counts['closing']}, {placement_counts['new']}; "
        f"conflicts {len(conflicts)}"
    )
    if conflicts:
        for conflict in conflicts:
            print(f"conflict: {conflict}")
        return 1, conflicts
    if not apply:
        return 0, []

    touched = set()
    for item in items:
        touched.add(_relative(item.changelog, root))
        touched.add(_relative(item.document, root))
        touched.add(item.companion.as_posix())
    touched.update(_relative(path, root) for path in reference_changes)
    dirty = sorted(touched.intersection(_dirty_paths(root)))
    if dirty:
        print("migrate: refused — dirty target files")
        for path in dirty:
            print(f"dirty: {path}")
        return 1, dirty

    today = date.today().isoformat()
    for item in items:
        assert item.document is not None and item.companion is not None
        document_text, document_bom = _read_text(item.document)
        changelog_text, changelog_bom = _read_text(item.changelog)
        document_id = str(uuid.uuid4())
        document_updated, _ = _insert_document_id(
            document_text, document_id, _relative(item.document, root)
        )
        newline = "\r\n" if "\r\n" in changelog_text else "\n"
        changelog_date = _frontmatter_value(changelog_text, "last_updated") or today
        history_body = _frontmatter_body(changelog_text)
        companion_text = (
            f"---{newline}"
            f'title: "Change history — {item.document.name}"{newline}'
            f'description: "Per-version change history for {item.document.name}."{newline}'
            f'document_id: "{document_id}"{newline}'
            f'document_path: "{_relative(item.document, root)}"{newline}'
            f'last_updated: "{changelog_date}"{newline}'
            f"---{newline}"
            + history_body
        )
        target = root / item.companion
        target.parent.mkdir(parents=True, exist_ok=True)
        move = subprocess.run(
            [
                "git",
                "mv",
                "--",
                item.changelog.relative_to(root).as_posix(),
                item.companion.as_posix(),
            ],
            cwd=root,
            check=False,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )
        if move.returncode:
            raise RuntimeError(f"git mv failed: {move.stderr.strip()}")
        _write_text(target, companion_text, changelog_bom)
        _write_text(item.document, document_updated, document_bom)
        print(f"migrated: {_relative(item.document, root)} -> {item.companion.as_posix()}")
    for path, (text, bom) in reference_changes.items():
        _write_text(path, text, bom)
        print(f"rewrote: {_relative(path, root)}")
    return 0, []


def _candidate_metadata_paths(root: Path) -> list[Path]:
    expression = r'^[[:space:]#]*document_id:[[:space:]]*"[0-9a-fA-F-]+"'
    result = subprocess.run(
        [
            "git",
            "grep",
            "--untracked",
            "-l",
            "-I",
            "-E",
            expression,
            "--",
            ":(glob)**/*.md",
            ":(glob)**/*.yml",
            ":(glob)**/*.yaml",
            ":(glob)**/*.ps1",
        ],
        cwd=root,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        check=False,
    )
    if result.returncode not in (0, 1):
        raise RuntimeError(result.stderr.decode("utf-8", errors="replace").strip() or "git grep failed")
    return [
        root / line.decode("utf-8", errors="surrogateescape")
        for line in result.stdout.splitlines()
        if line
    ]


def _metadata_records(
    root: Path, candidates: list[Path] | None = None,
    reports: list[dict[str, str]] | None = None,
) -> list[MetadataRecord]:
    records = []
    metadata_root = _configured_roots(root)["metadata"]
    for path in candidates if candidates is not None else _candidate_metadata_paths(root):
        try:
            _contained(root, path.relative_to(root).as_posix())
        except ValueError as error:
            if reports is None:
                raise
            reports.append({"kind": "unsafe-path", "path": str(path), "detail": str(error)})
            continue
        if not path.is_file():
            continue
        try:
            text, _ = _read_text(path)
        except (OSError, UnicodeError):
            continue
        for value in _key_values(text, "document_id"):
            normalized = value.strip().strip("\"'")
            if not UUID_PATTERN.fullmatch(normalized):
                continue
            relative = _relative(path, root)
            companion = relative.startswith(metadata_root.as_posix() + "/")
            records.append(
                MetadataRecord(
                    relative,
                    normalized,
                    companion,
                    _field_from_text(text, "document_path") if companion else None,
                )
            )
    return records


def _all_metadata_files(root: Path) -> list[Path]:
    suffixes = {".md", ".yml", ".yaml"}
    script_candidates = {
        path for path in _candidate_metadata_paths(root) if path.suffix.casefold() == ".ps1"
    }
    return [
        path
        for path in _repository_paths(root)
        if (path.suffix.casefold() in suffixes or path in script_candidates) and path.is_file()
    ]


def _is_work_item(text: str, path: str) -> bool:
    if path.startswith("src/docs/90.00-issues/"):
        return True
    return bool(re.search(r"(?m)^[ \t]*(?:work_item_id|work_item_metadata)[ \t]*:", text))


def new_document(
    document: str | Path,
    root: Path = REPOSITORY_ROOT,
    document_id: str | None = None,
    fork_from: str | None = None,
) -> tuple[str, str]:
    root = root.resolve()
    path = Path(document)
    if path.is_absolute():
        relative = _relative(path, root)
        path = Path(relative)
    path = Path(path.as_posix())
    if ".." in path.parts:
        raise ValueError(f"document path must remain within repository: {document}")
    document_file = _contained(root, path.as_posix())
    if not document_file.is_file():
        raise FileNotFoundError(f"document does not exist: {path.as_posix()}")
    text, bom = _read_text(document_file)
    original = base64.b64encode((b"\xef\xbb\xbf" if bom else b"") + text.encode("utf-8")).decode("ascii")
    if _is_work_item(text, path.as_posix()):
        raise ValueError("new refuses work-item documents")
    existing = [value.strip("\"'") for value in _key_values(text, "document_id")]
    if existing:
        if fork_from is None or existing != [fork_from]:
            raise ValueError("document already has a document_id; use explicit fork ancestry")
        lines = text.splitlines(keepends=True)
        for index, match in _metadata_entries(text):
            if match.group("key") == "document_id":
                lines[index] = ""
        text = "".join(lines)
    elif fork_from is not None:
        raise ValueError("fork source identity does not match the copied document")
    identifier = document_id or str(uuid.uuid4())
    if not UUID_PATTERN.fullmatch(identifier):
        raise ValueError(f"document_id must be a lowercase UUID version 4: {identifier}")
    if any(record.document_id == identifier for record in _metadata_records(root)):
        raise ValueError(f"document_id is already in use: {identifier}")
    updated, _ = _insert_document_id(text, identifier, path.as_posix(), root)
    companion = derive_companion_path(path.as_posix(), root)
    companion_file = _contained(root, companion)
    if companion_file.exists():
        raise FileExistsError(f"companion already exists: {companion}")
    today = date.today().isoformat()
    history_title = path.stem
    content = (
        "---\n"
        f'title: "Change history — {path.name}"\n'
        f'description: "Per-version change history for {path.name}."\n'
        f'document_id: "{identifier}"\n'
        f'document_path: "{path.as_posix()}"\n'
        f'last_updated: "{today}"\n'
        "---\n\n"
        f"# Change history — {history_title}\n"
    )
    if fork_from:
        content += f"\nForked from document identity `{fork_from}`; original history remains with that identity.\n"
    with _metadata_lock(root) as state:
        _recover_transaction(root, state)
        _transaction(root, state, [
            (companion, None, base64.b64encode(content.encode("utf-8")).decode("ascii")),
            (path.as_posix(), original, base64.b64encode(
                (b"\xef\xbb\xbf" if bom else b"") + updated.encode("utf-8")
            ).decode("ascii")),
        ])
        _remember_pairs(state, {identifier: [path.as_posix(), companion]})
    return identifier, companion


def _update_document_path(text: str, path: str) -> str:
    entries = [
        (index, match)
        for index, match in _metadata_entries(text)
        if match.group("key") == "document_path"
    ]
    if len(entries) != 1:
        raise ValueError(f"expected one document_path field, found {len(entries)}")
    lines = text.splitlines(keepends=True)
    index, match = entries[0]
    prefix = match.group("indent") + (match.group("comment") or "")
    ending = "\r\n" if lines[index].endswith("\r\n") else "\n" if lines[index].endswith("\n") else ""
    lines[index] = f'{prefix}document_path: "{path}"{ending}'
    return "".join(lines)


def _document_guard(root: Path, relative: str, identifier: str) -> dict[str, str | None]:
    snapshot = _snapshot(_contained(root, relative))
    if snapshot is None or _field_from_text(
        base64.b64decode(snapshot).decode("utf-8-sig"), "document_id"
    ) != identifier:
        raise RuntimeError(f"source identity changed: {relative}")
    return {relative: snapshot}


def _move_companion(source: Path, target: Path) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    if source.as_posix().casefold() == target.as_posix().casefold():
        temporary = source.with_name(f".{source.name}.{uuid.uuid4().hex}.tmp")
        os.replace(source, temporary)
        os.replace(temporary, target)
        return
    shutil.move(str(source), str(target))


def reconcile(
    root: Path = REPOSITORY_ROOT, apply: bool = False
) -> list[dict[str, str]]:
    root = root.resolve()
    if apply:
        with _metadata_lock(root) as state:
            _recover_transaction(root, state)
            reports = _reconcile(root, state)
            return reports
    reports = _reconcile(root, None)
    journal = _state_directory(root) / "pending.json"
    if journal.exists():
        reports.append({"kind": "interrupted-transaction", "path": str(journal)})
    return reports


def _reconcile(root: Path, state: Path | None) -> list[dict[str, str]]:
    groups: dict[str, list[MetadataRecord]] = defaultdict(list)
    reports: list[dict[str, str]] = []
    for record in _metadata_records(root, reports=reports):
        groups[record.document_id].append(record)
    catalog_file = _state_directory(root) / "pairs.json"
    catalog = json.loads(catalog_file.read_text(encoding="utf-8")) if catalog_file.exists() else {}
    for identifier, pair in catalog.items():
        if identifier not in groups:
            reports.append({"kind": "deleted-pair", "document_id": identifier, "paths": ", ".join(pair)})
    for identifier, records in sorted(groups.items()):
        documents = [record for record in records if not record.companion]
        companions = [record for record in records if record.companion]
        if len(documents) > 1:
            reports.append({"kind": "duplicate-id", "document_id": identifier, "paths": ", ".join(r.path for r in documents)})
            continue
        if len(companions) > 1:
            reports.append({"kind": "duplicate-companion", "document_id": identifier, "paths": ", ".join(r.path for r in companions)})
            continue
        if not documents and companions:
            reports.append({"kind": "orphan", "document_id": identifier, "path": companions[0].path})
            continue
        if documents and not companions:
            reports.append({"kind": "missing-companion", "document_id": identifier, "path": documents[0].path})
            continue
        if not documents:
            continue

        document = documents[0]
        companion = companions[0]
        try:
            _contained(root, companion.document_path or "")
        except ValueError as error:
            reports.append({"kind": "unsafe-path", "path": companion.path, "detail": str(error)})
            continue
        expected = derive_companion_path(document.path, root)
        if companion.path == expected:
            if companion.document_path != document.path:
                reports.append({"kind": "stale-document-path", "document_id": identifier, "path": companion.path})
                if state is not None:
                    companion_file = root / companion.path
                    text, bom = _read_text(companion_file)
                    updated = (b"\xef\xbb\xbf" if bom else b"") + _update_document_path(text, document.path).encode("utf-8")
                    before = base64.b64encode((b"\xef\xbb\xbf" if bom else b"") + text.encode("utf-8")).decode("ascii")
                    _transaction(root, state, [(companion.path, before,
                        base64.b64encode(updated).decode("ascii"))],
                        _document_guard(root, document.path, identifier))
            continue

        destination = root / expected
        same_casefold_path = companion.path.casefold() == expected.casefold()
        if destination.exists() and not same_casefold_path:
            reports.append({"kind": "occupied-destination", "document_id": identifier, "path": expected})
            continue
        reports.append({"kind": "moved-pair", "document_id": identifier, "from": companion.path, "to": expected})
        if state is not None:
            source_file = _contained(root, companion.path)
            moved_text, bom = _read_text(source_file)
            updated = (b"\xef\xbb\xbf" if bom else b"") + _update_document_path(moved_text, document.path).encode("utf-8")
            if _field_from_text(moved_text, "document_id") != identifier:
                raise RuntimeError(f"companion identity changed: {companion.path}")
            before = base64.b64encode((b"\xef\xbb\xbf" if bom else b"") + moved_text.encode("utf-8")).decode("ascii")
            encoded = base64.b64encode(updated).decode("ascii")
            guard = _document_guard(root, document.path, identifier)
            if same_casefold_path:
                temporary = companion.path + f".{uuid.uuid4().hex}.case-move"
                _transaction(root, state, [(temporary, None, encoded),
                    (companion.path, before, None), (expected, None, encoded),
                    (temporary, encoded, None)], guard)
            else:
                _transaction(root, state, [(expected, None, encoded),
                    (companion.path, before, None)], guard)
    if state is not None:
        for identifier, records in groups.items():
            if len(records) == 2 and sum(record.companion for record in records) == 1:
                document = next(record for record in records if not record.companion)
                conflict = any(report.get("document_id") == identifier and report["kind"]
                               not in {"moved-pair", "stale-document-path"} for report in reports)
                catalog[identifier] = [record.path for record in records] if conflict else [
                    document.path, derive_companion_path(document.path, root)]
        _remember_pairs(state, catalog)
    return reports


def _findings(root: Path) -> list[dict[str, str]]:
    root = root.resolve()
    reports = reconcile(root, apply=False)
    for path in _all_metadata_files(root):
        try:
            _contained(root, path.relative_to(root).as_posix())
        except ValueError as error:
            reports.append({"kind": "unsafe-path", "path": str(path), "detail": str(error)})
            continue
        relative = _relative(path, root)
        try:
            text, _ = _read_text(path)
        except (OSError, UnicodeError) as error:
            reports.append({"kind": "unreadable", "path": relative, "detail": str(error)})
            continue
        for _, match in _metadata_entries(text):
            key = match.group("key")
            if key == "changelog":
                reports.append({"kind": "leftover-changelog", "path": relative})
            elif key == "document_id":
                value = match.group("value").strip().strip("\"'")
                if not UUID_PATTERN.fullmatch(value):
                    reports.append({"kind": "malformed-document-id", "path": relative, "value": value})
    return reports


def check(root: Path = REPOSITORY_ROOT) -> list[dict[str, str]]:
    reports = _findings(root)
    print(f"check: {len(reports)} finding(s)")
    for report in reports:
        print(json.dumps(report, sort_keys=True))
    return reports


def _hook_result(reports: list[dict[str, str]]) -> str:
    if not reports:
        return "{}"
    details = "; ".join(
        f"{report['kind']} ({report.get('path') or report.get('from') or report.get('paths') or report.get('document_id')})"
        for report in reports
    )
    return json.dumps({"systemMessage": "Metadata reconciliation reports: " + details})


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    migrate_parser = commands.add_parser("migrate", help="Plan or apply changelog migration.")
    migrate_parser.add_argument("--root", type=Path, default=REPOSITORY_ROOT)
    migrate_parser.add_argument("--apply", action="store_true")
    check_parser = commands.add_parser("check", help="Report metadata pairing findings.")
    check_parser.add_argument("--root", type=Path, default=REPOSITORY_ROOT)
    reconcile_parser = commands.add_parser("reconcile", help="Reconcile moved metadata companions.")
    reconcile_parser.add_argument("--root", type=Path, default=REPOSITORY_ROOT)
    reconcile_parser.add_argument("--apply", action="store_true")
    reconcile_parser.add_argument("--hook", action="store_true")
    reconcile_parser.add_argument("--manifest", action="store_true")
    new_parser = commands.add_parser("new", help="Create an identifier and empty companion.")
    new_parser.add_argument("document")
    new_parser.add_argument("--root", type=Path, default=REPOSITORY_ROOT)
    new_parser.add_argument("--fork-from", help="Explicit ancestry identity for an intentional copy.")
    lookup_parser = commands.add_parser("lookup", help="Find a unique source/companion pair by path or identity.")
    lookup_parser.add_argument("document")
    lookup_parser.add_argument("--root", type=Path, default=REPOSITORY_ROOT)
    relocate_parser = commands.add_parser("relocate", help="Review or apply an exact companion relocation manifest.")
    relocate_parser.add_argument("--root", type=Path, default=REPOSITORY_ROOT)
    relocate_parser.add_argument(
        "--target-root",
        default=repository_relative_path("metadata", REPOSITORY_ROOT).as_posix(),
    )
    relocate_parser.add_argument("--manifest", type=Path, required=True)
    relocate_parser.add_argument("--apply", action="store_true")
    return parser


def relocation_manifest(root: Path, target_root: str) -> dict:
    root = root.resolve()
    _contained(root, target_root)
    reports = _findings(root)
    if reports:
        raise ValueError(f"pairing is not clean: {json.dumps(reports)}")
    pairs = []
    metadata_root = _configured_roots(root)["metadata"]
    for record in _metadata_records(root):
        if not record.companion:
            continue
        source = _contained(root, record.path)
        target = (
            Path(target_root) / Path(record.path).relative_to(metadata_root)
        ).as_posix()
        if _contained(root, target).exists():
            raise FileExistsError(f"occupied destination: {target}")
        document = _contained(root, record.document_path)
        text, _ = _read_text(source)
        pairs.append({
            "document_id": record.document_id, "document": record.document_path,
            "document_sha256": hashlib.sha256(document.read_bytes()).hexdigest(),
            "source": record.path, "target": target,
            "sha256": hashlib.sha256(source.read_bytes()).hexdigest(),
            "history_sha256": hashlib.sha256(_frontmatter_body(text).encode("utf-8")).hexdigest(),
        })
    return {"schema": 1, "pairs": pairs}


def apply_relocation(root: Path, manifest: dict) -> None:
    root = root.resolve()
    if manifest.get("schema") != 1 or not isinstance(manifest.get("pairs"), list):
        raise ValueError("unsupported relocation manifest")
    with _metadata_lock(root) as state:
        _recover_transaction(root, state)
        changes = []
        guards = {}
        destinations = set()
        for pair in manifest["pairs"]:
            source = _contained(root, pair["source"])
            target = _contained(root, pair["target"])
            document = _contained(root, pair["document"])
            if str(target).casefold() in destinations or target.exists():
                raise FileExistsError(f"occupied or duplicate destination: {pair['target']}")
            destinations.add(str(target).casefold())
            data = source.read_bytes()
            if hashlib.sha256(data).hexdigest() != pair["sha256"]:
                raise RuntimeError(f"stale manifest companion: {pair['source']}")
            if hashlib.sha256(document.read_bytes()).hexdigest() != pair["document_sha256"]:
                raise RuntimeError(f"stale manifest document: {pair['document']}")
            text = data.decode("utf-8-sig")
            if _field_from_text(text, "document_id") != pair["document_id"]:
                raise ValueError(f"identity mismatch: {pair['source']}")
            guards[pair["document"]] = _snapshot(document)
            encoded = base64.b64encode(data).decode("ascii")
            changes.extend([(pair["target"], None, encoded),
                            (pair["source"], encoded, None)])
        _transaction(root, state, changes, guards)
        _remember_pairs(state, {pair["document_id"]: [pair["document"], pair["target"]]
                               for pair in manifest["pairs"]})


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    if args.command == "lookup":
        try:
            root = args.root.resolve()
            identifier = args.document if UUID_PATTERN.fullmatch(args.document) else _field_from_text(
                _read_text(_contained(root, args.document))[0], "document_id"
            )
            records = [record for record in _metadata_records(root) if record.document_id == identifier]
            if len(records) != 2 or sum(record.companion for record in records) != 1:
                raise ValueError(f"missing or ambiguous pair: {args.document}; {len(records)} matching records")
            print(json.dumps({"document_id": identifier,
                "document": next(record.path for record in records if not record.companion),
                "companion": next(record.path for record in records if record.companion)}, indent=2))
            return 0
        except (OSError, ValueError, RuntimeError) as error:
            print(f"lookup: refused — {error}", file=sys.stderr)
            return 1
    if args.command == "relocate":
        try:
            if args.apply:
                apply_relocation(args.root, json.loads(args.manifest.read_text(encoding="utf-8")))
                print("relocate: manifest applied; run pairing and digest verification")
            else:
                manifest = relocation_manifest(args.root, args.target_root)
                args.manifest.parent.mkdir(parents=True, exist_ok=True)
                args.manifest.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8", newline="")
                print(f"relocate: dry-run manifest: {len(manifest['pairs'])} pairs at {args.manifest}")
            return 0
        except (OSError, ValueError, RuntimeError) as error:
            print(f"relocate: refused — {error}", file=sys.stderr)
            return 1
    if args.command == "migrate":
        code, _ = migrate(args.root, args.apply)
        return code
    if args.command == "check":
        return 1 if check(args.root) else 0
    if args.command == "reconcile":
        try:
            reports = reconcile(args.root, args.apply)
        except (OSError, RuntimeError, ValueError) as error:
            if args.hook:
                print(json.dumps({"systemMessage": f"Metadata reconciliation failed: {error}"}))
                return 2
            print(f"reconcile: error — {error}", file=sys.stderr)
            return 2
        if args.hook:
            print(_hook_result(reports))
            return 1 if reports and (not args.apply or any(
                report["kind"] not in {"moved-pair", "stale-document-path"} for report in reports
            )) else 0
        if args.manifest:
            print(json.dumps({"reports": reports, "pairs": [
                record.__dict__ for record in _metadata_records(args.root.resolve())
            ]}, indent=2))
            return 1 if reports else 0
        print(f"reconcile: {len(reports)} report(s)")
        for report in reports:
            print(json.dumps(report, sort_keys=True))
        return 1 if reports else 0
    if args.command == "new":
        try:
            identifier, companion = new_document(args.document, args.root, fork_from=args.fork_from)
        except (OSError, ValueError) as error:
            print(f"new: refused — {error}", file=sys.stderr)
            return 1
        print(f"new: {identifier} -> {companion}")
        return 0
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
