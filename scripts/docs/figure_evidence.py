"""Parse figures, captions, capture markers and capture gaps in generated Markdown and join them locally.

Imported by ``doc_change_planner``; this module is not a command. It reads only the local files it is
given, needs no network, renderer or browser, and returns typed diagnostics. Code examples are never
parsed as figures. A form it cannot read is reported for explicit review, never passed silently.

Slot states follow the evidence-slot classes: ``observed`` and ``substitute`` support a capture slot,
``approved-gap`` only accounts for it, and ``unresolved`` fails it.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
import hashlib
from pathlib import Path
import re
from typing import Any, Iterable
from urllib.parse import unquote

import yaml

try:
    from scripts.docs import portable_syntax
except ImportError:  # Running beside this file puts scripts/docs, not the repo root, on sys.path.
    import portable_syntax


STRUCTURAL = "structural"
REVIEW = "review"
SLOT_STATES = ("unresolved", "approved-gap", "substitute", "observed")
SUPPORTING_STATES = frozenset({"observed", "substitute"})
MAX_ALT_TEXT = 125
MAX_PROVENANCE_AGE_DAYS = 180
# Longer hidden destinations break some viewers; the limit only routes a link to review.
MAX_DESTINATION_LENGTH = 2048
ASSET_SUFFIXES = frozenset({".png", ".jpg", ".jpeg", ".gif", ".webp", ".svg"})
PROVENANCE_SUFFIX = ".provenance.yml"
# Acquisition statuses that record no observation; an image carrying one cannot be evidence.
NO_ACCESS_STATUSES = frozenset({"denied", "unavailable", "requested", "reserved"})
CAPTURE_KEYS = ("slot", "asset", "date")

_IMAGE = re.compile(r"!\[(?P<alt>[^\]]*)\]\((?P<target><[^>]*>|[^)\s]*)(?:\s+\"[^\"]*\")?\)")
_REFERENCE_IMAGE = re.compile(r"!\[[^\]]*\]\[[^\]]*\]")
_HTML_IMAGE = re.compile(r"<img\b", re.IGNORECASE)
_LINK = re.compile(r"(?<!!)\[(?P<text>[^\]]*)\]\((?P<target><[^>]*>|[^)\s]*)(?:\s+\"[^\"]*\")?\)")
_UNCLOSED_LINK = re.compile(r"(?<!!)\[[^\]]*\]\((?![^)]*\))")
_COMMENT = re.compile(r"<!--.*?-->")
_CAPTION = re.compile(r"^\s*(?P<mark>\*|_)(?!(?P=mark))(?P<text>.+?)(?P=mark)\s*$")
_CAPTURE_SLOT = re.compile(r"<!--\s*capture-slot:\s*(?P<body>.*?)\s*-->", re.IGNORECASE)
_CAPTURE_GAP = re.compile(
    r"<!--\s*capture-gap:\s*slot=(?P<slot>[^;]+);\s*missing=(?P<missing>[^;]+);"
    r"\s*why=(?P<why>[^;]+);\s*date=(?P<date>\d{4}-\d{2}-\d{2})\s*-->",
    re.IGNORECASE,
)
_ANY_CAPTURE = re.compile(r"<!--\s*capture(?P<kind>-gap)?:\s*(?P<body>.*?)\s*-->", re.IGNORECASE)
_EXTERNAL = re.compile(r"^(?:[a-z][a-z0-9+.-]*:|//)", re.IGNORECASE)


@dataclass(frozen=True)
class Diagnostic:
    code: str
    severity: str
    page: str
    line: int
    detail: str
    slot: str | None = None

    def as_dict(self) -> dict[str, Any]:
        return {
            "code": self.code,
            "severity": self.severity,
            "page": self.page,
            "line": self.line,
            "slot": self.slot,
            "detail": self.detail,
        }


@dataclass(frozen=True)
class Figure:
    line: int
    kind: str
    alt: str
    target: str
    standalone: bool
    caption: str | None = None
    end_line: int | None = None


@dataclass(frozen=True)
class Capture:
    line: int
    slot: str
    asset: str
    observed: str


@dataclass(frozen=True)
class Gap:
    line: int
    slot: str
    valid: bool


@dataclass
class PageEvidence:
    page: str
    figures: list[Figure] = field(default_factory=list)
    captures: list[Capture] = field(default_factory=list)
    gaps: list[Gap] = field(default_factory=list)
    placeholders: list[tuple[int, str]] = field(default_factory=list)
    links: list[tuple[int, str]] = field(default_factory=list)
    diagnostics: list[Diagnostic] = field(default_factory=list)
    # Resolved local asset for each figure line, and the provenance mapping joined to it.
    assets: dict[int, Path] = field(default_factory=dict)
    provenance: dict[int, dict[str, Any]] = field(default_factory=dict)

    def structural_lines(self) -> set[int]:
        return {item.line for item in self.diagnostics if item.severity == STRUCTURAL}


def _fields(body: str) -> dict[str, str]:
    values: dict[str, str] = {}
    for part in body.split(";"):
        key, separator, value = part.partition("=")
        if separator:
            values[key.strip().casefold()] = value.strip().strip("`")
    return values


def _valid_gap(match: re.Match[str]) -> bool:
    try:
        date.fromisoformat(match.group("date"))
    except ValueError:
        return False
    return bool(match.group("missing").strip() and match.group("why").strip())


def _destination(target: str) -> str:
    return target[1:-1] if target.startswith("<") and target.endswith(">") else target


def _prose_segments(line: str) -> str:
    return "".join(segment for _, segment in portable_syntax._outside_code_spans(_COMMENT.sub("", line)))


def parse_page(text: str, page: str) -> PageEvidence:
    """Parse one page's figures, markers and links from prose; fenced and inline code are excluded."""
    evidence = PageEvidence(page)
    lines = text.replace("\r\n", "\n").split("\n")
    in_front_matter = bool(lines) and lines[0].strip() == "---"
    fence: tuple[str, int] | None = None
    diagram_start: int | None = None
    in_comment = False
    prose: dict[int, str] = {}
    for number, line in enumerate(lines, start=1):
        if in_front_matter:
            if number > 1 and line.strip() in {"---", "..."}:
                in_front_matter = False
            continue
        if fence is not None:
            stripped = line.strip()
            if stripped.startswith(fence[0] * fence[1]) and not stripped.lstrip(fence[0]):
                fence = None
                if diagram_start is not None:
                    evidence.figures.append(Figure(diagram_start, "diagram", "", "", True, end_line=number))
                    diagram_start = None
            continue
        if in_comment:
            in_comment = "-->" not in line
            continue
        opening = portable_syntax._FENCE.match(line)
        if opening:
            marker = opening.group("fence")
            fence = (marker[0], len(marker))
            info = line.strip()[len(marker):].strip().casefold()
            diagram_start = number if info.startswith("mermaid") else None
            continue
        for match in _CAPTURE_GAP.finditer(line):
            evidence.gaps.append(Gap(number, match.group("slot").strip(), _valid_gap(match)))
        for match in _CAPTURE_SLOT.finditer(line):
            evidence.placeholders.append((number, match.group("body")))
        for match in _ANY_CAPTURE.finditer(line):
            if match.group("kind"):
                complete = bool(_CAPTURE_GAP.fullmatch(match.group(0)))
            else:
                values = _fields(match.group("body"))
                complete = all(values.get(key) for key in CAPTURE_KEYS)
                if complete:
                    evidence.captures.append(Capture(number, values["slot"], values["asset"], values["date"]))
            if not complete:
                evidence.diagnostics.append(Diagnostic(
                    "capture-marker-partial", STRUCTURAL, page, number,
                    "capture or capture-gap marker lacks a required field; it accounts for no slot",
                ))
        stripped = line.lstrip()
        if stripped.startswith("<!--") and "-->" not in stripped[4:]:
            in_comment = True
            continue
        segment = _prose_segments(line)
        if not segment.strip():
            continue
        prose[number] = segment
        for match in _IMAGE.finditer(segment):
            standalone = segment.strip().startswith("![") and segment.strip().endswith(")")
            evidence.figures.append(Figure(number, "image", match.group("alt"), _destination(match.group("target")), standalone))
        if _REFERENCE_IMAGE.search(segment) or _HTML_IMAGE.search(segment):
            evidence.diagnostics.append(Diagnostic(
                "figure-unsupported-form", REVIEW, page, number, "reference-style or HTML image needs explicit review",
            ))
        for match in _LINK.finditer(segment):
            evidence.links.append((number, _destination(match.group("target"))))
    evidence.figures = [_with_caption(item, prose, len(lines)) for item in sorted(evidence.figures, key=lambda f: f.line)]
    for item in evidence.figures:
        evidence.diagnostics.extend(_text_diagnostics(item, page))
    return evidence


