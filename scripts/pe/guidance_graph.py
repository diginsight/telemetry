#!/usr/bin/env python3
"""Measure static guidance-route coupling from a classified inventory baseline."""

from __future__ import annotations

import argparse
from collections import Counter
import hashlib
import json
import posixpath
from pathlib import Path
import sys
from typing import Any


REFERENCE_CLASSES = {"resolved", "example", "live-unresolved", "historical"}
REPOSITORY_ROOT = Path(__file__).resolve().parents[2]


def _repo_path(value: Any, label: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{label} must be a non-empty repository-relative path")
    path = value.replace("\\", "/").strip()
    if path.startswith("/") or ":" in path:
        raise ValueError(f"{label} must be repository-relative: {value}")
    normalized = posixpath.normpath(path)
    if normalized in {".", ".."} or normalized.startswith("../"):
        raise ValueError(f"{label} escapes the repository: {value}")
    return normalized


def _list(value: Any, label: str) -> list[dict[str, Any]]:
    if not isinstance(value, list) or any(not isinstance(item, dict) for item in value):
        raise ValueError(f"{label} must be a list of objects")
    return value


def build_report(
    inventory: dict[str, Any],
    reference_baseline: dict[str, Any],
    repository_root: Path | None = None,
) -> dict[str, Any]:
    """Return unique resolved-neighbor counts and a fingerprint-checked route ranking."""
    if not isinstance(inventory, dict) or not isinstance(reference_baseline, dict):
        raise ValueError("inventory and reference baseline must be JSON objects")

    files = _list(inventory.get("files"), "inventory.files")
    samples = _list(inventory.get("load_samples"), "inventory.load_samples")
    capabilities = _list(inventory.get("capabilities"), "inventory.capabilities")
    references = _list(reference_baseline.get("references"), "reference_baseline.references")

    file_hashes: dict[str, str] = {}
    for item in files:
        path = _repo_path(item.get("path"), "inventory file path")
        digest = item.get("sha256")
        if not isinstance(digest, str) or len(digest) != 64:
            raise ValueError(f"inventory file {path} has no SHA-256 fingerprint")
        if path in file_hashes:
            raise ValueError(f"duplicate inventory file path: {path}")
        file_hashes[path] = digest.lower()

    edges: set[tuple[str, str]] = set()
    class_counts: Counter[str] = Counter()
    for item in references:
        source = _repo_path(item.get("source"), "reference source")
        reference_class = item.get("class")
        if reference_class not in REFERENCE_CLASSES:
            raise ValueError(f"unknown reference class for {source}: {reference_class!r}")
        class_counts[reference_class] += 1
        if reference_class == "resolved":
            target = _repo_path(item.get("resolved"), f"resolved target from {source}")
            if source != target:
                edges.add((source, target))

    root = repository_root.resolve() if repository_root is not None else None
    route_rows: list[dict[str, Any]] = []
    for sample in samples:
        task = sample.get("task")
        if not isinstance(task, str) or not task.strip():
            raise ValueError("each load sample must have a task name")
        entry = _repo_path(sample.get("entry"), f"{task} entry")
        expected_hash = sample.get("sha256") or file_hashes.get(entry)
        if entry not in file_hashes or expected_hash != file_hashes[entry]:
            raise ValueError(f"{task} entry fingerprint does not match the inventory")
        if root is not None:
            candidate = root / Path(entry)
            try:
                candidate.resolve().relative_to(root)
            except ValueError as exc:
                raise ValueError(f"{task} entry escapes the repository: {entry}") from exc
            if not candidate.is_file():
                raise ValueError(f"{task} entry is missing: {entry}")
            actual_hash = hashlib.sha256(candidate.read_bytes()).hexdigest()
            if actual_hash != expected_hash:
                raise ValueError(f"{task} entry changed since the inventory: {entry}")

        inbound = {source for source, target in edges if target == entry}
        outbound = {target for source, target in edges if source == entry}
        route_rows.append(
            {
                "task": task,
                "entry": entry,
                "entry_words": sample.get("entry_words"),
                "inbound_neighbors": len(inbound),
                "outbound_neighbors": len(outbound),
                "coupling_score": len(inbound) + len(outbound),
            }
        )

    if not route_rows:
        raise ValueError("inventory.load_samples must contain at least one route")
    ranked = sorted(route_rows, key=lambda row: (row["coupling_score"], row["task"]))
    lowest_score = ranked[0]["coupling_score"]
    lowest = [row for row in ranked if row["coupling_score"] == lowest_score]

    return {
        "inventory_files": len(file_hashes),
        "catalogued_capabilities": len(capabilities),
        "classified_reference_occurrences": dict(sorted(class_counts.items())),
        "unique_resolved_edges": len(edges),
        "metric": (
            "Distinct resolved source-to-target file neighbors for each sampled entry; "
            "inbound plus outbound. Examples, historical and live-unresolved references "
            "are counted by class but excluded from coupling."
        ),
        "limitations": (
            "Static lexical references are not proof of host discovery, runtime loading, "
            "or task outcomes."
        ),
        "routes": ranked,
        "lowest_coupling_score": lowest_score,
        "lowest_coupling_candidates": lowest,
        "unique_lowest_coupling_candidate": lowest[0] if len(lowest) == 1 else None,
    }


def _load_object(path: Path) -> dict[str, Any]:
    value = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(value, dict):
        raise ValueError(f"{path}: expected a JSON object")
    return value


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Rank sampled guidance routes by static resolved-reference coupling."
    )
    parser.add_argument("--inventory", required=True, type=Path)
    parser.add_argument("--references", required=True, type=Path)
    parser.add_argument("--root", type=Path, default=REPOSITORY_ROOT)
    args = parser.parse_args(argv)
    try:
        report = build_report(
            _load_object(args.inventory),
            _load_object(args.references),
            repository_root=args.root,
        )
    except (OSError, UnicodeError, json.JSONDecodeError, ValueError) as exc:
        print(f"guidance_graph: error: {exc}", file=sys.stderr)
        return 2
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
