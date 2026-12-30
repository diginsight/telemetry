#!/usr/bin/env python3
"""Generate guidance indexes and run migration-preservation checks."""

from __future__ import annotations

import argparse
from collections import deque
import hashlib
import json
from pathlib import Path, PurePosixPath
import posixpath
import re
import sys
from typing import Any
from urllib.parse import unquote

import yaml


REPOSITORY_ROOT = Path(__file__).resolve().parents[2]
MAX_CATEGORY_INDEX_BYTES = 12 * 1024
MAX_ROUTE_INDEX_ITEMS = 20
CATEGORIZED_ROOTS = (
    ".copilot/context",
    ".github/agents",
    ".github/prompts",
    ".github/templates",
)
ROOT_KEYS = {
    ".copilot/context": "context",
    ".github/agents": "agents",
    ".github/prompts": "prompts",
    ".github/templates": "templates",
}
ROOT_LABELS = {
    ".copilot/context": "Context",
    ".github/agents": "Agents",
    ".github/prompts": "Prompts",
    ".github/templates": "Templates",
}
ROLE_BANDS = {
    "context": set(range(0, 100, 10)),
    "agents": set(range(10, 100, 10)),
    "prompts": set(range(0, 100, 10)),
    "templates": set(range(0, 100, 10)),
}
PRIORITY_ORDER = {"essential": 0, "supporting": 1, "optional": 2}
CATEGORY_RE = re.compile(r"^[0-9]{2}\.[0-9]{2}-[a-z0-9]+(?:-[a-z0-9]+)*$")
ORDINAL_RE = re.compile(r"^(?P<group>[0-9]{2})\.(?P<position>[0-9]{2})-(?P<stem>.+)$")
MARKDOWN_LINK_RE = re.compile(
    r"(?<!\!)\[[^\]\n]*\]\(\s*(?:<(?P<angle>[^>\n]+)>|(?P<plain>[^)\s]+))"
)


class GuidanceCheckError(ValueError):
    """Raised when a guidance register or check input is malformed."""


