#!/usr/bin/env python3
"""Deterministic mechanics for aligning shared guidance between this repository and one or more peers.

The judgement (direction, rationale, portability) stays with 10.40-align-pe-artifacts.prompt.md;
this tool only hashes, classifies, archives, copies, records and verifies, so one run replaces
hundreds of per-file reads and every write is reversible and receipted. `matrix` groups content
variants across every peer so a variant shared by several peers is judged once; the other
commands work on one peer at a time, with the hub as the only side every peer is synced with.
"""

from __future__ import annotations

import argparse
import csv
import fnmatch
import hashlib
import json
import shutil
import subprocess
import sys
from collections import Counter
from pathlib import Path, PurePosixPath

import yaml


SURFACE_DIRS = (".github", ".copilot", ".metadata", "scripts")
IDENTITY_FILES = ("AGENTS.md", "authoring-config.yml", "metadata.yml")
SKIPPED_PARTS = {".git", "__pycache__", ".pytest_cache", "node_modules"}
SKIPPED_SUFFIXES = (".pyc",)
DIRECTIONS = ("push", "pull", "retire", "localize")
LEGACY_ROOT = ".copilot/legacy"
MOJIBAKE = "\u00e2\u20ac"


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def normalised_sha256(data: bytes) -> str:
    lines = data.replace(b"\r\n", b"\n").split(b"\n")
    return sha256(b"\n".join(line.rstrip() for line in lines).rstrip(b"\n"))


def local_patterns(root: Path) -> tuple[list[str], bool]:
    """Return the root's declared local-only globs and whether the declaration exists."""
    config = root / "authoring-config.yml"
    if not config.is_file():
        return [], False
    value = yaml.safe_load(config.read_text(encoding="utf-8")) or {}
    alignment = value.get("alignment") if isinstance(value, dict) else None
    patterns = alignment.get("local_paths") if isinstance(alignment, dict) else None
    if not isinstance(patterns, list):
        return [], False
    return [str(pattern) for pattern in patterns if str(pattern).strip()], True


def is_local(path: str, patterns: list[str]) -> bool:
    return path in IDENTITY_FILES or any(fnmatch.fnmatchcase(path, pattern) for pattern in patterns)


def walk(root: Path) -> dict[str, bytes]:
    files: dict[str, bytes] = {}
    for directory in SURFACE_DIRS:
        base = root / directory
        if not base.is_dir():
            continue
        for path in base.rglob("*"):
            if not path.is_file() or path.name.endswith(SKIPPED_SUFFIXES):
                continue
            relative = path.relative_to(root)
            if SKIPPED_PARTS.intersection(relative.parts):
                continue
            files[relative.as_posix()] = path.read_bytes()
    for name in IDENTITY_FILES:
        if (root / name).is_file():
            files[name] = (root / name).read_bytes()
    return files


def base_blob(repository: Path, reference: str, path: str) -> bytes | None:
    result = subprocess.run(["git", "-C", str(repository), "show", f"{reference}:{path}"], capture_output=True)
    return result.stdout if result.returncode == 0 else None


def relation(local: bytes | None, peer: bytes | None, base: bytes | None) -> str:
    if local is not None and peer is not None and normalised_sha256(local) == normalised_sha256(peer):
        return "whitespace-only"
    if base is None:
        return "no-base"
    base_hash = normalised_sha256(base)
    local_moved = local is None or normalised_sha256(local) != base_hash
    peer_moved = peer is None or normalised_sha256(peer) != base_hash
    if local_moved and peer_moved:
        return "both-moved"
    return "local-moved" if local_moved else "peer-moved"


def area(path: str) -> str:
    parts = path.split("/")
    return "(root)" if len(parts) == 1 else "/".join(parts[:2])


def inventory(local_root: Path, peer_root: Path, base: str | None, base_repository: Path) -> dict:
    local_globs, local_declared = local_patterns(local_root)
    peer_globs, peer_declared = local_patterns(peer_root)
    local_files, peer_files = walk(local_root), walk(peer_root)
    rows, exceptions = [], {"local": {}, "peer": {}}
    for path in sorted(set(local_files) | set(peer_files)):
        local, peer = local_files.get(path), peer_files.get(path)
        if is_local(path, local_globs) or is_local(path, peer_globs):
            if local is not None:
                exceptions["local"][path] = sha256(local)
            if peer is not None:
                exceptions["peer"][path] = sha256(peer)
            rows.append({"path": path, "state": "local-exception"})
            continue
        if local is not None and peer is not None:
            state = "identical" if local == peer else "differing"
        else:
            state = "local-only" if local is not None else "peer-only"
        row = {"path": path, "state": state}
        if state != "identical":
            blob = base_blob(base_repository, base, path) if base else None
            row["relation"] = relation(local, peer, blob)
            row["in_base"] = blob is not None
        rows.append(row)
    by_area: dict[str, Counter] = {}
    for row in rows:
        by_area.setdefault(area(row["path"]), Counter())[row["state"]] += 1
    return {
        "local": str(local_root),
        "peer": str(peer_root),
        "base": base,
        "declarations": {"local": local_declared, "peer": peer_declared},
        "summary": dict(Counter(row["state"] for row in rows)),
        "relations": dict(Counter(row.get("relation", "") for row in rows if "relation" in row)),
        "areas": {name: dict(counts) for name, counts in sorted(by_area.items())},
        "local_exceptions": exceptions,
        "rows": rows,
    }