def _with_caption(item: Figure, prose: dict[int, str], last: int) -> Figure:
    if not item.standalone:
        return item
    start = (item.end_line or item.line) + 1
    for number in range(start, min(start + 3, last + 1)):
        segment = prose.get(number)
        if segment is None:
            continue
        match = _CAPTION.match(segment)
        return Figure(item.line, item.kind, item.alt, item.target, item.standalone, match.group("text") if match else None, item.end_line)
    return item


def _text_diagnostics(item: Figure, page: str) -> list[Diagnostic]:
    found: list[Diagnostic] = []
    if item.kind == "diagram":
        if item.caption is None:
            found.append(Diagnostic("diagram-caption-missing", REVIEW, page, item.line, "diagram has no adjacent caption"))
        return found
    if not item.alt.strip():
        found.append(Diagnostic("figure-alt-missing", STRUCTURAL, page, item.line, "image has no text alternative"))
    elif len(item.alt.strip()) > MAX_ALT_TEXT:
        found.append(Diagnostic(
            "figure-alt-too-long", STRUCTURAL, page, item.line, f"text alternative exceeds {MAX_ALT_TEXT} characters",
        ))
    if not item.standalone:
        return found
    if item.caption is None:
        found.append(Diagnostic("caption-missing", STRUCTURAL, page, item.line, "figure has no adjacent caption"))
        return found
    links = list(_LINK.finditer(item.caption))
    if _UNCLOSED_LINK.search(item.caption) or any(not _destination(link.group("target")).strip() for link in links):
        found.append(Diagnostic("caption-link-malformed", STRUCTURAL, page, item.line, "caption link is malformed or empty"))
    elif not links:
        found.append(Diagnostic("caption-link-missing", REVIEW, page, item.line, "caption names no linked object"))
    for link in links:
        if len(_destination(link.group("target"))) > MAX_DESTINATION_LENGTH:
            found.append(Diagnostic(
                "caption-link-long", REVIEW, page, item.line,
                f"hidden caption destination exceeds {MAX_DESTINATION_LENGTH} characters",
            ))
    return found


