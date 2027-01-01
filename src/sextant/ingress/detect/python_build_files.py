"""Reads what one folder's Python build files declare.

**Dependencies (§3e).** The names in `[project] dependencies`, Poetry's table,
`setup.cfg install_requires`, each `requirements*.txt`, `Pipfile [packages]` and every group
of `[dependency-groups]` (amended 2026-11-23, approved by the user: zulip declares Django
only there). All groups are read, as `requirements-dev.txt` is: a dependency in any group
means the code path can exist (GUIDELINES §8).

**Identity (§3e).** `[project]`, then `[tool.poetry]`, then `setup.cfg [metadata]`, with
the name normalized by PEP 503. A dynamic version is the installed project's own
version, else `.`. A module with no name is unpublished: its coordinates and version
are `.`, and its id is its folder relative to the repository root (D00 §1).

**Entry points (design 2026-11-06-reading-decorators §7a).** `[project.scripts]`,
`[tool.poetry.scripts]` and `setup.cfg`'s `[options.entry_points] console_scripts`, each
program name with its target as written (`sextant.cli.app:cli`). GUI scripts and
`setup.py` are not read.
"""

import configparser
import os
import re
import tomllib
from collections.abc import Iterable, Iterator
from pathlib import Path
from typing import Any, NamedTuple

_PYPROJECT = "pyproject.toml"
_SETUP_CFG = "setup.cfg"
_SETUP_PY = "setup.py"
PIPFILE = "Pipfile"

REQUIREMENTS = re.compile(r"requirements.*\.txt")

# A requirement's distribution name and extras (PEP 508): the name, then extras, a version,
# a marker, a URL (`name @ url`) or nothing. A line that starts with an option (`-r`,
# `-e`) or a bare URL (`git+https://...`) names no distribution here.
_REQUIREMENT = re.compile(r"([A-Za-z0-9][A-Za-z0-9._-]*)\s*(?=$|[\[<>=!~;@ ,(])(?:\[([^\]]*)\])?")

_POETRY_SETTINGS = "poetry.toml"
_ENTRY_POINT_NOT_STRING = "entry point not read, the target is not a string: "
_ENTRY_POINT_NOT_A_LINE = (
    "entry point not read, not a name = target line: setup.cfg console_scripts "
)


class _Identity(NamedTuple):
    """A module's normalized name and version, as its build file states them. `name`
    is None for an unpublished module; `version` is None where it is dynamic."""

    name: str | None
    version: str | None


def normalize_name(name: str) -> str:
    """PEP 503: lower case, and every run of `-`, `_` and `.` made one `-`."""
    return re.sub(r"[-_.]+", "-", name).lower()


def is_build_file(name: str) -> bool:
    return (
        name in (_PYPROJECT, _SETUP_CFG, _SETUP_PY, PIPFILE)
        or REQUIREMENTS.fullmatch(name) is not None
    )


class UnreadableBuildFile(ValueError):
    """A build file that is not valid TOML or `setup.cfg`, or not UTF-8."""

    def __init__(self, path: Path, reason: str) -> None:
        super().__init__(f"{path} is not a readable build file: {reason}")
        self.path = path
        self.reason = reason


def _read_toml(path: Path) -> dict[str, Any]:
    try:
        with path.open("rb") as handle:
            return tomllib.load(handle)
    except (tomllib.TOMLDecodeError, UnicodeDecodeError) as malformed:
        raise UnreadableBuildFile(path, str(malformed)) from malformed


def _read_cfg(path: Path) -> configparser.RawConfigParser:
    """`setup.cfg` with no interpolation: a `%` in a value is text, as setuptools
    reads it."""
    parser = configparser.RawConfigParser(strict=False)
    try:
        parser.read(path, encoding="utf-8")
    except (configparser.Error, UnicodeDecodeError) as malformed:
        raise UnreadableBuildFile(path, str(malformed)) from malformed
    return parser


# A distribution's normalized name, and the normalized names of the extras asked of it.
Requirement = tuple[str, frozenset[str]]


def requirement(line: str) -> Requirement | None:
    """The distribution and its extras a requirement line declares (`fastapi[all]>=0.1`), or
    None. A comment line or an option line does not start with a letter or digit, so it
    names nothing."""
    found = _REQUIREMENT.match(line.strip())
    if found is None:
        return None
    return normalize_name(found.group(1)), _extras((found.group(2) or "").split(","))


def _extras(names: Iterable[str]) -> frozenset[str]:
    return frozenset(normalize_name(name.strip()) for name in names if name.strip())


