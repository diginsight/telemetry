"""Share navigation and render excluded evidence references without serving their sources."""

from __future__ import annotations

import argparse
from collections.abc import Iterator
import contextlib
from dataclasses import dataclass
import fnmatch
import html
import json
from pathlib import Path
import posixpath
import re
import sys
from typing import Any
from urllib.parse import unquote, urlsplit

from markdown.extensions import Extension
from markdown.treeprocessors import Treeprocessor
from mkdocs.config.defaults import MkDocsConfig
from mkdocs.exceptions import MkDocsException
from mkdocs.plugins import event_priority, get_plugin_logger
from mkdocs.structure.files import Files
from mkdocs.structure.pages import Page
import yaml


logger = get_plugin_logger("smartdocs-nav")

_ASSET_FOLDERS = {
    "images",
    "img",
    "assets",
    "asset",
    "media",
    "attachments",
    "files",
}
_DATE_PATTERN = re.compile(
    r"^(?P<date>20\d{2}(?:0[1-9]|1[0-2])(?:\d{2})?(?:\.\d+)?)(?:[-_\s]+(?P<rest>.*))?$"
)
_NUMBER_PATTERN = re.compile(r"^\d+(?:\.\d+)?[-_\s]+(?P<rest>.*)$")
_LEADING_NUMBER_PATTERN = re.compile(r"^(?P<number>\d+(?:\.\d+)?)")
_ICON_NAME_PATTERN = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")
_FRONTMATTER_PATTERN = re.compile(r"\A---\s*\n(?P<yaml>.*?)\n---(?:\s*\n|\Z)", re.DOTALL)
_H1_PATTERN = re.compile(r"^#\s+(?P<title>.+?)\s*$", re.MULTILINE)
# Repository-specific check rules and address-only companion patterns are declared per repository in
# mkdocs.yml under extra.smartdocs_nav; without that block only the portable renderer-contract rules apply.
_DECLARATION_KEY = "smartdocs_nav"
_DECLARATION_FIELDS = {
    "hook", "excluded_roots", "internal_companions", "requirement_companions",
    "markdown_extensions", "page_redirects", "redirect_delay_seconds",
}
# Moved addresses show their notice briefly before redirecting; section and root redirects stay immediate.
_DEFAULT_REDIRECT_DELAY_SECONDS = 5
_MAX_REDIRECT_DELAY_SECONDS = 60
_CONTENT_HREF_PATTERN = re.compile(r"<a\b[^>]*?\bhref=\"(?P<href>[^\"#][^\"]*)\"", re.IGNORECASE)
_HOOK_FILE_NAME = Path(__file__).name
_REQUIREMENT_FACTS_PATTERN = re.compile(
    r"(?P<heading><h1\b[^>]*>.*?</h1>\s*)"
    r"(?P<facts><p\b[^>]*>)(?=<strong>Category:</strong>)",
    re.DOTALL,
)
_HTML_CLASS_ATTRIBUTE_PATTERN = re.compile(
    r"(?P<prefix>\sclass\s*=\s*)(?P<quote>[\"'])(?P<classes>.*?)(?P=quote)"
)

_excluded_source_uris: set[str] = set()
_served_unlisted_source_uris: set[str] = set()
_exclude_spec: Any = None
_section_targets: dict[str, list[dict[str, Any]]] = {}
_page_redirects: dict[str, str] = {}


@dataclass(frozen=True)
class InternalCompanions:
    root: str
    suffix: str


# Keep the earlier requirement-only declaration API available to existing producers.
RequirementCompanions = InternalCompanions


@dataclass(frozen=True)
class RepositoryDeclaration:
    hook: str | None = None
    excluded_roots: tuple[str, ...] = ()
    requirement_companions: RequirementCompanions | None = None
    markdown_extensions: tuple[str, ...] = ()
    page_redirects: str | None = None
    internal_companions: InternalCompanions | None = None
    redirect_delay_seconds: int | None = None

    @property
    def effective_redirect_delay_seconds(self) -> int:
        if self.redirect_delay_seconds is None:
            return _DEFAULT_REDIRECT_DELAY_SECONDS
        return self.redirect_delay_seconds


_declaration = RepositoryDeclaration()


@dataclass(frozen=True)
class Article:
    path: Path
    source_uri: str
    title: str | None
    hidden: bool
    moved: bool
    served_unlisted: bool


@dataclass(frozen=True)
class FolderMetadata:
    label: str | None = None
    order: float | None = None
    hidden: bool = False
    icon: str | None = None


@dataclass(frozen=True)
class NavigationNode:
    label: str
    target: str | list[dict[str, Any]]
    sort_key: tuple[int, float, str]
    moved: bool = False

    def as_nav_entry(self) -> dict[str, Any]:
        return {self.label: self.target}


@dataclass(frozen=True)
class CheckFinding:
    category: str
    path: str
    message: str


@dataclass(frozen=True)
class _PythonNameReference:
    name: str


class _ConfigCheckLoader(yaml.SafeLoader):
    pass


def _construct_python_name_reference(
    _loader: yaml.SafeLoader,
    suffix: str,
    node: yaml.Node,
) -> _PythonNameReference:
    if not isinstance(node, yaml.ScalarNode):
        raise yaml.constructor.ConstructorError(
            "while reading a safe Python-name reference",
            node.start_mark,
            "expected a scalar value",
            node.start_mark,
        )
    if _loader.construct_scalar(node) != "":
        raise yaml.constructor.ConstructorError(
            "while reading a safe Python-name reference",
            node.start_mark,
            "expected an empty scalar value",
            node.start_mark,
        )
    if not re.fullmatch(r"[A-Za-z_]\w*(?:\.[A-Za-z_]\w*)*", suffix):
        raise yaml.constructor.ConstructorError(
            "while reading a safe Python-name reference",
            node.start_mark,
            f"invalid Python-name reference {suffix!r}",
            node.start_mark,
        )
    return _PythonNameReference(suffix)


_ConfigCheckLoader.add_multi_constructor(
    "tag:yaml.org,2002:python/name:",
    _construct_python_name_reference,
)


def _navigation_sort_key(node: NavigationNode) -> tuple[int, int, float, str]:
    if node.moved:
        return 1, 0, 0.0, node.label
    return 0, *node.sort_key


def _string_list(value: Any, field: str, problems: list[str]) -> tuple[str, ...]:
    if value is None:
        return ()
    if not isinstance(value, list) or not all(isinstance(item, str) and item.strip() for item in value):
        problems.append(f"extra.{_DECLARATION_KEY}.{field} must be a list of non-empty strings.")
        return ()
    return tuple(item.strip() for item in value)


def _parse_declaration(extra: Any) -> tuple[RepositoryDeclaration, list[str]]:
    """Read the optional extra.smartdocs_nav block; an absent block declares no repository rules."""
    if not isinstance(extra, dict) or extra.get(_DECLARATION_KEY) is None:
        return RepositoryDeclaration(), []
    block = extra[_DECLARATION_KEY]
    if not isinstance(block, dict):
        return RepositoryDeclaration(), [f"extra.{_DECLARATION_KEY} must be a mapping."]

    problems = [
        f"extra.{_DECLARATION_KEY} has unknown key {key!r}; allowed: {', '.join(sorted(_DECLARATION_FIELDS))}."
        for key in block
        if key not in _DECLARATION_FIELDS
    ]
    hook = block.get("hook")
    if hook is not None and (not isinstance(hook, str) or not hook.strip()):
        problems.append(f"extra.{_DECLARATION_KEY}.hook must be a non-empty path string.")
        hook = None

    companion_patterns = {}
    for field in ("internal_companions", "requirement_companions"):
        companions_value = block.get(field)
        if companions_value is None:
            continue
        root = companions_value.get("root") if isinstance(companions_value, dict) else None
        if isinstance(root, str):
            root = root.strip()
        suffix = companions_value.get("suffix") if isinstance(companions_value, dict) else None
        if (
            not isinstance(companions_value, dict)
            or set(companions_value) != {"root", "suffix"}
            or not isinstance(root, str)
            or not root.strip("/ ")
            or root.startswith("/")
            or "\\" in root
            or ":" in root
            or ".." in root.split("/")
            or not isinstance(suffix, str)
            or not suffix.startswith(".")
            or (field == "internal_companions" and suffix != ".internal.md")
        ):
            problems.append(
                f"extra.{_DECLARATION_KEY}.{field} must be a mapping with a docs-relative "
                "root ('.' selects all pages) and a file suffix "
                + ("of '.internal.md'." if field == "internal_companions" else "starting with '.'.")
            )
        else:
            companion_patterns[field] = InternalCompanions(root.strip("/ "), suffix)

    page_redirects = block.get("page_redirects")
    if page_redirects is not None and (not isinstance(page_redirects, str) or not page_redirects.strip()):
        problems.append(f"extra.{_DECLARATION_KEY}.page_redirects must be a path to a YAML file with moved_pages.")
        page_redirects = None

    redirect_delay = block.get("redirect_delay_seconds")
    if redirect_delay is not None and (
        isinstance(redirect_delay, bool)
        or not isinstance(redirect_delay, int)
        or not 0 <= redirect_delay <= _MAX_REDIRECT_DELAY_SECONDS
    ):
        problems.append(
            f"extra.{_DECLARATION_KEY}.redirect_delay_seconds must be a whole number of seconds "
            f"from 0 to {_MAX_REDIRECT_DELAY_SECONDS}."
        )
        redirect_delay = None

    declaration = RepositoryDeclaration(
        hook=hook.strip() if isinstance(hook, str) else None,
        excluded_roots=_string_list(block.get("excluded_roots"), "excluded_roots", problems),
        requirement_companions=companion_patterns.get("requirement_companions"),
        internal_companions=companion_patterns.get("internal_companions"),
        markdown_extensions=_string_list(block.get("markdown_extensions"), "markdown_extensions", problems),
        page_redirects=page_redirects.strip() if isinstance(page_redirects, str) else None,
        redirect_delay_seconds=redirect_delay,
    )
    return declaration, problems


