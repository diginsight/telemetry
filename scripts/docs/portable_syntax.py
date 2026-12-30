"""Find and convert theme-only Markdown syntax into the subset both documentation renderers display.

The portable subset is owned by the renderer contract: Mermaid fences, ``<details markdown="1">`` with a
blank line after ``<summary>``, ``<mark>``, GitHub alerts and Unicode emoji. ``scan`` reports everything
else that one renderer shows as literal text; ``convert`` rewrites admonitions to GitHub alerts,
collapsible admonitions to ``<details>`` and known icon shortcodes to emoji. Code blocks, inline code,
front matter and HTML comments are never scanned or changed.
"""

from __future__ import annotations

import argparse
from collections import Counter
from dataclasses import dataclass, field
import html
import importlib.util
import json
from pathlib import Path
import re
import sys
from typing import Callable, Iterable, Iterator


ALERT_TYPES = {
    "note": "NOTE",
    "info": "NOTE",
    "tip": "TIP",
    "hint": "TIP",
    "important": "IMPORTANT",
    "warning": "WARNING",
    "caution": "WARNING",
    "attention": "WARNING",
    "danger": "CAUTION",
    "error": "CAUTION",
}
ICON_EMOJI = {
    "material-check-circle": "\u2705",
    "material-alert-circle": "\u26a0\ufe0f",
    "material-minus-circle": "\u2796",
}
KINDS = ("admonition", "collapsible", "icon", "tabs", "snippet", "jinja", "attr-list")

_ADMONITION = re.compile(
    r"^(?P<indent>[ \t]*)(?P<marker>!!!|\?\?\?\+?)[ \t]+(?P<kind>[A-Za-z][\w-]*)"
    r"(?P<modifiers>(?:[ \t]+[A-Za-z][\w-]*)*)(?:[ \t]+\"(?P<title>[^\"]*)\")?[ \t]*$"
)
_ICON = re.compile(r":(?P<name>(?:material|octicons|fontawesome|simple)-[a-z0-9-]+):")
_LINE_PATTERNS = {
    "tabs": re.compile(r"^[ \t]*===[+!]?[ \t]+\""),
    "snippet": re.compile(r"^[ \t]*-{2,}8<-{2,}"),
}
_INLINE_PATTERNS = {
    "jinja": re.compile(r"\{\{.*?\}\}|\{%.*?%\}"),
    "attr-list": re.compile(r"\{:[^{}\n]*\}|\{[ \t]*[.#][A-Za-z][\w-]*(?:[ \t]+[^{}\n]*)?\}"),
}
_FENCE = re.compile(r"^[ \t]*(?P<fence>`{3,}|~{3,})")
_CODE_SPAN = re.compile(r"(?P<ticks>`+)(?:(?!(?P=ticks)).)+?(?P=ticks)")


@dataclass(frozen=True)
class Finding:
    path: str
    line: int
    kind: str
    text: str


@dataclass
class Conversion:
    text: str
    converted: Counter[str] = field(default_factory=Counter)


def _indent_width(line: str) -> int:
    width = 0
    for character in line:
        if character == " ":
            width += 1
        elif character == "\t":
            width += 4 - width % 4
        else:
            break
    return width


def _dedent(line: str, columns: int) -> str:
    width = 0
    for index, character in enumerate(line):
        if width >= columns or character not in " \t":
            return " " * (width - columns) + line[index:]
        width += 1 if character == " " else 4 - width % 4
    return ""


class _Regions:
    """Track the line regions that are not page prose: front matter, fenced code and HTML comments."""

    def __init__(self, front_matter: bool) -> None:
        self._front_matter_possible = front_matter
        self._in_front_matter = False
        self._fence: str | None = None
        self._in_comment = False
        self._first = True

    def is_prose(self, line: str) -> bool:
        first, self._first = self._first, False
        if self._in_front_matter:
            if line.strip() in {"---", "..."}:
                self._in_front_matter = False
            return False
        if first and self._front_matter_possible and line.strip() == "---":
            self._in_front_matter = True
            return False
        if self._fence is not None:
            stripped = line.strip()
            if stripped.startswith(self._fence[0] * len(self._fence)) and not stripped.lstrip(self._fence[0]):
                self._fence = None
            return False
        if self._in_comment:
            if "-->" in line:
                self._in_comment = False
            return False
        fence = _FENCE.match(line)
        if fence:
            self._fence = fence.group("fence")
            return False
        stripped = line.lstrip()
        if stripped.startswith("<!--"):
            self._in_comment = "-->" not in stripped[4:]
            return False
        return True


def _outside_code_spans(line: str) -> Iterator[tuple[int, str]]:
    position = 0
    for span in _CODE_SPAN.finditer(line):
        yield position, line[position : span.start()]
        position = span.end()
    yield position, line[position:]