def _digest(path: Path, cache: dict[Path, str]) -> str:
    if path not in cache:
        cache[path] = hashlib.sha256(path.read_bytes()).hexdigest()
    return cache[path]


def _sidecar(asset: Path) -> Path:
    return asset.with_name(asset.stem + PROVENANCE_SUFFIX)


def provenance_index(roots: Iterable[Path], cache: dict[Path, str] | None = None) -> dict[str, Path]:
    """Map the SHA-256 of every asset that has a sidecar to that sidecar, so copies join by content."""
    cache = {} if cache is None else cache
    index: dict[str, Path] = {}
    for root in roots:
        if not root.is_dir():
            continue
        for sidecar in sorted(root.rglob("*" + PROVENANCE_SUFFIX)):
            stem = sidecar.name[: -len(PROVENANCE_SUFFIX)]
            for asset in sorted(sidecar.parent.glob(stem + ".*")):
                if asset.suffix.casefold() in ASSET_SUFFIXES and asset.is_file():
                    index.setdefault(_digest(asset, cache), sidecar)
    return index


def _load_provenance(path: Path) -> dict[str, Any] | None:
    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, yaml.YAMLError):
        return None
    return data if isinstance(data, dict) else None


def resolve_page(
    evidence: PageEvidence,
    page_path: Path,
    index: dict[str, Path],
    *,
    as_of: date,
    cache: dict[Path, str] | None = None,
) -> PageEvidence:
    """Join each image to its local asset and provenance, then check capture markers against them."""
    cache = {} if cache is None else cache
    page = evidence.page
    for item in evidence.figures:
        if item.kind != "image":
            continue
        target = item.target.split("#", 1)[0].split("?", 1)[0]
        if not target or _EXTERNAL.match(target):
            evidence.diagnostics.append(Diagnostic(
                "figure-unsupported-form", REVIEW, page, item.line, "external or embedded image cannot be resolved locally",
            ))
            continue
        asset = (page_path.parent / unquote(target)).resolve()
        if not asset.is_file():
            evidence.diagnostics.append(Diagnostic("figure-asset-missing", STRUCTURAL, page, item.line, f"asset not found: {target}"))
            continue
        evidence.assets[item.line] = asset
        sidecar = _sidecar(asset)
        if not sidecar.is_file():
            sidecar = index.get(_digest(asset, cache), sidecar)
        data = _load_provenance(sidecar) if sidecar.is_file() else None
        if data is None:
            evidence.diagnostics.append(Diagnostic(
                "figure-provenance-unrecorded", REVIEW, page, item.line, "no readable provenance for this asset",
            ))
            continue
        evidence.provenance[item.line] = data
        status = str(data.get("status") or data.get("evidence") or "").strip().casefold()
        if status in NO_ACCESS_STATUSES:
            evidence.diagnostics.append(Diagnostic(
                "figure-no-access", STRUCTURAL, page, item.line, f"provenance records status {status!r}; nothing was observed",
            ))
        evidence.diagnostics.extend(_provenance_diagnostics(data, asset, page, item.line, as_of, cache))
    for capture in evidence.captures:
        evidence.diagnostics.extend(_capture_diagnostics(evidence, capture))
    return evidence


