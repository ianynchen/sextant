"""Which of a module's files are test code (plan 2, final review M1; OI-595). The user's rule
is "do not parse test code" (2026-11-09: "We only care about code that eventually goes to
prod"); which files are test code is our derivation, from pytest's own collection rules. Python
has no source sets, so the scanner does not read these files, as the JVM scanner does not read
`src/test` (it is not in the compiled output).

A file is test code when any of these holds (`scripts/probes/pytest_collection.md`, pytest
9.2.0):
- its name matches a `python_files` pattern: the settings' list, else pytest's default
  `test_*.py` and `*_test.py`. A pattern with no `/` is matched against the file's name, and
  one with a `/` against its whole path, as pytest's `fnmatch_ex` matches;
- it is a `conftest.py`;
- it is in a folder named `tests` or `test` below the scanned root;

except a file that non-test code imports (`imported_tests`): it runs wherever its importer
runs, so it is read whatever its name or folder (the role of the JVM's compile rule: a class
main code uses is main code). Being below `testpaths` alone does not make a file test code:
`testpaths` only tells pytest where to look, and there it collects only the files the rules
above name.

**The settings file** is the one pytest itself chooses: from the scanned root up to the
analysed root, the first folder with one of `pytest.toml`, `.pytest.toml`, `pytest.ini`,
`.pytest.ini`, `pyproject.toml`, `tox.ini` and `setup.cfg`, in that order, that holds
pytest's settings. A `pytest.toml` or `pytest.ini` holds them even with no pytest table or
section; a `pyproject.toml` only with `[tool.pytest]` or `[tool.pytest.ini_options]`, a
`tox.ini` only with `[pytest]`, a `setup.cfg` only with `[tool:pytest]`. pytest goes on up to
the file system's root; Sextant stops at the analysed root, which is also where
`.sextantignore` is read. A settings file that cannot be read is passed over: pytest itself
would not run with it.
"""

import ast
import configparser
import fnmatch
import os
import re
import shlex
import tomllib
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

from sextant.domain.resource_files import TEST_TOOL_SETTINGS
from sextant.ingress.extract.python.import_roots import module_path
from sextant.ingress.extract.python.imports import imported_modules

_DEFAULT_FILES = ("test_*.py", "*_test.py")
_CONFTEST = "conftest.py"
_TEST_FOLDERS = frozenset({"tests", "test"})
# The settings files pytest looks for in each folder, in its order of precedence.
_TOML_FILES = ("pytest.toml", ".pytest.toml")
_INI_FILES = ("pytest.ini", ".pytest.ini")
_PYPROJECT = "pyproject.toml"
_TOX = "tox.ini"
_SETUP_CFG = "setup.cfg"
_ORDER = TEST_TOOL_SETTINGS
assert _ORDER == (*_TOML_FILES, *_INI_FILES, _PYPROJECT, _TOX, _SETUP_CFG)


@dataclass(frozen=True)
class PytestCollection:
    """The test code of one scanned root: `root` is that folder, `patterns` the `python_files`
    patterns."""

    root: Path
    patterns: tuple[str, ...] = _DEFAULT_FILES

    @classmethod
    def of(cls, root: Path, top: Path) -> "PytestCollection":
        """The rules for the files under `root`, from the settings file pytest would choose
        between `root` and `top`."""
        for folder in _upward(root, top):
            for name in _ORDER:
                path = folder / name
                if not path.is_file():
                    continue
                settings = pytest_settings(path)
                if settings is None:
                    continue
                return cls(root, tuple(_args(settings.get("python_files"))) or _DEFAULT_FILES)
        return cls(root)

    def holds(self, path: Path) -> bool:
        """Whether the file at `path`, below `root`, is test code unless non-test code imports
        it."""
        folders = path.parent.relative_to(self.root).parts
        return (
            path.name == _CONFTEST
            or any(folder in _TEST_FOLDERS for folder in folders)
            or any(_matches(pattern, path) for pattern in self.patterns)
        )


