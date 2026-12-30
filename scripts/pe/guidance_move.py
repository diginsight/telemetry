#!/usr/bin/env python3
"""Apply and reverse manifest-driven guidance moves without rewriting history."""

from __future__ import annotations

import argparse
import base64
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import posixpath
import re
import sys
import tempfile
from typing import Any


REPOSITORY_ROOT = Path(__file__).resolve().parents[2]
TEXT_SUFFIXES = {
    ".agent.md", ".cs", ".csproj", ".json", ".md", ".prompt.md", ".ps1", ".py",
    ".sh", ".skill.md", ".template.md", ".toml", ".txt", ".xml", ".yaml", ".yml",
}
SKIP_DIRECTORIES = {".git", "__pycache__", "bin", "node_modules", "obj"}


class GuidanceMoveError(ValueError):
    """Raised when a move manifest is unsafe or cannot be applied consistently."""


def _repo_path(value: Any, label: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise GuidanceMoveError(f"{label} must be a non-empty repository-relative path")
    normalized_input = value.strip().replace("\\", "/")
    if normalized_input.startswith("/") or re.match(r"^[A-Za-z]:", normalized_input):
        raise GuidanceMoveError(f"{label} must be repository-relative: {value}")
    normalized = posixpath.normpath(normalized_input)
    if normalized in {".", ".."} or normalized.startswith("../"):
        raise GuidanceMoveError(f"{label} escapes the repository: {value}")
    return normalized


def _inside_root(root: Path, relative: str, label: str) -> Path:
    candidate = root / PurePosixPath(relative)
    try:
        candidate.resolve(strict=False).relative_to(root.resolve())
    except ValueError as exc:
        raise GuidanceMoveError(f"{label} escapes the repository: {relative}") from exc
    return candidate


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _atomic_write(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary_path: Path | None = None
    try:
        with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as temporary:
            temporary_path = Path(temporary.name)
            temporary.write(data)
        os.replace(temporary_path, path)
    except OSError:
        if temporary_path is not None:
            temporary_path.unlink(missing_ok=True)
        raise


def _read_manifest(path: Path) -> dict[str, Any]:
    value = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(value, dict):
        raise GuidanceMoveError("manifest must be a JSON object")
    if value.get("version") != 1:
        raise GuidanceMoveError("manifest version must be 1")
    moves = value.get("moves", [])
    retirements = value.get("retirements", [])
    file_updates = value.get("file_updates", [])
    file_creations = value.get("file_creations", [])
    coverage_inventories = value.get("coverage_inventories", [])
    if not isinstance(moves, list) or not isinstance(retirements, list):
        raise GuidanceMoveError("manifest.moves and manifest.retirements must be lists")
    if not isinstance(file_updates, list) or not isinstance(file_creations, list):
        raise GuidanceMoveError("manifest.file_updates and manifest.file_creations must be lists")
    if not isinstance(coverage_inventories, list):
        raise GuidanceMoveError("manifest.coverage_inventories must be a list")
    if not moves and not retirements and not file_updates and not file_creations:
        raise GuidanceMoveError("manifest must contain at least one batch operation")
    return value


def _validated_manifest(
    manifest: dict[str, Any], root: Path
) -> tuple[
    list[dict[str, str]],
    list[dict[str, str]],
    list[dict[str, str]],
    list[dict[str, str]],
    list[str],
    list[dict[str, Any]],
    list[dict[str, str]],
    list[dict[str, str]],
    list[str],
]:
    raw_moves = manifest.get("moves", [])
    raw_retirements = manifest.get("retirements", [])
    raw_file_updates = manifest.get("file_updates", [])
    raw_file_creations = manifest.get("file_creations", [])
    raw_coverage_inventories = manifest.get("coverage_inventories", [])
    if not isinstance(raw_moves, list) or not isinstance(raw_retirements, list):
        raise GuidanceMoveError("manifest.moves and manifest.retirements must be lists")
    if not isinstance(raw_file_updates, list) or not isinstance(raw_file_creations, list):
        raise GuidanceMoveError("manifest.file_updates and manifest.file_creations must be lists")
    if not isinstance(raw_coverage_inventories, list):
        raise GuidanceMoveError("manifest.coverage_inventories must be a list")
    if not raw_moves and not raw_retirements and not raw_file_updates and not raw_file_creations:
        raise GuidanceMoveError("manifest must contain at least one batch operation")
    require_source_hashes = manifest.get("require_source_hashes", False)
    if not isinstance(require_source_hashes, bool):
        raise GuidanceMoveError("manifest.require_source_hashes must be a boolean")

    moves: list[dict[str, str]] = []
    source_keys: set[str] = set()
    target_keys: set[str] = set()
    for index, item in enumerate(raw_moves):
        if not isinstance(item, dict):
            raise GuidanceMoveError(f"manifest.moves[{index}] must be an object")
        source = _repo_path(item.get("source"), f"moves[{index}].source")
        target = _repo_path(item.get("target"), f"moves[{index}].target")
        if source == target:
            raise GuidanceMoveError(f"move source and target are identical: {source}")
        if source.casefold() in source_keys or target.casefold() in target_keys:
            raise GuidanceMoveError(f"duplicate move source or target at moves[{index}]")
        if source.casefold() in target_keys or target.casefold() in source_keys:
            raise GuidanceMoveError("move chains and cycles must be split into separate batches")
        source_path = _inside_root(root, source, "move source")
        target_path = _inside_root(root, target, "move target")
        if not source_path.is_file() or source_path.is_symlink():
            raise GuidanceMoveError(f"move source is not a regular file: {source}")
        if target_path.exists():
            raise GuidanceMoveError(f"move target already exists: {target}")
        expected_sha256 = item.get("expected_sha256")
        if require_source_hashes or expected_sha256 is not None:
            if not isinstance(expected_sha256, str) or not re.fullmatch(r"[0-9a-f]{64}", expected_sha256):
                raise GuidanceMoveError(
                    f"moves[{index}].expected_sha256 must be a lowercase SHA-256 digest"
                )
            if _sha256(source_path.read_bytes()) != expected_sha256:
                raise GuidanceMoveError(f"move source hash does not match: {source}")
        move = {"source": source, "target": target}
        if isinstance(expected_sha256, str):
            move["expected_sha256"] = expected_sha256
        source_keys.add(source.casefold())
        target_keys.add(target.casefold())
        moves.append(move)

    retirements: list[dict[str, str]] = []
    retirement_successors: dict[str, str] = {}
    for index, item in enumerate(raw_retirements):
        if not isinstance(item, dict):
            raise GuidanceMoveError(f"manifest.retirements[{index}] must be an object")
        source = _repo_path(item.get("source"), f"retirements[{index}].source")
        successor = _repo_path(item.get("successor"), f"retirements[{index}].successor")
        if source == successor:
            raise GuidanceMoveError(f"retirement source and successor are identical: {source}")
        if source.casefold() in source_keys or source.casefold() in target_keys:
            raise GuidanceMoveError(f"duplicate move or retirement source: {source}")
        source_path = _inside_root(root, source, "retirement source")
        if not source_path.is_file() or source_path.is_symlink():
            raise GuidanceMoveError(f"retirement source is not a regular file: {source}")
        expected_sha256 = item.get("expected_sha256")
        if require_source_hashes or expected_sha256 is not None:
            if not isinstance(expected_sha256, str) or not re.fullmatch(r"[0-9a-f]{64}", expected_sha256):
                raise GuidanceMoveError(
                    f"retirements[{index}].expected_sha256 must be a lowercase SHA-256 digest"
                )
            if _sha256(source_path.read_bytes()) != expected_sha256:
                raise GuidanceMoveError(f"retirement source hash does not match: {source}")
        source_keys.add(source.casefold())
        retirement_successors[source] = successor
        retirement = {"source": source, "successor": successor}
        if isinstance(expected_sha256, str):
            retirement["expected_sha256"] = expected_sha256
        retirements.append(retirement)

    file_updates: list[dict[str, str]] = []
    file_creation_keys: set[str] = set()
    file_update_keys: set[str] = set()
    for index, item in enumerate(raw_file_updates):
        if not isinstance(item, dict):
            raise GuidanceMoveError(f"manifest.file_updates[{index}] must be an object")
        relative = _repo_path(item.get("path"), f"file_updates[{index}].path")
        content = item.get("content")
        expected_sha256 = item.get("expected_sha256")
        if not isinstance(content, str):
            raise GuidanceMoveError(f"file_updates[{index}].content must be a string")
        if not isinstance(expected_sha256, str) or not re.fullmatch(r"[0-9a-f]{64}", expected_sha256):
            raise GuidanceMoveError(
                f"file_updates[{index}].expected_sha256 must be a lowercase SHA-256 digest"
            )
        key = relative.casefold()
        if key in file_update_keys or key in file_creation_keys or key in source_keys or key in target_keys:
            raise GuidanceMoveError(f"file update path conflicts with another batch path: {relative}")
        path = _inside_root(root, relative, "file update")
        if not path.is_file() or path.is_symlink():
            raise GuidanceMoveError(f"file update target is not a regular file: {relative}")
        if _sha256(path.read_bytes()) != expected_sha256:
            raise GuidanceMoveError(f"file update input hash does not match: {relative}")
        file_update_keys.add(key)
        file_updates.append(
            {"path": relative, "content": content, "expected_sha256": expected_sha256}
        )

    file_creations: list[dict[str, str]] = []
    for index, item in enumerate(raw_file_creations):
        if not isinstance(item, dict):
            raise GuidanceMoveError(f"manifest.file_creations[{index}] must be an object")
        relative = _repo_path(item.get("path"), f"file_creations[{index}].path")
        content = item.get("content")
        if not isinstance(content, str):
            raise GuidanceMoveError(f"file_creations[{index}].content must be a string")
        key = relative.casefold()
        if key in file_creation_keys or key in file_update_keys or key in source_keys or key in target_keys:
            raise GuidanceMoveError(f"file creation path conflicts with another batch path: {relative}")
        path = _inside_root(root, relative, "file creation")
        if path.exists() or path.is_symlink():
            raise GuidanceMoveError(f"file creation target already exists: {relative}")
        file_creation_keys.add(key)
        file_creations.append({"path": relative, "content": content})

    move_target_keys = {item["target"].casefold() for item in moves}
    for item in retirements:
        successor = item["successor"]
        if successor.casefold() in source_keys:
            raise GuidanceMoveError(f"retirement successor is also moved or retired: {successor}")
        successor_path = _inside_root(root, successor, "retirement successor")
        if (
            successor.casefold() not in move_target_keys
            and successor.casefold() not in file_creation_keys
            and (not successor_path.is_file() or successor_path.is_symlink())
        ):
            raise GuidanceMoveError(f"retirement successor is not a regular file: {successor}")

    raw_rewrites = manifest.get("rewrites", [])
    if not isinstance(raw_rewrites, list):
        raise GuidanceMoveError("manifest.rewrites must be a list")
    rewrites: list[dict[str, str]] = []
    rewrite_sources: set[str] = set()
    for index, item in enumerate(raw_rewrites):
        if not isinstance(item, dict):
            raise GuidanceMoveError(f"manifest.rewrites[{index}] must be an object")
        old = item.get("old")
        new = item.get("new")
        if (
            not isinstance(old, str)
            or not old.strip()
            or not isinstance(new, str)
            or not new.strip()
        ):
            raise GuidanceMoveError(f"rewrites[{index}] must declare non-empty old and new values")
        if old == new:
            raise GuidanceMoveError(f"rewrites[{index}] is a no-op")
        if old in rewrite_sources:
            raise GuidanceMoveError(f"rewrites[{index}] duplicates an earlier source value")
        rewrite_sources.add(old)
        rewrites.append({"old": old, "new": new})

    raw_reference_files = manifest.get("reference_files", [])
    if not isinstance(raw_reference_files, list):
        raise GuidanceMoveError("manifest.reference_files must be a list")
    reference_files: list[str] = []
    reference_keys: set[str] = set()
    for index, raw in enumerate(raw_reference_files):
        relative = _repo_path(raw, f"reference_files[{index}]")
        key = relative.casefold()
        if key in reference_keys:
            raise GuidanceMoveError(f"duplicate explicit reference file: {relative}")
        if key in source_keys or key in target_keys:
            raise GuidanceMoveError(
                f"explicit reference file is also moved or retired: {relative}"
            )
        if key in file_update_keys or key in file_creation_keys:
            raise GuidanceMoveError(f"explicit reference file is also written: {relative}")
        path = _inside_root(root, relative, "explicit reference file")
        if not path.is_file() or path.is_symlink():
            raise GuidanceMoveError(
                f"explicit reference file is not a regular file: {relative}"
            )
        reference_keys.add(key)
        reference_files.append(relative)

    coverage_inventories: list[str] = []
    coverage_inventory_keys: set[str] = set()
    for index, raw in enumerate(raw_coverage_inventories):
        relative = _repo_path(raw, f"coverage_inventories[{index}]")
        key = relative.casefold()
        if key in coverage_inventory_keys:
            raise GuidanceMoveError(f"duplicate coverage inventory: {relative}")
        if (
            key in source_keys
            or key in target_keys
            or key in file_update_keys
            or key in file_creation_keys
            or key in reference_keys
        ):
            raise GuidanceMoveError(f"coverage inventory conflicts with another batch path: {relative}")
        path = _inside_root(root, relative, "coverage inventory")
        if not path.is_file() or path.is_symlink():
            raise GuidanceMoveError(f"coverage inventory is not a regular file: {relative}")
        coverage_inventory_keys.add(key)
        coverage_inventories.append(relative)

    raw_link_repairs = manifest.get("link_repairs", [])
    if not isinstance(raw_link_repairs, list):
        raise GuidanceMoveError("manifest.link_repairs must be a list")
    link_repairs: list[dict[str, Any]] = []
    link_repair_keys: set[tuple[str, str]] = set()
    for index, item in enumerate(raw_link_repairs):
        if not isinstance(item, dict):
            raise GuidanceMoveError(f"link_repairs[{index}] must be an object")
        page = _repo_path(item.get("page"), f"link_repairs[{index}].page")
        target = item.get("target")
        resolution = item.get("resolution")
        count = item.get("count")
        current_target = item.get("current_target")
        if (
            not isinstance(target, str)
            or not target.strip()
            or "\n" in target
            or "\r" in target
        ):
            raise GuidanceMoveError(f"link_repairs[{index}].target must be one non-empty line")
        if resolution not in {"repoint", "unlink-retired-target"}:
            raise GuidanceMoveError(f"link_repairs[{index}].resolution is not supported")
        if not isinstance(count, int) or isinstance(count, bool) or count < 1:
            raise GuidanceMoveError(f"link_repairs[{index}].count must be a positive integer")
        if page.casefold() not in reference_keys:
            raise GuidanceMoveError(
                f"link repair page must be listed in reference_files: {page}"
            )
        if page.casefold() in file_update_keys:
            raise GuidanceMoveError(f"link repair page is also explicitly written: {page}")
        if page.casefold() in coverage_inventory_keys:
            raise GuidanceMoveError(f"coverage inventory is also a link repair page: {page}")
        if resolution == "repoint":
            if (
                not isinstance(current_target, str)
                or not current_target.strip()
                or "\n" in current_target
                or "\r" in current_target
            ):
                raise GuidanceMoveError(
                    f"link_repairs[{index}].current_target must be one non-empty line"
                )
        elif current_target is not None:
            raise GuidanceMoveError(
                f"link_repairs[{index}] must not set current_target for an unlinked target"
            )
        key = (page.casefold(), target)
        if key in link_repair_keys:
            raise GuidanceMoveError(
                f"duplicate or conflicting link repair for {page}: {target}"
            )
        link_repair_keys.add(key)
        link_repairs.append(
            {
                "page": page,
                "target": target,
                "resolution": resolution,
                "count": count,
                **({"current_target": current_target} if resolution == "repoint" else {}),
            }
        )

    raw_aliases = manifest.get("aliases", {})
    if not isinstance(raw_aliases, dict):
        raise GuidanceMoveError("manifest.aliases must be an object")
    aliases_by_source = dict(retirement_successors)
    move_targets_by_source = {item["source"]: item["target"] for item in moves}
    for raw_source, raw_target in raw_aliases.items():
        source = _repo_path(raw_source, "alias source")
        target = _repo_path(raw_target, f"alias target for {source}")
        if source in move_targets_by_source and move_targets_by_source[source] != target:
            raise GuidanceMoveError(f"alias target conflicts with move target: {source}")
        if source in retirement_successors and retirement_successors[source] != target:
            raise GuidanceMoveError(f"alias target conflicts with retirement successor: {source}")
        if source not in move_targets_by_source and source not in retirement_successors:
            raise GuidanceMoveError(f"alias source must be moved or retired: {source}")
        aliases_by_source[source] = target

    move_targets = {item["target"] for item in moves}
    for source, target in aliases_by_source.items():
        if target.casefold() in source_keys:
            raise GuidanceMoveError(f"alias target is also moved or retired: {target}")
        if target not in move_targets and target.casefold() not in file_creation_keys:
            target_path = _inside_root(root, target, f"alias target for {source}")
            if not target_path.is_file() or target_path.is_symlink():
                raise GuidanceMoveError(f"alias target is not a regular file: {target}")

    aliases = [{"source": source, "target": target} for source, target in aliases_by_source.items()]
    return (
        moves,
        rewrites,
        retirements,
        aliases,
        reference_files,
        link_repairs,
        file_updates,
        file_creations,
        coverage_inventories,
    )


def _is_plan(path: str) -> bool:
    return path.startswith("src/docs/90.00-issues/") and path.endswith(".plan.md")


def _is_generated_page(path: str) -> bool:
    return path.startswith("src/docs/") and not _is_plan(path)


def _is_scannable(path: str) -> bool:
    if path.startswith((".copilot/changelogs/", ".copilot/metadata/")):
        return False
    if _is_generated_page(path):
        return False
    if path in {"AGENTS.md", "metadata.yml", "authoring-config.yml"}:
        return True
    if path.startswith("src/docs/"):
        return _is_plan(path)
    return path.startswith((".copilot/", ".github/", "scripts/", "tests/validation/bindings/"))


def _text_files(root: Path) -> set[str]:
    candidates: set[str] = set()
    scan_roots = (
        root / ".copilot",
        root / ".github",
        root / "scripts",
        root / "tests" / "validation" / "bindings",
        root / "src" / "docs" / "90.00-issues",
    )
    for scan_root in scan_roots:
        if not scan_root.is_dir():
            continue
        for path in scan_root.rglob("*"):
            if not path.is_file() or path.is_symlink():
                continue
            relative = path.relative_to(root).as_posix()
            parts = PurePosixPath(relative).parts
            if any(part in SKIP_DIRECTORIES for part in parts):
                continue
            if relative.startswith("scripts/pe/fixtures/"):
                continue
            if _is_scannable(relative) and path.suffix.casefold() in TEXT_SUFFIXES:
                candidates.add(relative)
    for root_file in ("AGENTS.md", "metadata.yml", "authoring-config.yml"):
        path = root / root_file
        if path.is_file() and not path.is_symlink():
            candidates.add(root_file)
    return candidates


def _replace_path(text: str, old: str, new: str) -> str:
    pattern = re.compile(r"(?<![A-Za-z0-9])" + re.escape(old) + r"(?![A-Za-z0-9_.-])")
    return pattern.sub(lambda _: new, text)


_MARKDOWN_LINK_RE = re.compile(
    r"(?<!\!)\[(?P<label>[^\]\n]*)\]\(\s*"
    r"(?:<(?P<angle>[^>\n]+)>|(?P<plain>[^)\s>]+))(?P<tail>[^)\n]*)\)"
)


def _code_span(text: str) -> str:
    runs = re.findall(r"`+", text)
    fence = "`" * (max((len(run) for run in runs), default=0) + 1)
    padding = " " if text.startswith("`") or text.endswith("`") else ""
    return f"{fence}{padding}{text}{padding}{fence}"


def _apply_link_repairs(
    text: str,
    page: str,
    repairs: list[dict[str, Any]],
) -> str:
    repairs_by_target = {repair["target"]: repair for repair in repairs}
    counts = {target: 0 for target in repairs_by_target}
    replacements: list[tuple[int, int, str]] = []
    for match in _MARKDOWN_LINK_RE.finditer(text):
        target_group = "angle" if match.group("angle") is not None else "plain"
        raw_target = match.group(target_group)
        suffix_start = min(
            (index for index in (raw_target.find("#"), raw_target.find("?")) if index >= 0),
            default=len(raw_target),
        )
        target = raw_target[:suffix_start]
        suffix = raw_target[suffix_start:]
        repair = repairs_by_target.get(target)
        if repair is None:
            continue
        counts[target] += 1
        if repair["resolution"] == "repoint":
            start, end = match.span(target_group)
            replacements.append((start, end, repair["current_target"] + suffix))
        else:
            replacements.append(
                (match.start(), match.end(), _code_span(match.group("label")))
            )
    for target, repair in repairs_by_target.items():
        if counts[target] != repair["count"]:
            raise GuidanceMoveError(
                f"expected {repair['count']} links to {target} in {page}; found {counts[target]}"
            )
    for start, end, replacement in sorted(replacements, reverse=True):
        text = text[:start] + replacement + text[end:]
    return text


def _mask_moved_source_links(
    text: str,
    source_path: str,
    future_path: str,
    root: Path | None,
    path_rewrites: list[dict[str, str]],
) -> tuple[str, dict[str, str]]:
    if root is None or source_path == future_path or not source_path.endswith(".md"):
        return text, {}

    pattern = re.compile(
        r"(?P<prefix>\]\(\s*|^[ \t]*\[[^\]\n]+\]:[ \t]*)"
        r"(?P<open><)?(?P<target>[^)\s>]+)(?P<close>>?)",
        re.MULTILINE,
    )
    move_map = {item["source"]: item["target"] for item in path_rewrites}
    replacements: dict[str, str] = {}
    spans: list[tuple[int, int, str]] = []

    for match in pattern.finditer(text):
        raw_target = match.group("target")
        if raw_target.startswith("/") or re.match(r"^[A-Za-z][A-Za-z0-9+.-]*:", raw_target):
            continue

        suffix_start = min(
            (index for index in (raw_target.find("#"), raw_target.find("?")) if index >= 0),
            default=len(raw_target),
        )
        raw_path = raw_target[:suffix_start]
        if not raw_path:
            continue
        path_part = raw_path.replace("\\", "/")
        resolved = posixpath.normpath(
            posixpath.join(posixpath.dirname(source_path), path_part)
        )
        if resolved in {".", ".."} or resolved.startswith("../"):
            continue
        target_path = _inside_root(root, resolved, "Markdown link target")
        if not target_path.is_file() or target_path.is_symlink():
            continue

        mapped_target = move_map.get(resolved, resolved)
        future_parent = posixpath.dirname(future_path) or "."
        relative_target = posixpath.relpath(mapped_target, future_parent)
        if path_part.startswith("./") and not relative_target.startswith("../"):
            relative_target = f"./{relative_target}"
        if "\\" in raw_path:
            relative_target = relative_target.replace("/", "\\")
        rewritten_target = relative_target + raw_target[suffix_start:]
        if rewritten_target == raw_target:
            continue

        token = f"\x00PE_GUIDANCE_LINK_{len(replacements)}\x00"
        replacements[token] = rewritten_target
        spans.append((match.start("target"), match.end("target"), token))

    for start, end, token in reversed(spans):
        text = text[:start] + token + text[end:]
    return text, replacements


def _rewrite_file_content(
    text: str,
    source_path: str,
    future_path: str,
    path_rewrites: list[dict[str, str]],
    rewrites: list[dict[str, str]],
    root: Path | None,
) -> str:
    masked, replacements = _mask_moved_source_links(
        text, source_path, future_path, root, path_rewrites
    )
    rewritten = _rewrite_content(masked, source_path, future_path, path_rewrites, rewrites)
    for token, target in replacements.items():
        rewritten = rewritten.replace(token, target)
    return rewritten


def _rewrite_content(
    text: str,
    source_path: str,
    future_path: str,
    path_rewrites: list[dict[str, str]],
    rewrites: list[dict[str, str]],
) -> str:
    rewritten = text
    old_to_new = {item["source"]: item["target"] for item in path_rewrites}
    for old_path, new_path in sorted(old_to_new.items(), key=lambda pair: len(pair[0]), reverse=True):
        variants = {
            old_path: new_path,
            old_path.replace("/", "\\"): new_path.replace("/", "\\"),
            f"./{old_path}": f"./{new_path}",
            f".\\{old_path.replace('/', chr(92))}": f".\\{new_path.replace('/', chr(92))}",
        }
        source_parent = posixpath.dirname(source_path) or "."
        future_parent = posixpath.dirname(future_path) or "."
        relative_old = posixpath.relpath(old_path, source_parent)
        relative_new = posixpath.relpath(new_path, future_parent)
        variants[relative_old] = relative_new
        if not relative_old.startswith("../"):
            variants[f"./{relative_old}"] = f"./{relative_new}"
        if "\\" in relative_old:
            variants[relative_old.replace("/", "\\")] = relative_new.replace("/", "\\")
        for old_variant, new_variant in sorted(variants.items(), key=lambda pair: len(pair[0]), reverse=True):
            rewritten = _replace_path(rewritten, old_variant, new_variant)

    for item in sorted(rewrites, key=lambda pair: len(pair["old"]), reverse=True):
        pattern = re.compile(r"(?<![\w.-])" + re.escape(item["old"]) + r"(?![\w-]|\.[\w.-])")
        rewritten = pattern.sub(lambda _: item["new"], rewritten)
    return rewritten


def _rewrite_plan_pending_rows(
    text: str,
    path: str,
    future_path: str,
    path_rewrites: list[dict[str, str]],
    rewrites: list[dict[str, str]],
    root: Path | None = None,
) -> str:
    lines = text.splitlines(keepends=True)
    active = False
    if lines and lines[0].lstrip("\ufeff").strip() == "---":
        closing = next(
            (index for index in range(1, len(lines)) if lines[index].strip() == "---"),
            None,
        )
        if closing is not None:
            frontmatter = lines[1:closing]
            if any(
                re.match(r"^status:\s*[\"']?(?:done|superseded)[\"']?\s*$", line.strip())
                for line in frontmatter
            ):
                return text
            active = any(
                re.match(r"^status:\s*[\"']?(?:draft|actionable|in-progress)[\"']?\s*$", line.strip())
                for line in frontmatter
            )
            if active:
                in_executor = False
                for index in range(1, closing):
                    line = lines[index]
                    stripped = line.strip()
                    if not stripped or stripped.startswith("#"):
                        continue
                    indent = len(line) - len(line.lstrip())
                    if indent == 0:
                        in_executor = bool(re.match(r"^executor\s*:", line))
                    elif in_executor:
                        lines[index] = _rewrite_file_content(
                            line, path, future_path, path_rewrites, rewrites, root
                        )
                text = "".join(lines)

    lines = text.splitlines(keepends=True)
    output: list[str] = []
    in_metadata_comment = False
    in_run_instructions = False
    completed_section_level: int | None = None
    for line in lines:
        heading = re.match(r"^(#{2,6})\s+", line) if not in_metadata_comment else None
        if heading:
            level = len(heading[1])
            if completed_section_level is not None and level <= completed_section_level:
                completed_section_level = None
            if completed_section_level is None and "✅ done" in line:
                completed_section_level = level
        if active and not in_metadata_comment and re.match(r"^##\s+", line):
            in_run_instructions = "how to run" in line.casefold() and "✅ done" not in line
        chunks: list[tuple[str, bool]] = []
        cursor = 0
        pending_row = False
        while cursor < len(line):
            marker = "-->" if in_metadata_comment else "<!--"
            boundary = line.find(marker, cursor)
            if boundary < 0:
                segment = line[cursor:]
                if not in_metadata_comment and "🟡 todo" in segment:
                    pending_row = True
                chunks.append((segment, in_metadata_comment))
                break
            segment_end = boundary + len(marker)
            segment = line[cursor:segment_end]
            if not in_metadata_comment and "🟡 todo" in segment:
                pending_row = True
            chunks.append((segment, in_metadata_comment))
            in_metadata_comment = not in_metadata_comment
            cursor = segment_end
        if cursor == len(line) and not chunks:
            chunks.append((line, in_metadata_comment))
        if completed_section_level is None and (
            pending_row or (in_run_instructions and "✅ done" not in line)
        ):
            output.extend(
                _rewrite_file_content(
                    segment, path, future_path, path_rewrites, rewrites, root
                )
                if not in_comment
                else segment
                for segment, in_comment in chunks
            )
        else:
            output.extend(segment for segment, _ in chunks)
    return "".join(output)


def _render_for_file(
    path: str,
    data: bytes,
    future_path: str,
    moves: list[dict[str, str]],
    path_rewrites: list[dict[str, str]],
    rewrites: list[dict[str, str]],
    root: Path | None = None,
    include_generated_page: bool = False,
) -> bytes:
    if path.startswith("scripts/pe/fixtures/"):
        return data
    if path.startswith(".metadata/"):
        text = data.decode("utf-8")
        frontmatter = re.match(r"\ufeff?---\r?\n.*?\r?\n---(?:\r?\n|$)", text, re.DOTALL)
        if frontmatter is None:
            return data
        move_map = {item["source"]: item["target"] for item in moves}
        header = frontmatter.group()
        pattern = re.compile(
            r"^(document_path:[ \t]*)([\"']?)([^\"'\r\n]+?)\2[ \t]*(?=\r?$)", re.MULTILINE
        )
        updated = pattern.sub(
            lambda match: (
                f'{match[1]}{match[2]}{move_map[match[3]]}{match[2]}'
                if match[3] in move_map else match.group()
            ),
            header,
        )
        return (updated + text[frontmatter.end():]).encode("utf-8")
    if _is_generated_page(path) and not include_generated_page:
        return data
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise GuidanceMoveError(f"cannot rewrite non-UTF-8 text file: {path}") from exc
    if _is_plan(path):
        return _rewrite_plan_pending_rows(
            text, path, future_path, path_rewrites, rewrites, root
        ).encode("utf-8")
    return _rewrite_file_content(
        text, path, future_path, path_rewrites, rewrites, root
    ).encode("utf-8")


def _existing_parent_directories(root: Path, relative_paths: list[str]) -> list[str]:
    directories: set[str] = set()
    for relative in relative_paths:
        parent = PurePosixPath(relative).parent
        while str(parent) != ".":
            directory = str(parent)
            path = _inside_root(root, directory, "source directory")
            if path.is_symlink() or not path.is_dir():
                break
            directories.add(directory)
            parent = parent.parent
    return sorted(directories, key=lambda item: (len(PurePosixPath(item).parts), item))


def _missing_parent_directories(root: Path, relative_paths: list[str]) -> list[str]:
    directories: set[str] = set()
    for relative in relative_paths:
        parent = PurePosixPath(relative).parent
        while str(parent) != ".":
            directory = str(parent)
            path = _inside_root(root, directory, "target directory")
            if path.exists() or path.is_symlink():
                if path.is_symlink() or not path.is_dir():
                    break
            else:
                directories.add(directory)
            parent = parent.parent
    return sorted(directories, key=lambda item: (len(PurePosixPath(item).parts), item))


def _restore_directories(root: Path, directories: list[str]) -> None:
    for relative in sorted(directories, key=lambda item: (len(PurePosixPath(item).parts), item)):
        path = _inside_root(root, _repo_path(relative, "journal directory"), "journal directory")
        if path.exists() or path.is_symlink():
            if path.is_symlink() or not path.is_dir():
                raise GuidanceMoveError(f"refusing to replace non-directory: {relative}")
        else:
            path.mkdir()


def _prune_empty_folders(root: Path, directories: list[str]) -> list[str]:
    pruned: list[str] = []
    for relative in sorted(
        set(directories),
        key=lambda item: (len(PurePosixPath(item).parts), item),
        reverse=True,
    ):
        path = _inside_root(root, _repo_path(relative, "directory to prune"), "directory to prune")
        if path.is_symlink() or not path.is_dir():
            continue
        try:
            next(path.iterdir())
        except StopIteration:
            path.rmdir()
            pruned.append(relative)
        except FileNotFoundError:
            continue
    return pruned


def _rewrite_coverage_inventory(
    original: bytes,
    inventory: str,
    move_map: dict[str, str],
    retired_sources: set[str],
) -> tuple[bytes, list[dict[str, str]], list[dict[str, str]]]:
    try:
        content = original.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise GuidanceMoveError(f"cannot rewrite non-UTF-8 coverage inventory: {inventory}") from exc

    lines = content.splitlines(keepends=True)
    if not lines or lines[0].rstrip("\r\n") != "---":
        raise GuidanceMoveError(f"coverage inventory has no YAML frontmatter: {inventory}")
    closing = next(
        (index for index in range(1, len(lines)) if lines[index].rstrip("\r\n") == "---"),
        None,
    )
    if closing is None:
        raise GuidanceMoveError(f"coverage inventory has unterminated YAML frontmatter: {inventory}")

    coverage_header = next(
        (
            index
            for index in range(1, closing)
            if lines[index].rstrip("\r\n") == "coverage_inputs:"
        ),
        None,
    )
    if coverage_header is None:
        raise GuidanceMoveError(f"coverage inventory has no coverage_inputs mapping: {inventory}")

    block_end = coverage_header + 1
    while block_end < closing:
        line = lines[block_end]
        if line.strip() and not line[:1].isspace():
            break
        block_end += 1

    entries: list[tuple[str, str, str, str]] = []
    rewritten: list[dict[str, str]] = []
    dependents: list[dict[str, str]] = []
    seen_keys: set[str] = set()
    for line in lines[coverage_header + 1 : block_end]:
        if not line.strip():
            continue
        if line.lstrip().startswith("#"):
            raise GuidanceMoveError(
                f"coverage_inputs comments cannot be reordered safely: {inventory}"
            )
        ending = "\r\n" if line.endswith("\r\n") else "\n" if line.endswith("\n") else ""
        body = line[: -len(ending)] if ending else line
        match = re.fullmatch(r"(?P<indent>[ \t]+)(?P<key>[^:]+):(?P<value>.*)", body)
        if match is None:
            raise GuidanceMoveError(f"invalid coverage_inputs entry in {inventory}")
        raw_key = match.group("key").strip()
        key = raw_key[1:-1] if len(raw_key) >= 2 and raw_key[0] == raw_key[-1] and raw_key[0] in {"'", '"'} else raw_key
        target = move_map.get(key, key)
        if key in retired_sources:
            dependents.append(
                {"inventory": inventory, "path": key, "digest": match.group("value").strip()}
            )
        if target != key:
            rewritten.append(
                {
                    "inventory": inventory,
                    "source": key,
                    "target": target,
                    "digest": match.group("value").strip(),
                }
            )
        if target in seen_keys:
            raise GuidanceMoveError(f"coverage_inputs key collision in {inventory}: {target}")
        seen_keys.add(target)
        entries.append(
            (
                target,
                match.group("indent"),
                match.group("value"),
                ending,
            )
        )

    if not rewritten:
        return original, [], dependents

    sorted_entries = sorted(entries, key=lambda item: item[0])
    replacement = "".join(
        f"{indent}{key}:{value}{ending}"
        for key, indent, value, ending in sorted_entries
    )
    updated = "".join(lines[: coverage_header + 1]) + replacement + "".join(lines[block_end:])
    return updated.encode("utf-8"), rewritten, dependents


def apply_batch(manifest: dict[str, Any], root: Path, journal_path: Path) -> dict[str, Any]:
    root = root.resolve()
    (
        moves,
        rewrites,
        retirements,
        aliases,
        reference_files,
        link_repairs,
        file_updates,
        file_creations,
        coverage_inventories,
    ) = _validated_manifest(manifest, root)
    move_map = {item["source"]: item["target"] for item in moves}
    path_rewrites = moves + aliases
    retired_sources = {item["source"] for item in retirements}
    expected_source_hashes = {
        item["source"]: item["expected_sha256"]
        for item in moves + retirements
        if "expected_sha256" in item
    }
    source_paths = [item["source"] for item in moves + retirements]
    source_directories = _existing_parent_directories(root, source_paths)
    created_directories = _missing_parent_directories(
        root,
        [item["target"] for item in moves]
        + [item["path"] for item in file_creations],
    )
    journal_path = journal_path.resolve()
    if journal_path.exists():
        raise GuidanceMoveError(f"journal already exists: {journal_path}")

    candidates = _text_files(root)
    candidates.update(move_map)
    candidates.update(retired_sources)
    candidates.update(reference_files)
    candidates.update(item["path"] for item in file_updates)
    candidates.update(coverage_inventories)
    file_update_map = {
        item["path"]: item["content"].encode("utf-8") for item in file_updates
    }
    link_repairs_by_page: dict[str, list[dict[str, Any]]] = {}
    for repair in link_repairs:
        link_repairs_by_page.setdefault(repair["page"], []).append(repair)
    original_by_path: dict[str, bytes] = {}
    final_by_path: dict[str, bytes] = {}
    preimages: dict[str, str] = {}
    postimages: dict[str, str] = {}
    move_digests: list[dict[str, str]] = []
    rewritten_files: list[str] = []
    coverage_inputs_rewritten: list[dict[str, str]] = []
    coverage_inputs_dependents: list[dict[str, str]] = []

    for relative in sorted(candidates):
        path = _inside_root(root, relative, "reference file")
        if not path.is_file() or path.is_symlink():
            continue
        original = path.read_bytes()
        expected_source_hash = expected_source_hashes.get(relative)
        if expected_source_hash is not None and _sha256(original) != expected_source_hash:
            raise GuidanceMoveError(f"batch source changed after validation: {relative}")
        if relative in retired_sources:
            original_by_path[relative] = original
            preimages[relative] = base64.b64encode(original).decode("ascii")
            continue
        if relative in coverage_inventories:
            updated, rewritten, dependents = _rewrite_coverage_inventory(
                original, relative, move_map, retired_sources
            )
            coverage_inputs_rewritten.extend(rewritten)
            coverage_inputs_dependents.extend(dependents)
            if updated != original:
                original_by_path[relative] = original
                final_by_path[relative] = updated
                preimages[relative] = base64.b64encode(original).decode("ascii")
                postimages[relative] = _sha256(updated)
                rewritten_files.append(relative)
            continue
        if relative in file_update_map:
            update = next(item for item in file_updates if item["path"] == relative)
            if _sha256(original) != update["expected_sha256"]:
                raise GuidanceMoveError(f"file update input changed after validation: {relative}")
            updated = file_update_map[relative]
            original_by_path[relative] = original
            final_by_path[relative] = updated
            preimages[relative] = base64.b64encode(original).decode("ascii")
            postimages[relative] = _sha256(updated)
            if updated != original:
                rewritten_files.append(relative)
            continue
        repairs = link_repairs_by_page.get(relative, [])
        render_input = original
        if repairs:
            try:
                repaired_text = _apply_link_repairs(original.decode("utf-8"), relative, repairs)
            except UnicodeDecodeError as exc:
                raise GuidanceMoveError(
                    f"cannot rewrite non-UTF-8 link-repair page: {relative}"
                ) from exc
            render_input = repaired_text.encode("utf-8")
        future = move_map.get(relative, relative)
        updated = _render_for_file(
            relative,
            render_input,
            future,
            moves,
            path_rewrites,
            rewrites,
            root,
            include_generated_page=relative in reference_files,
        )
        if relative in move_map or updated != original:
            original_by_path[relative] = original
            final_by_path[future] = updated
            preimages[relative] = base64.b64encode(original).decode("ascii")
            postimages[future] = _sha256(updated)
            if updated != original:
                rewritten_files.append(relative)

    for item in file_creations:
        relative = item["path"]
        updated = item["content"].encode("utf-8")
        final_by_path[relative] = updated
        postimages[relative] = _sha256(updated)

    for item in moves:
        source = item["source"]
        target = item["target"]
        if source not in original_by_path:
            raise GuidanceMoveError(f"move source was not included in the batch: {source}")
        move_digests.append(
            {
                "source": source,
                "target": target,
                "source_sha256": _sha256(original_by_path[source]),
                "expected_sha256": postimages[target],
                "target_sha256": postimages[target],
            }
        )

    journal: dict[str, Any] = {
        "format": 1,
        "batch": str(manifest.get("batch", "unnamed")),
        "moves": moves,
        "retirements": retirements,
        "reference_files": reference_files,
        "link_repairs": link_repairs,
        "file_updates": [
            {"path": item["path"], "expected_sha256": item["expected_sha256"]}
            for item in file_updates
        ],
        "file_creations": [item["path"] for item in file_creations],
        "coverage_inventories": coverage_inventories,
        "coverage_inputs_rewritten": coverage_inputs_rewritten,
        "coverage_inputs_dependents": coverage_inputs_dependents,
        "old_to_new": move_map,
        "aliases": aliases,
        "rewrites": rewrites,
        "rewritten_files": rewritten_files,
        "move_digests": move_digests,
        "preimages": preimages,
        "postimages": postimages,
        "source_directories": source_directories,
        "created_directories": created_directories,
        "pruned_directories": [],
    }
    _atomic_write(journal_path, json.dumps(journal, ensure_ascii=False, indent=2).encode("utf-8"))

    try:
        for relative, expected in original_by_path.items():
            path = _inside_root(root, relative, "reference file")
            if path.is_symlink() or not path.is_file() or path.read_bytes() != expected:
                raise GuidanceMoveError(f"input changed after the batch was prepared: {relative}")
        for item in moves:
            target_path = _inside_root(root, item["target"], "move target")
            if target_path.exists():
                raise GuidanceMoveError(f"move target appeared after validation: {item['target']}")
        for item in file_creations:
            target_path = _inside_root(root, item["path"], "file creation target")
            if target_path.exists() or target_path.is_symlink():
                raise GuidanceMoveError(
                    f"file creation target appeared after validation: {item['path']}"
                )
        for relative in created_directories:
            path = _inside_root(root, relative, "target directory")
            if path.exists() or path.is_symlink():
                raise GuidanceMoveError(f"target directory appeared after validation: {relative}")
        for relative, data in sorted(final_by_path.items()):
            _atomic_write(_inside_root(root, relative, "output path"), data)
        for item in moves + retirements:
            source = item["source"]
            source_path = _inside_root(root, source, "batch source")
            if source_path.is_symlink() or not source_path.is_file():
                raise GuidanceMoveError(f"batch source changed after validation: {source}")
            if source_path.read_bytes() != original_by_path[source]:
                raise GuidanceMoveError(f"batch source changed after validation: {source}")
            source_path.unlink()
        journal["pruned_directories"] = _prune_empty_folders(root, source_directories)
        _atomic_write(journal_path, json.dumps(journal, ensure_ascii=False, indent=2).encode("utf-8"))
    except (OSError, GuidanceMoveError) as exc:
        try:
            _rollback_partial(journal, root)
        except (OSError, GuidanceMoveError) as rollback_error:
            raise GuidanceMoveError(
                f"batch failed ({exc}); rollback also failed ({rollback_error}); journal: {journal_path}"
            ) from rollback_error
        journal_path.unlink(missing_ok=True)
        if isinstance(exc, GuidanceMoveError):
            raise GuidanceMoveError(f"batch failed and was rolled back: {exc}") from exc
        raise GuidanceMoveError(f"batch failed and was rolled back: {exc}") from exc

    return {
        "batch": journal["batch"],
        "moves": len(moves),
        "retirements": len(retirements),
        "file_updates": len(file_updates),
        "file_creations": len(file_creations),
        "pruned_directories": journal["pruned_directories"],
        "rewritten_files": len(rewritten_files),
        "old_to_new": move_map,
        "journal": str(journal_path),
        "move_digests": move_digests,
        "coverage_inputs_rewritten": coverage_inputs_rewritten,
        "coverage_inputs_dependents": coverage_inputs_dependents,
    }


def _load_journal(path: Path) -> dict[str, Any]:
    value = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(value, dict) or value.get("format") != 1:
        raise GuidanceMoveError("journal must be a format-1 JSON object")
    moves = value.get("moves")
    retirements = value.get("retirements", [])
    preimages = value.get("preimages")
    postimages = value.get("postimages")
    old_to_new = value.get("old_to_new")
    file_updates = value.get("file_updates", [])
    file_creations = value.get("file_creations", [])
    if not isinstance(moves, list) or not isinstance(retirements, list):
        raise GuidanceMoveError("journal.moves and journal.retirements must be lists")
    if not moves and not retirements and not file_updates and not file_creations:
        raise GuidanceMoveError("journal must contain at least one operation")
    if not isinstance(preimages, dict) or not isinstance(postimages, dict):
        raise GuidanceMoveError("journal preimages and postimages must be objects")
    if not isinstance(old_to_new, dict):
        raise GuidanceMoveError("journal.old_to_new must be an object")
    if not isinstance(file_updates, list) or not isinstance(file_creations, list):
        raise GuidanceMoveError("journal.file_updates and journal.file_creations must be lists")
    normalized_moves: list[dict[str, str]] = []
    for index, item in enumerate(moves):
        if not isinstance(item, dict):
            raise GuidanceMoveError(f"journal.moves[{index}] must be an object")
        source = _repo_path(item.get("source"), f"journal.moves[{index}].source")
        target = _repo_path(item.get("target"), f"journal.moves[{index}].target")
        if source == target:
            raise GuidanceMoveError(f"journal.moves[{index}] has identical source and target")
        normalized_moves.append({"source": source, "target": target})
    normalized_retirements: list[dict[str, str]] = []
    for index, item in enumerate(retirements):
        if not isinstance(item, dict):
            raise GuidanceMoveError(f"journal.retirements[{index}] must be an object")
        source = _repo_path(item.get("source"), f"journal.retirements[{index}].source")
        successor = _repo_path(item.get("successor"), f"journal.retirements[{index}].successor")
        if source == successor:
            raise GuidanceMoveError(f"journal.retirements[{index}] has identical source and successor")
        normalized_retirements.append({"source": source, "successor": successor})
    for relative, encoded in preimages.items():
        _repo_path(relative, "journal preimage path")
        if not isinstance(encoded, str):
            raise GuidanceMoveError(f"journal preimage is not base64 text: {relative}")
        try:
            base64.b64decode(encoded, validate=True)
        except (ValueError, base64.binascii.Error) as exc:
            raise GuidanceMoveError(f"journal preimage is invalid base64: {relative}") from exc
    for relative, digest in postimages.items():
        _repo_path(relative, "journal postimage path")
        if not isinstance(digest, str) or not re.fullmatch(r"[0-9a-f]{64}", digest):
            raise GuidanceMoveError(f"journal postimage digest is invalid: {relative}")
    normalized_map = {
        _repo_path(source, "journal old_to_new source"): _repo_path(target, "journal old_to_new target")
        for source, target in old_to_new.items()
    }
    if normalized_map != {item["source"]: item["target"] for item in normalized_moves}:
        raise GuidanceMoveError("journal.old_to_new does not match journal.moves")
    normalized_updates: list[dict[str, str]] = []
    update_paths: set[str] = set()
    for index, item in enumerate(file_updates):
        if not isinstance(item, dict):
            raise GuidanceMoveError(f"journal.file_updates[{index}] must be an object")
        relative = _repo_path(item.get("path"), f"journal.file_updates[{index}].path")
        digest = item.get("expected_sha256")
        if not isinstance(digest, str) or not re.fullmatch(r"[0-9a-f]{64}", digest):
            raise GuidanceMoveError(
                f"journal.file_updates[{index}].expected_sha256 is invalid"
            )
        if relative in update_paths:
            raise GuidanceMoveError(f"journal.file_updates contains duplicate path: {relative}")
        if relative not in preimages or relative not in postimages:
            raise GuidanceMoveError(f"journal.file_update is missing its preimage or postimage: {relative}")
        update_paths.add(relative)
        normalized_updates.append({"path": relative, "expected_sha256": digest})
    normalized_creations: list[str] = []
    creation_paths: set[str] = set()
    for index, raw in enumerate(file_creations):
        relative = _repo_path(raw, f"journal.file_creations[{index}]")
        if relative in creation_paths or relative in update_paths:
            raise GuidanceMoveError(f"journal.file_creations contains duplicate path: {relative}")
        if relative in preimages or relative not in postimages:
            raise GuidanceMoveError(f"journal.file_creation has an invalid image record: {relative}")
        creation_paths.add(relative)
        normalized_creations.append(relative)
    for field in ("source_directories", "created_directories", "pruned_directories"):
        directories = value.get(field, [])
        if not isinstance(directories, list):
            raise GuidanceMoveError(f"journal.{field} must be a list")
        normalized_directories = [_repo_path(item, f"journal.{field} path") for item in directories]
        if len(set(normalized_directories)) != len(normalized_directories):
            raise GuidanceMoveError(f"journal.{field} contains duplicate paths")
        value[field] = normalized_directories
    value["moves"] = normalized_moves
    value["retirements"] = normalized_retirements
    value["old_to_new"] = normalized_map
    value["file_updates"] = normalized_updates
    value["file_creations"] = normalized_creations
    return value


def _rollback_partial(journal: dict[str, Any], root: Path) -> None:
    move_map = journal["old_to_new"]
    postimages = journal["postimages"]
    _restore_directories(root, journal.get("source_directories", []))
    for relative in journal.get("file_creations", []):
        path = _inside_root(root, relative, "journal file creation")
        if path.exists() or path.is_symlink():
            if (
                path.is_symlink()
                or not path.is_file()
                or _sha256(path.read_bytes()) != postimages.get(relative)
            ):
                raise GuidanceMoveError(f"refusing to remove changed created file: {relative}")
            path.unlink()
    for relative, encoded in sorted(journal["preimages"].items()):
        original_path = _repo_path(relative, "journal preimage path")
        original = base64.b64decode(encoded, validate=True)
        future = _repo_path(move_map.get(original_path, original_path), "journal future path")
        future_path = _inside_root(root, future, "journal postimage")
        expected = postimages.get(future)
        if future != original_path and future_path.exists():
            if (
                expected is None
                or future_path.is_symlink()
                or not future_path.is_file()
                or _sha256(future_path.read_bytes()) != expected
            ):
                raise GuidanceMoveError(f"refusing to remove changed rollback target: {future}")
            future_path.unlink()

        destination = _inside_root(root, original_path, "journal preimage")
        if destination.exists() or destination.is_symlink():
            if destination.is_symlink() or not destination.is_file():
                raise GuidanceMoveError(f"refusing to overwrite changed rollback source: {original_path}")
            current = destination.read_bytes()
            if current == original:
                continue
            if expected is None or _sha256(current) != expected:
                raise GuidanceMoveError(f"refusing to overwrite changed rollback source: {original_path}")
        _atomic_write(destination, original)
    _prune_empty_folders(root, journal.get("created_directories", []))


def reverse_batch(journal: dict[str, Any], root: Path) -> dict[str, Any]:
    root = root.resolve()
    moves = journal["moves"]
    preimages = journal["preimages"]
    postimages = journal["postimages"]
    move_sources = {_repo_path(item["source"], "journal move source") for item in moves}
    move_targets = {_repo_path(item["target"], "journal move target") for item in moves}
    file_creations = {
        _repo_path(item, "journal file creation")
        for item in journal.get("file_creations", [])
    }
    retired_sources = {
        _repo_path(item["source"], "journal retirement source")
        for item in journal.get("retirements", [])
    }

    for relative, expected in postimages.items():
        path = _inside_root(root, _repo_path(relative, "journal postimage path"), "journal postimage")
        if path.is_symlink() or not path.is_file() or _sha256(path.read_bytes()) != expected:
            raise GuidanceMoveError(f"post-move content changed; refusing to reverse: {relative}")
    for relative in move_sources:
        path = _inside_root(root, relative, "journal move source")
        if path.exists() or path.is_symlink():
            raise GuidanceMoveError(f"original move source was recreated; refusing to reverse: {relative}")
    for relative in retired_sources:
        path = _inside_root(root, relative, "journal retirement source")
        if path.exists() or path.is_symlink():
            raise GuidanceMoveError(f"retired source was recreated; refusing to reverse: {relative}")

    if move_targets & file_creations:
        raise GuidanceMoveError("journal file creations overlap move targets")
    for relative in sorted(move_targets):
        target = _inside_root(root, relative, "journal move target")
        if target.is_symlink() or not target.is_file():
            raise GuidanceMoveError(f"refusing to remove non-file move target: {relative}")
        target.unlink()
    for relative in sorted(file_creations):
        target = _inside_root(root, relative, "journal file creation")
        if target.is_symlink() or not target.is_file():
            raise GuidanceMoveError(f"refusing to remove non-file created target: {relative}")
        target.unlink()
    _restore_directories(root, journal.get("source_directories", []))
    for relative, encoded in sorted(preimages.items()):
        destination = _inside_root(root, _repo_path(relative, "journal preimage path"), "journal preimage")
        _atomic_write(destination, base64.b64decode(encoded, validate=True))
    _prune_empty_folders(root, journal.get("created_directories", []))
    return {
        "batch": journal.get("batch", "unnamed"),
        "restored_files": len(preimages),
        "restored_retirements": len(retired_sources),
        "removed_created_files": len(file_creations),
    }


def replay_batch(manifest: dict[str, Any], root: Path) -> dict[str, Any]:
    with tempfile.TemporaryDirectory(prefix="guidance-move-replay-") as directory:
        journal_path = Path(directory) / "replay.json"
        applied = apply_batch(manifest, root, journal_path)
        journal = _load_journal(journal_path)
        reversed_result = reverse_batch(journal, root)
        return {
            "batch": applied["batch"],
            "replayed_moves": applied["moves"],
            "restored_files": reversed_result["restored_files"],
            "replay": "pass",
        }


def _load_object(path: Path) -> dict[str, Any]:
    value = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(value, dict):
        raise GuidanceMoveError(f"{path}: expected a JSON object")
    return value


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Apply and reverse guidance move batches.")
    commands = parser.add_subparsers(dest="command", required=True)
    apply_command = commands.add_parser("apply", help="Apply a move manifest and write its journal.")
    apply_command.add_argument("--manifest", required=True, type=Path)
    apply_command.add_argument("--root", type=Path, default=REPOSITORY_ROOT)
    apply_command.add_argument("--journal", required=True, type=Path)
    reverse_command = commands.add_parser("reverse", help="Restore a journaled move batch.")
    reverse_command.add_argument("--journal", required=True, type=Path)
    reverse_command.add_argument("--root", type=Path, default=REPOSITORY_ROOT)
    replay_command = commands.add_parser("replay", help="Apply and reverse a manifest in a fixture root.")
    replay_command.add_argument("--manifest", required=True, type=Path)
    replay_command.add_argument("--root", required=True, type=Path)
    args = parser.parse_args(argv)

    try:
        if args.command == "apply":
            result = apply_batch(_read_manifest(args.manifest), args.root, args.journal)
        elif args.command == "reverse":
            result = reverse_batch(_load_journal(args.journal), args.root)
        else:
            result = replay_batch(_read_manifest(args.manifest), args.root)
    except (OSError, UnicodeError, json.JSONDecodeError, GuidanceMoveError) as exc:
        print(f"guidance_move: error: {exc}", file=sys.stderr)
        return 2
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
