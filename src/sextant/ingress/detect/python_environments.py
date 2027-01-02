"""Finds the virtual environment a Python module's libraries are installed in.

**Environment (§3e).** `.venv`, `venv` or `env` beside the build file; for a uv workspace
member, the same names at the workspace root; for a Poetry project, the folder Poetry
itself names under `virtualenvs.path` from `poetry.toml`, or under Poetry's default cache.
A Poetry project with no environment, or with more than one, gets a note.
"""

import base64
import hashlib
import os
import re
import sys
from collections.abc import Collection, Mapping
from pathlib import Path
from typing import NamedTuple

from sextant.application.ports.detector import LibraryRoot
from sextant.ingress.detect.python_build_files import (
    BuildFiles,
    Requirement,
    normalize_name,
    requirement,
    table_of,
)

# Each extra a requirement's marker names: it is required only where one of them is asked for.
_OF_AN_EXTRA = re.compile(r"""\bextra\s*==\s*["']([^"']+)""")

ENVIRONMENT_MARKER = "pyvenv.cfg"
# The folder names `python -m venv`, uv and Poetry give an environment beside the
# build file, in the order they are tried. A folder is an environment only when it
# holds `pyvenv.cfg`; `.python-version` names an interpreter and is never one.
_ENVIRONMENT_NAMES = (".venv", "venv", "env")


def poetry_environment_name(name: str, folder: Path) -> str:
    """The name Poetry gives a project's environment in its central folder, without
    the `-py<major>.<minor>` that follows it: Poetry's own `EnvManager.generate_env_name`.
    `name` is the PEP 503 name (Poetry's `package.name`); `folder` holds `pyproject.toml`."""
    sanitized = re.sub(r'[ $`!*@"\\\r\n\t]', "_", name.lower())[:42]
    real_folder = os.path.normcase(os.path.realpath(folder))
    digest = hashlib.sha256(real_folder.encode("utf-8")).digest()
    return f"{sanitized}-{base64.urlsafe_b64encode(digest).decode()[:8]}"


class _Environment(NamedTuple):
    folder: Path
    site_packages: Path | None
    # Normalized distribution name -> installed version.
    installed: dict[str, str]


def read_environment(folder: Path) -> _Environment:
    """The distributions installed in one environment: each one under
    `lib/python*/site-packages`."""
    candidates = sorted((folder / "lib").glob("python*/site-packages"))
    site_packages = candidates[0] if candidates else None
    installed = {} if site_packages is None else _distributions(site_packages)
    return _Environment(
        folder, site_packages, {name: one.version for name, one in installed.items()}
    )


class _Distribution(NamedTuple):
    version: str
    # What it requires, each with the extras of it that do; none where it always does.
    requires: tuple[tuple[Requirement, frozenset[str]], ...]


def _distributions(site_packages: Path) -> dict[str, _Distribution]:
    """Each distribution of a `site-packages` folder by its normalized name, from the headers
    of its `*.dist-info/METADATA`."""
    found: dict[str, _Distribution] = {}
    for metadata in sorted(site_packages.glob("*.dist-info/METADATA")):
        headers: dict[str, str] = {}
        requires: list[tuple[Requirement, frozenset[str]]] = []
        for line in metadata.read_text(encoding="utf-8", errors="replace").splitlines():
            if not line.strip():
                break
            key, _, value = line.partition(":")
            if key in ("Name", "Version") and key not in headers:
                headers[key] = value.strip()
            elif key == "Requires-Dist" and (required := requirement(value)) is not None:
                asking = frozenset(normalize_name(one) for one in _OF_AN_EXTRA.findall(value))
                requires.append((required, asking))
        if "Name" in headers and "Version" in headers:
            name = normalize_name(headers["Name"])
            found.setdefault(name, _Distribution(headers["Version"], tuple(requires)))
    return found


