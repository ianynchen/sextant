"""The name of each file one scan reads, and the names its imports read the other files by."""

import ast
from collections.abc import Iterable
from dataclasses import dataclass
from functools import cached_property
from pathlib import Path

from sextant.ingress.extract.python.import_folders import (
    ImportFolders,
    Renames,
    renames_key,
    with_real_names,
)
from sextant.ingress.extract.python.import_roots import module_path
from sextant.ingress.extract.python.libraries import Libraries


@dataclass(frozen=True)
class FileNames:
    """The name of each file that is read, and the names its imports read other files by."""

    # Each file, an import root and a path below it: its module path, and whether it is a
    # package.
    paths: dict[tuple[Path, str], tuple[str, bool]]
    folders: ImportFolders | None

    @classmethod
    def of(
        cls,
        files: list[tuple[Path, str]],
        package: str,
        libraries: Libraries | None,
        declared: Iterable[str],
        uncovered: list[str],
    ) -> "FileNames":
        """`package` is the derived import root's prefix (D3): the module is then run from above
        its folder, so no folder below it is asked. Nor is one for a library's own scan."""
        if package or libraries is None:
            return cls({file: module_path(file[1], package) for file in files}, None)
        known = {name.lower().replace("_", "-") for name in declared}
        folders = ImportFolders(
            files,
            lambda module: (
                module.partition(".")[0].lower().replace("_", "-") in known
                or libraries.holds(module)
            ),
        )
        uncovered.extend(folders.notes)
        return cls({file: folders.name(*file) for file in files}, folders)

    def renames(self, root: Path, relative: str) -> Renames:
        return {} if self.folders is None else self.folders.renames(root, relative)

    def key(self, root: Path, relative: str) -> str:
        return renames_key(self.paths[root, relative][0], self.renames(root, relative))

    def files(self) -> dict[str, tuple[Path, bool]]:
        """Each file by its module path, with whether it is a package; the first root's where two
        import roots hold one path, as the module index has it."""
        found: dict[str, tuple[Path, bool]] = {}
        for (root, relative), (here, is_package) in self.paths.items():
            if here and here not in found:
                found[here] = (root / relative, is_package)
        return found

    @cached_property
    def _by_module(self) -> dict[str, Renames]:
        found: dict[str, Renames] = {}
        for (root, relative), (here, _) in self.paths.items():
            found.setdefault(here, self.renames(root, relative))
        return found

    def renamed(self, tree: ast.Module, module: str) -> ast.Module:
        return with_real_names(tree, self._by_module.get(module, {}))


def module_paths(files: Iterable[tuple[str, bool]], package: str) -> set[str]:
    """Every module path the files make importable: each file's own, and each folder
    above it up to the derived import root's prefix, as a package or a namespace package."""
    paths: set[str] = set()
    for here, _ in files:
        while here:
            paths.add(here)
            here = "" if here == package else here.rpartition("/")[0]
    return paths