def _replace_outside_code_spans(line: str, pattern: re.Pattern[str], replace: Callable[[re.Match[str]], str]) -> str:
    pieces: list[str] = []
    position = 0
    for span in _CODE_SPAN.finditer(line):
        pieces.append(pattern.sub(replace, line[position : span.start()]))
        pieces.append(span.group(0))
        position = span.end()
    pieces.append(pattern.sub(replace, line[position:]))
    return "".join(pieces)


def scan_text(text: str, path: str = "") -> list[Finding]:
    findings: list[Finding] = []
    regions = _Regions(front_matter=True)
    for number, line in enumerate(text.replace("\r\n", "\n").split("\n"), start=1):
        if not regions.is_prose(line):
            continue
        admonition = _ADMONITION.match(line)
        if admonition:
            kind = "admonition" if admonition.group("marker") == "!!!" else "collapsible"
            findings.append(Finding(path, number, kind, line.strip()))
            continue
        for kind, pattern in _LINE_PATTERNS.items():
            if pattern.match(line):
                findings.append(Finding(path, number, kind, line.strip()))
        for _, segment in _outside_code_spans(line):
            for match in _ICON.finditer(segment):
                findings.append(Finding(path, number, "icon", match.group(0)))
            for kind, pattern in _INLINE_PATTERNS.items():
                for match in pattern.finditer(segment):
                    findings.append(Finding(path, number, kind, match.group(0)))
    return findings


def _alert_block(alert: str, kind: str, title: str | None, body: list[str]) -> list[str]:
    block = [f"> [!{alert}]"]
    if title and title.strip().casefold() not in {alert.casefold(), kind.casefold()}:
        block.append(f"> **{title.strip()}**")
        if body:
            block.append(">")
    block.extend(f"> {line}" if line.strip() else ">" for line in body)
    return block


def _details_block(kind: str, title: str | None, opened: bool, body: list[str]) -> list[str]:
    summary = html.escape(title.strip() if title and title.strip() else kind.capitalize(), quote=False)
    block = [f'<details markdown="1"{" open" if opened else ""}>', f"<summary>{summary}</summary>", ""]
    if body:
        block.extend(body)
        block.append("")
    block.append("</details>")
    return block


def convert_text(text: str, *, front_matter: bool = True) -> Conversion:
    """Convert admonitions, collapsible admonitions and known icons; leave everything else unchanged."""
    lines = text.split("\n")
    output: list[str] = []
    converted: Counter[str] = Counter()
    regions = _Regions(front_matter)
    index = 0
    while index < len(lines):
        line = lines[index]
        if not regions.is_prose(line):
            output.append(line)
            index += 1
            continue
        admonition = _ADMONITION.match(line)
        kind = admonition.group("kind").lower() if admonition else ""
        collapsible = bool(admonition) and admonition.group("marker") != "!!!"
        if admonition and (collapsible or kind in ALERT_TYPES):
            indent = admonition.group("indent")
            width = _indent_width(line)
            last = index
            cursor = index + 1
            while cursor < len(lines):
                candidate = lines[cursor]
                if candidate.strip() and _indent_width(candidate) < width + 4:
                    break
                if candidate.strip():
                    last = cursor
                cursor += 1
            inner = convert_text("\n".join(_dedent(item, width + 4) for item in lines[index + 1 : last + 1]), front_matter=False)
            converted.update(inner.converted)
            body = inner.text.split("\n") if last > index else []
            if collapsible:
                block = _details_block(kind, admonition.group("title"), admonition.group("marker") == "???+", body)
                converted["collapsible"] += 1
            else:
                block = _alert_block(ALERT_TYPES[kind], kind, admonition.group("title"), body)
                converted["admonition"] += 1
            if output and output[-1].strip():
                output.append("")
            output.extend(f"{indent}{item}" if item else "" for item in block)
            index = last + 1
            if index < len(lines) and lines[index].strip():
                output.append("")
            continue

        def emoji(match: re.Match[str]) -> str:
            replacement = ICON_EMOJI.get(match.group("name"))
            if replacement is None:
                return match.group(0)
            converted["icon"] += 1
            return replacement

        output.append(_replace_outside_code_spans(line, _ICON, emoji))
        index += 1
    return Conversion("\n".join(output), converted)


def _read(path: Path) -> tuple[str, str, bool]:
    raw = path.read_bytes()
    bom = raw.startswith(b"\xef\xbb\xbf")
    text = raw[3:].decode("utf-8") if bom else raw.decode("utf-8")
    newline = "\r\n" if text.count("\r\n") > text.count("\n") - text.count("\r\n") else "\n"
    return text.replace("\r\n", "\n"), newline, bom


def _write(path: Path, text: str, newline: str, bom: bool) -> None:
    data = text.replace("\n", newline).encode("utf-8")
    path.write_bytes((b"\xef\xbb\xbf" if bom else b"") + data)