def held_libraries(copy: Path) -> tuple[LibraryRoot, ...]:
    """Every library Sextant's copy holds."""
    return tuple(
        LibraryRoot(name, held.version, copy, copied=True)
        for name, held in _distributions(copy).items()
    )


def copied_libraries(
    declared: Mapping[str, frozenset[str]], installed: Collection[str], copy: Path
) -> tuple[LibraryRoot, ...]:
    """The libraries of Sextant's copy a module uses and has not installed: each one it
    declares (with the extras it asks for), and what those require, as a classpath holds a
    jar's own dependencies."""
    missing: list[Requirement] = [one for one in declared.items() if one[0] not in installed]
    if not missing:
        return ()
    held = _distributions(copy)
    found: dict[str, LibraryRoot] = {}
    seen: set[Requirement] = set()
    while missing:
        name, extras = asked = missing.pop(0)
        if name in held and name not in installed and asked not in seen:
            seen.add(asked)
            found[name] = LibraryRoot(name, held[name].version, copy, copied=True)
            missing += [one for one, of in held[name].requires if not of or of & extras]
    return tuple(found.values())


def _environment_in(folder: Path) -> Path | None:
    for name in _ENVIRONMENT_NAMES:
        if (folder / name / ENVIRONMENT_MARKER).is_file():
            return folder / name
    return None


def _poetry_cache() -> Path:
    """Poetry's default cache folder: `platformdirs.user_cache_path("pypoetry",
    appauthor=False)`, as Poetry's `locations.py` sets it, for this platform."""
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Caches" / "pypoetry"
    if sys.platform == "win32":
        return Path.home() / "AppData" / "Local" / "pypoetry" / "Cache"
    return Path.home() / ".cache" / "pypoetry"


def _poetry_environments(files: BuildFiles, name: str) -> tuple[Path, list[Path]]:
    """The folder Poetry keeps this project's environments in (`virtualenvs.path` from
    `poetry.toml`, else `<cache>/virtualenvs`), and each environment there that Poetry
    named for this project: its exact name, then `-py<major>.<minor>`."""
    configured = table_of(files.poetry_settings, "virtualenvs").get("path")
    cache = _poetry_cache()
    if configured is None:
        location = cache / "virtualenvs"
    else:
        expanded = Path(str(configured).replace("{cache-dir}", str(cache))).expanduser()
        location = Path(os.path.normpath(files.folder / expanded))
    prefix = f"{poetry_environment_name(name, files.folder)}-py"
    found = (
        sorted(
            entry
            for entry in location.iterdir()
            if entry.name.startswith(prefix) and (entry / ENVIRONMENT_MARKER).is_file()
        )
        if location.is_dir()
        else []
    )
    return location, found


def environment_of(
    files: BuildFiles,
    name: str | None,
    module_id: str,
    workspaces: dict[Path, set[Path]],
) -> tuple[Path | None, list[str]]:
    """The environment a module's libraries are installed in (§3e), and the notes
    about it: `.venv`, `venv` or `env` beside the build file (Poetry's `in-project`
    folder is `.venv`); for a uv workspace member, the same names at the workspace
    root; for a Poetry project, the one environment Poetry named for it. Two or more
    are a closed list this detector cannot narrow, so none is read."""
    folder = files.folder
    found = _environment_in(folder)
    if found is not None:
        return found, []
    # A uv workspace has one environment, at its root, for every member.
    for workspace, members in sorted(workspaces.items()):
        if folder in members:
            return _environment_in(workspace), []
    if not files.uses_poetry:
        return None, []
    if name is None:
        return None, [f"{module_id}: no Poetry environment found: the project has no name"]
    location, environments = _poetry_environments(files, name)
    if len(environments) == 1:
        return environments[0], []
    if environments:
        listed = ", ".join(str(environment) for environment in environments)
        return None, [f"{module_id}: more than one Poetry environment, none read: {listed}"]
    return None, [f"{module_id}: no Poetry environment found (looked for .venv and in {location})"]