def _load_page_redirects(
    declared: str | None,
    config_dir: Path,
    docs_dir: Path,
    excluded: set[str],
) -> tuple[dict[str, str], list[str]]:
    """Read the declared moved_pages file: each old docs-relative page must be gone and its new page served."""
    if declared is None:
        return {}, []
    path = Path(declared)
    if not path.is_absolute():
        path = config_dir / path
    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8-sig")) or {}
    except (OSError, yaml.YAMLError) as exc:
        return {}, [f"extra.{_DECLARATION_KEY}.page_redirects: cannot read {path}: {exc}"]
    moved = data.get("moved_pages") if isinstance(data, dict) else None
    if not isinstance(moved, dict) or not all(isinstance(k, str) and isinstance(v, str) for k, v in moved.items()):
        return {}, [f"extra.{_DECLARATION_KEY}.page_redirects: {path} must map moved_pages old: new docs-relative paths."]

    redirects: dict[str, str] = {}
    problems: list[str] = []
    for old, new in moved.items():
        old_uri = posixpath.normpath(old.replace("\\", "/").lstrip("/"))
        new_uri = posixpath.normpath(new.replace("\\", "/").lstrip("/"))
        if not old_uri.endswith(".md") or not new_uri.endswith(".md"):
            problems.append(f"page redirect {old} -> {new}: both paths must be Markdown pages.")
        elif (docs_dir / old_uri).exists():
            problems.append(f"page redirect {old}: the old page still exists, so its address is not free.")
        elif not (docs_dir / new_uri).is_file() or new_uri in excluded:
            problems.append(f"page redirect {old} -> {new}: the new page is not a built page.")
        else:
            redirects[old_uri] = new_uri
    return redirects, problems


def on_config(config: MkDocsConfig, **_: Any) -> MkDocsConfig:
    docs_dir = Path(config.docs_dir)
    if not docs_dir.is_dir():
        raise FileNotFoundError(f"MkDocs docs_dir does not exist: {docs_dir}")

    global _declaration, _exclude_spec, _excluded_source_uris, _served_unlisted_source_uris, _section_targets
    global _page_redirects
    declaration, problems = _parse_declaration(dict(config.extra or {}))
    if problems:
        raise ValueError("; ".join(problems))
    _declaration = declaration
    _section_targets = {}
    _exclude_spec = config.exclude_docs
    _excluded_source_uris, _served_unlisted_source_uris = _collect_excluded_source_uris(docs_dir)
    config_dir = Path(config.config_file_path).parent if config.config_file_path else Path.cwd()
    _page_redirects, problems = _load_page_redirects(
        declaration.page_redirects, config_dir, docs_dir, _excluded_source_uris
    )
    if problems:
        raise ValueError("; ".join(problems))

    shared_menu = _navigation_menu(docs_dir)
    config.nav = list(shared_menu)

    # The docs-root index.md is the Home page: MkDocs renders it at the site root, and it leads the menu.
    home = _published_root_index(docs_dir)
    if home is not None:
        article = _read_article(home, docs_dir)
        config.nav.insert(0, {article.title or "Home": article.source_uri})

    logger.info(
        "Generated %d top-level MkDocs entries from %s; excluded %d unpublished or infrastructure files.",
        len(config.nav),
        docs_dir,
        len(_excluded_source_uris),
    )
    logger.info("SmartDocs shared menu JSON: %s", json.dumps(shared_menu, ensure_ascii=False))
    return config


def on_files(files: Files, **_: Any) -> Files:
    for file in list(files):
        if file.src_uri in _excluded_source_uris or (
            file.src_uri not in _served_unlisted_source_uris
            and _is_infrastructure_uri(file.src_uri)
        ):
            files.remove(file)
    return files


class _SourceEvidenceLinks(Treeprocessor):
    def __init__(self, md: Any, source_uri: str, files: Files, docs_dir: Path) -> None:
        super().__init__(md)
        self.source_uri = source_uri
        self.files = files
        self.docs_dir = docs_dir.resolve()

    def run(self, root: Any) -> None:
        for element in root.iter("a"):
            target = urlsplit(element.get("href", ""))
            if target.scheme or target.netloc or not target.path or target.path.startswith(("/", "\\")):
                continue
            source_uri = posixpath.normpath(
                posixpath.join(posixpath.dirname(self.source_uri), unquote(target.path))
            )
            if (
                "_evidence" not in source_uri.split("/")
                or source_uri not in _excluded_source_uris
                or self.files.get_file_from_path(source_uri) is not None
            ):
                continue
            source = (self.docs_dir / source_uri).resolve()
            if not source.is_relative_to(self.docs_dir) or not source.is_file():
                continue
            element.tag = "span"
            element.attrib.pop("href", None)


class _SourceEvidenceLinksExtension(Extension):
    def __init__(self, source_uri: str, files: Files, docs_dir: Path) -> None:
        super().__init__()
        self.source_uri = source_uri
        self.files = files
        self.docs_dir = docs_dir

    def extendMarkdown(self, md: Any) -> None:
        # Parsed Markdown links exist here; MkDocs' relative-link validation runs at priority 0.
        md.treeprocessors.register(
            _SourceEvidenceLinks(md, self.source_uri, self.files, self.docs_dir),
            "smartdocs_source_evidence",
            1,
        )


def on_page_markdown(markdown: str, page: Page, config: MkDocsConfig, files: Files, **_: Any) -> str:
    """Keep source Markdown intact; only existing, excluded evidence links become rendered text.

    Preserve link text/children and non-link attributes. Missing sources, included targets,
    other excluded folders, images, and published links retain MkDocs' normal diagnostics.
    """
    config.markdown_extensions = [
        extension
        for extension in config.markdown_extensions
        if not isinstance(extension, _SourceEvidenceLinksExtension)
    ]
    config.markdown_extensions.append(
        _SourceEvidenceLinksExtension(page.file.src_uri, files, Path(config.docs_dir))
    )
    return markdown


def on_page_content(html_content: str, page: Page, **_: Any) -> str:
    if page.meta.get("legacy_mode") == "moved":
        return html_content + _moved_page_redirect(html_content, page.file.src_uri)

    identity = page.meta.get("requirement_identity")
    if not isinstance(identity, str) or not identity:
        return html_content

    match = _REQUIREMENT_FACTS_PATTERN.search(html_content)
    if match is None:
        raise ValueError(
            f"Requirement page must start with a title followed by its unbulleted facts paragraph: {page.file.src_uri}"
        )

    heading = re.sub(
        r"<h1\b[^>]*>",
        lambda tag: _add_html_class(tag.group(0), "requirement-title"),
        match.group("heading"),
        count=1,
    )
    facts = _add_html_class(match.group("facts"), "requirement-facts")
    return html_content[: match.start()] + heading + facts + html_content[match.end() :]


def _moved_page_redirect(html_content: str, source_uri: str) -> str:
    targets = [match.group("href") for match in _CONTENT_HREF_PATTERN.finditer(html_content)]
    if len(targets) != 1:
        logger.warning(
            "Moved page %s needs exactly one destination link for its redirect; found %d.",
            source_uri,
            len(targets),
        )
        return ""
    return _redirect_notice(html.unescape(targets[0]), _declaration.effective_redirect_delay_seconds)


