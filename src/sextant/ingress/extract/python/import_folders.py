"""The folders below a module's import root that its own import lines start from, and the name
each file has for them (spec 2027-01-01 §5b, §5c).

A program often starts in a folder of the module (`PYTHONPATH=/app/api`, a function's own
folder), so its files import each other from there: `from common.store import Store` in
`api/main.py`, for `api/common/store.py`. Nothing beside the code need say so, but the import
line must be true for the program to run: folder D is an import folder where an absolute import
of a file below D names a file below D that has EACH member the line takes from it.
"""

import ast
import json
import re
from collections import defaultdict
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path

from sextant.ingress.extract.python.import_roots import module_path
from sextant.ingress.extract.python.imports import ModuleIndex, bind_names
from sextant.ingress.extract.python.module_header import module_statements

# One import as the source writes it: its module, and the names a `from` takes from it (None for
# `import m`).
Written = tuple[str, tuple[str, ...] | None]
# The dotted name of the file each import reads, where that is not the one written.
Renames = Mapping[Written, str]

_IMPORT_LINE = re.compile(rb"^[ \t]*(?:from[ \t]+([\w.]+)|import[ \t]+([^\n#;(]+))", re.MULTILINE)
_PACKAGE = "__init__.py"


@dataclass(frozen=True)
class _Import:
    module: str
    names: tuple[str, ...] | None
    # What the file takes from the module: the names of a `from`, or the attributes it reads of
    # `import m`'s `m`.
    members: tuple[str, ...]
    line: int
    # The leading dots of a relative import.
    level: int