def _load_navigation_hook() -> object:
    hook_path = Path(__file__).with_name("mkdocs_smartdocs_nav.py")
    spec = importlib.util.spec_from_file_location("_portable_syntax_navigation_hook", hook_path)
    if spec is None or spec.loader is None:
        raise FileNotFoundError(f"navigation hook not found beside this script: {hook_path}")
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def markdown_files(root: Path, config_file: Path | None = None) -> list[Path]:
    """All Markdown files under root, or only those the static site builds when a configuration is given."""
    if config_file is None:
        return sorted(path for path in root.rglob("*.md") if path.is_file())
    hook = _load_navigation_hook()
    publish_set = hook._publish_set(config_file.resolve())
    return sorted(publish_set.docs_dir / uri for uri in publish_set.served if uri.lower().endswith(".md"))


def scan_files(root: Path, files: Iterable[Path]) -> list[Finding]:
    findings: list[Finding] = []
    for path in files:
        text, _, _ = _read(path)
        findings.extend(scan_text(text, path.relative_to(root).as_posix()))
    return findings


def _counts(findings: list[Finding]) -> dict[str, int]:
    counter = Counter(finding.kind for finding in findings)
    return {kind: counter.get(kind, 0) for kind in KINDS}


def _build_cli_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Scan or convert theme-only Markdown syntax to the portable subset.")
    commands = parser.add_subparsers(dest="command", required=True)
    for name, help_text in (
        ("scan", "report theme-only syntax outside code; exit 1 when any remains"),
        ("convert", "convert admonitions, collapsible admonitions and known icons; dry run unless --write"),
    ):
        command = commands.add_parser(name, help=help_text)
        command.add_argument("root", type=Path, help="documentation root")
        command.add_argument(
            "--config-file",
            type=Path,
            help="limit to the Markdown pages this MkDocs configuration builds",
        )
        command.add_argument("--format", choices=("text", "json"), default="text")
        if name == "scan":
            command.add_argument("--summary-only", action="store_true", help="print counts without each finding")
        else:
            command.add_argument("--write", action="store_true", help="write the converted files in place")
    return parser


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if callable(reconfigure):
            reconfigure(encoding="utf-8", errors="backslashreplace")
    args = _build_cli_parser().parse_args(argv)
    root = args.root.resolve()
    if not root.is_dir():
        print(f"ERROR [input] {root}: documentation root does not exist.", file=sys.stderr)
        return 2
    try:
        files = markdown_files(root, args.config_file)
    except Exception as exc:  # the configuration loader raises several MkDocs and YAML error types
        print(f"ERROR [input] {exc}", file=sys.stderr)
        return 2

    if args.command == "scan":
        findings = scan_files(root, files)
        counts = _counts(findings)
        affected = len({finding.path for finding in findings})
        if args.format == "json":
            print(json.dumps({
                "files": len(files),
                "affected_files": affected,
                "counts": counts,
                "findings": [] if args.summary_only else [finding.__dict__ for finding in findings],
            }, indent=2, ensure_ascii=False))
        else:
            if not args.summary_only:
                for finding in findings:
                    print(f"{finding.kind.upper()} {finding.path}:{finding.line}: {finding.text}")
            print(
                f"Summary: {len(files)} file(s) scanned, {affected} affected; "
                + ", ".join(f"{count} {kind}" for kind, count in counts.items())
                + "."
            )
        return 1 if findings else 0

    converted: Counter[str] = Counter()
    changed: list[str] = []
    remaining: list[Finding] = []
    for path in files:
        text, newline, bom = _read(path)
        result = convert_text(text)
        relative = path.relative_to(root).as_posix()
        remaining.extend(scan_text(result.text, relative))
        if result.text != text:
            changed.append(relative)
            converted.update(result.converted)
            if args.write:
                _write(path, result.text, newline, bom)
    summary = {
        "mode": "write" if args.write else "dry-run",
        "files": len(files),
        "changed_files": changed,
        "converted": {kind: converted.get(kind, 0) for kind in ("admonition", "collapsible", "icon")},
        "remaining": _counts(remaining),
    }
    if args.format == "json":
        summary["remaining_findings"] = [finding.__dict__ for finding in remaining]
        print(json.dumps(summary, indent=2, ensure_ascii=False))
    else:
        for relative in changed:
            print(f"{'CONVERTED' if args.write else 'WOULD CONVERT'} {relative}")
        for finding in remaining:
            print(f"REMAINS {finding.kind.upper()} {finding.path}:{finding.line}: {finding.text}")
        print(
            f"Summary ({summary['mode']}): {len(changed)} of {len(files)} file(s) changed; "
            + ", ".join(f"{count} {kind}" for kind, count in summary["converted"].items())
            + f" converted; {len(remaining)} finding(s) remain."
        )
    return 1 if remaining else 0


if __name__ == "__main__":
    raise SystemExit(main())