def _redirect_notice(target: str, delay_seconds: int) -> str:
    """A delayed meta refresh cannot be stopped (WCAG 2.2.1, failure F41), so a delayed redirect is a stoppable timer."""
    location = json.dumps(target).replace("</", "<\\/")
    if delay_seconds == 0:
        return f"<script>location.replace({location});</script>\n"
    unit = "second" if delay_seconds == 1 else "seconds"
    return (
        f'<p id="smartdocs-redirect" hidden>You will be redirected in {delay_seconds} {unit}. '
        '<button type="button">Stay on this page</button></p>\n'
        "<script>\n"
        "(() => {\n"
        f"  const timer = setTimeout(() => location.replace({location}), {delay_seconds * 1000});\n"
        '  const notice = document.getElementById("smartdocs-redirect");\n'
        "  notice.hidden = false;\n"
        '  notice.querySelector("button").addEventListener("click", () => {\n'
        "    clearTimeout(timer);\n"
        '    notice.textContent = "Automatic redirect stopped.";\n'
        "  });\n"
        "})();\n"
        "</script>\n"
    )


def _add_html_class(opening_tag: str, class_name: str) -> str:
    match = _HTML_CLASS_ATTRIBUTE_PATTERN.search(opening_tag)
    if match is None:
        return opening_tag[:-1] + f' class="{class_name}">'

    classes = match.group("classes").split()
    if class_name in classes:
        return opening_tag

    replacement = (
        f'{match.group("prefix")}{match.group("quote")}'
        f'{" ".join([*classes, class_name])}{match.group("quote")}'
    )
    return opening_tag[: match.start()] + replacement + opening_tag[match.end() :]


@event_priority(-100)
def on_post_build(config: MkDocsConfig, **_: Any) -> None:
    site_dir = Path(config.site_dir)
    _exclude_companions_from_search(site_dir, config.use_directory_urls)
    # Declared page redirects run first: a moved page's old address outranks a generated section redirect.
    docs_dir = Path(config.docs_dir)
    delay = _declaration.effective_redirect_delay_seconds
    for old_uri, new_uri in _page_redirects.items():
        old_url = _page_url(old_uri, config.use_directory_urls)
        new_url = _page_url(new_uri, config.use_directory_urls)
        if config.use_directory_urls:
            redirect = site_dir / old_url / "index.html"
            relative_target = posixpath.relpath(new_url, old_url) + "/"
        else:
            redirect = site_dir / old_url
            relative_target = posixpath.relpath(new_url, posixpath.dirname(old_url) or ".")
        if redirect.exists():
            logger.warning("Page redirect %s -> %s would overwrite a built file: %s", old_uri, new_uri, redirect)
            continue
        new_title = _read_article(docs_dir / new_uri, docs_dir).title or config.site_name
        _write_redirect(redirect, new_title, relative_target, delay, moved=True)

    for section, children in _section_targets.items():
        index = site_dir / section / "index.html"
        if index.exists():
            continue
        target = _first_page_url(children, config.use_directory_urls)
        if target is None:
            continue
        relative_target = posixpath.relpath(target, section)
        if target.endswith("/"):
            relative_target += "/"
        _write_redirect(index, config.site_name, relative_target)

    # A published docs-root index.md is already the site's root page; only a site without one
    # needs a root page, which redirects to the first page of the menu.
    if _published_root_index(Path(config.docs_dir)) is not None:
        return
    target = _first_page_url(config.nav or [], config.use_directory_urls)
    if target is None:
        return
    _write_redirect(site_dir / "index.html", config.site_name, target)


def _exclude_companions_from_search(site_dir: Path, use_directory_urls: bool) -> None:
    """Stock MkDocs search ignores search.exclude; filter its output after search plugins run."""
    index = site_dir / "search" / "search_index.json"
    if not _served_unlisted_source_uris or not index.is_file():
        return
    data = json.loads(index.read_text(encoding="utf-8"))
    excluded_urls = {_page_url(uri, use_directory_urls) for uri in _served_unlisted_source_uris}
    entries = [
        entry for entry in data["docs"]
        if unquote(urlsplit(entry["location"]).path) not in excluded_urls
    ]
    if len(entries) == len(data["docs"]):
        return
    data["docs"] = entries
    # A cached Lunr index can still contain private text; the stock worker rebuilds it from docs.
    data.pop("index", None)
    index.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")


def _write_redirect(path: Path, title: str, target: str, delay_seconds: int = 0, *, moved: bool = False) -> None:
    escaped_title = html.escape(title)
    escaped_target = html.escape(target, quote=True)
    refresh = f'  <meta http-equiv="refresh" content="0; url={escaped_target}">\n' if delay_seconds == 0 else ""
    if moved:
        page_title = f"Moved: {escaped_title}"
        body = f"  <p>This page has moved to <a href=\"{escaped_target}\">{escaped_title}</a>.</p>\n"
        if delay_seconds > 0:
            body += _redirect_notice(target, delay_seconds)
    else:
        page_title = escaped_title
        body = f"  <p>Continue to <a href=\"{escaped_target}\">{escaped_title}</a>.</p>\n"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        f"""<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
{refresh}  <link rel="canonical" href="{escaped_target}">
  <title>{page_title}</title>
</head>
<body>
{body}</body>
</html>
""",
        encoding="utf-8",
    )


def _section_relative_url(source_uri: str, folder_source_uri: str, use_directory_urls: bool) -> str:
    source = Path(source_uri)
    if use_directory_urls:
        target_path = source.parent.as_posix() if _is_index_name(source.name) else source.with_suffix("").as_posix()
        relative = posixpath.relpath(target_path or ".", folder_source_uri)
        return "./" if relative == "." else f"{relative.rstrip('/')}/"
    return posixpath.relpath(source.with_suffix(".html").as_posix(), folder_source_uri)


def _first_page_source(target: str | list[dict[str, Any]]) -> str | None:
    if isinstance(target, str):
        return target
    for entry in target:
        for child in entry.values():
            source = _first_page_source(child)
            if source is not None:
                return source
    return None


def _published_root_index(docs_dir: Path) -> Path | None:
    for name in ("index.md", "README.md"):
        path = docs_dir / name
        if path.is_file() and not _is_config_excluded(path, docs_dir) and not _read_article(path, docs_dir).hidden:
            return path
    return None


def _published_folder_index(folder: Path, docs_dir: Path) -> Path | None:
    for name in ("index.md", "README.md"):
        path = folder / name
        if path.is_file() and not _is_config_excluded(path, docs_dir) and not _read_article(path, docs_dir).hidden:
            return path
    return None


def _first_page_url(nav: list[Any], use_directory_urls: bool) -> str | None:
    for entry in nav:
        targets = entry.values() if isinstance(entry, dict) else [entry]
        for target in targets:
            if isinstance(target, list):
                found = _first_page_url(target, use_directory_urls)
            elif isinstance(target, str) and not re.match(r"^[a-z][a-z0-9+.-]*:", target, re.IGNORECASE):
                found = _page_url(target, use_directory_urls)
            else:
                found = None
            if found is not None:
                return found
    return None


def _page_url(source_uri: str, use_directory_urls: bool) -> str:
    path = Path(source_uri)
    if not use_directory_urls:
        return path.with_suffix(".html").as_posix()
    if _is_index_name(path.name):
        parent = path.parent.as_posix()
        return "./" if parent == "." else f"{parent}/"
    return f"{path.with_suffix('').as_posix()}/"


def _navigation_menu(docs_dir: Path, *, skip_invalid: bool = False) -> list[dict[str, Any]]:
    nodes = [
        node
        for entry in docs_dir.iterdir()
        if (node := _build_node(entry, docs_dir, skip_invalid=skip_invalid)) is not None
    ]
    nodes.sort(key=_navigation_sort_key)
    return [node.as_nav_entry() for node in nodes]


def _build_node(path: Path, docs_dir: Path, *, skip_invalid: bool = False) -> NavigationNode | None:
    if _is_excluded_name(path.name) or _is_config_excluded(path, docs_dir):
        return None

    if path.is_dir():
        if path.name.casefold() in _ASSET_FOLDERS:
            return None
        return _build_folder_node(path, docs_dir, skip_invalid=skip_invalid)

    if path.suffix.casefold() not in {".md", ".qmd"} or _is_index_name(path.name):
        return None

    try:
        article = _read_article(path, docs_dir)
    except (OSError, ValueError, yaml.YAMLError):
        if skip_invalid:
            return None
        raise
    if article.hidden or article.moved:
        return None
    return NavigationNode(
        article.title or _label(path.stem),
        article.source_uri,
        _sort_key(path.name),
        article.moved,
    )