def _table_requirements(table: dict[str, Any]) -> Iterator[Requirement]:
    """What a table of names and versions declares (Poetry's, a `Pipfile`'s). A list holds one
    declaration for each Python or platform."""
    for name, value in table.items():
        for one in value if isinstance(value, list) else [value]:
            extras = one.get("extras") if isinstance(one, dict) else None
            listed = extras if isinstance(extras, list) else []
            yield normalize_name(name), _extras(str(extra) for extra in listed)


def _cfg_lines(value: str) -> list[str]:
    return [line for line in value.splitlines() if line.strip()]


def table_of(data: dict[str, Any], *keys: str) -> dict[str, Any]:
    """The nested table at `keys`, or an empty table where any part is absent."""
    for key in keys:
        value = data.get(key)
        if not isinstance(value, dict):
            return {}
        data = value
    return data


class BuildFiles:
    """The build files of one folder, each read once."""

    def __init__(self, folder: Path, files: list[str]) -> None:
        self.folder = folder
        self.files = files
        self.pyproject = _read_toml(folder / _PYPROJECT) if _PYPROJECT in files else {}
        self.setup_cfg = _read_cfg(folder / _SETUP_CFG) if _SETUP_CFG in files else None
        self.pipfile = _read_toml(folder / PIPFILE) if PIPFILE in files else {}
        self.poetry_settings = (
            _read_toml(folder / _POETRY_SETTINGS) if _POETRY_SETTINGS in files else {}
        )

    @property
    def project(self) -> dict[str, Any]:
        return table_of(self.pyproject, "project")

    @property
    def poetry(self) -> dict[str, Any]:
        return table_of(self.pyproject, "tool", "poetry")

    @property
    def workspace_patterns(self) -> tuple[list[str], list[str]] | None:
        """The `members` and `exclude` patterns of a uv workspace root, or None for any
        other folder."""
        if "workspace" not in table_of(self.pyproject, "tool", "uv"):
            return None
        workspace = table_of(self.pyproject, "tool", "uv", "workspace")
        return (
            [str(member) for member in workspace.get("members", [])],
            [str(excluded) for excluded in workspace.get("exclude", [])],
        )

    @property
    def uses_poetry(self) -> bool:
        """`[tool.poetry]`, a `poetry.toml`, or Poetry's build backend."""
        backend = str(table_of(self.pyproject, "build-system").get("build-backend", ""))
        return bool(self.poetry) or bool(self.poetry_settings) or backend.startswith("poetry")

    def kind(self) -> str | None:
        """The build file that marks this folder as a module, strongest first, or None
        where none does. `setup_py` and `requirements` are the weak kinds (§3e)."""
        if (
            self.project
            or self.poetry
            or "build-system" in self.pyproject
            or "dependency-groups" in self.pyproject
        ):
            return "pyproject"
        if self.setup_cfg is not None and self.setup_cfg.has_section("metadata"):
            return "setup_cfg"
        if _SETUP_PY in self.files:
            return "setup_py"
        if PIPFILE in self.files or any(REQUIREMENTS.fullmatch(f) for f in self.files):
            return "requirements"
        return None

    def identity(self) -> _Identity:
        """`[project]`, then `[tool.poetry]`, then `setup.cfg [metadata]` (§3e)."""
        for table in (self.project, self.poetry):
            if "name" in table:
                dynamic = "version" in table.get("dynamic", [])
                version = None if dynamic else table.get("version")
                return _Identity(normalize_name(str(table["name"])), _version_or_none(version))
        if self.setup_cfg is not None and self.setup_cfg.has_option("metadata", "name"):
            version = self.setup_cfg.get("metadata", "version", fallback=None)
            # `attr:` and `file:` read the version from code or a file at build time.
            if version is not None and version.strip().startswith(("attr:", "file:")):
                version = None
            return _Identity(
                normalize_name(self.setup_cfg.get("metadata", "name")), _version_or_none(version)
            )
        return _Identity(None, None)

    def dependencies(self) -> dict[str, frozenset[str]]:
        """Every distribution name this folder's build files declare, normalized and
        sorted, with every extra asked of it: `[project] dependencies`, Poetry's dependency
        table (less `python`), `setup.cfg install_requires`, each `requirements*.txt`,
        `Pipfile [packages]`, and every group of `[dependency-groups]` (PEP 735); an
        `include-group` entry adds nothing, since every group is read."""
        declared: list[Requirement | None] = [*self._group_requirements()]
        declared += [requirement(str(line)) for line in self.project.get("dependencies", [])]
        poetry = table_of(self.poetry, "dependencies")
        declared += _table_requirements({k: v for k, v in poetry.items() if k.lower() != "python"})
        if self.setup_cfg is not None:
            install_requires = self.setup_cfg.get("options", "install_requires", fallback="")
            declared += [requirement(line) for line in _cfg_lines(install_requires)]
        for name in self.files:
            if REQUIREMENTS.fullmatch(name):
                text = (self.folder / name).read_text(encoding="utf-8", errors="replace")
                declared += [requirement(line) for line in text.splitlines()]
        declared += _table_requirements(table_of(self.pipfile, "packages"))
        extras: dict[str, frozenset[str]] = {}
        for name, asked in filter(None, declared):
            extras[name] = extras.get(name, frozenset()) | asked
        return dict(sorted(extras.items()))

    def _group_requirements(self) -> Iterator[Requirement | None]:
        """What each requirement string of `[dependency-groups]` declares, in every group
        (a dependency in any group means the code path can exist). An `include-group` table
        adds nothing: the group it names is read in its own right, so a cycle, a missing group
        or a spelling that differs by case or `-`/`_`/`.` cannot change the result. Any other
        entry is ignored."""
        for entries in table_of(self.pyproject, "dependency-groups").values():
            if isinstance(entries, list):
                yield from (requirement(e) for e in entries if isinstance(e, str))

    def entry_points(self) -> tuple[dict[str, str], list[str]]:
        """Each program this folder's build files declare, with its target as written
        (design 2026-11-06-reading-decorators §7a), extras included: `[project.scripts]`,
        `[tool.poetry.scripts]`, then `setup.cfg [options.entry_points] console_scripts`.
        A name declared twice keeps the first table's target. Each entry that is not a
        name with a target string (a number, Poetry's table form, a line with no `=` or
        no name) is a reason, so it is noted rather than dropped."""
        found: dict[str, str] = {}
        unread: list[str] = []
        tables = (
            ("[project.scripts]", table_of(self.project, "scripts")),
            ("[tool.poetry.scripts]", table_of(self.poetry, "scripts")),
        )
        for label, table in tables:
            for name, target in table.items():
                if isinstance(target, str):
                    found.setdefault(str(name), target.strip())
                else:
                    unread.append(f"{_ENTRY_POINT_NOT_STRING}{label} {name}")
        if self.setup_cfg is not None:
            scripts = self.setup_cfg.get("options.entry_points", "console_scripts", fallback="")
            for line in _cfg_lines(scripts):
                name, separator, target = line.partition("=")
                if separator and name.strip() and target.strip():
                    found.setdefault(name.strip(), target.strip())
                else:
                    unread.append(f"{_ENTRY_POINT_NOT_A_LINE}'{line.strip()}'")
        return dict(sorted(found.items())), unread

    def import_roots(self, has_python: set[Path]) -> tuple[Path, ...]:
        """The folders a name like `app.api` is found from (§3e): the package settings
        of setuptools, hatch or Poetry, else a `src/` layout, else the module folder.
        `has_python` is every folder that holds a `.py` file."""
        existing = self.named_roots()
        if existing:
            return existing
        src = self.folder / "src"
        if any(src == path or src in path.parents for path in has_python):
            return (src,)
        return (self.folder,)

    def named_roots(self) -> tuple[Path, ...]:
        """The existing import roots the package settings of setuptools, hatch or Poetry
        name (§3e)."""
        folder = self.folder
        named: list[str] = []
        setuptools = table_of(self.pyproject, "tool", "setuptools")
        package_dir = setuptools.get("package-dir", {})
        if isinstance(package_dir, dict) and "" in package_dir:
            named.append(str(package_dir[""]))
        named.extend(
            str(where) for where in table_of(setuptools, "packages", "find").get("where", [])
        )
        wheel = table_of(self.pyproject, "tool", "hatch", "build", "targets", "wheel")
        named.extend(str(Path(str(package)).parent) for package in wheel.get("packages", []))
        for package in self.poetry.get("packages", []):
            if isinstance(package, dict):
                named.append(str(package.get("from", ".")))
        if self.setup_cfg is not None:
            for line in _cfg_lines(self.setup_cfg.get("options", "package_dir", fallback="")):
                key, _, value = line.partition("=")
                if not key.strip() and value.strip():
                    named.append(value.strip())
            where = self.setup_cfg.get("options.packages.find", "where", fallback="")
            named.extend(line.strip() for line in _cfg_lines(where))
        roots = sorted({Path(os.path.normpath(folder / name)) for name in named})
        return tuple(root for root in roots if root.is_dir())


def names_no_import_root(folder: Path) -> bool:
    """Whether `folder` is a module folder that is its own import root only because its build
    files name none (§3e): the root a derived import root may move (D3)."""
    files = BuildFiles(folder, sorted(entry.name for entry in folder.iterdir() if entry.is_file()))
    return files.kind() is not None and not files.named_roots()


def _version_or_none(version: object) -> str | None:
    return None if version is None else str(version).strip() or None