def _provenance_diagnostics(
    data: dict[str, Any], asset: Path, page: str, line: int, as_of: date, cache: dict[Path, str],
) -> list[Diagnostic]:
    found: list[Diagnostic] = []
    declared = str(data.get("sha256") or "").strip().casefold()
    if declared and declared != _digest(asset, cache):
        found.append(Diagnostic("figure-provenance-stale", STRUCTURAL, page, line, "provenance digest does not match the asset"))
    try:
        observed = date.fromisoformat(str(data.get("observed", "")).strip()[:10])
    except ValueError:
        observed = None
    if observed is None:
        found.append(Diagnostic("figure-provenance-unrecorded", REVIEW, page, line, "provenance has no observation date"))
    elif (as_of - observed).days > MAX_PROVENANCE_AGE_DAYS:
        found.append(Diagnostic(
            "figure-provenance-stale", STRUCTURAL, page, line, f"observed {observed.isoformat()}, older than {MAX_PROVENANCE_AGE_DAYS} days",
        ))
    if not str(data.get("slot") or data.get("surface") or "").strip():
        found.append(Diagnostic("figure-subject-unbound", REVIEW, page, line, "provenance declares no slot or surface"))
    return found


def _figure_for(evidence: PageEvidence, capture: Capture) -> Figure | None:
    wanted = unquote(capture.asset).replace("\\", "/").strip()
    if not wanted:
        return None
    for item in evidence.figures:
        target = unquote(item.target).replace("\\", "/")
        if item.kind == "image" and (target == wanted or target.rsplit("/", 1)[-1] == wanted.rsplit("/", 1)[-1]):
            return item
    return None


def _capture_diagnostics(evidence: PageEvidence, capture: Capture) -> list[Diagnostic]:
    item = _figure_for(evidence, capture)
    if item is None:
        return [Diagnostic(
            "capture-orphan", STRUCTURAL, evidence.page, capture.line, f"capture marker names no embedded figure: {capture.asset}",
            capture.slot or None,
        )]
    declared = str((evidence.provenance.get(item.line) or {}).get("slot") or (evidence.provenance.get(item.line) or {}).get("surface") or "")
    if declared.strip() and capture.slot and declared.strip().casefold() != capture.slot.casefold():
        return [Diagnostic(
            "figure-slot-mismatch", STRUCTURAL, evidence.page, item.line,
            f"capture marker slot {capture.slot!r} differs from provenance {declared.strip()!r}", capture.slot,
        )]
    return []