def _build_folder_node(
    folder: Path,
    docs_dir: Path,
    *,
    skip_invalid: bool = False,
) -> NavigationNode | None:
    if _is_config_excluded(folder, docs_dir):
        return None

    try:
        metadata = _read_folder_metadata(folder)
    except (OSError, ValueError, yaml.YAMLError):
        if skip_invalid:
            return None
        raise
    if metadata.hidden:
        return None

    entries = [
        entry
        for entry in sorted(folder.iterdir(), key=lambda item: item.name)
        if not _is_excluded_name(entry.name)
        and not (entry.is_dir() and entry.name.casefold() in _ASSET_FOLDERS)
        and entry.name.casefold() != "metadata.yml"
    ]
    subfolders = [entry for entry in entries if entry.is_dir()]
    articles = [
        entry
        for entry in entries
        if entry.is_file()
        and entry.suffix.casefold() in {".md", ".qmd"}
        and not _is_index_name(entry.name)
    ]
    index = next(
        (
            entry
            for entry in entries
            if entry.is_file()
            and entry.suffix.casefold() in {".md", ".qmd"}
            and _is_index_name(entry.name)
        ),
        None,
    )

    folder_sort_key = (
        (0, metadata.order, folder.name.casefold())
        if metadata.order is not None
        else _sort_key(folder.name)
    )

    if subfolders or len(articles) > 1:
        children = [
            node
            for entry in entries
            if (node := _build_node(entry, docs_dir, skip_invalid=skip_invalid)) is not None
        ]
        children.sort(key=_navigation_sort_key)
        if not children:
            return None
        child_entries = [child.as_nav_entry() for child in children]
        _section_targets[folder.relative_to(docs_dir).as_posix()] = child_entries
        return NavigationNode(
            metadata.label or _label(folder.name),
            child_entries,
            folder_sort_key,
            all(child.moved for child in children),
        )

    article_path = articles[0] if len(articles) == 1 else index
    if article_path is None:
        return None

    try:
        article = _read_article(article_path, docs_dir)
    except (OSError, ValueError, yaml.YAMLError):
        if skip_invalid:
            return None
        raise
    if article.hidden or article.moved:
        if index is None or article_path == index:
            return None
        try:
            article = _read_article(index, docs_dir)
        except (OSError, ValueError, yaml.YAMLError):
            if skip_invalid:
                return None
            raise
        if article.hidden or article.moved:
            return None

    resolved_title = article.title
    if metadata.label:
        label = metadata.label
    elif resolved_title:
        label = _with_date_prefix(folder.name, resolved_title)
    else:
        label = _label(folder.name)

    return NavigationNode(label, article.source_uri, folder_sort_key, article.moved)


def _read_article(path: Path, docs_dir: Path) -> Article:
    content = path.read_text(encoding="utf-8-sig")
    metadata, body = _read_frontmatter(content, path)
    title = metadata.get("title")
    if title is not None and not isinstance(title, str):
        raise ValueError(f"Frontmatter title must be a string: {path}")
    if not title:
        heading = _H1_PATTERN.search(body)
        title = heading.group("title").strip() if heading else None

    hidden = (
        metadata.get("publish") is False
        or metadata.get("draft") is True
    )
    source_uri = path.relative_to(docs_dir).as_posix()
    return Article(
        path,
        source_uri,
        title,
        hidden,
        metadata.get("legacy_mode") == "moved",
        _is_served_internal_companion(source_uri, metadata, docs_dir),
    )


def _matches_companion_path(source_uri: str, companions: InternalCompanions | None) -> bool:
    return (
        companions is not None
        and (companions.root == "." or source_uri.startswith(f"{companions.root}/"))
        and source_uri.casefold().endswith(companions.suffix.casefold())
    )


def _is_internal_companion_path(source_uri: str) -> bool:
    return any(
        _matches_companion_path(source_uri, companions)
        for companions in (_declaration.internal_companions, _declaration.requirement_companions)
    )


def _is_served_internal_companion(
    source_uri: str,
    metadata: dict[str, Any],
    docs_dir: Path,
) -> bool:
    companions = _declaration.internal_companions
    if not _matches_companion_path(source_uri, companions):
        companions = _declaration.requirement_companions
        if not isinstance(metadata.get("requirement_identity"), str) or not metadata["requirement_identity"]:
            return False
    if companions is None or not _matches_companion_path(source_uri, companions):
        return False

    public_uri = source_uri[:-len(companions.suffix)] + ".md"
    public_path = docs_dir / public_uri
    search = metadata.get("search")
    return (
        metadata.get("companion_of") == posixpath.basename(public_uri)
        and metadata.get("classification") == "internal"
        and metadata.get("publish") is False
        and metadata.get("draft") is not True
        and isinstance(search, dict)
        and search.get("exclude") is True
        and public_path.is_file()
        and not _is_infrastructure_uri(public_uri)
        and not _is_config_excluded(public_path, docs_dir)
        and not _read_article(public_path, docs_dir).hidden
    )


def _read_folder_metadata(folder: Path) -> FolderMetadata:
    path = folder / "metadata.yml"
    if not path.is_file():
        return FolderMetadata()

    metadata = yaml.safe_load(path.read_text(encoding="utf-8-sig")) or {}
    if not isinstance(metadata, dict):
        raise ValueError(f"Folder metadata must be a YAML mapping: {path}")

    label = metadata.get("label")
    if label is not None and not isinstance(label, str):
        raise ValueError(f"Folder metadata label must be a string: {path}")

    order = metadata.get("order")
    if isinstance(order, bool):
        raise ValueError(f"Folder metadata order must be numeric: {path}")
    if isinstance(order, str):
        if not re.fullmatch(r"\d+(?:\.\d+)?", order):
            raise ValueError(f"Folder metadata order must be numeric: {path}")
        order = float(order)
    elif order is not None and not isinstance(order, (int, float)):
        raise ValueError(f"Folder metadata order must be numeric: {path}")

    hidden = metadata.get("hidden", False)
    if isinstance(hidden, str):
        if hidden == "true":
            hidden = True
        elif hidden == "false":
            hidden = False
        else:
            raise ValueError(f"Folder metadata hidden must be a boolean: {path}")
    elif not isinstance(hidden, bool):
        raise ValueError(f"Folder metadata hidden must be a boolean: {path}")

    icon = metadata.get("icon")
    if icon is not None and not isinstance(icon, str):
        raise ValueError(f"Folder metadata icon must be a string: {path}")

    return FolderMetadata(
        label=label,
        order=float(order) if order is not None else None,
        hidden=hidden,
        icon=icon,
    )


def _read_frontmatter(content: str, path: Path) -> tuple[dict[str, Any], str]:
    match = _FRONTMATTER_PATTERN.match(content)
    if match is None:
        return {}, content

    metadata = yaml.safe_load(match.group("yaml")) or {}
    if not isinstance(metadata, dict):
        raise ValueError(f"Frontmatter must be a YAML mapping: {path}")
    return metadata, content[match.end() :]


def _collect_excluded_source_uris(docs_dir: Path) -> tuple[set[str], set[str]]:
    excluded: set[str] = set()
    served_unlisted: set[str] = set()
    hidden_folders = {
        folder
        for folder in docs_dir.rglob("*")
        if folder.is_dir() and _read_folder_metadata(folder).hidden
    }

    for path in docs_dir.rglob("*"):
        if not path.is_file():
            continue
        source_uri = path.relative_to(docs_dir).as_posix()
        relative_parts = path.relative_to(docs_dir).parts

        if _is_config_excluded(path, docs_dir):
            excluded.add(source_uri)
            continue
        if any(_is_excluded_name(part) for part in relative_parts[:-1]):
            excluded.add(source_uri)
            continue
        if any(folder in path.parents for folder in hidden_folders):
            excluded.add(source_uri)
            continue
        if path.name.casefold() == "metadata.yml":
            excluded.add(source_uri)
            continue

        if _is_internal_companion_path(source_uri):
            article = _read_article(path, docs_dir)
            if article.served_unlisted:
                served_unlisted.add(source_uri)
            else:
                excluded.add(source_uri)
            continue

        if _is_excluded_name(path.name):
            excluded.add(source_uri)
            continue
        if path.suffix.casefold() in {".md", ".qmd"} and _read_article(path, docs_dir).hidden:
            excluded.add(source_uri)

    return excluded, served_unlisted


def _is_config_excluded(path: Path, docs_dir: Path) -> bool:
    if _exclude_spec is None:
        return False

    source_uri = path.relative_to(docs_dir).as_posix()
    if path.is_dir():
        source_uri = f"{source_uri}/"
    return _exclude_spec.match_file(source_uri)


def _is_infrastructure_uri(source_uri: str) -> bool:
    parts = source_uri.replace("\\", "/").split("/")
    return any(_is_excluded_name(part) for part in parts) or parts[-1].casefold() == "metadata.yml"


def _is_excluded_name(name: str) -> bool:
    lowered = name.casefold()
    return (
        name.startswith(("_", "."))
        or lowered.endswith(".changelog.md")
        or lowered.endswith(".internal.md")
    )


def _is_index_name(name: str) -> bool:
    return Path(name).stem.casefold() in {"index", "readme"}