def imported_tests(
    read: Sequence[tuple[Path, str]], tests: Sequence[tuple[Path, str]], prefix: str
) -> list[tuple[Path, str]]:
    """The `tests` files (each a root and a path below it) that non-test code imports: each one
    an import of a `read` file runs, by the scanner's module names (`prefix` is the derived
    import root's, D3), the packages above it included, then each one those import, until none
    is added."""
    waiting: dict[str, tuple[Path, str]] = {}
    for root, relative in tests:
        here, _ = module_path(relative, prefix)
        if here:
            waiting.setdefault(here, (root, relative))
    if not waiting:
        return []
    # An import from outside test code spells the test file's first test folder, else its own
    # name: only a file whose text holds one of those is parsed (GUIDELINES §8.7).
    names = sorted({_spelled(relative) for _, relative in waiting.values()})
    spells = re.compile(
        rb"\b(?:%b)\b" % b"|".join(re.escape(name.encode()) for name in names)
    ).search
    found: list[tuple[Path, str]] = []
    importers, first = list(read), True
    while importers and waiting:
        imported: set[str] = set()
        for root, relative in importers:
            try:
                content = (root / relative).read_bytes()
                spelled = not first or spells(content)
                tree = ast.parse(content, filename=relative) if spelled else None
            except (OSError, SyntaxError, ValueError, RecursionError):
                # The scan says why the file is not read.
                continue
            if tree is not None:
                imported |= imported_modules(tree, *module_path(relative, prefix))
        importers = [waiting.pop(module) for module in sorted(imported & waiting.keys())]
        found.extend(importers)
        # An added file's own imports need not spell a test name (`from .helpers import x`).
        first = False
    return found


def _spelled(relative: str) -> str:
    """The name an import from outside test code spells to reach the test file at
    `relative`."""
    parts = relative.removesuffix(".py").split("/")
    return next((part for part in parts if part in _TEST_FOLDERS), parts[-1])


def _upward(root: Path, top: Path) -> list[Path]:
    """`root` and each folder above it up to `top`; `root` alone where it is not below
    `top`."""
    if not root.is_relative_to(top):
        return [root]
    folders = [root]
    while folders[-1] != top:
        folders.append(folders[-1].parent)
    return folders


def pytest_settings(path: Path) -> dict[str, object] | None:
    """The pytest settings `path` holds, or None where pytest would pass the file over."""
    try:
        if path.name in _TOML_FILES:
            document = tomllib.loads(path.read_text(encoding="utf-8"))
            table = document.get("pytest", {})
            return table if isinstance(table, dict) else {}
        if path.name == _PYPROJECT:
            tool = tomllib.loads(path.read_text(encoding="utf-8")).get("tool", {})
            pytest = tool.get("pytest") if isinstance(tool, dict) else None
            if not isinstance(pytest, dict):
                return None
            table = pytest.get("ini_options")
            native = {key: value for key, value in pytest.items() if key != "ini_options"}
            return native or (table if isinstance(table, dict) else None)
        parser = configparser.RawConfigParser(strict=False)
        # pytest reads a name as it is written (`iniconfig`): `DJANGO_SETTINGS_MODULE`.
        parser.optionxform = str  # type: ignore[assignment,method-assign]
        parser.read(path, encoding="utf-8")
    except (OSError, UnicodeDecodeError, tomllib.TOMLDecodeError, configparser.Error):
        return None
    section = "tool:pytest" if path.name == _SETUP_CFG else "pytest"
    if parser.has_section(section):
        return dict(parser.items(section))
    return {} if path.name in _INI_FILES else None


def _args(value: object) -> list[str]:
    """A setting of pytest's `args` kind: a list as written, or a string split as a shell
    splits it."""
    if isinstance(value, list):
        return [str(item) for item in value]
    if isinstance(value, str):
        try:
            return shlex.split(value)
        except ValueError:
            return []
    return []


def _matches(pattern: str, path: Path) -> bool:
    """pytest's `fnmatch_ex`: a pattern with no path separator matches the file's name, and
    one with a separator matches the whole path, preceded by `*/` where it is relative."""
    if os.sep not in pattern:
        return fnmatch.fnmatch(path.name, pattern)
    if not os.path.isabs(pattern):
        pattern = f"*{os.sep}{pattern}"
    return fnmatch.fnmatch(str(path), pattern)