def slot_state(evidence: PageEvidence, slot: str) -> tuple[str | None, str]:
    """Return the strongest state this page gives ``slot``, or ``None`` when the page does not address it."""
    wanted = slot.casefold()
    best: tuple[str | None, str] = (None, "")
    structural = evidence.structural_lines()

    def keep(state: str, detail: str) -> None:
        nonlocal best
        if best[0] is None or SLOT_STATES.index(state) > SLOT_STATES.index(best[0]):
            best = (state, detail)

    for capture in evidence.captures:
        if capture.slot.casefold() != wanted:
            continue
        item = _figure_for(evidence, capture)
        if item is None or item.line in structural or capture.line in structural or item.line not in evidence.assets:
            keep("unresolved", "keyed capture does not resolve to a passing figure")
            continue
        substitute = str((evidence.provenance.get(item.line) or {}).get("evidence", "")).casefold() in {"substitute", "declared-substitute"}
        keep("substitute" if substitute else "observed", f"line {item.line}")
    for gap in evidence.gaps:
        if gap.slot.casefold() == wanted:
            keep("approved-gap" if gap.valid else "unresolved", f"line {gap.line}" if gap.valid else "capture gap is incomplete or undated")
    for line, body in evidence.placeholders:
        if wanted in body.casefold():
            keep("unresolved", f"capture-slot marker remains at line {line}")
    return best


def page_assets(evidence: PageEvidence, repo_root: Path) -> set[str]:
    """Repository-relative paths of every resolved asset and existing sidecar the page depends on."""
    found: set[str] = set()
    root = repo_root.resolve()
    for asset in evidence.assets.values():
        for path in (asset, _sidecar(asset)):
            if path.is_file():
                try:
                    found.add(path.resolve().relative_to(root).as_posix())
                except ValueError:
                    continue
    return found


def evaluate_pages(
    docs_root: Path, pages: Iterable[Path], *, as_of: date | None = None, texts: dict[Path, str] | None = None,
) -> dict[str, PageEvidence]:
    """Parse and resolve every page once, sharing one provenance index and digest cache."""
    as_of = as_of or date.today()
    cache: dict[Path, str] = {}
    index = provenance_index((docs_root,), cache)
    result: dict[str, PageEvidence] = {}
    for page in pages:
        text = texts[page] if texts is not None and page in texts else page.read_text(encoding="utf-8")
        relative = page.relative_to(docs_root).as_posix()
        result[relative] = resolve_page(parse_page(text, relative), page, index, as_of=as_of, cache=cache)
    return result


def navigation_findings(docs_root: Path, evidence: dict[str, PageEvidence]) -> list[Diagnostic]:
    """Each generated child of a generated folder overview must be linked from it; repeats go to review."""
    pages = {(docs_root / relative).resolve(): relative for relative in evidence}
    findings: list[Diagnostic] = []
    for path, relative in sorted(pages.items(), key=lambda item: item[1]):
        if path.name != "00-overview.md":
            continue
        folder = path.parent
        children = [
            other for other in pages
            if other != path and (other.parent == folder or (other.name == "00-overview.md" and other.parent.parent == folder))
        ]
        counts: dict[Path, int] = {}
        for _, target in evidence[relative].links:
            local = unquote(target.split("#", 1)[0])
            if not local or _EXTERNAL.match(local):
                continue
            resolved = (folder / local).resolve()
            counts[resolved] = counts.get(resolved, 0) + 1
        for child in sorted(children, key=lambda item: pages[item]):
            count = counts.get(child, 0)
            if count == 0:
                findings.append(Diagnostic("nav-missing-child", STRUCTURAL, relative, 0, f"overview does not link {pages[child]}"))
            elif count > 1:
                findings.append(Diagnostic("nav-repeated-link", REVIEW, relative, 0, f"overview links {pages[child]} {count} times"))
    return findings


def slot_summary(states: Iterable[str]) -> dict[str, int]:
    """Per-class counts; accounted includes approved gaps, supported never does."""
    counts = {state: 0 for state in SLOT_STATES}
    for state in states:
        counts[state] += 1
    applicable = sum(counts.values())
    return {
        "applicable": applicable,
        "observed": counts["observed"],
        "substitute": counts["substitute"],
        "approved_gap": counts["approved-gap"],
        "unresolved": counts["unresolved"],
        "accounted": counts["observed"] + counts["substitute"] + counts["approved-gap"],
        "supported": counts["observed"] + counts["substitute"],
    }