def _sort_key(name: str) -> tuple[int, float, str]:
    date_match = _DATE_PATTERN.match(Path(name).stem)
    if date_match:
        return 1, -float(date_match.group("date")), ""

    number_match = _LEADING_NUMBER_PATTERN.match(name)
    if number_match:
        return 0, float(number_match.group("number")), name

    return 2, 0, name


def _label(raw_name: str) -> str:
    date_match = _DATE_PATTERN.match(raw_name)
    if date_match:
        date = date_match.group("date").split(".", 1)[0]
        rest = _titleize(date_match.group("rest") or "")
        return f"{date} - {rest}" if rest else date

    number_match = _NUMBER_PATTERN.match(raw_name)
    return _titleize(number_match.group("rest") if number_match else raw_name)


def _with_date_prefix(raw_folder_name: str, resolved_title: str) -> str:
    date_match = _DATE_PATTERN.match(raw_folder_name)
    if date_match is None:
        return resolved_title
    date = date_match.group("date").split(".", 1)[0]
    return f"{date} - {resolved_title}"


def _titleize(value: str) -> str:
    return re.sub(r"\s+", " ", value.replace("-", " ").replace("_", " ").strip()).title()


def _is_infrastructure_path(path: Path, docs_dir: Path) -> bool:
    parts = path.relative_to(docs_dir).parts
    return any(_is_excluded_name(part) or part.casefold() in _ASSET_FOLDERS for part in parts)


def _page_is_published(metadata: dict[str, Any]) -> bool:
    return metadata.get("publish") is not False and metadata.get("draft") is not True


def _relative_path(path: Path, docs_dir: Path) -> str:
    return path.relative_to(docs_dir).as_posix()


def _check_storage(
    docs_dir: Path,
    icon_names: set[str] | None,
    excluded_roots: tuple[str, ...] = (),
) -> tuple[list[CheckFinding], list[CheckFinding], list[CheckFinding], list[Path]]:
    """Check storage rules; a declared excluded root is source-only, not an unpublished-root defect."""
    excluded = {root.strip("/") for root in excluded_roots}
    errors: list[CheckFinding] = []
    debts: list[CheckFinding] = []
    warnings: list[CheckFinding] = []
    folders: list[Path] = []
    hidden_roots: list[Path] = []
    folder_metadata: dict[Path, FolderMetadata] = {}
    page_metadata: dict[Path, dict[str, Any]] = {}

    pending = list(reversed(sorted(docs_dir.iterdir(), key=lambda path: path.name)))
    while pending:
        path = pending.pop()
        if _is_infrastructure_path(path, docs_dir):
            continue
        if path.is_dir():
            folders.append(path)
            try:
                metadata = _read_folder_metadata(path)
            except (OSError, ValueError, yaml.YAMLError) as exc:
                errors.append(CheckFinding("metadata", _relative_path(path / "metadata.yml", docs_dir), str(exc)))
                metadata = FolderMetadata()
            folder_metadata[path] = metadata
            if metadata.icon is not None and not _ICON_NAME_PATTERN.fullmatch(metadata.icon):
                errors.append(
                    CheckFinding(
                        "icon",
                        _relative_path(path / "metadata.yml", docs_dir),
                        f"icon {metadata.icon!r} is not a Bootstrap Icons class name; use a lowercase "
                        "ASCII name such as 'diagram-3', not an emoji.",
                    )
                )
            elif metadata.icon is not None and icon_names is not None and metadata.icon not in icon_names:
                errors.append(
                    CheckFinding(
                        "icon",
                        _relative_path(path / "metadata.yml", docs_dir),
                        f"icon {metadata.icon!r} is not present in the supplied Bootstrap Icons catalog.",
                    )
                )
            if metadata.hidden:
                hidden_roots.append(path)
                continue
            children = sorted(path.iterdir(), key=lambda child: child.name)
            pending.extend(reversed(children))
            continue
        if not path.is_file() or path.suffix.casefold() not in {".md", ".qmd"}:
            continue
        try:
            metadata, _ = _read_frontmatter(path.read_text(encoding="utf-8-sig"), path)
        except (OSError, ValueError, yaml.YAMLError) as exc:
            errors.append(CheckFinding("metadata", _relative_path(path, docs_dir), str(exc)))
            continue

        page_metadata[path] = metadata
        for field in ("publish", "draft"):
            if field in metadata and not isinstance(metadata[field], bool):
                errors.append(
                    CheckFinding(
                        "visibility",
                        _relative_path(path, docs_dir),
                        f"frontmatter {field}: must be a boolean.",
                    )
                )
        if "hidden" in metadata:
            errors.append(
                CheckFinding(
                    "visibility",
                    _relative_path(path, docs_dir),
                    "page-level hidden is not a shared visibility rule; use publish: false or draft: true.",
                )
            )

    folders.sort(key=lambda folder: _relative_path(folder, docs_dir))

    def has_published_descendant(folder: Path) -> bool:
        return any(
            folder in path.parents
            and _page_is_published(metadata)
            and not any(hidden_root in path.parents for hidden_root in hidden_roots)
            for path, metadata in page_metadata.items()
        )

    for folder in folders:
        metadata = folder_metadata.get(folder, FolderMetadata())
        if metadata.hidden or _is_infrastructure_path(folder, docs_dir):
            continue
        if any(parent in hidden_roots for parent in folder.parents):
            continue
        if _relative_path(folder, docs_dir).split("/", 1)[0] in excluded:
            continue

        pages = [
            path
            for path in page_metadata
            if folder in path.parents
            and not any(hidden_root in path.parents for hidden_root in hidden_roots)
        ]
        if pages and not any(_page_is_published(page_metadata[path]) for path in pages):
            errors.append(
                CheckFinding(
                    "visibility",
                    _relative_path(folder / "metadata.yml", docs_dir),
                    "all pages in this root are unpublished; declare hidden: true on the root folder.",
                )
            )

        index = next(
            (
                folder / name
                for name in ("index.md", "README.md")
                if (folder / name) in page_metadata
                and _page_is_published(page_metadata[folder / name])
            ),
            None,
        )
        if index is None:
            continue
        has_other_content = any(
            (entry.is_file() and entry.suffix.casefold() in {".md", ".qmd"}
             and not _is_index_name(entry.name)
             and entry in page_metadata
             and _page_is_published(page_metadata[entry]))
            or (
                entry.is_dir()
                and not folder_metadata.get(entry, FolderMetadata()).hidden
                and has_published_descendant(entry)
            )
            for entry in folder.iterdir()
            if entry.name.casefold() != "metadata.yml"
            and not _is_excluded_name(entry.name)
            and not (entry.is_dir() and entry.name.casefold() in _ASSET_FOLDERS)
            and not _is_index_name(entry.name)
        )
        if has_other_content:
            errors.append(
                CheckFinding(
                    "overview-index",
                    _relative_path(index, docs_dir),
                    "section index pages are omitted or displaced when a folder contains other menu content; "
                    "rename the overview to 00-overview.md before continuing the write wave.",
                )
            )

    if icon_names is None and any(metadata.icon is not None for metadata in folder_metadata.values()):
        warnings.append(
            CheckFinding(
                "icon-catalog",
                "Bootstrap Icons 1.11.3",
                "only lowercase class-name syntax was checked; pass --icons-css to check catalog membership.",
            )
        )
    return errors, debts, warnings, hidden_roots