def _relative(value: Any, label: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise GuidanceCheckError(f"{label} must be a non-empty repository-relative path")
    value = value.strip().replace("\\", "/")
    normalized = posixpath.normpath(value)
    if (
        normalized.startswith("/")
        or re.match(r"^[A-Za-z]:", normalized)
        or re.match(r"^[A-Za-z][A-Za-z0-9+.-]*:", normalized)
        or normalized in {".", ".."}
        or normalized.startswith("../")
    ):
        raise GuidanceCheckError(f"{label} escapes the repository: {value}")
    return normalized


def _rooted(root: Path, value: str, label: str) -> Path:
    candidate = root / PurePosixPath(_relative(value, label))
    try:
        candidate.resolve(strict=False).relative_to(root.resolve())
    except ValueError as exc:
        raise GuidanceCheckError(f"{label} escapes the repository: {value}") from exc
    return candidate


def _mapping(value: Any, label: str) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise GuidanceCheckError(f"{label} must be an object")
    return value


def _list(value: Any, label: str) -> list[Any]:
    if not isinstance(value, list):
        raise GuidanceCheckError(f"{label} must be a list")
    return value


def _string_set(value: Any, label: str) -> set[str]:
    strings = _list(value, label)
    if any(not isinstance(item, str) or not item.strip() for item in strings):
        raise GuidanceCheckError(f"{label} must contain only non-empty strings")
    return set(strings)


def _external_sequence_authority_ids(authority_text: str) -> list[str]:
    lines = authority_text.splitlines()
    for index, line in enumerate(lines):
        header = [cell.strip().casefold() for cell in line.strip().strip("|").split("|")]
        if len(header) < 2 or header[:2] != ["order", "chapter"]:
            continue
        authority_ids: list[str] = []
        for row in lines[index + 1 :]:
            if not row.strip().startswith("|"):
                break
            cells = [cell.strip() for cell in row.strip().strip("|").split("|")]
            if len(cells) < 2:
                continue
            order = cells[0]
            if re.fullmatch(r":?-{3,}:?", order):
                continue
            if not re.fullmatch(r"[0-9]{1,2}", order):
                return []
            authority_ids.append(f"{int(order):02d}")
        return authority_ids
    return [
        f"{int(value):02d}"
        for value in re.findall(
            r"(?im)^\s*(?:chapter|section)\s+([0-9]{1,2})\b",
            authority_text,
        )
    ]


def _load_yaml(path: Path) -> dict[str, Any]:
    value = yaml.safe_load(path.read_text(encoding="utf-8"))
    if not isinstance(value, dict):
        raise GuidanceCheckError(f"{path}: expected a YAML mapping")
    return value


def _load_json(path: Path) -> dict[str, Any]:
    value = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(value, dict):
        raise GuidanceCheckError(f"{path}: expected a JSON object")
    return value


def _load_json_list(path: Path) -> list[Any]:
    value = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(value, list):
        raise GuidanceCheckError(f"{path}: expected a JSON list")
    return value


def _category_for_path(path: str) -> str | None:
    normalized = _relative(path, "target path")
    for root in CATEGORIZED_ROOTS:
        prefix = root + "/"
        if normalized.startswith(prefix):
            remainder = normalized[len(prefix):]
            if "/" not in remainder:
                return None
            category = remainder.split("/", 1)[0]
            if not CATEGORY_RE.fullmatch(category):
                raise GuidanceCheckError(f"invalid category in target path: {normalized}")
            return category
    return None


def _ordinal_name(name: str) -> tuple[int, int, str] | None:
    match = ORDINAL_RE.fullmatch(name)
    if match is None:
        return None
    return int(match.group("group")), int(match.group("position")), match.group("stem")


def _artifact_order(path: str) -> tuple[int, int, int, str]:
    name = PurePosixPath(path).name
    ordinal = _ordinal_name(name)
    if ordinal is None:
        return (1, 0, 0, path.casefold())
    return (0, ordinal[0], ordinal[1], path.casefold())


def _role_group(root: str, path: str) -> str:
    ordinal = _ordinal_name(PurePosixPath(path).name)
    if ordinal is None:
        return "Other registered material"
    band = ordinal[0]
    if root == ".copilot/context":
        if band == 0:
            return "Entry points"
        if band == 10:
            return "Core rules and completion"
        if band in {20, 30}:
            return "Shared methods"
        if 40 <= band <= 70:
            return "Specialized workflows"
        if band == 80:
            return "References"
        return "Operational support"
    if root == ".github/agents":
        if band == 10:
            return "Visible routes and stages"
        if band == 90:
            return "Internal workers"
        return "Visible specialists"
    if root == ".github/prompts":
        if band == 0:
            return "Route entry points"
        if band == 10:
            return "Common operations"
        if band == 90:
            return "Non-callable support"
        return "Specialized operations"
    if band <= 10:
        return "Shared inputs and base shapes"
    if band < 80:
        return "Construction and specialized outputs"
    return "Reports and references"


def _role_order(root: str, path: str) -> tuple[int, tuple[int, int, int, str]]:
    roles = {
        ".copilot/context": (
            "Entry points",
            "Core rules and completion",
            "Shared methods",
            "Specialized workflows",
            "References",
            "Operational support",
            "Other registered material",
        ),
        ".github/agents": (
            "Visible routes and stages",
            "Visible specialists",
            "Internal workers",
            "Other registered material",
        ),
        ".github/prompts": (
            "Route entry points",
            "Common operations",
            "Specialized operations",
            "Non-callable support",
            "Other registered material",
        ),
        ".github/templates": (
            "Shared inputs and base shapes",
            "Construction and specialized outputs",
            "Reports and references",
            "Other registered material",
        ),
    }[root]
    return roles.index(_role_group(root, path)), _artifact_order(path)


def _short_artifact_label(path: str) -> str:
    label = re.sub(r"^\d{2}\.\d{2}-", "", PurePosixPath(path).name)
    label = re.sub(r"\.(?:agent|prompt|template)\.[^.]+$", "", label)
    label = re.sub(r"\.[^.]+$", "", label)
    return label.replace("-", " ").capitalize()


def _index_link_target(index_path: str, target: str) -> str | None:
    target = unquote(target.strip().split("#", 1)[0])
    if not target or re.match(r"^[A-Za-z][A-Za-z0-9+.-]*:", target):
        return None
    return posixpath.normpath(posixpath.join(posixpath.dirname(index_path), target))


def _category_roots(structure_register: dict[str, Any]) -> dict[str, set[str]]:
    result: dict[str, set[str]] = {}
    for index, raw in enumerate(_list(structure_register.get("artifacts"), "structure.artifacts")):
        item = _mapping(raw, f"structure.artifacts[{index}]")
        target = item.get("target_path")
        if (
            not isinstance(target, str)
            or not target.strip()
            or item.get("generated_index") is True
        ):
            continue
        category = _category_for_path(target)
        if category is None:
            continue
        for root, key in ROOT_KEYS.items():
            if target.startswith(root + "/"):
                result.setdefault(category, set()).add(key)
                break
    return result


def check_category_registry(structure_register: dict[str, Any]) -> tuple[bool, str]:
    """Validate one purpose and a complete migration state for every populated category root."""
    expected_roots = _category_roots(structure_register)
    categories = _list(structure_register.get("categories"), "structure.categories")
    registered: dict[str, dict[str, Any]] = {}
    for index, raw in enumerate(categories):
        item = _mapping(raw, f"structure.categories[{index}]")
        category = item.get("id")
        if not isinstance(category, str) or not CATEGORY_RE.fullmatch(category):
            return False, f"categories[{index}].id must be a fixed-width category identity"
        if category in registered:
            return False, f"duplicate category purpose: {category}"
        purpose = item.get("purpose")
        if not isinstance(purpose, str) or not purpose.strip():
            return False, f"category purpose is missing: {category}"
        registered[category] = item

    if set(registered) != set(expected_roots):
        missing = sorted(set(expected_roots) - set(registered))
        extra = sorted(set(registered) - set(expected_roots))
        return False, f"category registry differs from populated targets (missing={missing}, extra={extra})"

    for category, item in registered.items():
        roots = _mapping(item.get("roots"), f"categories.{category}.roots")
        expected = expected_roots[category]
        if set(roots) != expected:
            return False, (
                f"category root states differ from populated roots for {category} "
                f"(missing={sorted(expected - set(roots))}, extra={sorted(set(roots) - expected)})"
            )
        for root_key, raw_state in roots.items():
            state = _mapping(raw_state, f"categories.{category}.roots.{root_key}")
            if state.get("order_scheme") not in {"legacy", "role-bands"}:
                return False, f"missing or invalid order_scheme for {category}/{root_key}"
            reviewed = state.get("reviewed")
            if reviewed is not None and (
                not isinstance(reviewed, str)
                or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", reviewed)
            ):
                return False, f"invalid review date for {category}/{root_key}"
            if state["order_scheme"] == "role-bands" and reviewed is None:
                return False, f"role-bands requires a review date for {category}/{root_key}"
            if not isinstance(state.get("sequences"), list):
                return False, f"sequences must be a list for {category}/{root_key}"
            if not isinstance(state.get("order_exceptions"), list):
                return False, f"order_exceptions must be a list for {category}/{root_key}"
    legacy_count = sum(
        state["order_scheme"] == "legacy"
        for item in registered.values()
        for state in item["roots"].values()
    )
    return True, (
        f"{len(registered)} categories have purpose and {sum(map(len, expected_roots.values()))} "
        f"root states; {legacy_count} roots remain legacy"
    )


def _check_external_sequences(
    root: Path,
    category: str,
    root_key: str,
    state: dict[str, Any],
    registered_targets: set[str],
) -> tuple[bool, str]:
    root_path = next(path for path, key in ROOT_KEYS.items() if key == root_key)
    problems: list[str] = []
    for index, raw in enumerate(state["sequences"]):
        sequence = _mapping(raw, f"{category}/{root_key}.sequences[{index}]")
        name = sequence.get("name")
        band = sequence.get("band")
        authority = _relative(
            sequence.get("authority"),
            f"{category}/{root_key}.sequences[{index}].authority",
        )
        if not isinstance(name, str) or not name.strip():
            return False, f"external sequence {index} needs a name in {category}/{root_key}"
        if sequence.get("root", root_key) != root_key:
            return False, f"external sequence {name} has a different root from {category}/{root_key}"
        if not isinstance(band, str) or not re.fullmatch(r"\d{2}", band):
            return False, f"external sequence {name} needs a two-digit band"
        authority_path = _rooted(root, authority, f"external sequence {name} authority")
        if not authority_path.is_file() or authority_path.is_symlink():
            return False, f"external sequence authority is missing: {authority}"
        authority_text = authority_path.read_text(encoding="utf-8")
        authority_ids = _external_sequence_authority_ids(authority_text)
        if not authority_ids:
            return False, f"external sequence authority contains no chapter/section ids: {authority}"
        members = _list(sequence.get("members"), f"{category}/{root_key}.sequences[{index}].members")
        member_ids: list[str] = []
        seen_paths: set[str] = set()
        for member_index, raw_member in enumerate(members):
            member = _mapping(raw_member, f"{name}.members[{member_index}]")
            source_id = member.get("source_id")
            if not isinstance(source_id, str) or not re.fullmatch(r"\d{2}", source_id):
                return False, f"external sequence {name} has an invalid source_id"
            target = _relative(member.get("path"), f"{name}.members[{member_index}].path")
            target_ordinal = _ordinal_name(PurePosixPath(target).name)
            if (
                target not in registered_targets
                or not target.startswith(f"{root_path}/{category}/")
                or target_ordinal is None
                or target_ordinal[0] != int(band)
            ):
                return False, f"external sequence {name} member is not a registered {band}-band target: {target}"
            target_path = _rooted(root, target, f"external sequence {name} member")
            if not target_path.is_file() or target_path.is_symlink():
                return False, f"external sequence member is missing: {target}"
            if target in seen_paths:
                return False, f"external sequence {name} repeats member path: {target}"
            seen_paths.add(target)
            member_ids.append(source_id)

        gaps = _string_set(
            sequence.get("justified_gaps", []),
            f"{category}/{root_key}.sequences[{index}].justified_gaps",
        )
        if any(not re.fullmatch(r"\d{2}", gap) for gap in gaps):
            return False, f"external sequence {name} has an invalid justified gap"
        if len(set(member_ids)) != len(member_ids):
            return False, f"external sequence {name} repeats a source id"
        expected_ids = [value for value in authority_ids if value not in gaps]
        if member_ids != expected_ids:
            problems.append(
                f"external sequence {name} differs from authority (members={member_ids}, "
                f"authority={expected_ids}, justified_gaps={sorted(gaps)})"
            )
    return (not problems, "; ".join(problems) if problems else "external sequences match their declared authorities")


def check_category_ordering(root: Path, structure_register: dict[str, Any]) -> tuple[bool, str]:
    registry_ok, registry_detail = check_category_registry(structure_register)
    if not registry_ok:
        return False, registry_detail
    artifacts = _list(structure_register.get("artifacts"), "structure.artifacts")
    registered_targets = {
        _relative(item["target_path"], "artifact target")
        for index, raw in enumerate(artifacts)
        if (
            isinstance((item := _mapping(raw, f"artifacts[{index}]")).get("target_path"), str)
            and item.get("generated_index") is not True
            and PurePosixPath(item["target_path"]).name != "README.md"
        )
    }
    categories = _list(structure_register.get("categories"), "structure.categories")
    legacy_roots = 0
    migrated_roots = 0
    problems: list[str] = []
    for index, raw in enumerate(categories):
        category = _mapping(raw, f"categories[{index}]")
        category_id = category["id"]
        roots = _mapping(category["roots"], f"categories.{category_id}.roots")
        for root_key, raw_state in roots.items():
            state = _mapping(raw_state, f"categories.{category_id}.roots.{root_key}")
            if state["order_scheme"] == "legacy":
                legacy_roots += 1
                continue
            migrated_roots += 1
            root_path = next(path for path, key in ROOT_KEYS.items() if key == root_key)
            for target in registered_targets:
                if not target.startswith(f"{root_path}/{category_id}/"):
                    continue
                ordinal = _ordinal_name(PurePosixPath(target).name)
                if ordinal is None or ordinal[0] not in ROLE_BANDS[root_key]:
                    problems.append(
                        f"role-bands root has an invalid role band or ordinal: {target}"
                    )
            sequence_ok, sequence_detail = _check_external_sequences(
                root, category_id, root_key, state, registered_targets
            )
            if not sequence_ok:
                problems.append(sequence_detail)
            for exception_index, raw_exception in enumerate(state["order_exceptions"]):
                exception = _mapping(
                    raw_exception,
                    f"categories.{category_id}.roots.{root_key}.order_exceptions[{exception_index}]",
                )
                target = _relative(exception.get("path"), "order exception path")
                reason = exception.get("reason")
                if target not in registered_targets or not isinstance(reason, str) or not reason.strip():
                    problems.append(
                        f"order exception needs a registered path and reason: {category_id}/{target}"
                    )
    detail = (
        f"{migrated_roots} role-bands roots checked; {legacy_roots} roots remain legacy"
    )
    return (not problems, "; ".join(problems[:10]) if problems else detail)
    return True, (
        f"{len(registered)} categories have purpose and {sum(map(len, expected_roots.values()))} "
        f"root states; {legacy_count} roots remain legacy"
    )


def parse_catalog_categories(markdown: str) -> set[str]:
    """Read structural category names from the generated capability catalog."""
    heading = re.search(r"^##\s+.*\bCategories\b.*$", markdown, re.MULTILINE)
    if heading is None:
        raise GuidanceCheckError("capability catalog has no Categories section")
    following = markdown[heading.end():]
    categories: set[str] = set()
    for line in following.splitlines():
        if line.startswith("## ") or line.startswith("# "):
            break
        match = re.match(r"^\|\s*`(?P<name>[^`]+)`\s*\|", line)
        if match:
            category = match.group("name")
            if not CATEGORY_RE.fullmatch(category):
                raise GuidanceCheckError(f"invalid category in catalog: {category}")
            categories.add(category)
    if not categories:
        raise GuidanceCheckError("capability catalog Categories table has no category rows")
    return categories


def check_category_tree(root: Path) -> tuple[bool, str]:
    """Validate live category directories, including their cross-root identities."""
    names: dict[str, str] = {}
    count = 0
    for relative in CATEGORIZED_ROOTS:
        directory = root / relative
        if not directory.is_dir():
            return False, f"guidance root is missing: {relative}"
        for path in sorted(directory.iterdir()):
            if not path.is_dir():
                continue
            if path.is_symlink() or (hasattr(path, "is_junction") and path.is_junction()):
                return False, f"linked category is not supported: {relative}/{path.name}"
            if not CATEGORY_RE.fullmatch(path.name):
                return False, f"invalid live category: {relative}/{path.name}"
            number = path.name.split("-", 1)[0]
            if number in names and names[number] != path.name:
                return False, f"category number {number} has conflicting names: {names[number]}, {path.name}"
            names[number] = path.name
            if not any(item.is_file() for item in path.rglob("*")):
                return False, f"empty category: {relative}/{path.name}"
            count += 1
    return True, f"{count} populated category folders use {len(names)} consistent NN.FF identities"


def check_register_matches_contract(
    structure: dict[str, Any],
    capability_register: dict[str, Any],
    contract_categories: set[str],
) -> tuple[bool, str]:
    roots = _list(structure.get("roots"), "structure.roots")
    artifacts = _list(structure.get("artifacts"), "structure.artifacts")
    capabilities = _list(capability_register.get("capabilities"), "capabilities")
    metadata = _mapping(structure.get("metadata"), "structure.metadata")
    root_count = metadata.get("root_count")
    artifact_count = metadata.get("artifact_count")
    if not isinstance(root_count, int) or isinstance(root_count, bool) or root_count != len(roots):
        return False, "structure root_count does not match roots"
    if (
        not isinstance(artifact_count, int)
        or isinstance(artifact_count, bool)
        or artifact_count != len(artifacts)
    ):
        return False, "structure artifact_count does not match artifacts"
    normalized_roots = [_relative(root, f"structure.roots[{index}]") for index, root in enumerate(roots)]
    if len(set(normalized_roots)) != len(roots):
        return False, "structure roots contain duplicates"

    artifact_paths: set[str] = set()
    target_categories: set[str] = set()
    for index, raw in enumerate(artifacts):
        item = _mapping(raw, f"artifacts[{index}]")
        source = _relative(item.get("path"), f"artifacts[{index}].path")
        if source in artifact_paths:
            return False, f"duplicate artifact source: {source}"
        artifact_paths.add(source)
        action = item.get("action")
        if not isinstance(action, str) or action not in {"merge", "move", "retire", "rename", "keep", "extract"}:
            return False, f"unknown action for {source}: {action!r}"
        target = item.get("target_path")
        if action == "retire" and target in (None, ""):
            continue
        target_path = _relative(target, f"artifacts[{index}].target_path")
        category = _category_for_path(target_path)
        if category:
            target_categories.add(category)
            if not CATEGORY_RE.fullmatch(category) or category not in contract_categories:
                return False, f"target category is not in the generated catalog: {target_path}"
    if target_categories != contract_categories:
        missing = sorted(target_categories - contract_categories)
        extra = sorted(contract_categories - target_categories)
        return False, f"generated category inventory differs from targets (missing={missing}, extra={extra})"

    names: set[str] = set()
    for index, raw in enumerate(capabilities):
        item = _mapping(raw, f"capabilities[{index}]")
        name = item.get("name")
        if not isinstance(name, str) or not name.strip() or name in names:
            return False, f"capabilities[{index}] has a missing or duplicate name"
        names.add(name)
        if not isinstance(item.get("default_entry"), str) or not item["default_entry"].strip():
            return False, f"capability {name} has no default_entry"
        if not isinstance(item.get("proof_scenario"), str) or not item["proof_scenario"].strip():
            return False, f"capability {name} has no proof_scenario"
        for field in ("advanced_routes", "workers", "contracts", "methods", "templates", "skills"):
            routes = item.get(field, [])
            if not isinstance(routes, list):
                return False, f"capability {name} field {field} must be a list"
            for route in routes:
                _relative(route, f"capability {name}.{field}")
    categories_match, category_detail = check_category_registry(structure)
    if not categories_match:
        return False, category_detail
    return True, f"{len(artifacts)} artifacts and {len(capabilities)} capabilities match the contract"


def generate_capability_catalog(
    structure_register: dict[str, Any],
    capability_register: dict[str, Any],
) -> str:
    catalog = _mapping(capability_register.get("catalog"), "catalog")
    title = catalog.get("title")
    description = catalog.get("description")
    domain = catalog.get("domain")
    goal = catalog.get("goal")
    scope = _mapping(catalog.get("scope"), "catalog.scope")
    authority = catalog.get("authority")
    purpose = catalog.get("purpose")
    loading_principle = catalog.get("loading_principle")
    host_controls = catalog.get("host_controls")
    if any(
        not isinstance(value, str) or not value.strip()
        for value in (
            title,
            description,
            domain,
            goal,
            authority,
            purpose,
            loading_principle,
            host_controls,
        )
    ):
        raise GuidanceCheckError(
            "catalog metadata requires title, description, domain, goal, authority, purpose, loading principle, and host controls"
        )
    scope_values: dict[str, list[str]] = {}
    for field in ("covers", "excludes"):
        values = _list(scope.get(field), f"catalog.scope.{field}")
        if any(not isinstance(value, str) or not value.strip() for value in values):
            raise GuidanceCheckError(f"catalog.scope.{field} must contain non-empty strings")
        scope_values[field] = values
    boundaries = _list(catalog.get("boundaries"), "catalog.boundaries")
    rationales = _list(catalog.get("rationales"), "catalog.rationales")
    for field, values in (("boundaries", boundaries), ("rationales", rationales)):
        if any(not isinstance(value, str) or not value.strip() for value in values):
            raise GuidanceCheckError(f"catalog.{field} must contain non-empty strings")
    referenced_by = _list(catalog.get("referenced_by"), "catalog.referenced_by")
    if any(not isinstance(value, str) or not value.strip() for value in referenced_by):
        raise GuidanceCheckError("catalog.referenced_by must contain non-empty strings")
    verification = _mapping(catalog.get("verification"), "catalog.verification")
    quick_verification = _list(verification.get("quick"), "catalog.verification.quick")
    deep_verification = _list(verification.get("deep"), "catalog.verification.deep")
    if any(not isinstance(value, str) or not value.strip() for value in quick_verification + deep_verification):
        raise GuidanceCheckError("catalog verification entries must be non-empty strings")
    regression_detection = verification.get("regression_detection")
    if not isinstance(regression_detection, str) or not regression_detection.strip():
        raise GuidanceCheckError("catalog.verification.regression_detection must be non-empty text")
    authoritative_sources = _list(catalog.get("authoritative_sources"), "catalog.authoritative_sources")
    if not authoritative_sources:
        raise GuidanceCheckError("catalog.authoritative_sources must not be empty")
    context_metadata = _mapping(catalog.get("context_metadata"), "catalog.context_metadata")
    for field in ("version", "last_updated", "document_id"):
        if not isinstance(context_metadata.get(field), str) or not context_metadata[field].strip():
            raise GuidanceCheckError(f"catalog.context_metadata.{field} must be non-empty text")

    categories: set[str] = set()
    artifacts = _list(structure_register.get("artifacts"), "structure.artifacts")
    for index, raw in enumerate(artifacts):
        item = _mapping(raw, f"structure.artifacts[{index}]")
        target = item.get("target_path")
        if (
            not isinstance(target, str)
            or not target.strip()
            or item.get("generated_index") is True
        ):
            continue
        category = _category_for_path(target)
        if category:
            if not CATEGORY_RE.fullmatch(category):
                raise GuidanceCheckError(f"invalid target category: {category}")
            categories.add(category)
    if not categories:
        raise GuidanceCheckError("structure register has no categorized targets")

    capabilities = _list(capability_register.get("capabilities"), "capabilities")
    rows: list[tuple[str, str, str, str, str]] = []
    for index, raw in enumerate(capabilities):
        item = _mapping(raw, f"capabilities[{index}]")
        fields = ("name", "category", "priority", "default_entry", "proof_scenario")
        if any(not isinstance(item.get(field), str) or not item[field].strip() for field in fields):
            raise GuidanceCheckError(f"capabilities[{index}] lacks a required catalog field")
        if item["priority"] not in PRIORITY_ORDER:
            raise GuidanceCheckError(f"capabilities[{index}] has an unknown priority")
        rows.append(tuple(item[field] for field in fields))
    rows.sort(key=lambda row: (PRIORITY_ORDER.get(row[2], 99), row[1].casefold(), row[0].casefold()))
    task_routes = _list(capability_register.get("task_routes"), "task_routes")
    task_rows: list[tuple[int, tuple[str, str, str, str, str]]] = []
    findability_rows: list[tuple[int, str, dict[str, str]]] = []
    for index, raw in enumerate(task_routes):
        item = _mapping(raw, f"task_routes[{index}]")
        fields = (
            "task",
            "default_role_and_handoff",
            "required_contract_input",
            "conditional_method",
            "result_and_proof",
        )
        if any(not isinstance(item.get(field), str) or not item[field].strip() for field in fields):
            raise GuidanceCheckError(f"task_routes[{index}] lacks a required catalog field")
        if item.get("priority") not in PRIORITY_ORDER:
            raise GuidanceCheckError(f"task_routes[{index}] has an unknown priority")
        if not isinstance(item.get("default_entry"), str) or not item["default_entry"].strip():
            raise GuidanceCheckError(f"task_routes[{index}] has no default_entry")
        if not item["default_role_and_handoff"].startswith(item["default_entry"]):
            raise GuidanceCheckError(
                f"task_routes[{index}] display entry must begin with default_entry"
            )
        task_rows.append(
            (
                PRIORITY_ORDER[item["priority"]],
                tuple(item[field] for field in fields),
            )
        )
        findability = _mapping(item.get("findability"), f"task_routes[{index}].findability")
        target_fields = (
            "entry",
            "inputs",
            "result",
            "owner_contract",
            "loading_trigger",
        )
        targets = {
            field: _relative(
                findability.get(field),
                f"task_routes[{index}].findability.{field}",
            )
            for field in target_fields
        }
        findability_rows.append((PRIORITY_ORDER[item["priority"]], item["task"], targets))
    task_rows.sort(key=lambda entry: (entry[0], entry[1][0].casefold()))
    findability_rows.sort(key=lambda entry: (entry[0], entry[1].casefold()))

    sources: list[tuple[str, str]] = []
    for index, raw in enumerate(authoritative_sources):
        item = _mapping(raw, f"catalog.authoritative_sources[{index}]")
        url = item.get("url")
        source_description = item.get("description")
        if (
            not isinstance(url, str)
            or not url.strip()
            or not isinstance(source_description, str)
            or not source_description.strip()
        ):
            raise GuidanceCheckError(
                f"catalog.authoritative_sources[{index}] requires url and description"
            )
        sources.append((url, source_description))
    references = _list(catalog.get("references"), "catalog.references")
    if not references:
        raise GuidanceCheckError("catalog.references must not be empty")

    def scalar(value: str) -> str:
        return json.dumps(value, ensure_ascii=False)

    def table_row(values: tuple[str, ...]) -> str:
        return "| " + " | ".join(
            cell.replace("|", r"\|").replace("\r", " ").replace("\n", " ")
            for cell in values
        ) + " |"

    lines = [
        "---",
        f"title: {scalar(title)}",
        f"description: {scalar(description)}",
        f"domain: {scalar(domain)}",
        "authoritative_sources:",
    ]
    for url, source_description in sources:
        lines.extend(
            [
                f"  - url: {scalar(url)}",
                f"    description: {scalar(source_description)}",
            ]
        )
    lines.extend(
        [
            f"goal: {scalar(goal)}",
            "scope:",
            "  covers:",
            *[f"    - {scalar(value)}" for value in scope_values["covers"]],
            "  excludes:",
            *[f"    - {scalar(value)}" for value in scope_values["excludes"]],
            "boundaries:",
            *[f"  - {scalar(value)}" for value in boundaries],
            "rationales:",
            *[f"  - {scalar(value)}" for value in rationales],
        ]
    )
    lines.extend(
        [
            "---",
            "",
            f"# {title}",
            "",
            f"**Purpose:** {purpose}",
            "",
            f"**Authority:** {authority}",
            "",
            "## 🔗 Referenced by",
            "",
        ]
    )
    lines.extend(f"- {reference}" for reference in referenced_by)
    lines.extend(
        [
            "",
            "<!-- Generated from structure-register.yml and capability-register.yml. Do not edit by hand. -->",
            "",
            "## 🗂️ Categories",
            "",
            "| Category |",
            "|---|",
        ]
    )
    lines.extend(f"| `{category}` |" for category in sorted(categories))
    lines.extend(
        [
            "",
            "## 🧭 Capability routes",
            "",
            "| Capability | Area | Priority | Default entry |",
            "|---|---|---|---|",
        ]
    )
    lines.extend(table_row(row[:4]) for row in rows)
    lines.extend(
        [
            "",
            "## 🚦 Task route catalog",
            "",
            "| Task | Default role and handoff | Required contract/input | Conditional method | Result and proof |",
            "|---|---|---|---|---|",
        ]
    )
    lines.extend(table_row(row) for _, row in task_rows)
    lines.extend(
        [
            "",
            "## 🧭 Task-route findability",
            "",
            "| Task | Default entry | Inputs | Result | Owner contract | Loading trigger |",
            "|---|---|---|---|---|---|",
        ]
    )
    for _, task, targets in findability_rows:
        cells = [task]
        for field in ("entry", "inputs", "result", "owner_contract", "loading_trigger"):
            target = targets[field]
            relative = posixpath.relpath(target, ".copilot/context/00.00-core")
            cells.append(f"[{target}]({relative})")
        lines.append(table_row(tuple(cells)))
    lines.extend(["", loading_principle, "", "## 🧭 Host-specific audience and model controls", "", host_controls])
    lines.extend(["", "## ✅ Capability preservation verification", "", "### Quick verification", ""])
    lines.extend(f"- {item}" for item in quick_verification)
    lines.extend(["", "### Deep verification", ""])
    lines.extend(f"{index}. {item}" for index, item in enumerate(deep_verification, start=1))
    lines.extend(["", "### Regression detection", "", regression_detection, "", "## 📚 References", ""])
    for raw in references:
        item = _mapping(raw, "catalog.references[]")
        label = item.get("label")
        if not isinstance(label, str) or not label.strip():
            raise GuidanceCheckError("catalog reference requires a label")
        path = item.get("path")
        url = item.get("url")
        if isinstance(path, str) and path.strip():
            lines.append(f"- **📖 {label}:** [{label}]({path})")
        elif isinstance(url, str) and url.strip():
            reference_description = item.get("description", "")
            if not isinstance(reference_description, str):
                raise GuidanceCheckError(
                    f"catalog reference description must be text: {label}"
                )
            classification = item.get("classification", "official")
            marker = "📘 [Official]" if classification == "official" else "📗 [Verified community]"
            suffix = f" — {reference_description}" if reference_description else ""
            lines.append(f"- **[{label}]({url})** {marker}{suffix}")
        else:
            raise GuidanceCheckError(f"catalog reference requires a path or URL: {label}")
    lines.extend(
        [
            "",
            "<!--",
            "context_metadata:",
            f"  version: {scalar(context_metadata['version'])}",
            f"  last_updated: {scalar(context_metadata['last_updated'])}",
            f"  document_id: {scalar(context_metadata['document_id'])}",
            "-->",
        ]
    )
    return "\n".join(lines) + "\n"


def generate_category_readme(
    category: str,
    structure_register: dict[str, Any],
    purpose: str | None,
    context_metadata: dict[str, Any],
) -> str:
    if not CATEGORY_RE.fullmatch(category):
        raise GuidanceCheckError(f"invalid category name: {category}")
    if purpose is None and "categories" in structure_register:
        for index, raw in enumerate(
            _list(structure_register.get("categories"), "structure.categories")
        ):
            item = _mapping(raw, f"categories[{index}]")
            if item.get("id") == category:
                purpose = item.get("purpose")
                break
    if not isinstance(purpose, str) or not purpose.strip():
        raise GuidanceCheckError(f"category purpose is missing: {category}")
    context_metadata = _mapping(context_metadata, "context_metadata")
    version = context_metadata.get("version")
    last_updated = context_metadata.get("last_updated")
    document_id = context_metadata.get("document_id")
    if not isinstance(version, str) or not re.fullmatch(r"\d+\.\d+\.\d+", version):
        raise GuidanceCheckError("context_metadata.version must be full SemVer")
    if not isinstance(last_updated, str) or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", last_updated):
        raise GuidanceCheckError("context_metadata.last_updated must be an ISO date")
    if document_id is not None and (
        not isinstance(document_id, str)
        or not re.fullmatch(
            r"[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}",
            document_id,
        )
    ):
        raise GuidanceCheckError("context_metadata.document_id must be a lowercase UUID v4")
    selected_by_root = _category_index_items(category, structure_register)
    if ".copilot/context" not in selected_by_root:
        raise GuidanceCheckError(f"no registered artifacts target {category}")

    lines = [
        "---",
        f'title: "{category}"',
        f'description: "Generated index for the {category} context category and its routes."',
        'domain: "prompt-engineering"',
        "authoritative_sources:",
        '  - "../STRUCTURE-README.md"',
        '  - "../00.00-core/10.10-capability-map.md"',
        "---",
        "",
        f"# {category}",
        "",
        "## Purpose",
        "",
        purpose.strip(),
        "",
        "## Referenced by",
        "",
        "- The [guidance structure contract](../STRUCTURE-README.md) defines generated category-index requirements.",
        "",
        "## Reading order",
        "",
    ]
    context_items = selected_by_root[".copilot/context"]
    context_roles = dict.fromkeys(
        _role_group(".copilot/context", str(item["target_path"]))
        for item in context_items
    )
    for role in context_roles:
        lines.extend([f"### {role}", ""])
        for item in context_items:
            target = item["target_path"]
            if _role_group(".copilot/context", target) != role:
                continue
            target = item["target_path"]
            relative_target = posixpath.relpath(target, f".copilot/context/{category}")
            lines.append(f"- [{_short_artifact_label(target)}]({relative_target})")
        lines.append("")

    other_roots = [root for root in CATEGORIZED_ROOTS[1:] if root in selected_by_root]
    if other_roots:
        lines.extend(["## Routes and other roots", ""])
        for root_path in other_roots:
            lines.extend([f"### {ROOT_LABELS[root_path]}", ""])
            selected = selected_by_root[root_path]
            roles = dict.fromkeys(
                _role_group(root_path, str(item["target_path"])) for item in selected
            )
            for role in roles:
                lines.extend([f"#### {role}", ""])
                for item in selected:
                    target = item["target_path"]
                    if _role_group(root_path, target) != role:
                        continue
                    relative_target = posixpath.relpath(
                        target, f".copilot/context/{category}"
                    )
                    trigger_value = item.get("loading_trigger", "")
                    if trigger_value is None:
                        trigger_value = ""
                    if not isinstance(trigger_value, str):
                        raise GuidanceCheckError(f"loading trigger must be text: {target}")
                    detail = f" — {trigger_value.strip()}" if trigger_value.strip() else ""
                    lines.append(
                        f"- [{_short_artifact_label(target)}]({relative_target}){detail}"
                    )
                lines.append("")
    lines.extend(
        [
            "",
            "## References",
            "",
            "- **📖** [Guidance structure contract](../STRUCTURE-README.md)",
            "- **📖** [Capability map](../00.00-core/10.10-capability-map.md)",
            "",
            "<!--",
            "context_metadata:",
            f'  version: "{version}"',
            f'  last_updated: "{last_updated}"',
        ]
    )
    if document_id:
        lines.append(f'  document_id: "{document_id}"')
    lines.append("-->")
    content = "\n".join(lines) + "\n"
    if len(content.encode("utf-8")) <= MAX_CATEGORY_INDEX_BYTES:
        return content

    compact_lines = [
        "---",
        f'title: "{category}"',
        f'description: "Generated index for the {category} context category and its routes."',
        'domain: "prompt-engineering"',
        "authoritative_sources:",
        '  - "../STRUCTURE-README.md"',
        '  - "../00.00-core/10.10-capability-map.md"',
        "---",
        "",
        f"# {category}",
        "",
        "## Purpose",
        "",
        purpose.strip(),
        "",
        "## Referenced by",
        "",
        "- The [guidance structure contract](../STRUCTURE-README.md) defines generated category-index requirements.",
        "",
        "## Reading order",
        "",
    ]
    route_groups = _category_route_groups(category, selected_by_root)
    route_targets: dict[tuple[str, str], list[str]] = {}
    for root_path, role, _, target in route_groups:
        route_targets.setdefault((root_path, role), []).append(target)
    for role in dict.fromkeys(
        _role_group(".copilot/context", str(item["target_path"]))
        for item in selected_by_root[".copilot/context"]
    ):
        targets = route_targets[(".copilot/context", role)]
        compact_lines.extend([f"### {role}", ""])
        for part, target in enumerate(targets, start=1):
            part_label = f" (part {part})" if len(targets) > 1 else ""
            relative_target = posixpath.relpath(target, f".copilot/context/{category}")
            compact_lines.append(
                f"- [Complete {role.lower()} index{part_label}]({relative_target})"
            )
        compact_lines.append("")

    other_roots = [root for root in CATEGORIZED_ROOTS[1:] if root in selected_by_root]
    if other_roots:
        compact_lines.extend(["## Routes and other roots", ""])
        for root_path in other_roots:
            compact_lines.extend([f"### {ROOT_LABELS[root_path]}", ""])
            roles = dict.fromkeys(
                _role_group(root_path, str(item["target_path"]))
                for item in selected_by_root[root_path]
            )
            for role in roles:
                targets = route_targets[(root_path, role)]
                compact_lines.extend([f"#### {role}", ""])
                for part, target in enumerate(targets, start=1):
                    part_label = f" (part {part})" if len(targets) > 1 else ""
                    relative_target = posixpath.relpath(
                        target, f".copilot/context/{category}"
                    )
                    compact_lines.append(
                        f"- [Complete {role.lower()} index{part_label}]({relative_target})"
                    )
                compact_lines.append("")
    compact_lines.extend(
        [
            "",
            "## References",
            "",
            "- **📖** [Guidance structure contract](../STRUCTURE-README.md)",
            "- **📖** [Capability map](../00.00-core/10.10-capability-map.md)",
            "",
            "<!--",
            "context_metadata:",
            f'  version: "{version}"',
            f'  last_updated: "{last_updated}"',
        ]
    )
    if document_id:
        compact_lines.append(f'  document_id: "{document_id}"')
    compact_lines.append("-->")
    compact = "\n".join(compact_lines) + "\n"
    if len(compact.encode("utf-8")) > MAX_CATEGORY_INDEX_BYTES:
        raise GuidanceCheckError(f"compact category index exceeds 12 KiB: {category}")
    return compact


def _category_index_items(
    category: str,
    structure_register: dict[str, Any],
) -> dict[str, list[dict[str, Any]]]:
    selected_by_root: dict[str, list[dict[str, Any]]] = {}
    for index, raw in enumerate(_list(structure_register.get("artifacts"), "structure.artifacts")):
        item = _mapping(raw, f"artifacts[{index}]")
        target = item.get("target_path")
        if (
            not isinstance(target, str)
            or _category_for_path(target) != category
            or target == f".copilot/context/{category}/README.md"
            or item.get("generated_index") is True
        ):
            continue
        for root_path in CATEGORIZED_ROOTS:
            if target.startswith(root_path + "/"):
                selected_by_root.setdefault(root_path, []).append(item)
                break
    for root_path, selected in selected_by_root.items():
        selected.sort(key=lambda item: _role_order(root_path, str(item["target_path"])))
    return selected_by_root


def _category_route_groups(
    category: str,
    selected_by_root: dict[str, list[dict[str, Any]]],
) -> list[tuple[str, str, list[dict[str, Any]], str]]:
    base_groups: list[tuple[str, str, list[dict[str, Any]]]] = []
    for root_path in CATEGORIZED_ROOTS:
        selected = selected_by_root.get(root_path, [])
        roles = dict.fromkeys(
            _role_group(root_path, str(item["target_path"])) for item in selected
        )
        for role in roles:
            items = [
                item for item in selected
                if _role_group(root_path, str(item["target_path"])) == role
            ]
            base_groups.append((root_path, role, items))

    groups: list[tuple[str, str, list[dict[str, Any]], str]] = []
    extra_position = len(base_groups)
    for base_position, (root_path, role, items) in enumerate(base_groups):
        parts = [
            items[offset : offset + MAX_ROUTE_INDEX_ITEMS]
            for offset in range(0, len(items), MAX_ROUTE_INDEX_ITEMS)
        ]
        for part_index, part_items in enumerate(parts, start=1):
            position = base_position if part_index == 1 else extra_position
            if part_index > 1:
                extra_position += 1
            if position > 99:
                raise GuidanceCheckError(f"too many generated route indexes: {category}")
            root_key = ROOT_KEYS[root_path]
            role_slug = re.sub(r"[^a-z0-9]+", "-", role.casefold()).strip("-")
            suffix = f"-part-{part_index:02d}" if part_index > 1 else ""
            target = (
                f".copilot/context/{category}/_indexes/"
                f"00.{position:02d}-index-{root_key}-{role_slug}{suffix}.md"
            )
            groups.append((root_path, role, part_items, target))
    return groups


def generate_category_route_indexes(
    category: str,
    structure_register: dict[str, Any],
    purpose: str | None,
    context_metadata: dict[str, Any],
) -> dict[str, str]:
    main_index = generate_category_readme(
        category, structure_register, purpose, context_metadata
    )
    if "_indexes/00." not in main_index:
        return {}
    selected_by_root = _category_index_items(category, structure_register)
    purpose_text = purpose
    if purpose_text is None:
        purpose_text = next(
            item["purpose"]
            for item in _list(structure_register.get("categories"), "categories")
            if item["id"] == category
        )
    route_indexes: dict[str, str] = {}
    for root_path, role, items, target in _category_route_groups(category, selected_by_root):
        lines = [
            "---",
            f'title: "{category} — {role}"',
            f'description: "Complete generated route index for {category} / {role}."',
            'domain: "prompt-engineering"',
            "---",
            "",
            f"# {category} — {role}",
            "",
            "## Purpose",
            "",
            purpose_text.strip(),
            "",
            f"## Reading order — {ROOT_LABELS[root_path]}",
            "",
        ]
        base = posixpath.dirname(target)
        for item in items:
            path = str(item["target_path"])
            relative_target = posixpath.relpath(path, base)
            detail = ""
            if root_path != ".copilot/context":
                trigger = item.get("loading_trigger", "")
                if trigger is not None and not isinstance(trigger, str):
                    raise GuidanceCheckError(f"loading trigger must be text: {path}")
                if trigger and trigger.strip():
                    detail = f" — {trigger.strip()}"
            lines.append(f"- [{_short_artifact_label(path)}]({relative_target}){detail}")
        content = "\n".join(lines) + "\n"
        if len(content.encode("utf-8")) > MAX_CATEGORY_INDEX_BYTES:
            raise GuidanceCheckError(f"generated route index exceeds 12 KiB: {target}")
        route_indexes[target] = content
    return route_indexes


def check_digest_equal(receipt: dict[str, Any], root: Path) -> tuple[bool, str]:
    moves = _list(receipt.get("move_digests"), "receipt.move_digests")
    if not moves:
        return False, "receipt has no move digests"
    for index, raw in enumerate(moves):
        item = _mapping(raw, f"move_digests[{index}]")
        target = _relative(item.get("target"), f"move_digests[{index}].target")
        expected = item.get("expected_sha256")
        target_digest = item.get("target_sha256")
        if not isinstance(expected, str) or expected != target_digest:
            return False, f"manifest digest does not match reported target digest for {target}"
        path = _rooted(root, target, "move digest target")
        if not path.is_file() or path.is_symlink():
            return False, f"moved file is missing: {target}"
        actual = hashlib.sha256(path.read_bytes()).hexdigest()
        if actual != expected:
            return False, f"moved content differs from the reference-rewritten source: {target}"
    return True, f"{len(moves)} moved files match their reference-rewritten digests"


def check_stage_consistency(
    snapshot: dict[str, Any],
    root: Path,
    old_to_new: dict[str, str],
    current_capabilities: list[str],
) -> tuple[bool, str]:
    retired = {_relative(value, "retired path") for value in _list(snapshot.get("retired", []), "retired")}
    paths = _list(snapshot.get("paths"), "snapshot.paths")
    current_paths: list[str] = []
    for raw in paths:
        old = _relative(raw, "snapshot path")
        if old in retired:
            continue
        current = _relative(old_to_new.get(old, old), "mapped snapshot path")
        path = _rooted(root, current, "snapshot path")
        if not path.is_file() or path.is_symlink():
            return False, f"stage lost a registered artifact: {old} -> {current}"
        current_paths.append(current)

    for index, raw in enumerate(_list(snapshot.get("references"), "snapshot.references")):
        item = _mapping(raw, f"references[{index}]")
        if item.get("resolved", True) is not True:
            continue
        source_old = _relative(item.get("source"), "reference source")
        source = _relative(old_to_new.get(source_old, source_old), "mapped reference source")
        target_old = _relative(item.get("target"), "reference target")
        target = _relative(old_to_new.get(target_old, target_old), "mapped reference target")
        source_path = _rooted(root, source, "reference source")
        target_path = _rooted(root, target, "reference target")
        if not source_path.is_file() or source_path.is_symlink():
            return False, f"previously resolved reference source is missing: {source}"
        if not target_path.is_file() or target_path.is_symlink():
            return False, f"previously resolved reference target is missing: {target}"
        expected_text = item.get("expected_text")
        if expected_text is not None:
            if not isinstance(expected_text, str) or not expected_text:
                return False, f"invalid expected reference text for {source}"
            content = source_path.read_text(encoding="utf-8")
            if expected_text not in content:
                return False, f"previously resolved reference is no longer present in {source}"
        else:
            source_parent = posixpath.dirname(source) or "."
            candidates = {
                target,
                f"./{target}",
                posixpath.relpath(target, source_parent),
            }
            candidates.update(
                candidate.replace("/", "\\")
                for candidate in tuple(candidates)
            )
            content = source_path.read_text(encoding="utf-8")
            if not any(candidate in content for candidate in candidates):
                basename = posixpath.basename(target)
                basename_matches = {
                    candidate for candidate in current_paths
                    if posixpath.basename(candidate) == basename
                }
                if basename not in content or basename_matches != {target}:
                    return False, f"previously resolved reference no longer points to {target} from {source}"

    expected_capabilities = _string_set(snapshot.get("capabilities"), "snapshot.capabilities")
    actual_capabilities = _string_set(current_capabilities, "current_capabilities")
    if expected_capabilities != actual_capabilities:
        return False, "capability names changed during the stage"
    for raw in _list(snapshot.get("companions", []), "snapshot.companions"):
        old = _relative(raw, "companion path")
        current = _relative(old_to_new.get(old, old), "mapped companion path")
        path = _rooted(root, current, "companion path")
        if not path.is_file() or path.is_symlink():
            return False, f"metadata companion is missing: {current}"
    return True, "resolved references, capabilities, history pairs, and registered paths remain intact"


def check_identity_resolves(
    root: Path,
    visible_names: set[str],
    handoffs: list[str],
    allowlists: list[str],
) -> tuple[bool, str]:
    agent_root = root / ".github" / "agents"
    if not agent_root.is_dir():
        return False, "agent root is missing"
    agent_names: set[str] = set()
    visible_agent_names: set[str] = set()
    agent_paths = sorted(agent_root.rglob("*.agent.md"))
    if not agent_paths:
        return False, "agent root contains no agent entries"
    if any(not isinstance(name, str) or not name.strip() for name in visible_names):
        return False, "visible catalog names must be non-empty strings"
    if any(not isinstance(name, str) or not name.strip() for name in handoffs + allowlists):
        return False, "handoff and allow-list targets must be non-empty strings"
    for path in agent_paths:
        text = path.read_text(encoding="utf-8")
        frontmatter = re.match(r"\A---\s*\n(.*?)\n---\s*(?:\n|\Z)", text, re.DOTALL)
        if frontmatter is None:
            return False, f"agent has no parseable frontmatter: {path.relative_to(root)}"
        metadata = yaml.safe_load(frontmatter.group(1))
        if not isinstance(metadata, dict):
            return False, f"agent frontmatter is not a mapping: {path.relative_to(root)}"
        filename_stem = path.name.removesuffix(".agent.md")
        ordinal = _ordinal_name(filename_stem)
        stem = ordinal[2] if ordinal is not None else filename_stem
        name = metadata.get("name")
        if not isinstance(name, str) or not name:
            return False, f"agent has no usable name: {path.relative_to(root)}"
        expected = f"{path.parent.name} {stem}"
        if not CATEGORY_RE.fullmatch(path.parent.name) or path.parent.parent != agent_root:
            return False, f"agent must be directly inside a category: {path.relative_to(root)}"
        if name != expected:
            return False, f"agent must explicitly declare name {expected!r}: {path.relative_to(root)}"
        if name in agent_names:
            return False, f"duplicate agent name: {name}"
        agent_names.add(name)
        user_invocable = metadata.get("user-invocable", True)
        if not isinstance(user_invocable, bool):
            return False, f"agent user-invocable must be boolean: {path.relative_to(root)}"
        if user_invocable is False:
            if not stem.startswith("internal-"):
                return False, f"hidden agent filename stem must start with internal-: {name}"
        else:
            if stem.startswith("internal-"):
                return False, f"internal agent must set user-invocable: false: {name}"
            visible_agent_names.add(name)
    if visible_agent_names != visible_names:
        missing = sorted(visible_agent_names - visible_names)
        stale = sorted(visible_names - visible_agent_names)
        return False, f"visible catalog differs from agent entries; missing={missing}, stale={stale}"
    for name in handoffs + allowlists:
        if name not in agent_names:
            return False, f"handoff or allow-list target does not resolve: {name}"
    return True, f"{len(agent_names)} agent identities and {len(handoffs) + len(allowlists)} handoffs resolve"


def parse_registered_verbs(operations_contract: str) -> set[str]:
    verbs: set[str] = set()
    for line in operations_contract.splitlines():
        match = re.match(r"^\|\s*`([^`]+)`\s*\|", line)
        if match is None:
            continue
        operation = match.group(1).strip()
        if operation.endswith("-<subject>"):
            operation = operation.removesuffix("-<subject>")
        if re.fullmatch(r"[a-z]+(?:-[a-z]+)*", operation):
            verbs.add(operation)
    if not verbs:
        raise GuidanceCheckError("operations contract has no registered verbs")
    return verbs


def check_prompt_names(root: Path, registered_verbs: set[str]) -> tuple[bool, str]:
    prompt_root = root / ".github" / "prompts"
    if not prompt_root.is_dir():
        return False, "prompt root is missing"
    names: set[str] = set()
    problems: list[str] = []
    verbs = sorted(registered_verbs, key=lambda value: (-len(value), value))
    for path in sorted(prompt_root.rglob("*.prompt.md")):
        relative = path.relative_to(root).as_posix()
        if path.parent.parent != prompt_root or not CATEGORY_RE.fullmatch(path.parent.name):
            problems.append(f"prompt is not directly inside a category: {relative}")
            continue
        text = path.read_text(encoding="utf-8")
        frontmatter = re.match(r"\A---\s*\n(.*?)\n---\s*(?:\n|\Z)", text, re.DOTALL)
        if frontmatter is None:
            problems.append(f"prompt has no parseable frontmatter: {relative}")
            continue
        metadata = yaml.safe_load(frontmatter.group(1))
        if not isinstance(metadata, dict):
            problems.append(f"prompt frontmatter is not a mapping: {relative}")
            continue
        filename_stem = path.name.removesuffix(".prompt.md")
        ordinal = _ordinal_name(filename_stem)
        expected = ordinal[2] if ordinal is not None else filename_stem
        declared = metadata.get("name")
        if not isinstance(declared, str) or declared != expected:
            problems.append(f"prompt name must equal its filename stem without ordinal: {relative}")
            continue
        operation = next((verb for verb in verbs if expected.startswith(verb + "-")), None)
        if operation is None:
            problems.append(f"prompt uses an unregistered operation: {relative}")
        if declared in names:
            problems.append(f"duplicate prompt name: {declared}")
        names.add(declared)
    return (not problems, "; ".join(problems[:10]) if problems else f"{len(names)} prompt names resolve to registered operations")


def check_file_ordinals(root: Path) -> tuple[bool, str]:
    files: list[Path] = []
    for relative_root in CATEGORIZED_ROOTS:
        directory = root / relative_root
        if not directory.is_dir():
            return False, f"guidance root is missing: {relative_root}"
        if relative_root == ".copilot/context":
            files.extend(
                path
                for path in directory.rglob("*.md")
                if path.name != "README.md"
                and path.relative_to(root).as_posix() != ".copilot/context/STRUCTURE-README.md"
            )
        elif relative_root == ".github/agents":
            files.extend(directory.rglob("*.agent.md"))
        elif relative_root == ".github/prompts":
            files.extend(directory.rglob("*.prompt.md"))
            files.extend(
                path
                for path in directory.rglob("90.*.md")
                if not path.name.endswith(".prompt.md")
            )
        else:
            files.extend(
                path for path in directory.rglob("*.template.md")
                if _category_for_path(path.relative_to(root).as_posix()) is not None
            )

    seen: dict[tuple[str, int, int], str] = {}
    problems: list[str] = []
    for path in sorted(files):
        relative = path.relative_to(root).as_posix()
        filename = path.name
        ordinal = _ordinal_name(filename)
        if ordinal is None:
            problems.append(f"categorized artifact lacks NN.FF- ordinal: {relative}")
            continue
        group, position, _ = ordinal
        if group not in range(0, 100, 10):
            problems.append(f"ordinal group must be 00, 10 through 80, or 90: {relative}")
            continue
        key = (path.parent.relative_to(root).as_posix().casefold(), group, position)
        if key in seen:
            problems.append(f"duplicate ordinal in one folder: {seen[key]}, {relative}")
        else:
            seen[key] = relative
    return (not problems, "; ".join(problems[:10]) if problems else f"{len(files)} categorized artifacts have unique local ordinals")


def check_template_formats(root: Path) -> tuple[bool, str]:
    template_root = root / ".github" / "templates"
    if not template_root.is_dir():
        return False, "template root is missing"
    problems: list[str] = []
    checked = 0
    for path in sorted(template_root.rglob("*.template.*")):
        relative = path.relative_to(root).as_posix()
        if _category_for_path(relative) is None:
            continue
        extension = path.name.rsplit(".", 1)[-1].casefold()
        if extension not in {"md", "yml", "yaml"}:
            problems.append(f"unsupported categorized template format: {relative}")
            continue
        if extension in {"yml", "yaml"}:
            try:
                list(yaml.parse(path.read_text(encoding="utf-8")))
            except (OSError, UnicodeError, yaml.YAMLError) as exc:
                problems.append(f"categorized YAML template is invalid: {relative}: {exc}")
                continue
        checked += 1
    return (
        not problems,
        "; ".join(problems[:10]) if problems else f"{checked} categorized Markdown/YAML templates use supported formats",
    )


def check_non_callable_support(root: Path) -> tuple[bool, str]:
    prompt_root = root / ".github" / "prompts"
    if not prompt_root.is_dir():
        return False, "prompt root is missing"
    problems: list[str] = []
    checked = 0
    for path in sorted(prompt_root.rglob("90.*.md")):
        if path.name.endswith(".prompt.md"):
            continue
        relative = path.relative_to(root).as_posix()
        text = path.read_text(encoding="utf-8")
        frontmatter = re.match(r"\A---\s*\n(.*?)\n---\s*(?:\n|\Z)", text, re.DOTALL)
        if frontmatter is not None:
            try:
                metadata = yaml.safe_load(frontmatter.group(1))
            except yaml.YAMLError as exc:
                problems.append(f"prompt support frontmatter is invalid: {relative}: {exc}")
                continue
            if not isinstance(metadata, dict):
                problems.append(f"prompt support frontmatter is not a mapping: {relative}")
                continue
            forbidden = {"name", "agent", "tools", "command", "slash_command"} & metadata.keys()
            if forbidden:
                problems.append(
                    f"non-callable prompt support declares callable fields {sorted(forbidden)}: {relative}"
                )
                continue
        checked += 1
    return (
        not problems,
        "; ".join(problems[:10]) if problems else f"{checked} 90-band prompt support files declare no callable identity or tools",
    )


def check_category_indexes(root: Path, structure_register: dict[str, Any]) -> tuple[bool, str]:
    registry_ok, registry_detail = check_category_registry(structure_register)
    if not registry_ok:
        return False, registry_detail
    artifacts = _list(structure_register.get("artifacts"), "structure.artifacts")
    context_categories = {
        item["id"]
        for raw in _list(structure_register.get("categories"), "structure.categories")
        for item in [_mapping(raw, "category")]
        if "context" in _mapping(item.get("roots"), "category.roots")
    }
    problems: list[str] = []
    selected_by_category: dict[str, dict[str, list[str]]] = {}
    generated_targets = {
        _relative(item["target_path"], "generated index target")
        for index, raw in enumerate(artifacts)
        if (
            (item := _mapping(raw, f"artifacts[{index}]")).get("generated_index") is True
            and isinstance(item.get("target_path"), str)
        )
    }
    for index, raw in enumerate(artifacts):
        item = _mapping(raw, f"structure.artifacts[{index}]")
        target = item.get("target_path")
        if (
            not isinstance(target, str)
            or not target.strip()
            or item.get("generated_index") is True
        ):
            continue
        category = _category_for_path(target)
        if category not in context_categories or target == f".copilot/context/{category}/README.md":
            continue
        normalized = _relative(target, "target path")
        for root_path in CATEGORIZED_ROOTS:
            if normalized.startswith(root_path + "/"):
                selected_by_category.setdefault(category, {}).setdefault(root_path, []).append(
                    normalized
                )
                break

    for category, expected_by_root in sorted(selected_by_category.items()):
        group_inputs = {
            root_path: [{"target_path": target} for target in targets]
            for root_path, targets in expected_by_root.items()
        }
        route_groups = _category_route_groups(category, group_inputs)
        route_targets: dict[tuple[str, str], list[str]] = {}
        route_items: dict[str, list[str]] = {}
        for root_path, role, items, target in route_groups:
            route_targets.setdefault((root_path, role), []).append(target)
            route_items[target] = [str(item["target_path"]) for item in items]
        index_relative = f".copilot/context/{category}/README.md"
        index_path = root / PurePosixPath(index_relative)
        if not index_path.is_file() or index_path.is_symlink():
            problems.append(f"generated category index is missing: {index_relative}")
            continue
        text = index_path.read_text(encoding="utf-8")
        if index_path.stat().st_size > MAX_CATEGORY_INDEX_BYTES:
            problems.append(f"generated category index exceeds 12 KiB: {category}")
        purpose = re.search(r"^## Purpose\s*$([\s\S]*?)(?=^## |\Z)", text, re.MULTILINE)
        reading_order = re.search(
            r"^## Reading order\s*$([\s\S]*?)(?=^## |\Z)", text, re.MULTILINE
        )
        purpose_position = text.find("## Purpose")
        reading_position = text.find("## Reading order")
        if purpose is None or not purpose.group(1).strip():
            problems.append(f"generated category index has no Purpose: {category}")
        if reading_order is None or not reading_order.group(1).strip():
            problems.append(f"generated category index has no Reading order: {category}")
            continue
        if purpose_position < 0 or reading_position < 0 or (
            text[:purpose_position].count("\n") + 1 >= 40
            or text[:reading_position].count("\n") + 1 >= 40
        ):
            problems.append(f"generated category purpose or reading order starts at line 40 or later: {category}")

        for root_path, expected in expected_by_root.items():
            expected.sort(key=lambda path: _role_order(root_path, path))
            roles = list(dict.fromkeys(_role_group(root_path, path) for path in expected))
            expected_pages = [
                target
                for role in roles
                for target in route_targets[(root_path, role)]
            ]
            section_name = (
                "Reading order" if root_path == ".copilot/context" else "Routes and other roots"
            )
            section = re.search(
                rf"^## {re.escape(section_name)}\s*$([\s\S]*?)(?=^## |\Z)",
                text,
                re.MULTILINE,
            )
            if section is None:
                problems.append(f"generated category index has no {section_name}: {category}")
                continue
            actual: list[str] = []
            for match in MARKDOWN_LINK_RE.finditer(section.group(1)):
                raw_target = match.group("angle") or match.group("plain") or ""
                resolved = _index_link_target(index_relative, raw_target)
                if resolved in expected or resolved in expected_pages:
                    actual.append(resolved)
                    label = match.group(0).split("](", 1)[0][1:]
                    if len(label) > 80:
                        problems.append(f"generated category link is not concise: {category}/{resolved}")
            if actual != expected:
                if actual != expected_pages:
                    problems.append(
                        f"generated category index links or order differ for {category}/{ROOT_LABELS[root_path]}"
                    )
                    continue
                for route_target in expected_pages:
                    if route_target not in generated_targets:
                        problems.append(f"generated route index is unregistered: {route_target}")
                        continue
                    route_path = root / PurePosixPath(route_target)
                    if not route_path.is_file() or route_path.is_symlink():
                        problems.append(f"generated route index is missing: {route_target}")
                        continue
                    route_text = route_path.read_text(encoding="utf-8")
                    if route_path.stat().st_size > MAX_CATEGORY_INDEX_BYTES:
                        problems.append(f"generated route index exceeds 12 KiB: {route_target}")
                    route_order = re.search(
                        r"^## Reading order[^\n]*\s*$([\s\S]*?)(?=^## |\Z)",
                        route_text,
                        re.MULTILINE,
                    )
                    if route_order is None:
                        problems.append(f"generated route index has no Reading order: {route_target}")
                        continue
                    route_actual = []
                    for match in MARKDOWN_LINK_RE.finditer(route_order.group(1)):
                        raw_target = match.group("angle") or match.group("plain") or ""
                        resolved = _index_link_target(route_target, raw_target)
                        if resolved is not None:
                            route_actual.append(resolved)
                    if route_actual != route_items[route_target]:
                        problems.append(
                            f"generated route index links or order differ: {route_target}"
                        )
    return (
        not problems,
        "; ".join(problems[:10])
        if problems
        else f"{len(selected_by_category)} category indexes have concise root-grouped links in registered order",
    )


def _markdown_paths(root: Path, sources: list[Any]) -> list[Path]:
    paths: set[Path] = set()
    for raw in sources:
        relative = _relative(raw, "Markdown source")
        source = _rooted(root, relative, "Markdown source")
        if source.is_file() and source.suffix.casefold() == ".md":
            paths.add(source)
        elif source.is_dir():
            paths.update(path for path in source.rglob("*.md") if path.is_file() and not path.is_symlink())
        else:
            raise GuidanceCheckError(f"Markdown source does not exist: {relative}")
    return sorted(paths)


def _without_inline_code_spans(line: str) -> str:
    masked = list(line)
    cursor = 0
    while cursor < len(line):
        opener = line.find("`", cursor)
        if opener < 0:
            break
        opener_end = opener + 1
        while opener_end < len(line) and line[opener_end] == "`":
            opener_end += 1
        backslashes = 0
        previous = opener - 1
        while previous >= 0 and line[previous] == "\\":
            backslashes += 1
            previous -= 1
        if backslashes % 2:
            cursor = opener_end
            continue
        delimiter_length = opener_end - opener
        candidate = opener_end
        close_end = -1
        while candidate < len(line):
            candidate = line.find("`", candidate)
            if candidate < 0:
                break
            candidate_end = candidate + 1
            while candidate_end < len(line) and line[candidate_end] == "`":
                candidate_end += 1
            if candidate_end - candidate == delimiter_length:
                close_end = candidate_end
                break
            candidate = candidate_end
        if close_end < 0:
            cursor = opener_end
            continue
        masked[opener:close_end] = " " * (close_end - opener)
        cursor = close_end
    return "".join(masked)

def check_markdown_links(
    root: Path,
    sources: list[Any],
    aliases: dict[str, str] | None = None,
    exceptions: list[Any] | None = None,
) -> tuple[bool, str]:
    aliases = aliases or {}
    normalized_aliases = {
        _relative(source, "link alias source"): _relative(target, "link alias target")
        for source, target in aliases.items()
    }
    remaining_exceptions: dict[tuple[str, str], int] = {}
    for index, raw in enumerate(exceptions or []):
        exception = _mapping(raw, f"markdown_link_exceptions[{index}]")
        source = _relative(exception.get("source"), f"markdown_link_exceptions[{index}].source")
        target = exception.get("raw")
        if not isinstance(target, str) or not target:
            raise GuidanceCheckError(f"markdown_link_exceptions[{index}].raw must be a non-empty string")
        key = (source, target)
        remaining_exceptions[key] = remaining_exceptions.get(key, 0) + 1
    checked = 0
    problems: list[str] = []
    for source in _markdown_paths(root, sources):
        source_relative = source.relative_to(root).as_posix()
        in_fence: str | None = None
        for line_number, line in enumerate(source.read_text(encoding="utf-8").splitlines(), start=1):
            fence = re.match(r"^\s*(```+|~~~+)", line)
            if fence:
                marker = fence.group(1)[:3]
                if in_fence is None:
                    in_fence = marker
                elif marker == in_fence:
                    in_fence = None
                continue
            if in_fence is not None:
                continue
            line = _without_inline_code_spans(line)
            for match in MARKDOWN_LINK_RE.finditer(line):
                raw_target = match.group("angle") or match.group("plain") or ""
                exception_key = (source_relative, raw_target)
                if remaining_exceptions.get(exception_key, 0):
                    remaining_exceptions[exception_key] -= 1
                    continue
                target = unquote(raw_target)
                if not target or target.startswith("#") or target.startswith("//"):
                    continue
                if re.match(r"^[A-Za-z][A-Za-z0-9+.-]*:", target):
                    continue
                path_part = re.split(r"[?#]", target, maxsplit=1)[0].replace("\\", "/")
                if not path_part:
                    continue
                if path_part.startswith("/"):
                    resolved = posixpath.normpath(path_part.lstrip("/"))
                else:
                    resolved = posixpath.normpath(
                        posixpath.join(posixpath.dirname(source_relative), path_part)
                    )
                if resolved in {".", ".."} or resolved.startswith("../"):
                    problems.append(f"{source_relative}:{line_number} link escapes repository: {raw_target}")
                    continue
                resolved = normalized_aliases.get(resolved, resolved)
                target_path = _rooted(root, resolved, "Markdown link target")
                checked += 1
                if not target_path.exists() or target_path.is_symlink():
                    problems.append(f"{source_relative}:{line_number} target does not resolve: {raw_target}")
    for (source, target), remaining in remaining_exceptions.items():
        if remaining:
            problems.append(
                f"listed link exception was not found {remaining} time(s): {source} target {target}"
            )
    detail = "; ".join(problems[:10]) if problems else f"{checked} local Markdown links resolve"
    return (not problems, detail)


def check_alias_mentions(
    root: Path,
    mentions: list[Any],
    aliases: dict[str, str],
) -> tuple[bool, str]:
    normalized_aliases = {
        _relative(source, "mention alias source"): _relative(target, "mention alias target")
        for source, target in aliases.items()
    }
    problems: list[str] = []
    for index, raw in enumerate(mentions):
        item = _mapping(raw, f"mentions[{index}]")
        source = _relative(item.get("source"), f"mentions[{index}].source")
        mention = item.get("mention")
        expected = _relative(item.get("target"), f"mentions[{index}].target")
        if not isinstance(mention, str) or not mention.strip():
            raise GuidanceCheckError(f"mentions[{index}].mention must be non-empty text")
        source_path = _rooted(root, source, "mention source")
        target_path = _rooted(root, expected, "mention target")
        if not source_path.is_file() or source_path.is_symlink():
            problems.append(f"mention source is missing: {source}")
            continue
        if mention not in source_path.read_text(encoding="utf-8"):
            problems.append(f"expected filename mention is absent: {source} -> {mention}")
            continue
        mention_path = _relative(mention, f"mentions[{index}].mention")
        resolved = normalized_aliases.get(mention_path, mention_path)
        if resolved != expected or not target_path.is_file() or target_path.is_symlink():
            problems.append(f"filename mention does not resolve through its alias: {source} -> {mention}")
    return (not problems, "; ".join(problems[:10]) if problems else f"{len(mentions)} filename mentions resolve through aliases")


def check_logic_map(logic_map: dict[str, Any], label: str = "logic map") -> tuple[bool, str]:
    clauses = _list(logic_map.get("clauses"), f"{label}.clauses")
    tree_gaps = _list(logic_map.get("tree_gaps"), f"{label}.tree_gaps")
    ids: set[str] = set()
    problems: list[str] = []
    for index, raw in enumerate(clauses):
        item = _mapping(raw, f"{label}.clauses[{index}]")
        clause_id = item.get("id")
        if not isinstance(clause_id, str) or not re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", clause_id):
            problems.append(f"{label}.clauses[{index}] has an unreadable id")
        elif clause_id in ids:
            problems.append(f"{label} has duplicate clause id: {clause_id}")
        else:
            ids.add(clause_id)
        if any(not isinstance(item.get(field), str) or not item[field].strip() for field in ("source", "rationale")):
            problems.append(f"{label}.clauses[{index}] needs source and rationale")
        owner = item.get("owner")
        move_mark = item.get("move_mark")
        has_owner = isinstance(owner, (str, dict)) and bool(owner)
        has_move = isinstance(move_mark, str) and bool(move_mark.strip())
        if not has_owner and not has_move:
            problems.append(f"{label}.clauses[{index}] needs an owner or move_mark")
    for index, raw in enumerate(tree_gaps):
        item = _mapping(raw, f"{label}.tree_gaps[{index}]")
        path = item.get("path")
        if not isinstance(path, str) or not path.strip():
            problems.append(f"{label}.tree_gaps[{index}] needs a path")
        if any(not isinstance(item.get(field), str) or not item[field].strip() for field in ("disposition", "rationale")):
            problems.append(f"{label}.tree_gaps[{index}] needs disposition and rationale")
    evidence_gaps = logic_map.get("evidence_gaps", [])
    for index, raw in enumerate(_list(evidence_gaps, f"{label}.evidence_gaps")):
        item = _mapping(raw, f"{label}.evidence_gaps[{index}]")
        if any(
            not isinstance(item.get(field), str) or not item[field].strip()
            for field in ("id", "status", "finding", "handling")
        ):
            problems.append(f"{label}.evidence_gaps[{index}] needs id, status, finding, and handling")
    return (not problems, "; ".join(problems[:10]) if problems else f"{len(clauses)} clauses and {len(tree_gaps)} tree gaps are complete")


def _owner_resolves(root: Path, owner: Any) -> str | None:
    heading: str | None = None
    if isinstance(owner, dict):
        path_value = owner.get("path")
        heading_value = owner.get("heading")
        if heading_value is not None and not isinstance(heading_value, str):
            return "owner heading must be a string"
        heading = heading_value
    elif isinstance(owner, str):
        first_token = owner.split(" ", 1)[0]
        if "/" not in first_token and " § " not in owner:
            return None
        path_value, separator, heading_value = owner.partition(" § ")
        if separator:
            heading = heading_value
    else:
        return None

    if not isinstance(path_value, str) or not path_value.strip():
        return "owner path is missing"
    try:
        relative = _relative(path_value, "logic-map owner")
        path = _rooted(root, relative, "logic-map owner")
    except GuidanceCheckError as error:
        return str(error)
    if not path.is_file():
        return f"owner file does not exist: {relative}"

    try:
        text = path.read_text(encoding="utf-8").replace("\r\n", "\n")
    except (OSError, UnicodeError) as error:
        return f"owner file cannot be read: {relative} ({error})"
    if heading is None or not heading.strip():
        return None

    def normalize(value: str) -> str:
        return re.sub(r"\s+", " ", re.sub(r"[^\w\- ]", "", value)).strip().casefold()

    heading_titles = {
        normalize(match.group(1))
        for match in re.finditer(r"(?m)^#{1,6}\s+(.*)$", text)
    }
    candidates = [part.strip() for part in heading.split(",")]
    for end in range(len(candidates), 0, -1):
        candidate = ", ".join(candidates[:end])
        if candidate.casefold() == "frontmatter" and text.startswith("---\n"):
            return None
        if normalize(candidate) in heading_titles:
            return None
    return f"owner heading does not exist in {relative}: {heading}"


def check_logic_maps(root: Path, paths: list[Any]) -> tuple[bool, str]:
    if not paths:
        return False, "logic-map list is empty"
    problems: list[str] = []
    clause_ids: set[str] = set()
    tree_paths: set[str] = set()
    for index, raw in enumerate(paths):
        relative = _relative(raw, f"logic_maps[{index}]")
        path = _rooted(root, relative, "logic map")
        if not path.is_file() or path.is_symlink():
            problems.append(f"logic map is missing: {relative}")
            continue
        logic_map = _load_json(path)
        passed, detail = check_logic_map(logic_map, relative)
        if not passed:
            problems.append(detail)
        for clause in _list(logic_map.get("clauses"), f"{relative}.clauses"):
            item = _mapping(clause, "logic-map clause")
            clause_id = item.get("id")
            if isinstance(clause_id, str):
                if clause_id in clause_ids:
                    problems.append(f"logic maps share duplicate clause id: {clause_id}")
                clause_ids.add(clause_id)
            owner_problem = _owner_resolves(root, item.get("owner"))
            if owner_problem:
                problems.append(
                    f"clause {clause_id or 'missing'} owner does not resolve: "
                    f"{item.get('owner')} ({owner_problem})"
                )
        for gap in _list(logic_map.get("tree_gaps"), f"{relative}.tree_gaps"):
            item = _mapping(gap, "logic-map tree gap")
            gap_path = item.get("path")
            if isinstance(gap_path, str):
                normalized = _relative(gap_path, "tree-gap path")
                if normalized in tree_paths:
                    problems.append(f"logic maps duplicate tree-gap path: {normalized}")
                tree_paths.add(normalized)
    return (not problems, "; ".join(problems[:10]) if problems else f"{len(paths)} maps cover {len(clause_ids)} unique clauses and {len(tree_paths)} tree gaps")


RULE = re.compile(r"\b(MUST NOT|MUST|NEVER|SHOULD|SHALL)\b")


def _rule_comparison_units(text: str) -> tuple[list[str], set[str]]:
    text = text.replace("\r\n", "\n")
    frontmatter: dict[str, Any] = {}
    body = text
    if text.startswith("---\n"):
        end = text.find("\n---\n", 4)
        if end < 0:
            raise GuidanceCheckError("frontmatter is not closed")
        frontmatter_text = text[4:end]
        parsed = yaml.safe_load(frontmatter_text)
        if parsed is not None and not isinstance(parsed, dict):
            raise GuidanceCheckError("frontmatter must be a mapping")
        frontmatter = parsed or {}
        body = text[end + 5 :]

    rules: list[str] = []

    def collect_lists(value: Any) -> None:
        if isinstance(value, dict):
            for key, nested in value.items():
                if key == "required_handoff_fields" and isinstance(nested, list):
                    rules.extend(
                        str(item).strip().strip("'\"")
                        for item in nested
                        if isinstance(item, str) and item.strip()
                    )
                else:
                    collect_lists(nested)
        elif isinstance(value, list):
            for item in value:
                if isinstance(item, str) and RULE.search(item):
                    rules.append(item.strip().strip("'\""))
                else:
                    collect_lists(item)

    collect_lists(frontmatter)
    body = re.sub(
        r"(?ms)^[ \t]*(`{3,}|~{3,})[^\n]*\n.*?^[ \t]*\1[ \t]*$",
        "",
        body,
    )
    for piece in re.split(r"(?<=[.;:!?])\s+|\n", body):
        unit = re.sub(r"\s+", " ", piece).strip(" -*|>")
        if unit and RULE.search(unit):
            rules.append(unit)
    links = set(re.findall(r"\]\(([^)\s]+)\)", text))
    return rules, links


def _normalized_rule_unit(value: str) -> str:
    return re.sub(r"\s+", " ", value).strip().rstrip(".;:!?,")


def _compare_rules_command(before: Path, after: Path, bundle_path: Path) -> int:
    root = REPOSITORY_ROOT.resolve()
    before_text = before.read_text(encoding="utf-8")
    after_text = after.read_text(encoding="utf-8")
    before_rules, before_links = _rule_comparison_units(before_text)
    after_rules, after_links = _rule_comparison_units(after_text)
    after_relative = after.resolve().relative_to(root).as_posix()
    bundle = _load_json(bundle_path)
    logic_maps = bundle.get("logic_maps")
    if logic_maps is None:
        structure_checks = _mapping(bundle.get("structure_checks"), "structure_checks")
        logic_maps = structure_checks.get("logic_maps")
    clauses: list[dict[str, Any]] = []
    for index, raw_path in enumerate(_list(logic_maps, "logic_maps")):
        relative = _relative(raw_path, f"logic_maps[{index}]")
        logic_map = _load_json(_rooted(root, relative, "logic map"))
        clauses.extend(
            _mapping(raw_clause, "logic-map clause")
            for raw_clause in _list(logic_map.get("clauses"), f"{relative}.clauses")
        )

    def covered(unit: str) -> bool:
        normalized_unit = _normalized_rule_unit(unit)
        for clause in clauses:
            source = clause.get("source")
            rule = clause.get("rule")
            if (
                not isinstance(source, str)
                or not source.startswith(after_relative)
                or not isinstance(rule, str)
            ):
                continue
            normalized_clause = _normalized_rule_unit(rule)
            if not (
                normalized_clause in normalized_unit
                or normalized_unit in normalized_clause
            ):
                continue
            if _owner_resolves(root, clause.get("owner")) is None:
                return True
            if (
                clause.get("move_mark") == "removed"
                and isinstance(clause.get("rationale"), str)
                and clause["rationale"].strip()
            ):
                return True
        return False

    missing_rules = [
        rule
        for rule in before_rules
        if not any(
            _normalized_rule_unit(after_rule) == _normalized_rule_unit(rule)
            or _normalized_rule_unit(after_rule).startswith(
                _normalized_rule_unit(rule)
            )
            for after_rule in after_rules
        )
    ]
    uncovered = [
        ("rule", rule) for rule in missing_rules if not covered(rule)
    ]
    uncovered.extend(
        ("link", link) for link in sorted(before_links.difference(after_links))
    )
    if uncovered:
        print(f"compare-rules: FAIL — {len(uncovered)} uncovered")
        for kind, unit in uncovered:
            print(f"{kind}: {unit}")
        return 1
    print(
        f"compare-rules: PASS — {len(before_rules)} rule unit(s), "
        f"{len(before_links)} link(s) preserved or mapped"
    )
    return 0


def check_final_tree(
    root: Path,
    structure_register: dict[str, Any],
    maximum_category_artifacts: int = 30,
    category_roots: list[str] | None = None,
) -> tuple[bool, str]:
    if (
        not isinstance(maximum_category_artifacts, int)
        or isinstance(maximum_category_artifacts, bool)
        or maximum_category_artifacts < 1
    ):
        raise GuidanceCheckError("maximum_category_artifacts must be a positive integer")
    artifacts = _list(structure_register.get("artifacts"), "structure.artifacts")
    roots = [
        _relative(value, f"structure.roots[{index}]")
        for index, value in enumerate(_list(structure_register.get("roots"), "structure.roots"))
    ]
    if not roots or len(set(roots)) != len(roots):
        raise GuidanceCheckError("structure roots must be non-empty and unique")
    scoped_roots = roots
    if category_roots is not None:
        scoped_roots = [
            _relative(value, f"category_roots[{index}]")
            for index, value in enumerate(category_roots)
        ]
        if not scoped_roots or len(set(scoped_roots)) != len(scoped_roots):
            raise GuidanceCheckError("category_roots must be non-empty and unique")
        category_ids = {
            _mapping(raw, f"categories[{index}]").get("id")
            for index, raw in enumerate(
                _list(structure_register.get("categories"), "structure.categories")
            )
        }
        invalid_scopes = [
            scope
            for scope in scoped_roots
            if scope not in roots
            and not any(
                scope.startswith(relative_root + "/")
                and scope[len(relative_root) + 1 :] in category_ids
                for relative_root in roots
            )
        ]
        if invalid_scopes:
            raise GuidanceCheckError(
                "category_roots must be declared roots or registered category roots"
            )
        if any(
            left.startswith(right + "/") or right.startswith(left + "/")
            for index, left in enumerate(scoped_roots)
            for right in scoped_roots[index + 1 :]
        ):
            raise GuidanceCheckError("category_roots must not overlap")
    registered: set[str] = set()
    generated_indexes: set[str] = set()
    retired: set[str] = set()
    for index, raw in enumerate(artifacts):
        item = _mapping(raw, f"structure.artifacts[{index}]")
        source = _relative(item.get("path"), f"structure.artifacts[{index}].path")
        target = item.get("target_path")
        action = item.get("action")
        if action == "retire" or (action == "merge" and target != source):
            retired.add(source)
        if isinstance(target, str) and target.strip():
            normalized = _relative(target, f"structure.artifacts[{index}].target_path")
            if any(normalized.startswith(relative_root + "/") for relative_root in scoped_roots):
                registered.add(normalized)
                if item.get("generated_index") is True:
                    generated_indexes.add(normalized)

    live: set[str] = set()
    category_counts: dict[str, int] = {}
    for relative_root in scoped_roots:
        directory = root / relative_root
        if not directory.is_dir():
            return False, f"guidance root is missing: {relative_root}"
        for path in directory.rglob("*"):
            if not path.is_file() or path.is_symlink():
                continue
            relative = path.relative_to(root).as_posix()
            live.add(relative)
            category = _category_for_path(relative)
            if category and path.name != "README.md" and relative not in generated_indexes:
                root_category = (
                    relative_root
                    if relative_root.endswith("/" + category)
                    else f"{relative_root}/{category}"
                )
                category_counts[root_category] = category_counts.get(root_category, 0) + 1

    missing = registered - live
    unregistered = live - registered
    lingering = retired & live
    oversized = sorted(
        f"{root_category} ({count})"
        for root_category, count in category_counts.items()
        if count > maximum_category_artifacts
    )
    problems = []
    if missing:
        problems.append(f"registered targets missing: {', '.join(sorted(missing)[:5])}")
    if unregistered:
        problems.append(f"live artifacts unregistered: {', '.join(sorted(unregistered)[:5])}")
    if lingering:
        problems.append(f"retired sources remain: {', '.join(sorted(lingering)[:5])}")
    if oversized:
        problems.append(f"oversized categories need a disposition: {', '.join(oversized[:5])}")
    category_tree = check_category_tree(root)
    if not category_tree[0]:
        problems.append(category_tree[1])
    scope = f" in scoped roots {', '.join(scoped_roots)}" if category_roots is not None else ""
    return (
        not problems,
        "; ".join(problems) if problems else f"{len(live)} live files match registered targets{scope}",
    )


def check_category_extension(
    before: list[Any],
    after: list[Any],
    requested: str | None,
    exhausted: bool,
    fallback: str | None = None,
) -> tuple[bool, str]:
    before_names = _string_set(before, "category_extension.before")
    after_names = _string_set(after, "category_extension.after")
    for category in before_names | after_names:
        if not CATEGORY_RE.fullmatch(category):
            raise GuidanceCheckError(f"invalid category in extension fixture: {category}")
    if not before_names.issubset(after_names):
        return False, "category extension renamed or removed an existing category"
    additions = after_names - before_names
    if exhausted:
        if additions or requested is not None:
            return False, "exhausted category fractions must not add or rename a category"
        if fallback not in {"subfolder", "taxonomy-decision-required"}:
            return False, "exhausted category fractions need an allowed fallback"
        return True, f"exhausted fractions preserved {len(before_names)} category identities"
    if not isinstance(requested, str) or requested not in additions or additions != {requested}:
        return False, "category insertion must add exactly its requested category"
    subject = requested.split(".", 1)[0]
    same_subject = [category for category in before_names if category.split(".", 1)[0] == subject]
    if not same_subject or any(
        category.split("-", 1)[0] == requested.split("-", 1)[0]
        for category in same_subject
    ):
        return False, "category insertion must use a free fraction of an existing subject"
    return True, f"inserted {requested} without renaming existing categories"


def _run_structure_checks(bundle: dict[str, Any], root: Path) -> dict[str, dict[str, Any]]:
    structure_checks = _mapping(bundle.get("structure_checks"), "bundle.structure_checks")
    operations_path = _rooted(
        root, _relative(structure_checks.get("operations_contract"), "operations_contract"),
        "operations contract",
    )
    structure_path = _rooted(
        root, _relative(structure_checks.get("structure_register"), "structure_register"),
        "structure register",
    )
    operations = operations_path.read_text(encoding="utf-8")
    structure_register = _load_yaml(structure_path)
    aliases = dict(_mapping(structure_checks.get("aliases", {}), "structure_checks.aliases"))
    exceptions_value = structure_checks.get("markdown_link_exceptions", [])
    if isinstance(exceptions_value, str):
        exception_path = _rooted(
            root, _relative(exceptions_value, "markdown_link_exceptions path"),
            "Markdown link exceptions",
        )
        exceptions = _load_json_list(exception_path)
    else:
        exceptions = _list(exceptions_value, "markdown_link_exceptions")
    for index, raw in enumerate(_list(structure_register.get("artifacts"), "structure.artifacts")):
        item = _mapping(raw, f"structure.artifacts[{index}]")
        source = item.get("path")
        target = item.get("target_path")
        if (
            isinstance(source, str)
            and isinstance(target, str)
            and source != target
            and item.get("action") != "retire"
        ):
            aliases.setdefault(source, target)
    results: dict[str, dict[str, Any]] = {}

    def record(name: str, result: tuple[bool, str]) -> None:
        results[name] = {"status": "PASS" if result[0] else "FAIL", "detail": result[1]}

    record("prompt-names-and-verbs", check_prompt_names(root, parse_registered_verbs(operations)))
    record("file-ordinals", check_file_ordinals(root))
    record("template-formats", check_template_formats(root))
    record("prompt-support-shape", check_non_callable_support(root))
    record("category-root-order", check_category_ordering(root, structure_register))
    record("category-index-order", check_category_indexes(root, structure_register))
    record(
        "markdown-links",
        check_markdown_links(
            root,
            _list(structure_checks.get("markdown_sources", []), "markdown_sources"),
            aliases,
            exceptions,
        ),
    )
    record(
        "alias-aware-mentions",
        check_alias_mentions(
            root,
            _list(structure_checks.get("mentions", []), "mentions"),
            aliases,
        ),
    )
    record(
        "logic-maps",
        check_logic_maps(root, _list(structure_checks.get("logic_maps"), "logic_maps")),
    )
    record(
        "final-tree",
        check_final_tree(
            root,
            structure_register,
            structure_checks.get("maximum_category_artifacts", 30),
            _list(structure_checks["category_roots"], "category_roots")
            if "category_roots" in structure_checks
            else None,
        ),
    )
    extension = _mapping(structure_checks.get("category_extension"), "category_extension")
    requested = extension.get("requested")
    fallback = extension.get("fallback")
    record(
        "category-extensibility",
        check_category_extension(
            _list(extension.get("before"), "category_extension.before"),
            _list(extension.get("after"), "category_extension.after"),
            requested if isinstance(requested, str) else None,
            extension.get("exhausted") is True,
            fallback if isinstance(fallback, str) else None,
        ),
    )
    findability_config = structure_checks.get("findability")
    if findability_config is not None:
        findability = _mapping(findability_config, "structure_checks.findability")
        contract_path = _relative(
            findability.get("contract_path"),
            "findability.contract_path",
        )
        catalog_path = _relative(
            findability.get("catalog_path"),
            "findability.catalog_path",
        )
        capability_register_path = _rooted(
            root,
            _relative(
                findability.get("capability_register"),
                "findability.capability_register",
            ),
            "findability capability register",
        )
        capability_register = _load_yaml(capability_register_path)
        capabilities: list[dict[str, Any]] = []
        for index, raw in enumerate(
            _list(capability_register.get("task_routes"), "task_routes")
        ):
            task_route = _mapping(raw, f"task_routes[{index}]")
            targets = _mapping(
                task_route.get("findability"),
                f"task_routes[{index}].findability",
            )
            capabilities.append(
                {
                    "name": task_route.get("task"),
                    "proof_scenario": task_route.get("proof_scenario"),
                    "default_entry": targets.get("entry"),
                    "inputs": targets.get("inputs"),
                    "result": targets.get("result"),
                    "owner_contract": targets.get("owner_contract"),
                    "loading_trigger": targets.get("loading_trigger"),
                }
            )
        links = markdown_link_graph(root, [contract_path, catalog_path])
        record(
            "findability",
            check_findability(
                contract_path,
                capabilities,
                {},
                links,
                root,
                findability.get("maximum_links", 2),
            ),
        )
    return results


def check_load(baseline: dict[str, Any], current: dict[str, Any]) -> tuple[bool, str]:
    baseline_always = baseline.get("always_on_words")
    current_always = current.get("always_on_words")
    if (
        not isinstance(baseline_always, int)
        or isinstance(baseline_always, bool)
        or not isinstance(current_always, int)
        or isinstance(current_always, bool)
        or baseline_always < 0
        or current_always < 0
    ):
        raise GuidanceCheckError("load measurements need integer always_on_words values")
    if current_always > baseline_always:
        return False, f"always-on load grew from {baseline_always} to {current_always} words"
    baseline_samples = _mapping(baseline.get("per_task_words"), "baseline.per_task_words")
    current_samples = _mapping(current.get("per_task_words"), "current.per_task_words")
    for task, baseline_words in baseline_samples.items():
        current_words = current_samples.get(task)
        if (
            not isinstance(baseline_words, int)
            or isinstance(baseline_words, bool)
            or not isinstance(current_words, int)
            or isinstance(current_words, bool)
            or baseline_words < 0
            or current_words < 0
        ):
            return False, f"load sample is missing or invalid: {task}"
        if current_words > baseline_words:
            return False, f"load sample grew for {task}: {baseline_words} to {current_words} words"
    return True, f"always-on and {len(baseline_samples)} per-task load samples did not grow"


def check_findability(
    contract_path: str,
    capabilities: list[dict[str, Any]],
    routes: dict[str, str],
    links: dict[str, list[str]],
    root: Path,
    maximum_links: int = 2,
) -> tuple[bool, str]:
    contract = _relative(contract_path, "findability contract path")
    contract_file = _rooted(root, contract, "findability contract")
    if not contract_file.is_file() or contract_file.is_symlink():
        return False, f"structure contract is missing: {contract}"
    if len(capabilities) != 7:
        return False, f"findability needs exactly seven named scenarios, found {len(capabilities)}"
    if not isinstance(maximum_links, int) or isinstance(maximum_links, bool) or maximum_links < 0:
        raise GuidanceCheckError("maximum_links must be a non-negative integer")
    required_fields = (
        "default_entry",
        "inputs",
        "result",
        "owner_contract",
        "loading_trigger",
    )
    link_map: dict[str, list[str]] = {}
    for source, targets in links.items():
        normalized_source = _relative(source, "findability link source")
        if normalized_source in link_map:
            raise GuidanceCheckError(f"duplicate normalized findability link source: {normalized_source}")
        if not isinstance(targets, list):
            raise GuidanceCheckError(f"findability links for {source} must be a list")
        link_map[normalized_source] = [
            _relative(target, f"findability links for {source}")
            for target in targets
        ]
    scenario_names: set[str] = set()
    for index, capability in enumerate(capabilities):
        capability = _mapping(capability, f"findability.capabilities[{index}]")
        name = capability.get("name")
        proof = capability.get("proof_scenario")
        if not isinstance(name, str) or not name.strip() or not isinstance(proof, str) or not proof.strip():
            return False, f"capabilities[{index}] lacks a name or proof scenario"
        if name in scenario_names:
            return False, f"duplicate findability scenario: {name}"
        scenario_names.add(name)
        targets: dict[str, str] = {}
        for field in required_fields:
            value = capability.get(field)
            if not isinstance(value, str) or not value.strip():
                return False, f"{name} findability scenario lacks {field}"
            route = routes.get(value, value) if field == "default_entry" else value
            targets[field] = _relative(route, f"{name} {field}")
            target_path = _rooted(root, targets[field], f"{name} {field}")
            if not target_path.is_file() or target_path.is_symlink():
                return False, f"{name} {field} does not resolve: {value}"
        distances = {contract: 0}
        queue = deque([contract])
        while queue:
            source = queue.popleft()
            if distances[source] >= maximum_links:
                continue
            for linked in link_map.get(source, []):
                if linked not in distances:
                    distances[linked] = distances[source] + 1
                    queue.append(linked)
        for field, target in targets.items():
            if target not in distances:
                return False, f"{name} {field} is more than {maximum_links} links from the contract"
    return True, f"{len(capabilities)} scenarios expose all required targets within {maximum_links} links"


def markdown_link_graph(root: Path, sources: list[Any]) -> dict[str, list[str]]:
    graph: dict[str, list[str]] = {}
    for source in _markdown_paths(root, sources):
        source_relative = source.relative_to(root).as_posix()
        targets = graph.setdefault(source_relative, [])
        in_fence: str | None = None
        for line in source.read_text(encoding="utf-8").splitlines():
            fence = re.match(r"^\s*(```+|~~~+)", line)
            if fence:
                marker = fence.group(1)[:3]
                if in_fence is None:
                    in_fence = marker
                elif marker == in_fence:
                    in_fence = None
                continue
            if in_fence is not None:
                continue
            line = _without_inline_code_spans(line)
            for match in MARKDOWN_LINK_RE.finditer(line):
                raw_target = match.group("angle") or match.group("plain") or ""
                target = unquote(raw_target)
                if (
                    not target
                    or target.startswith("#")
                    or target.startswith("//")
                    or re.match(r"^[A-Za-z][A-Za-z0-9+.-]*:", target)
                ):
                    continue
                path_part = re.split(r"[?#]", target, maxsplit=1)[0].replace("\\", "/")
                if not path_part:
                    continue
                if path_part.startswith("/"):
                    resolved = posixpath.normpath(path_part.lstrip("/"))
                else:
                    resolved = posixpath.normpath(
                        posixpath.join(posixpath.dirname(source_relative), path_part)
                    )
                if resolved in {".", ".."} or resolved.startswith("../"):
                    continue
                if _rooted(root, resolved, "findability link target").is_file():
                    targets.append(resolved)
    return graph


def check_evolution(
    before: dict[str, str],
    after: dict[str, str],
    allowed_paths: set[str],
    label: str,
    required_paths: set[str] | None = None,
) -> tuple[bool, str]:
    normalized_before: dict[str, str] = {}
    normalized_after: dict[str, str] = {}
    for source, target in ((before, normalized_before), (after, normalized_after)):
        for raw_path, content in source.items():
            path = _relative(raw_path, f"{label} changed path")
            if path in target:
                raise GuidanceCheckError(f"{label} has duplicate normalized path: {path}")
            if not isinstance(content, str):
                raise GuidanceCheckError(f"{label} file content must be text: {path}")
            target[path] = content
    paths = set(normalized_before) | set(normalized_after)
    changed = {
        path
        for path in paths
        if normalized_before.get(path) != normalized_after.get(path)
    }
    allowed = {_relative(path, f"{label} allowed path") for path in allowed_paths}
    unexpected = changed - allowed
    if unexpected:
        return False, f"{label} changed files outside its owner scope: {', '.join(sorted(unexpected))}"
    if not changed:
        return False, f"{label} fixture did not produce an observable change"
    missing = {_relative(path, f"{label} required path") for path in (required_paths or set())} - changed
    if missing:
        return False, f"{label} did not change required owner paths: {', '.join(sorted(missing))}"
    return True, f"{label} changed only {', '.join(sorted(changed))}"


def _write_text(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    newline = "\n"
    if path.exists():
        existing = path.read_bytes()
        crlf_count = existing.count(b"\r\n")
        lf_count = existing.count(b"\n")
        if existing.count(b"\r") != crlf_count or (crlf_count and crlf_count != lf_count):
            raise GuidanceCheckError(f"{path} has mixed line endings; normalize it before generation")
        if crlf_count:
            newline = "\r\n"
    normalized = content.replace("\r\n", "\n").replace("\r", "\n").replace("\n", newline)
    path.write_text(normalized, encoding="utf-8", newline="")


def _run_bundle(bundle: dict[str, Any], root: Path) -> dict[str, dict[str, Any]]:
    results: dict[str, dict[str, Any]] = {}

    def record(name: str, result: tuple[bool, str]) -> None:
        results[name] = {"status": "PASS" if result[0] else "FAIL", "detail": result[1]}

    record(
        "register-matches-contract",
        check_register_matches_contract(
            _mapping(bundle.get("structure"), "bundle.structure"),
            _mapping(bundle.get("capability_register"), "bundle.capability_register"),
            _string_set(bundle.get("contract_categories"), "bundle.contract_categories"),
        ),
    )
    record(
        "stage-consistency",
        check_stage_consistency(
            _mapping(bundle.get("snapshot"), "bundle.snapshot"),
            root,
            _mapping(bundle.get("old_to_new", {}), "bundle.old_to_new"),
            _list(bundle.get("current_capabilities"), "bundle.current_capabilities"),
        ),
    )
    record(
        "digest-equal",
        check_digest_equal(_mapping(bundle.get("receipt"), "bundle.receipt"), root),
    )
    identity = _mapping(bundle.get("identity"), "bundle.identity")
    record(
        "identity-resolves",
        check_identity_resolves(
            root,
            _string_set(identity.get("visible_names", []), "identity.visible_names"),
            _list(identity.get("handoffs", []), "identity.handoffs"),
            _list(identity.get("allowlists", []), "identity.allowlists"),
        ),
    )
    load = _mapping(bundle.get("load"), "bundle.load")
    record("load", check_load(_mapping(load.get("baseline"), "load.baseline"),
                              _mapping(load.get("current"), "load.current")))
    findability = _mapping(bundle.get("findability"), "bundle.findability")
    record(
        "findability",
        check_findability(
            str(findability.get("contract_path", "")),
            _list(findability.get("capabilities"), "findability.capabilities"),
            _mapping(findability.get("routes", {}), "findability.routes"),
            _mapping(findability.get("links"), "findability.links"),
            root,
            findability.get("maximum_links", 2),
        ),
    )
    evolution = _mapping(bundle.get("evolution"), "bundle.evolution")
    rule_owner_paths = _string_set(evolution.get("rule_owner_paths"), "evolution.rule_owner_paths")
    if len(rule_owner_paths) != 1:
        rule_result = (False, "new-rule must change exactly one declared owner file")
    else:
        rule_result = check_evolution(
            _mapping(evolution.get("before_rule"), "evolution.before_rule"),
            _mapping(evolution.get("after_rule"), "evolution.after_rule"),
            rule_owner_paths,
            "new-rule",
        )
    catalog_path = _relative(
        evolution.get("capability_catalog_path"), "evolution.capability_catalog_path"
    )
    capability_owner_paths = {
        _relative(path, "evolution.capability_owner_paths")
        for path in _string_set(
            evolution.get("capability_owner_paths"), "evolution.capability_owner_paths"
        )
    }
    if catalog_path not in capability_owner_paths:
        capability_result = (False, "new-capability owner scope does not include its catalog")
    elif capability_owner_paths == {catalog_path}:
        capability_result = (False, "new-capability owner scope has no capability artifact")
    else:
        capability_result = check_evolution(
            _mapping(evolution.get("before_capability"), "evolution.before_capability"),
            _mapping(evolution.get("after_capability"), "evolution.after_capability"),
            capability_owner_paths,
            "new-capability",
            capability_owner_paths,
        )
    record(
        "evolution",
        (
            rule_result[0] and capability_result[0],
            f"{rule_result[1]}; {capability_result[1]}",
        ),
    )
    if "structure_checks" in bundle:
        results.update(_run_structure_checks(bundle, root))
    return results


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Generate guidance indexes and run structure checks.")
    commands = parser.add_subparsers(dest="command", required=True)
    catalog = commands.add_parser("generate-catalog", help="Generate the capability map.")
    catalog.add_argument("--structure", required=True, type=Path)
    catalog.add_argument("--capabilities", required=True, type=Path)
    catalog.add_argument("--output", required=True, type=Path)
    readme = commands.add_parser("generate-readme", help="Generate one category README.")
    readme.add_argument("--structure", required=True, type=Path)
    readme.add_argument("--category", required=True)
    readme.add_argument("--purpose")
    readme.add_argument("--version", required=True)
    readme.add_argument("--last-updated", required=True)
    readme.add_argument("--document-id")
    readme.add_argument("--output", required=True, type=Path)
    checks = commands.add_parser("check", help="Run migration and structure checks from a JSON bundle.")
    checks.add_argument("--bundle", required=True, type=Path)
    checks.add_argument("--root", type=Path, default=REPOSITORY_ROOT)
    structure_checks = commands.add_parser(
        "check-structure", help="Run live structure checks from a JSON bundle."
    )
    structure_checks.add_argument("--bundle", required=True, type=Path)
    structure_checks.add_argument("--root", type=Path, default=REPOSITORY_ROOT)
    compare_rules = commands.add_parser(
        "compare-rules", help="Check Markdown rules and links against a rollback copy."
    )
    compare_rules.add_argument("--before", required=True, type=Path)
    compare_rules.add_argument("--after", required=True, type=Path)
    compare_rules.add_argument("--bundle", required=True, type=Path)
    categories = commands.add_parser("check-categories", help="Check live NN.FF folders and cross-root category names.")
    categories.add_argument("--root", type=Path, default=REPOSITORY_ROOT)
    args = parser.parse_args(argv)

    try:
        if args.command == "check-categories":
            passed, detail = check_category_tree(args.root.resolve())
            print(json.dumps({"status": "PASS" if passed else "FAIL", "detail": detail}))
            return 0 if passed else 1
        if args.command == "compare-rules":
            return _compare_rules_command(args.before, args.after, args.bundle)
        if args.command == "generate-catalog":
            content = generate_capability_catalog(
                _load_yaml(args.structure),
                _load_yaml(args.capabilities),
            )
            _write_text(args.output, content)
            print(f"generated capability catalog: {args.output}")
            return 0
        if args.command == "generate-readme":
            context_metadata = {
                "version": args.version,
                "last_updated": args.last_updated,
            }
            if args.document_id:
                context_metadata["document_id"] = args.document_id
            content = generate_category_readme(
                args.category,
                _load_yaml(args.structure),
                args.purpose,
                context_metadata,
            )
            _write_text(args.output, content)
            print(f"generated category README: {args.output}")
            return 0
        if args.command == "check-structure":
            results = _run_structure_checks(_load_json(args.bundle), args.root.resolve())
            print(json.dumps(results, ensure_ascii=False, indent=2))
            return 0 if all(value["status"] == "PASS" for value in results.values()) else 1
        results = _run_bundle(_load_json(args.bundle), args.root.resolve())
    except (OSError, UnicodeError, yaml.YAMLError, json.JSONDecodeError, GuidanceCheckError) as exc:
        print(f"guidance_checks: error: {exc}", file=sys.stderr)
        return 2
    print(json.dumps(results, ensure_ascii=False, indent=2))
    return 0 if all(value["status"] == "PASS" for value in results.values()) else 1


if __name__ == "__main__":
    raise SystemExit(main())