class ImportFolders:
    """Where each absolute import of a module's own files leads, and the name of each file.

    `files` are the files that are read, each an import root and a path below it. `is_library`
    says whether a dotted module is the standard library's or a library's."""

    def __init__(
        self, files: Sequence[tuple[Path, str]], is_library: Callable[[str], bool]
    ) -> None:
        self._is_library = is_library
        self._roots = tuple(dict.fromkeys(root for root, _ in files))
        self._files = dict.fromkeys(root / relative for root, relative in files)
        # Each folder that holds one of the files, at any depth.
        self._holding: set[Path] = set()
        for file in self._files:
            for folder in file.parents:
                if folder in self._holding:
                    break
                self._holding.add(folder)
                if folder in self._roots:
                    break
        self._bound: dict[Path, tuple[ast.Module | None, bool]] = {}
        self._members: dict[tuple[Path, str], frozenset[str]] = {}
        self._found: frozenset[Path] = frozenset()
        # The first part below an import folder that keeps its long name.
        self._long: set[tuple[Path, str]] = set()
        self.notes: list[str] = []
        self._renames: dict[Path, Renames] = {}
        self._found = self._proved()
        if self._found:
            placed = {
                file: [
                    (line, None if line.level else self._place(file, line))
                    for line in _imports(file)
                ]
                for file in self._files
            }
            self._keep_long_names(placed)
            self._keep_apart()
            self._renames = {file: self._renamed(lines) for file, lines in placed.items()}
        # The trees: nothing below asks a file again, but `is_own`, which reads it anew.
        self._bound.clear()
        self._members.clear()

    def name(self, root: Path, relative: str) -> tuple[str, bool]:
        """The module path of a file, and whether it is a package (`import_roots.module_path`)."""
        base = self._base(root / relative)
        if base is None or base in self._roots:
            return module_path(relative)
        return module_path((root / relative).relative_to(base).as_posix())

    def renames(self, root: Path, relative: str) -> Renames:
        return self._renames.get(root / relative, {})

    def is_own(self, file: Path, line: int) -> bool:
        """Whether an import on that line of `file` reads the module's own files."""
        return any(
            one.line == line and not one.level and self._place(file, one) is not None
            for one in _imports(file)
        )

    # -- which folders ----------------------------------------------------------------------

    def _proved(self) -> frozenset[Path]:
        """The import folders. One that is a package counts only where one part of it imports
        ANOTHER part: a part that imports its own name means a library of that name."""
        below = {
            part.name.removesuffix(".py").encode()
            for part in (*self._files, *self._holding)
            if part not in self._roots and part.parent not in self._roots
        }
        found: set[Path] = set()
        across: set[Path] = set()
        for file in self._files:
            # Only a file that imports such a name is parsed (GUIDELINES §8.7).
            if not below & _first_names(file):
                continue
            for line in _imports(file):
                if line.level or self._is_elsewhere(line):
                    continue
                folder = next(
                    (one for one in self._above(file) if self._holds(one, line, alone=False)),
                    None,
                )
                if folder is None:
                    continue
                found.add(folder)
                first = file.relative_to(folder).parts[0]
                if file.parent == folder or first != line.module.partition(".")[0]:
                    across.add(folder)
        return frozenset(one for one in found if one in across or not self._is_package(one))

    def _is_elsewhere(self, line: _Import) -> bool:
        """Whether the import is answered before an import folder is asked: at an import root, or
        by a library."""
        return any(self._holds(root, line, alone=True) for root in self._roots) or (
            self._is_library(line.module)
        )

    def _above(self, file: Path) -> Iterable[Path]:
        """The folders above `file` and below an import root, the nearest first."""
        for folder in file.parents:
            if folder in self._roots or folder not in self._holding:
                return
            yield folder

    def _is_package(self, folder: Path) -> bool:
        return folder / _PACKAGE in self._files

    def _holds(self, folder: Path, line: _Import, *, alone: bool) -> bool:
        """Whether `folder` has the whole import: the file or folder it names, and each member the
        line takes. `alone`: a one-word name nothing is taken from counts."""
        named = folder.joinpath(*line.module.split("."))
        file = next(
            (
                one
                for one in (named.with_name(f"{named.name}.py"), named / _PACKAGE)
                if one in self._files
            ),
            None,
        )
        if file is None and named not in self._holding:
            return False
        if not line.members:
            return alone or "." in line.module
        return all(
            named / f"{member}.py" in self._files
            or named / member in self._holding
            or (file is not None and self._has(file, member, line.module))
            for member in line.members
        )

    def _has(self, file: Path, member: str, module: str) -> bool:
        """Whether `file` binds `member` itself: a name it imports from `module` proves nothing,
        as that import may mean a library."""
        tree, unread = self._tree(file)
        if unread or member == "*":
            return tree is not None
        if (file, module) not in self._members:
            asked = module.replace(".", "/") + "/"
            self._members[file, module] = frozenset(
                name
                for name, binding in bind_names(
                    [] if tree is None else tree.body,
                    "<here>",
                    is_package=file.name == _PACKAGE,
                    index=ModuleIndex(frozenset()),
                ).items()
                if not all(
                    "/".join(filter(None, (target.module, target.member, ""))).startswith(asked)
                    for target in binding.targets
                )
            )
        return member in self._members[file, module]

    def _tree(self, file: Path) -> tuple[ast.Module | None, bool]:
        """A file's tree, and whether it binds names its text does not spell."""
        if file not in self._bound:
            tree = _parsed(file)
            self._bound[file] = (
                tree,
                tree is not None
                and any(
                    (isinstance(node, ast.ImportFrom) and node.names[0].name == "*")
                    or (isinstance(node, ast.FunctionDef) and node.name == "__getattr__")
                    for node in module_statements(tree.body)
                ),
            )
        return self._bound[file]

    # -- which one an import means ------------------------------------------------------------

    def _place(self, file: Path, line: _Import) -> Path | None:
        """The import root or folder the import is read from; None where it is a library's or not
        known."""
        for root in self._roots:
            if self._holds(root, line, alone=True):
                return root
        if self._is_library(line.module):
            return None
        above = [one for one in self._above(file) if one in self._found]
        for alone in (False, True):
            for folder in above:
                if self._holds(folder, line, alone=alone):
                    return folder
        # A file elsewhere in the module may use a folder that imports below it proved.
        others = sorted(one for one in self._found if self._holds(one, line, alone=True))
        if len(others) > 1:
            held = ", ".join(self._shown(one) for one in others)
            self.notes.append(
                f"{self._shown(file)}:{line.line} imports `{line.module}`: {held} hold it, "
                "so which one is not known"
            )
        return others[0] if len(others) == 1 else None

    def _shown(self, path: Path) -> str:
        root = next(root for root in self._roots if path.is_relative_to(root))
        return path.relative_to(root).as_posix()

    def _renamed(self, lines: Sequence[tuple[_Import, Path | None]]) -> Renames:
        found: dict[Written, str] = {}
        for line, base in lines:
            if base is None:
                continue
            real = self._dotted(base.joinpath(*line.module.split(".")))
            if real and real != line.module:
                found[line.module, line.names] = real
        return found

    # -- the names ----------------------------------------------------------------------------

    def _base(self, path: Path) -> Path | None:
        """The folder a file's, or a folder's, name starts at: its nearest import folder, else its
        import root. The files of a package keep the long name, as Python's own tools name them."""
        for folder in path.parents:
            if folder in self._roots:
                return folder
            if (
                folder in self._found
                and not self._is_package(folder)
                and (folder, _first(folder, path)) not in self._long
            ):
                return folder
        return None

    def _dotted(self, path: Path) -> str:
        """The dotted name of a module at `path`, written with no suffix."""
        base = self._base(path)
        return "" if base is None else ".".join(path.relative_to(base).parts)

    def _keep_long_names(
        self, placed: Mapping[Path, Sequence[tuple[_Import, Path | None]]]
    ) -> None:
        """What the code also imports by its long name keeps it: two spellings, one file. So does
        what a relative import reaches from above the folder, and a name a library has."""
        for file, lines in placed.items():
            for line, base in lines:
                if line.level:
                    self._keep_relative(file, line)
                elif base is not None:
                    named = base.joinpath(*line.module.split("."))
                    for path in (named, *(named / member for member in line.members)):
                        self._keep_below(base, path)
        for file in self._files:
            for folder in self._above(file):
                if folder in self._found and self._is_library(_first(folder, file)):
                    self._long.add((folder, _first(folder, file)))

    def _keep_below(self, base: Path, path: Path) -> None:
        for folder in path.parents:
            if folder == base:
                return
            if folder in self._found:
                self._long.add((folder, _first(folder, path)))

    def _keep_relative(self, file: Path, line: _Import) -> None:
        """`from ..a import b` runs only where the folder it starts at is inside the package."""
        if line.level > len(file.parents):
            return
        start = file.parents[line.level - 1]
        for folder in self._above(file):
            if folder not in self._found or (start != folder and start.is_relative_to(folder)):
                continue
            self._long.add((folder, _first(folder, file)))
            if start == folder:
                named = [line.module.partition(".")[0]] if line.module else line.names or ()
                self._long.update((folder, name) for name in named)

    def _keep_apart(self) -> None:
        """Files that would get one name keep the long ones."""
        while True:
            named: dict[str, list[Path]] = defaultdict(list)
            for file in self._files:
                path = file.parent if file.name == _PACKAGE else file.with_suffix("")
                named[self._dotted(path)].append(path)
            shared = {
                (base, _first(base, path))
                for paths in named.values()
                if len(paths) > 1
                for path in paths
                if (base := self._base(path)) in self._found and base is not None
            }
            if not shared:
                return
            self._long |= shared