def _reader_set(
    docs_dir: Path, config_path: Path,
) -> tuple[list[CheckFinding], str]:
    """Compare the served menu, with configured exclusions applied, with the expected reader set.

    Expected: every top-level folder whose metadata order maps it to a non-Home canonical chapter (2-11)
    and that the declared-rules block does not exclude, plus Home reachable through a published root index.
    """
    import pathspec

    global _declaration, _exclude_spec, _excluded_source_uris, _served_unlisted_source_uris, _section_targets
    config = _load_config_for_check(config_path)
    if not isinstance(config, dict):
        return [], "Reader set: not evaluated (configuration is not a mapping)"
    declaration, _ = _parse_declaration(config.get("extra"))
    excluded = {root.strip("/") for root in declaration.excluded_roots}
    patterns = config.get("exclude_docs")
    lines = [line for line in patterns.splitlines() if line.strip()] if isinstance(patterns, str) else []
    expected: dict[str, str] = {}
    source_only: list[str] = []
    for folder in sorted(path for path in docs_dir.iterdir() if path.is_dir()):
        if _is_excluded_name(folder.name) or not (folder / "metadata.yml").is_file():
            continue
        metadata = _read_folder_metadata(folder)
        if metadata.order is None or not 2 <= metadata.order <= 11 or int(metadata.order) != metadata.order:
            continue
        if folder.name in excluded:
            source_only.append(folder.name)
        else:
            expected[folder.name] = metadata.label or folder.name
    if not expected and not source_only:
        return [], "Reader set: not evaluated (no folder maps to a canonical chapter through metadata order)"
    with _isolated_hook_state():
        _declaration = declaration
        _section_targets = {}
        _exclude_spec = pathspec.gitignore.GitIgnoreSpec.from_lines(lines)
        _excluded_source_uris, _served_unlisted_source_uris = _collect_excluded_source_uris(docs_dir)
        menu = _navigation_menu(docs_dir, skip_invalid=True)
        home = _published_root_index(docs_dir)
    errors: list[CheckFinding] = []
    served: set[str] = set()
    for item in menu:
        for label, target in item.items():
            source = _first_page_source(target) or ""
            top = source.split("/", 1)[0] if "/" in source else ""
            served.add(top)
            if top in excluded or _is_excluded_name(top):
                errors.append(CheckFinding("reader-set", source, f"excluded or internal root {top!r} appears in navigation as {label!r}."))

    def internal_sources(target: Any) -> list[str]:
        if isinstance(target, str):
            return [target] if target.endswith(".internal.md") else []
        return [source for entry in target for child in entry.values() for source in internal_sources(child)]

    for item in menu:
        for target in item.values():
            for source in internal_sources(target):
                errors.append(CheckFinding("reader-set", source, "an internal companion appears in navigation."))
    for folder, label in sorted(expected.items()):
        if folder not in served:
            errors.append(CheckFinding(
                "reader-set",
                f"{folder}/metadata.yml",
                f"expected reader section {label!r} is absent from navigation; publish its pages or exclude the root explicitly.",
            ))
    if home is None:
        errors.append(CheckFinding("reader-set", "index.md", "Home is not reachable: the root index is missing or unpublished."))
    summary = (
        f"Reader set: {len(set(expected) & served)} of {len(expected)} expected section(s) served; "
        f"Home {'reachable' if home is not None else 'not reachable'}; "
        f"source-only excluded: {', '.join(source_only) if source_only else 'none'}"
    )
    return errors, summary


def _pattern_covers(pattern: str, relative_path: str) -> bool:
    normalized = pattern.replace("\\", "/").lstrip("/")
    relative_path = relative_path.strip("/")
    if normalized.rstrip("/") == relative_path:
        return True
    probe = "__mkdocs_navigation_check__.md"
    candidates = (
        f"{relative_path}/{probe}",
        f"x/{relative_path}/{probe}",
        f"x/y/{relative_path}/{probe}",
    )
    return any(fnmatch.fnmatchcase(candidate, normalized) for candidate in candidates)


def _load_config_for_check(config_path: Path) -> Any:
    return yaml.load(
        config_path.read_text(encoding="utf-8-sig"),
        Loader=_ConfigCheckLoader,
    )


def _check_config(config_path: Path, docs_dir: Path, hidden_roots: list[Path]) -> list[CheckFinding]:
    errors: list[CheckFinding] = []
    try:
        config = _load_config_for_check(config_path)
    except (OSError, yaml.YAMLError) as exc:
        return [CheckFinding("configuration", str(config_path), f"cannot read configuration: {exc}")]
    if not isinstance(config, dict):
        return [CheckFinding("configuration", str(config_path), "configuration must be a YAML mapping.")]

    site_name = config.get("site_name")
    if not isinstance(site_name, str) or not site_name.strip() or "[" in site_name or "]" in site_name:
        errors.append(CheckFinding("configuration", str(config_path), "site_name is missing or still has a template placeholder."))
    site_url = config.get("site_url")
    if not isinstance(site_url, str) or not re.match(r"^https?://[^/\s]+", site_url):
        errors.append(CheckFinding("configuration", str(config_path), "site_url must be a concrete HTTP(S) URL from the rendering bindings."))

    configured_docs_dir = config.get("docs_dir")
    if not isinstance(configured_docs_dir, str) or not configured_docs_dir:
        errors.append(CheckFinding("configuration", str(config_path), "docs_dir is required and must identify the documentation root."))
    else:
        configured_path = Path(configured_docs_dir)
        if not configured_path.is_absolute():
            configured_path = config_path.parent / configured_path
        if configured_path.resolve() != docs_dir.resolve():
            errors.append(
                CheckFinding(
                    "configuration",
                    str(config_path),
                    f"docs_dir resolves to {configured_path.resolve()}, not {docs_dir.resolve()}.",
                )
            )

    if "nav" in config:
        errors.append(CheckFinding("configuration", str(config_path), "hand-maintained nav is forbidden; the hook owns navigation."))

    hooks_value = config.get("hooks", [])
    hooks = [hooks_value] if isinstance(hooks_value, str) else hooks_value
    declaration, declaration_problems = _parse_declaration(config.get("extra"))
    errors.extend(CheckFinding("configuration", str(config_path), problem) for problem in declaration_problems)
    _, redirect_problems = _load_page_redirects(declaration.page_redirects, config_path.parent, docs_dir, set())
    errors.extend(CheckFinding("configuration", str(config_path), problem) for problem in redirect_problems)
    if not isinstance(hooks, list) or not all(isinstance(hook, str) for hook in hooks):
        errors.append(CheckFinding("configuration", str(config_path), "hooks must be a list of script paths."))
    else:
        configured_hooks = []
        for hook in hooks:
            hook_path = Path(hook)
            if not hook_path.is_absolute():
                hook_path = config_path.parent / hook_path
            configured_hooks.append(hook_path.resolve())
        if declaration.hook is not None:
            expected_hook = Path(declaration.hook)
            if not expected_hook.is_absolute():
                expected_hook = config_path.parent / expected_hook
            expected_hook = expected_hook.resolve()
            if expected_hook not in configured_hooks:
                errors.append(
                    CheckFinding(
                        "configuration",
                        str(config_path),
                        f"hooks must include the navigation hook at {expected_hook}.",
                    )
                )
            elif not expected_hook.is_file():
                errors.append(
                    CheckFinding(
                        "configuration",
                        str(config_path),
                        f"the declared navigation hook does not exist: {expected_hook}.",
                    )
                )
        elif not any(hook.name == _HOOK_FILE_NAME for hook in configured_hooks):
            errors.append(
                CheckFinding(
                    "configuration",
                    str(config_path),
                    f"hooks must include the navigation hook ({_HOOK_FILE_NAME}).",
                )
            )

    exclude_value = config.get("exclude_docs")
    if isinstance(exclude_value, str):
        exclude_patterns = [line.strip() for line in exclude_value.splitlines() if line.strip()]
    else:
        exclude_patterns = []
        errors.append(
            CheckFinding(
                "configuration",
                str(config_path),
                "exclude_docs must be a multiline string (MkDocs does not accept a YAML list); "
                "declare infrastructure and hidden-root exclusions.",
            )
        )

    for root in declaration.excluded_roots:
        if not any(_pattern_covers(pattern, root) for pattern in exclude_patterns):
            errors.append(
                CheckFinding(
                    "configuration",
                    str(config_path),
                    f"exclude_docs must exclude the declared root {root!r}.",
                )
            )
    for companions in (declaration.internal_companions, declaration.requirement_companions):
        if companions is None:
            continue
        include_pattern = (
            f"!**/*{companions.suffix}" if companions.root == "."
            else f"!{companions.root}/**/*{companions.suffix}"
        )
        if f"**/*{companions.suffix}" not in exclude_patterns or include_pattern not in exclude_patterns:
            errors.append(
                CheckFinding(
                    "configuration",
                    str(config_path),
                    f"exclude_docs must exclude **/*{companions.suffix} pages and re-include "
                    f"{include_pattern}; the hook admits only eligible internal companions.",
                )
            )
    for hidden_root in hidden_roots:
        relative = _relative_path(hidden_root, docs_dir)
        if not any(_pattern_covers(pattern, relative) for pattern in exclude_patterns):
            errors.append(
                CheckFinding(
                    "configuration",
                    str(config_path),
                    f"exclude_docs does not exclude hidden root {relative!r}.",
                )
            )

    extensions_value = config.get("markdown_extensions", [])
    extensions: set[str] = set()
    if isinstance(extensions_value, list):
        for extension in extensions_value:
            if isinstance(extension, str):
                extensions.add(extension)
            elif isinstance(extension, dict):
                extensions.update(key for key in extension if isinstance(key, str))
    missing_extensions = sorted(set(declaration.markdown_extensions) - extensions)
    if missing_extensions:
        errors.append(
            CheckFinding(
                "configuration",
                str(config_path),
                "markdown_extensions is missing: " + ", ".join(missing_extensions) + ".",
            )
        )
    return errors


def _load_icon_names(css_path: Path) -> set[str]:
    content = css_path.read_text(encoding="utf-8-sig")
    names = set(re.findall(r"\.bi-([a-z0-9]+(?:-[a-z0-9]+)*)::before", content))
    if not names:
        raise ValueError(f"no Bootstrap Icons classes found in stylesheet: {css_path}")
    return names


