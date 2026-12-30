"""Freeze, verify and hand off exact review fingerprints for a documentation page set.

The executor runs this script; a read-only reviewer accepts its bound report as proof and never
computes hashes itself. Full hashes bind exact page bytes; body hashes drop only the `verified`
and `gates` fields of the page's `verification_stamp`, so final stamping does not change them.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from pathlib import Path
from typing import Any

import yaml

SCHEMA = "review-fingerprints/1"
STAGES = ("content-review", "final-confirmation")
FINAL_STAMP_FIELDS = frozenset({"verified", "gates"})
HANDOFF_FIELDS = (
    "owner_authorization",
    "requested_stages",
    "current_stage",
    "reviewer",
    "scope",
    "manifest",
    "permitted_final_stamp_fields",
)

_STAMP_START = re.compile(r"^verification_stamp\s*:\s*$")
_STAMP_END = re.compile(r"^\s*(?:-->|---)\s*$")
_FINAL_FIELD = re.compile(r"^(?P<indent>[ \t]+)(?:verified|gates)\s*:")
_STAMP_DOSSIER = re.compile(r"^\s*-?\s*dossier\s*:\s*[\"']?(?P<path>[^\"'\r\n]+?)[\"']?\s*$")
_STAMP_TEMPLATE = re.compile(r"^\s*template\s*:\s*[\"']?(?P<name>[^\"'@\r\n]+?)(?:@[^\"'\r\n]*)?[\"']?\s*$")


class FingerprintError(Exception):
    pass


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest().upper()


def _stamp_lines(text: str) -> list[tuple[int, str]]:
    """Return (index, line) pairs inside every `verification_stamp` block."""
    lines = text.splitlines(keepends=True)
    inside = False
    result: list[tuple[int, str]] = []
    for index, line in enumerate(lines):
        if not inside:
            inside = bool(_STAMP_START.match(line.rstrip("\r\n")))
            continue
        if _STAMP_END.match(line) or (line.strip() and not line[0].isspace()):
            inside = False
            continue
        result.append((index, line))
    return result


def body_bytes(data: bytes) -> bytes:
    """Drop only the stamp's `verified` and `gates` fields, including indented continuations."""
    text = data.decode("utf-8")
    lines = text.splitlines(keepends=True)
    drop: set[int] = set()
    field_indent: int | None = None
    stamp_indent: int | None = None
    previous_index = -2
    for index, line in _stamp_lines(text):
        if index != previous_index + 1:
            stamp_indent = None
            field_indent = None
        previous_index = index
        indent = len(line) - len(line.lstrip(" \t"))
        if stamp_indent is None and line.strip():
            stamp_indent = indent
        if field_indent is not None and line.strip() and indent > field_indent:
            drop.add(index)
            continue
        field_indent = None
        match = _FINAL_FIELD.match(line)
        if match and indent == stamp_indent:
            drop.add(index)
            field_indent = len(match.group("indent"))
    return "".join(line for index, line in enumerate(lines) if index not in drop).encode("utf-8")


def stamp_inputs(page: Path, root: Path, docs_root: Path, template_root: Path | None) -> list[Path]:
    """Resolve dossiers docs-root first, explicit template paths directly, and basenames uniquely."""
    found: list[Path] = []
    for _, line in _stamp_lines(page.read_text(encoding="utf-8")):
        dossier = _STAMP_DOSSIER.match(line)
        if dossier:
            relative = dossier.group("path").strip()
            candidate = docs_root / relative
            found.append(candidate if candidate.is_file() else root / relative)
            continue
        template = _STAMP_TEMPLATE.match(line)
        if template and template_root is not None:
            name = template.group("name").strip()
            relative = Path(name)
            if relative.name != name:
                candidates = [template_root / relative] if (template_root / relative).is_file() else []
            else:
                candidates = sorted(path for path in template_root.rglob("*") if path.is_file() and path.name == name)
            if not candidates:
                raise FingerprintError(f"missing template: {name} under {template_root}")
            if len(candidates) != 1:
                raise FingerprintError(f"ambiguous template: {name} under {template_root}: {candidates}")
            found.append(candidates[0])
    return found