def shape(hub: str | None, variants: dict[str, list[str]]) -> str:
    present = set(variants) - {"absent"}
    if hub is None:
        return "peers-only"
    if not present:
        return "hub-only"
    if present == {hub}:
        return "uniform" if "absent" not in variants else "hub-partial"
    return "peers-agree" if len(present) == 1 else "peers-split"


def matrix(local_root: Path, peer_roots: list[Path]) -> dict:
    """Group every shared path across the hub and all peers by normalised content variant.

    A variant held by several peers is read and decided once; `reader` names one peer holding it.
    A path one peer declares local is excluded for that peer only.
    """
    local_globs, local_declared = local_patterns(local_root)
    peers = {root.name: (root, *local_patterns(root)) for root in peer_roots}
    files = {"local": walk(local_root)} | {name: walk(root) for name, (root, _, _) in peers.items()}
    rows, decisions = [], 0
    for path in sorted(set().union(*files.values())):
        if is_local(path, local_globs):
            continue
        data = files["local"].get(path)
        hub = normalised_sha256(data)[:12] if data is not None else None
        variants: dict[str, list[str]] = {}
        excluded = []
        for name, (_, globs, _) in peers.items():
            if is_local(path, globs):
                excluded.append(name)
                continue
            peer_data = files[name].get(path)
            key = normalised_sha256(peer_data)[:12] if peer_data is not None else "absent"
            variants.setdefault(key, []).append(name)
        if not variants or (hub is None and not (set(variants) - {"absent"})):
            continue
        row_shape = shape(hub, variants)
        if row_shape == "uniform":
            continue
        new = {key: names for key, names in variants.items() if key not in ("absent", hub)}
        decisions += len(new)
        rows.append({
            "path": path,
            "shape": row_shape,
            "hub": hub,
            "variants": variants,
            "reader": {key: names[0] for key, names in new.items()},
            "excluded": excluded,
        })
    uniform = len(set().union(*files.values())) - len(rows)
    return {
        "local": str(local_root),
        "peers": {name: str(root) for name, (root, _, _) in peers.items()},
        "declarations": {"local": local_declared} | {name: declared for name, (_, _, declared) in peers.items()},
        "summary": {"uniform-or-hub-local": uniform, **Counter(row["shape"] for row in rows)},
        "decisions": decisions,
        "rows": rows,
    }


def read_set(path: Path) -> list[tuple[str, str]]:
    with path.open(encoding="utf-8", newline="") as handle:
        entries = [(row["path"].strip(), row["direction"].strip()) for row in csv.DictReader(handle)]
    for relative, direction in entries:
        if direction not in DIRECTIONS:
            raise ValueError(f"{relative}: direction must be one of {', '.join(DIRECTIONS)}")
        posix = PurePosixPath(relative)
        if (not posix.parts or posix.parts[0] not in (*SURFACE_DIRS, *IDENTITY_FILES)
                or "\\" in relative or ":" in relative or ".." in posix.parts or posix.as_posix() != relative):
            raise ValueError(f"{relative}: path must stay within the repository")
    return entries


def digest_or_none(path: Path) -> str | None:
    return sha256(path.read_bytes()) if path.is_file() else None


def snapshot(local_root: Path, peer_root: Path, entries: list[tuple[str, str]], archive: Path) -> dict:
    if (archive / "manifest.json").exists():
        raise ValueError("archive already exists; use a new run directory")
    manifest = {"local_root": str(local_root), "peer_root": str(peer_root), "files": {}}
    paths = [path for path, _ in entries]
    paths.extend(f"{LEGACY_ROOT}/{path}" for path, direction in entries if direction == "localize")
    for relative in paths:
        record = {}
        for side, root in (("local", local_root), ("peer", peer_root)):
            source = root / relative
            if source.resolve() != source.absolute():
                raise ValueError(f"{relative}: linked paths cannot be archived")
            record[side] = digest_or_none(source)
            if record[side] is not None:
                target = archive / side / relative
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(source, target)
        manifest["files"][relative] = record
    archive.mkdir(parents=True, exist_ok=True)
    (archive / "manifest.json").write_text(json.dumps(manifest, indent=1) + "\n", encoding="utf-8")
    return manifest