@dataclass(frozen=True)
class PublishSet:
    docs_dir: Path
    served: frozenset[str]
    navigation_inputs: frozenset[str]
    excluded_files: frozenset[str]
    exclusions: tuple[str, ...]


def _publish_set(config_file: Path) -> PublishSet:
    """Derive a space's upload exclusions from what MkDocs builds, never from re-implemented patterns.

    MkDocs' own get_files applies exclude_docs, and this hook's on_config/on_files apply its file filter.
    Folder metadata.yml files stay uploaded wherever their folder still serves a page, because SmartDocs
    reads them for menu labels and order although MkDocs never serves them.
    """
    from mkdocs.config import load_config
    from mkdocs.structure.files import get_files

    with _isolated_hook_state():
        config = load_config(config_file=str(config_file))
        docs_dir = Path(config.docs_dir).resolve()
        on_config(config)
        files = on_files(get_files(config))
        served = {file.src_uri for file in files if file.inclusion.is_included()}

    all_files = sorted(path.relative_to(docs_dir).as_posix() for path in docs_dir.rglob("*") if path.is_file())
    served_folders = {
        parent.as_posix()
        for uri in served
        for parent in Path(uri).parents
    }
    navigation_inputs = {
        uri
        for uri in all_files
        if uri not in served
        and Path(uri).name.casefold() == "metadata.yml"
        and Path(uri).parent.as_posix() in served_folders
    }
    kept = served | navigation_inputs
    excluded_files = [uri for uri in all_files if uri not in kept]

    # A folder with nothing kept beneath it is excluded as one entry; the publish script skips it whole.
    kept_folders = {parent.as_posix() for uri in kept for parent in Path(uri).parents}
    exclusions: list[str] = []
    for uri in excluded_files:
        parts = Path(uri).parts
        entry = uri
        for depth in range(1, len(parts)):
            folder = "/".join(parts[:depth])
            if folder not in kept_folders:
                entry = folder
                break
        if not exclusions or exclusions[-1] != entry:
            exclusions.append(entry)

    return PublishSet(
        docs_dir,
        frozenset(served),
        frozenset(navigation_inputs),
        frozenset(excluded_files),
        tuple(dict.fromkeys(exclusions)),
    )


def _like_literal(path: str) -> str:
    # The publish script matches -ExcludePath with PowerShell -like, where these characters are wildcards.
    return re.sub(r"([`\[\]*?])", r"`\1", path)


@contextlib.contextmanager
def _isolated_hook_state() -> Iterator[None]:
    """Run on_config for a command without leaking that configuration into this module's build state."""
    global _declaration, _exclude_spec, _excluded_source_uris, _served_unlisted_source_uris, _section_targets
    global _page_redirects
    saved = (_declaration, _exclude_spec, _excluded_source_uris, _served_unlisted_source_uris, _section_targets)
    saved_redirects = _page_redirects
    try:
        yield
    finally:
        _declaration, _exclude_spec, _excluded_source_uris, _served_unlisted_source_uris, _section_targets = saved
        _page_redirects = saved_redirects


@dataclass(frozen=True)
class NavDifference:
    kind: str
    key: str
    hand: str
    generated: str

    @property
    def id(self) -> str:
        return f"{self.kind}:{self.key}"


@dataclass(frozen=True)
class _NavPage:
    label: str | None
    source: str
    trail: tuple[str, ...]


@dataclass(frozen=True)
class _NavGroup:
    trail: tuple[str, ...]
    label: str | None
    items: tuple[Any, ...]


def _nav_entry_parts(entry: Any) -> tuple[str | None, Any]:
    if isinstance(entry, dict) and len(entry) == 1:
        label, target = next(iter(entry.items()))
        return (str(label) if label is not None else None), target
    return None, entry


def _is_external_target(target: str) -> bool:
    return bool(re.match(r"^[a-z][a-z0-9+.-]*:", target, re.IGNORECASE))


def _walk_nav(
    nav: list[Any],
    moved_pages: dict[str, str],
    trail: tuple[str, ...] = (),
    label: str | None = None,
) -> tuple[list[_NavPage], list[_NavGroup]]:
    """Flatten a nav into pages in menu order and groups whose items are pages or nested groups."""
    pages: list[_NavPage] = []
    groups: list[_NavGroup] = []
    items: list[Any] = []
    for entry in nav:
        entry_label, target = _nav_entry_parts(entry)
        if isinstance(target, list):
            child_label = entry_label or ""
            child_pages, child_groups = _walk_nav(target, moved_pages, (*trail, child_label), entry_label)
            pages.extend(child_pages)
            groups.extend(child_groups)
            items.append(child_groups[-1])
        elif isinstance(target, str) and not _is_external_target(target):
            source = posixpath.normpath(target.replace("\\", "/").lstrip("/"))
            page = _NavPage(entry_label, moved_pages.get(source, source), trail)
            pages.append(page)
            items.append(page)
    groups.append(_NavGroup(trail, label, tuple(items)))
    return pages, groups


def _group_folder(group: _NavGroup) -> str | None:
    sources = [page.source for page in _group_pages(group)]
    if not sources:
        return None
    folder = posixpath.commonpath([posixpath.dirname(source) or "." for source in sources])
    return folder or "."


def _group_pages(group: _NavGroup) -> list[_NavPage]:
    pages: list[_NavPage] = []
    for item in group.items:
        pages.extend([item] if isinstance(item, _NavPage) else _group_pages(item))
    return pages


def _trail_key(trail: tuple[str, ...]) -> str:
    return " > ".join(trail) if trail else "(top level)"


def _is_increasing(values: list[int]) -> bool:
    return all(earlier < later for earlier, later in zip(values, values[1:]))


def _compare_nav(
    hand_nav: list[Any],
    generated_nav: list[Any],
    page_titles: dict[str, str],
    moved_pages: dict[str, str] | None = None,
) -> list[NavDifference]:
    """Report how the generated menu differs from the hand nav it replaces, page by page and group by group."""
    hand_pages, hand_groups = _walk_nav(hand_nav, moved_pages or {})
    generated_pages, generated_groups = _walk_nav(generated_nav, {})
    generated_index = {page.source: index for index, page in enumerate(generated_pages)}
    generated_label = {page.source: page.label for page in generated_pages}
    hand_sources = {page.source for page in hand_pages}
    differences: list[NavDifference] = []

    for page in hand_pages:
        if page.source not in generated_index:
            differences.append(NavDifference("missing", page.source, page.label or page.source, ""))
            continue
        hand_label = page.label or page_titles.get(page.source) or page.source
        shown = generated_label[page.source] or page.source
        if hand_label != shown:
            kind = "label-case" if hand_label.casefold() == shown.casefold() else "label"
            differences.append(NavDifference(kind, page.source, hand_label, shown))
    for page in generated_pages:
        if page.source not in hand_sources:
            differences.append(NavDifference("added", page.source, "", page.label or page.source))

    generated_sections = {
        folder: group.label
        for group in generated_groups
        if group.trail and (folder := _group_folder(group)) is not None
    }
    for group in hand_groups:
        key = _trail_key(group.trail)
        folder = _group_folder(group)
        if group.trail and folder in generated_sections and generated_sections[folder] != group.label:
            differences.append(NavDifference("section-label", key, group.label or "", generated_sections[folder] or ""))
        elif group.trail and folder not in generated_sections:
            # A hand section whose pages share no folder, or whose folder collapses into one link, has no
            # generated counterpart; without this its disappearance would pass unreported.
            differences.append(NavDifference("section-missing", key, group.label or "", ""))

        def first_index(item: Any) -> int | None:
            sources = [item.source] if isinstance(item, _NavPage) else [page.source for page in _group_pages(item)]
            indexes = [generated_index[source] for source in sources if source in generated_index]
            return min(indexes) if indexes else None

        page_order = [index for item in group.items if isinstance(item, _NavPage) and (index := first_index(item)) is not None]
        section_order = [index for item in group.items if isinstance(item, _NavGroup) and (index := first_index(item)) is not None]
        all_order = [index for item in group.items if (index := first_index(item)) is not None]
        if not _is_increasing(page_order):
            differences.append(NavDifference("page-order", key, "hand order", "generated order"))
        if not _is_increasing(section_order) or (_is_increasing(page_order) and not _is_increasing(all_order)):
            differences.append(NavDifference("section-order", key, "hand order", "generated order"))
    return differences


def _read_accepted(path: Path | None) -> tuple[set[str], dict[str, str]]:
    if path is None:
        return set(), {}
    data = yaml.safe_load(path.read_text(encoding="utf-8-sig")) or {}
    if not isinstance(data, dict):
        raise ValueError(f"accepted-differences file must be a YAML mapping: {path}")
    accepted = data.get("accepted_differences") or []
    moved = data.get("moved_pages") or {}
    if not isinstance(accepted, list) or not all(isinstance(item, str) for item in accepted):
        raise ValueError(f"accepted_differences must be a list of difference ids: {path}")
    if not isinstance(moved, dict) or not all(isinstance(k, str) and isinstance(v, str) for k, v in moved.items()):
        raise ValueError(f"moved_pages must map old docs-relative paths to new ones: {path}")
    return set(accepted), moved


