"""Resolve repository paths declared by authoring-config.yml."""

from __future__ import annotations

from pathlib import Path, PurePosixPath
from typing import Any

import yaml


METADATA_FILE = "authoring-config.yml"


def _repository_mapping(value: Any) -> dict[str, Any]:
    if not isinstance(value, dict) or not isinstance(value.get("repository"), dict):
        raise ValueError(f"{METADATA_FILE} must declare a repository mapping")
    return value["repository"]


def _read_metadata(metadata_directory: Path) -> tuple[Path, dict[str, Any]]:
    metadata_file = metadata_directory / METADATA_FILE
    try:
        value = yaml.safe_load(metadata_file.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, yaml.YAMLError) as error:
        raise ValueError(f"cannot read repository metadata: {metadata_file}") from error
    repository = _repository_mapping(value)
    root_value = repository.get("root")
    if not isinstance(root_value, str) or not root_value.strip():
        raise ValueError(f"{METADATA_FILE} must declare repository.root")
    root_path = PurePosixPath(root_value)
    if root_path.is_absolute() or ".." in root_path.parts:
        raise ValueError("repository.root must stay within the metadata directory")
    root = (metadata_directory / Path(*root_path.parts)).resolve()
    if not (root / METADATA_FILE).is_file():
        raise ValueError(f"repository.root does not contain {METADATA_FILE}: {root}")
    return root, repository


def _metadata_directory(start: str | Path | None) -> Path:
    path = Path(start or __file__).resolve()
    directory = path if path.is_dir() else path.parent
    for candidate in (directory, *directory.parents):
        if (candidate / METADATA_FILE).is_file():
            return candidate
    raise FileNotFoundError(f"could not find {METADATA_FILE} above {path}")


def repository_root(start: str | Path | None = None) -> Path:
    """Find the nearest repository metadata file and resolve its declared root."""
    metadata_directory = _metadata_directory(start)
    root, _ = _read_metadata(metadata_directory)
    return root


def _configuration(root: str | Path | None) -> tuple[Path, dict[str, Any]]:
    metadata_directory = (
        Path(root).resolve() if root is not None else _metadata_directory(__file__)
    )
    return _read_metadata(metadata_directory)


def repository_path(
    key: str,
    root: str | Path | None = None,
    *,
    section: str = "guidance_paths",
) -> Path:
    """Resolve one repository-relative path from the declared metadata section."""
    repository_root_path, repository = _configuration(root)
    values = repository.get(section)
    value = values.get(key) if isinstance(values, dict) else None
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{METADATA_FILE} must declare repository.{section}.{key}")
    relative = PurePosixPath(value)
    if relative.is_absolute() or ".." in relative.parts:
        raise ValueError(f"repository.{section}.{key} must stay within the repository")
    path = (repository_root_path / Path(*relative.parts)).resolve()
    if not path.is_relative_to(repository_root_path):
        raise ValueError(f"repository.{section}.{key} escapes the repository root")
    return path


def repository_paths(
    key: str,
    root: str | Path | None = None,
    *,
    section: str = "guidance_paths",
) -> tuple[Path, ...]:
    """Resolve a declared list of repository-relative paths."""
    repository_root_path, repository = _configuration(root)
    values = repository.get(section)
    paths = values.get(key) if isinstance(values, dict) else None
    if not isinstance(paths, list) or not paths:
        raise ValueError(f"{METADATA_FILE} must declare a non-empty list at repository.{section}.{key}")
    resolved: list[Path] = []
    for value in paths:
        if not isinstance(value, str) or not value.strip():
            raise ValueError(f"repository.{section}.{key} entries must be non-empty paths")
        relative = PurePosixPath(value)
        if relative.is_absolute() or ".." in relative.parts:
            raise ValueError(f"repository.{section}.{key} entries must stay within the repository")
        path = (repository_root_path / Path(*relative.parts)).resolve()
        if not path.is_relative_to(repository_root_path):
            raise ValueError(f"repository.{section}.{key} entry escapes the repository root")
        resolved.append(path)
    return tuple(resolved)


def repository_relative_path(
    key: str,
    root: str | Path | None = None,
    *,
    section: str = "roots",
) -> Path:
    """Return one configured path as a repository-relative Path."""
    absolute = repository_path(key, root, section=section)
    repository_root_path, _ = _configuration(root)
    return Path(absolute.relative_to(repository_root_path))


def repository_relative_paths(
    key: str,
    root: str | Path | None = None,
    *,
    section: str = "guidance_paths",
) -> tuple[Path, ...]:
    """Return configured paths as repository-relative Paths."""
    repository_root_path, _ = _configuration(root)
    return tuple(
        Path(path.relative_to(repository_root_path))
        for path in repository_paths(key, root, section=section)
    )