def apply(local_root: Path, peer_root: Path, entries: list[tuple[str, str]], archive: Path) -> dict:
    manifest = json.loads((archive / "manifest.json").read_text(encoding="utf-8"))
    if Path(manifest["local_root"]) != local_root or Path(manifest["peer_root"]) != peer_root:
        raise ValueError("archive belongs to a different pair of roots")
    local_globs, local_declared = local_patterns(local_root)
    peer_globs, peer_declared = local_patterns(peer_root)
    if not local_declared or not peer_declared:
        raise ValueError("declare alignment.local_paths on both sides before apply")
    receipt = {}
    for relative, record in manifest["files"].items():
        for side, root in (("local", local_root), ("peer", peer_root)):
            path = root / relative
            if path.resolve() != path.absolute() or digest_or_none(path) != record[side]:
                raise ValueError(f"{side}:{relative}: changed since snapshot")
    for relative, direction in entries:
        if is_local(relative, local_globs) or is_local(relative, peer_globs):
            raise ValueError(f"{relative}: declared local; bind its values instead of copying it")
        if relative not in manifest["files"]:
            raise ValueError(f"{relative}: not archived; run snapshot first")
        if direction == "localize":
            destination = f"{LEGACY_ROOT}/{relative}"
            if (not is_local(destination, peer_globs) or destination not in manifest["files"]
                    or (peer_root / destination).exists() or (local_root / relative).exists()
                    or not (peer_root / relative).is_file()):
                raise ValueError(f"{relative}: expected a peer-only source and unused declared local destination")
        elif direction not in DIRECTIONS:
            raise ValueError(f"{relative}: unknown direction {direction}")
    for relative, direction in entries:
        if direction == "localize":
            destination = f"{LEGACY_ROOT}/{relative}"
            target = peer_root / destination
            target.parent.mkdir(parents=True, exist_ok=True)
            (peer_root / relative).rename(target)
            receipt[relative] = {"direction": direction, "sha256": None, "preserved": destination,
                                 "original_sha256": manifest["files"][relative]["peer"]}
            continue
        if direction == "retire":
            for root in (local_root, peer_root):
                (root / relative).unlink(missing_ok=True)
            receipt[relative] = {"direction": direction, "sha256": None}
            continue
        source, target = (local_root, peer_root) if direction == "push" else (peer_root, local_root)
        if not (source / relative).is_file():
            raise ValueError(f"{relative}: source copy missing for {direction}")
        (target / relative).parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source / relative, target / relative)
        receipt[relative] = {"direction": direction, "sha256": digest_or_none(target / relative)}
    return receipt


def rollback(archive: Path) -> int:
    manifest = json.loads((archive / "manifest.json").read_text(encoding="utf-8"))
    restored = 0
    for relative, record in manifest["files"].items():
        for side in ("local", "peer"):
            target = Path(manifest[f"{side}_root"]) / relative
            if record[side] is None:
                target.unlink(missing_ok=True)
            else:
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(archive / side / relative, target)
            restored += 1
    return restored


def text_findings(path: Path) -> list[str]:
    data = path.read_bytes()
    findings = []
    crlf = data.count(b"\r\n")
    if crlf and data.count(b"\n") != crlf:
        findings.append("mixed line endings")
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError:
        return findings
    if "\ufffd" in text:
        findings.append("replacement character")
    if MOJIBAKE in text:
        findings.append("mojibake")
    return findings


def verify(local_root: Path, peer_root: Path, receipt: dict, baseline: dict, changed_local: set[str]) -> list[str]:
    failures = []
    for relative, record in receipt.items():
        if record["direction"] == "localize":
            if digest_or_none(peer_root / record["preserved"]) != record["original_sha256"]:
                failures.append(f"peer:{relative}: original not preserved")
        for side, root in (("local", local_root), ("peer", peer_root)):
            actual = digest_or_none(root / relative)
            if actual != record["sha256"]:
                failures.append(f"{side}:{relative}: expected {record['sha256']}, found {actual}")
            elif actual is not None:
                failures.extend(f"{side}:{relative}: {finding}" for finding in text_findings(root / relative))
    for side, root in (("local", local_root), ("peer", peer_root)):
        for relative, expected in baseline.get("local_exceptions", {}).get(side, {}).items():
            if f"{side}:{relative}" in changed_local:
                continue
            if digest_or_none(root / relative) != expected:
                failures.append(f"{side}:{relative}: local exception changed without being declared")
    return failures