def _compare_nav_for_config(
    config_file: Path,
    hand_nav_file: Path | None,
    accepted_file: Path | None,
) -> tuple[list[NavDifference], list[NavDifference], list[str]]:
    from mkdocs.config import load_config

    accepted, moved_pages = _read_accepted(accepted_file)
    with _isolated_hook_state():
        config = load_config(config_file=str(config_file))
        if hand_nav_file is not None:
            saved = yaml.load(hand_nav_file.read_text(encoding="utf-8-sig"), Loader=_ConfigCheckLoader)
            hand_nav = saved.get("nav") if isinstance(saved, dict) else saved
        else:
            hand_nav = config.nav
        if not isinstance(hand_nav, list) or not hand_nav:
            raise ValueError("no hand nav to compare: pass --hand-nav or a configuration that still has nav:")
        docs_dir = Path(config.docs_dir)
        config.nav = None
        on_config(config)
        generated_nav = list(config.nav or [])

    page_titles: dict[str, str] = {}
    for page in _walk_nav(hand_nav, moved_pages)[0]:
        path = docs_dir / page.source
        if page.label is None and path.is_file():
            title = _read_article(path, docs_dir).title
            if title:
                page_titles[page.source] = title

    differences = _compare_nav(hand_nav, generated_nav, page_titles, moved_pages)
    found = {difference.id for difference in differences}
    unaccepted = [difference for difference in differences if difference.id not in accepted]
    accepted_found = [difference for difference in differences if difference.id in accepted]
    stale = sorted(accepted - found)
    return unaccepted, accepted_found, stale


def _print_check(
    errors: list[CheckFinding],
    debts: list[CheckFinding],
    warnings: list[CheckFinding],
    menu: list[dict[str, Any]],
    config_checked: bool,
    summary_only: bool,
    reader_summary: str | None = None,
) -> None:
    for finding in errors:
        print(f"ERROR [{finding.category}] {finding.path}: {finding.message}")
    for finding in debts:
        print(f"DEBT [{finding.category}] {finding.path}: {finding.message}")
    for finding in warnings:
        print(f"WARNING [{finding.category}] {finding.path}: {finding.message}")
    print(f"Configuration: {'checked' if config_checked else 'not checked'}")
    if reader_summary is not None:
        print(reader_summary)
    if summary_only:
        print("Shared menu: omitted (--summary-only)")
    else:
        print("Shared menu (JSON):")
        print(json.dumps(menu, indent=2, ensure_ascii=False))
    print(
        f"Summary: {len(errors)} blocking violation(s), {len(debts)} overview/index debt(s), "
        f"{len(warnings)} warning(s)."
    )


def _build_cli_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Print and validate the SmartDocs-derived MkDocs navigation."
    )
    commands = parser.add_subparsers(dest="command", required=True)

    print_command = commands.add_parser("print", help="print the deterministic shared menu as JSON")
    print_command.add_argument("--docs-dir", type=Path, required=True)

    check_command = commands.add_parser(
        "check",
        help="check storage rules and optionally validate generated MkDocs configuration",
    )
    check_command.add_argument("--docs-dir", type=Path, required=True)
    check_command.add_argument("--config-file", type=Path, help="generated MkDocs configuration to validate")
    check_command.add_argument(
        "--icons-css",
        type=Path,
        help="Bootstrap Icons 1.11.3 stylesheet for exact icon catalog validation",
    )
    check_command.add_argument(
        "--summary-only",
        action="store_true",
        help="omit the full menu JSON while printing findings and summary counts",
    )

    publish_command = commands.add_parser(
        "publish-set",
        help="print the paths a SmartDocs space must not upload because MkDocs does not build them",
    )
    publish_command.add_argument("--config-file", type=Path, required=True, help="the repository's mkdocs.yml")
    publish_command.add_argument(
        "--format",
        choices=("lines", "json"),
        default="lines",
        help="one -ExcludePath entry per line, or a JSON array; entries are -like patterns with wildcards escaped",
    )

    compare_command = commands.add_parser(
        "compare-nav",
        help="report section-order, page-order and label differences between a hand nav and the generated menu",
    )
    compare_command.add_argument("--config-file", type=Path, required=True, help="the repository's mkdocs.yml")
    compare_command.add_argument(
        "--hand-nav",
        type=Path,
        help="saved hand nav (a YAML list, or a mapping with nav:); defaults to the configuration's own nav:",
    )
    compare_command.add_argument(
        "--accepted",
        type=Path,
        help="YAML mapping with accepted_differences (difference ids) and optional moved_pages (old: new)",
    )
    compare_command.add_argument("--format", choices=("text", "json"), default="text")
    return parser


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if callable(reconfigure):
            reconfigure(encoding="utf-8", errors="backslashreplace")

    args = _build_cli_parser().parse_args(argv)
    if args.command == "publish-set":
        try:
            publish_set = _publish_set(args.config_file.resolve())
        except (OSError, ValueError, yaml.YAMLError, MkDocsException) as exc:
            print(f"ERROR [input] {exc}", file=sys.stderr)
            return 2
        entries = [_like_literal(entry) for entry in publish_set.exclusions]
        print(json.dumps(entries, ensure_ascii=False) if args.format == "json" else "\n".join(entries))
        print(
            f"publish-set: {len(publish_set.served)} served file(s), "
            f"{len(publish_set.navigation_inputs)} navigation metadata file(s) kept, "
            f"{len(publish_set.excluded_files)} excluded file(s) in {len(entries)} entr(ies).",
            file=sys.stderr,
        )
        return 0

    if args.command == "compare-nav":
        try:
            unaccepted, accepted, stale = _compare_nav_for_config(
                args.config_file.resolve(),
                args.hand_nav.resolve() if args.hand_nav is not None else None,
                args.accepted.resolve() if args.accepted is not None else None,
            )
        except (OSError, ValueError, yaml.YAMLError, MkDocsException) as exc:
            print(f"ERROR [input] {exc}", file=sys.stderr)
            return 2
        counts = {
            kind: sum(1 for difference in unaccepted if difference.kind == kind)
            for kind in (
                "label", "label-case", "section-label", "section-missing", "page-order", "section-order", "missing", "added"
            )
        }
        if args.format == "json":
            print(
                json.dumps(
                    {
                        "differences": [
                            {"id": item.id, "kind": item.kind, "hand": item.hand, "generated": item.generated}
                            for item in unaccepted
                        ],
                        "accepted": [item.id for item in accepted],
                        "stale_accepted": stale,
                        "counts": counts,
                    },
                    indent=2,
                    ensure_ascii=False,
                )
            )
        else:
            for item in unaccepted:
                detail = (
                    f": {item.hand!r} -> {item.generated!r}"
                    if item.kind in {"label", "label-case", "section-label", "section-missing"}
                    else ""
                )
                print(f"DIFF {item.id}{detail}")
            for item in stale:
                print(f"STALE accepted difference no longer occurs: {item}")
            print(
                "Summary: "
                + ", ".join(f"{count} {kind}" for kind, count in counts.items())
                + f" difference(s); {len(accepted)} accepted; {len(stale)} stale."
            )
        return 1 if unaccepted else 0

    docs_dir = args.docs_dir.resolve()
    if not docs_dir.is_dir():
        print(f"ERROR [input] {docs_dir}: documentation root does not exist.", file=sys.stderr)
        return 2

    try:
        if args.command == "print":
            print(json.dumps(_navigation_menu(docs_dir), indent=2, ensure_ascii=False))
            return 0

        icon_names = _load_icon_names(args.icons_css) if args.icons_css is not None else None
        excluded_roots: tuple[str, ...] = ()
        reader_summary = None
        if args.config_file is not None:
            loaded = _load_config_for_check(args.config_file.resolve())
            if isinstance(loaded, dict):
                excluded_roots = _parse_declaration(loaded.get("extra"))[0].excluded_roots
        errors, debts, warnings, hidden_roots = _check_storage(docs_dir, icon_names, excluded_roots)
        if args.config_file is not None:
            errors.extend(_check_config(args.config_file.resolve(), docs_dir, hidden_roots))
            reader_errors, reader_summary = _reader_set(docs_dir, args.config_file.resolve())
            errors.extend(reader_errors)
        menu = _navigation_menu(docs_dir, skip_invalid=True)
        _print_check(
            errors,
            debts,
            warnings,
            menu,
            args.config_file is not None,
            args.summary_only,
            reader_summary,
        )
        return 1 if errors else 0
    except (OSError, ValueError, yaml.YAMLError) as exc:
        print(f"ERROR [input] {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