def _relative(path: Path, base: Path) -> str:
    try:
        return path.resolve().relative_to(base.resolve()).as_posix()
    except ValueError as error:
        raise FingerprintError(f"{path} is outside {base}") from error


def _read(path: Path) -> bytes:
    if not path.is_file():
        raise FingerprintError(f"missing file: {path}")
    return path.read_bytes()


def _list_file(path: Path | None) -> list[str]:
    if path is None:
        return []
    return [
        line.strip()
        for line in path.read_text(encoding="utf-8").splitlines()
        if line.strip() and not line.lstrip().startswith("#")
    ]


def freeze(
    root: Path,
    docs_root: Path,
    pages: list[str],
    inputs: list[str],
    template_root: Path | None = None,
    include_stamp_inputs: bool = False,
) -> dict[str, Any]:
    if not pages:
        raise FingerprintError("no pages to freeze")
    page_hashes: dict[str, dict[str, str]] = {}
    input_paths = {(root / item).resolve() for item in inputs}
    for page in sorted(set(pages)):
        path = docs_root / page
        data = _read(path)
        page_hashes[page] = {"full": sha256(data), "body": sha256(body_bytes(data))}
        if include_stamp_inputs:
            input_paths.update(item.resolve() for item in stamp_inputs(path, root, docs_root, template_root))
    input_hashes = {
        _relative(path, root): sha256(_read(path))
        for path in sorted(input_paths, key=lambda item: _relative(item, root))
    }
    return {
        "schema": SCHEMA,
        "docs_root": _relative(docs_root, root),
        "pages": page_hashes,
        "inputs": dict(sorted(input_hashes.items())),
    }


def load_manifest(path: Path) -> dict[str, Any]:
    manifest = json.loads(_read(path).decode("utf-8"))
    if not isinstance(manifest, dict) or manifest.get("schema") != SCHEMA:
        raise FingerprintError(f"{path}: not a {SCHEMA} manifest")
    for key in ("docs_root", "pages", "inputs"):
        if key not in manifest:
            raise FingerprintError(f"{path}: manifest has no {key}")
    return manifest


def verify(root: Path, manifest: dict[str, Any]) -> list[str]:
    """Return one message per changed or missing page or input; empty means exact match."""
    docs_root = root / manifest["docs_root"]
    problems: list[str] = []
    for page, expected in manifest["pages"].items():
        path = docs_root / page
        if not path.is_file():
            problems.append(f"page missing: {page}")
            continue
        data = path.read_bytes()
        if sha256(data) != expected.get("full"):
            problems.append(f"page full hash changed: {page}")
        if sha256(body_bytes(data)) != expected.get("body"):
            problems.append(f"page body hash changed: {page}")
    for item, expected in manifest["inputs"].items():
        path = root / item
        if not path.is_file():
            problems.append(f"input missing: {item}")
        elif sha256(path.read_bytes()) != expected:
            problems.append(f"input hash changed: {item}")
    return problems


def check_handoff(root: Path, handoff_path: Path) -> list[str]:
    """Return handoff gaps; an empty list means the staged handoff is complete and current."""
    text = _read(handoff_path).decode("utf-8")
    handoff = json.loads(text) if handoff_path.suffix.lower() == ".json" else yaml.safe_load(text)
    if not isinstance(handoff, dict):
        return ["handoff is not a mapping"]
    problems = [f"missing field: {field}" for field in HANDOFF_FIELDS if not handoff.get(field)]
    if problems:
        return problems
    stages = handoff["requested_stages"]
    if (
        not isinstance(stages, list)
        or not stages
        or len(set(stages)) != len(stages)
        or any(stage not in STAGES for stage in stages)
        or stages != sorted(stages, key=STAGES.index)
    ):
        problems.append(f"requested_stages must be an ordered subset of {list(STAGES)}")
    elif handoff["current_stage"] not in stages:
        problems.append("current_stage is not a requested stage")
    fields = handoff["permitted_final_stamp_fields"]
    if not isinstance(fields, list) or not set(fields) <= FINAL_STAMP_FIELDS:
        problems.append(f"permitted_final_stamp_fields must be a subset of {sorted(FINAL_STAMP_FIELDS)}")
    manifest_path = (handoff_path.parent / handoff["manifest"]).resolve()
    try:
        manifest = load_manifest(manifest_path)
    except (FingerprintError, json.JSONDecodeError) as error:
        return [*problems, f"manifest unusable: {error}"]
    scope = handoff["scope"]
    if not isinstance(scope, list) or set(scope) != set(manifest["pages"]) or len(scope) != len(set(scope)):
        problems.append("scope does not equal the manifest's exact page set")
    if not manifest["inputs"]:
        problems.append("manifest binds no inputs")
    problems.extend(verify(root, manifest))
    return problems