def print_summary(report: dict) -> None:
    print("declarations", report["declarations"])
    print("summary", report["summary"])
    print("relations", report["relations"])
    for name, counts in report["areas"].items():
        if set(counts) != {"identical"}:
            print(f"  {name}: {counts}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--local", type=Path, default=Path.cwd())
    parser.add_argument("--peer", type=Path, help="the one peer for inventory, snapshot, apply and verify")
    parser.add_argument("--folder-peer", type=Path, action="append", default=[],
                        help="explicitly allow this existing non-Git guidance root (repeat per folder)")
    commands = parser.add_subparsers(dest="command", required=True)
    grid = commands.add_parser("matrix", help="group shared paths by content variant across the hub and several peers")
    grid.add_argument("--peers", type=Path, nargs="+", required=True)
    grid.add_argument("--output", type=Path, required=True)
    survey = commands.add_parser("inventory", help="hash and classify both surfaces")
    survey.add_argument("--base", help="commit of the last alignment, resolvable in --base-repository")
    survey.add_argument("--base-repository", choices=("local", "peer"), default="peer")
    survey.add_argument("--output", type=Path, required=True)
    for name in ("snapshot", "apply"):
        command = commands.add_parser(name)
        command.add_argument("--set", type=Path, required=True, help="CSV with path,direction in execution order")
        command.add_argument("--archive", type=Path, required=True)
        if name == "apply":
            command.add_argument("--receipt", type=Path, required=True)
    undo = commands.add_parser("rollback")
    undo.add_argument("--archive", type=Path, required=True)
    check = commands.add_parser("verify")
    check.add_argument("--receipt", type=Path, required=True)
    check.add_argument("--baseline", type=Path, required=True, help="inventory JSON written before any write")
    check.add_argument("--changed-local", nargs="*", default=[], help="side:path exceptions intentionally edited")
    check.add_argument("--output", type=Path, required=True)
    args = parser.parse_args(argv)

    local_root = args.local.resolve()
    folders = {path.resolve() for path in args.folder_peer}

    def validate_roots(peers: list[Path]) -> None:
        if not (local_root / ".git").exists():
            parser.error(f"not a git working tree: {local_root}")
        if not folders.issubset(peers):
            parser.error("--folder-peer must name a selected peer")
        for root in peers:
            if root in folders:
                if (root / ".git").exists() or not (root / ".github" / "copilot-instructions.md").is_file():
                    parser.error(f"expected a non-Git guidance root with an existing bootstrap: {root}")
            elif not (root / ".git").exists():
                parser.error(f"not a git working tree: {root}")
            if root.is_relative_to(local_root) or local_root.is_relative_to(root):
                parser.error("hub and peer roots must be disjoint")

    if args.command == "matrix":
        peer_roots = [root.resolve() for root in args.peers]
        validate_roots(peer_roots)
        names = [root.name for root in peer_roots]
        if local_root in peer_roots or len(set(names)) != len(names):
            parser.error("--peers must be distinct repositories with distinct folder names, excluding --local")
        report = matrix(local_root, peer_roots)
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(json.dumps(report, indent=1) + "\n", encoding="utf-8")
        print("declarations", report["declarations"])
        print("summary", report["summary"])
        print("decisions", report["decisions"])
        return 0
    if args.peer is None and args.command != "rollback":
        parser.error("--peer is required for this command")
    peer_root = args.peer.resolve() if args.peer else None
    if args.command != "rollback":
        validate_roots([peer_root])

    if args.command == "inventory":
        base_repository = local_root if args.base_repository == "local" else peer_root
        if args.base and base_repository in folders:
            parser.error("a folder peer cannot supply a Git base")
        report = inventory(local_root, peer_root, args.base, base_repository)
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(json.dumps(report, indent=1) + "\n", encoding="utf-8")
        print_summary(report)
        return 0
    if args.command == "snapshot":
        manifest = snapshot(local_root, peer_root, read_set(args.set), args.archive)
        print("archived", len(manifest["files"]))
        return 0
    if args.command == "apply":
        receipt = apply(local_root, peer_root, read_set(args.set), args.archive)
        args.receipt.parent.mkdir(parents=True, exist_ok=True)
        args.receipt.write_text(json.dumps(receipt, indent=1) + "\n", encoding="utf-8")
        print("applied", dict(Counter(record["direction"] for record in receipt.values())))
        return 0
    if args.command == "rollback":
        print("restored", rollback(args.archive))
        return 0

    receipt = json.loads(args.receipt.read_text(encoding="utf-8"))
    baseline = json.loads(args.baseline.read_text(encoding="utf-8"))
    failures = verify(local_root, peer_root, receipt, baseline, set(args.changed_local))
    report = inventory(local_root, peer_root, None, peer_root)
    report["verification_failures"] = failures
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, indent=1) + "\n", encoding="utf-8")
    print_summary(report)
    print("failures", len(failures))
    for failure in failures:
        print("  " + failure)
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