def renames_key(name: str, renames: Renames) -> str:
    """What a file's facts read of the folders: its own name, and where its imports lead."""
    # By `json`, as `import m` has no names to sort by.
    return json.dumps([name, *sorted(json.dumps(one) for one in renames.items())])


def with_real_names(tree: ast.Module, renames: Renames) -> ast.Module:
    """`tree` with each import of `renames` written by the name of the file it reads."""
    if not renames:
        return tree
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and not node.level and node.module:
            names = tuple(alias.name for alias in node.names)
            node.module = renames.get((node.module, names), node.module)
        elif isinstance(node, ast.Import):
            for alias in node.names:
                real = renames.get((alias.name, None))
                if real is None:
                    continue
                if alias.asname is None and "." in alias.name:
                    # It binds the first name, which is as far below the same folder.
                    alias.asname = alias.name.partition(".")[0]
                    real = real.removesuffix(alias.name.removeprefix(alias.asname))
                elif alias.asname is None:
                    alias.asname = alias.name
                alias.name = real
    return tree


def _first(folder: Path, path: Path) -> str:
    return path.relative_to(folder).parts[0].removesuffix(".py")


def _first_names(file: Path) -> set[bytes]:
    """The first part of each name the import lines of a file read, by its text alone."""
    try:
        content = file.read_bytes()
    except OSError:
        # The scan says so.
        return set()
    return {
        name.strip().partition(b".")[0].partition(b" ")[0]
        for taken, whole in _IMPORT_LINE.findall(content)
        for name in (taken or whole).split(b",")
    }


def _parsed(file: Path) -> ast.Module | None:
    try:
        return ast.parse(file.read_bytes(), filename=str(file))
    except (OSError, SyntaxError, ValueError, RecursionError):
        # The scan says why the file is not read.
        return None


def _imports(file: Path) -> list[_Import]:
    """Each import of a file, anywhere in it."""
    tree = _parsed(file)
    found: list[_Import] = []
    if tree is None:
        return found
    read: dict[str, set[str]] = defaultdict(set)
    nodes = list(ast.walk(tree))
    for node in nodes:
        if isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name):
            read[node.value.id].add(node.attr)
    for node in nodes:
        if isinstance(node, ast.Import):
            for alias in node.names:
                taken = () if "." in alias.name else sorted(read[alias.asname or alias.name])
                found.append(_Import(alias.name, None, tuple(taken), node.lineno, 0))
        elif isinstance(node, ast.ImportFrom):
            names = tuple(alias.name for alias in node.names)
            found.append(_Import(node.module or "", names, names, node.lineno, node.level))
    return found