def markdown_tables(manifest: dict[str, Any]) -> str:
    rows = [
        "| Page (docs-root relative) | Full SHA-256 | Body SHA-256 |",
        "|---|---|---|",
        *(
            f"| `{page}` | `{hashes['full']}` | `{hashes['body']}` |"
            for page, hashes in manifest["pages"].items()
        ),
        "",
        "| Input path (repository-root relative) | SHA-256 |",
        "|---|---|",
        *(f"| `{item}` | `{digest}` |" for item, digest in manifest["inputs"].items()),
    ]
    return "\n".join(rows) + "\n"


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--root", type=Path, default=Path("."), help="Repository root (default: current directory)")
    commands = parser.add_subparsers(dest="command", required=True)

    frozen = commands.add_parser("freeze", help="Hash pages and inputs into a manifest")
    frozen.add_argument("--docs-root", type=Path, required=True, help="Documentation root, repository-root relative")
    frozen.add_argument("--page", action="append", default=[], help="Page path, docs-root relative; repeatable")
    frozen.add_argument("--pages-file", type=Path, help="File listing one docs-root-relative page per line")
    frozen.add_argument("--input", action="append", default=[], help="Input path, repository-root relative; repeatable")
    frozen.add_argument("--inputs-file", type=Path, help="File listing one repository-root-relative input per line")
    frozen.add_argument("--stamp-inputs", action="store_true", help="Add dossiers (and templates) named by page stamps")
    frozen.add_argument(
        "--template-root", type=Path,
        help="Template root, repository-root relative; basename stamps must resolve uniquely in its subtree",
    )
    frozen.add_argument("--output", type=Path, required=True, help="Manifest JSON path to write")
    frozen.add_argument("--markdown", action="store_true", help="Also print the page and input tables")

    verified = commands.add_parser("verify", help="Re-hash a manifest's pages and inputs")
    verified.add_argument("--manifest", type=Path, required=True)

    handed = commands.add_parser("handoff", help="Validate a staged-review handoff and re-verify its manifest")
    handed.add_argument("--handoff", type=Path, required=True, help="Handoff JSON or YAML; manifest path is relative to it")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    root = args.root.resolve()
    try:
        if args.command == "freeze":
            manifest = freeze(
                root,
                root / args.docs_root,
                [*args.page, *_list_file(args.pages_file)],
                [*args.input, *_list_file(args.inputs_file)],
                root / args.template_root if args.template_root else None,
                args.stamp_inputs,
            )
            output = args.output if args.output.is_absolute() else root / args.output
            output.parent.mkdir(parents=True, exist_ok=True)
            output.write_bytes((json.dumps(manifest, indent=2) + "\n").replace("\n", "\r\n").encode("utf-8"))
            print(
                f"freeze: {len(manifest['pages'])} page(s), {len(manifest['inputs'])} input(s); "
                f"manifest SHA-256 {sha256(output.read_bytes())}"
            )
            if args.markdown:
                print(markdown_tables(manifest), end="")
            return 0
        if args.command == "verify":
            manifest = load_manifest(args.manifest if args.manifest.is_absolute() else root / args.manifest)
            problems = verify(root, manifest)
            label = f"{len(manifest['pages'])} page(s), {len(manifest['inputs'])} input(s)"
        else:
            problems = check_handoff(root, args.handoff if args.handoff.is_absolute() else root / args.handoff)
            label = "staged handoff"
    except (FingerprintError, OSError, UnicodeError, json.JSONDecodeError, yaml.YAMLError) as error:
        print(f"{args.command}: fail — {error}")
        return 1
    for problem in problems:
        print(f"  {problem}")
    print(f"{args.command}: {'fail' if problems else 'pass'} — {label}; {len(problems)} problem(s)")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
