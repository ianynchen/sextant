"""Where a file sits under its import root: the module path of a file, and the derived import
root of a module folder (D3).
"""

import ast
from collections.abc import Sequence
from pathlib import Path


def module_path(relative: str, prefix: str = "") -> tuple[str, bool]:
    """The module path of a file relative to its import root, and whether it is a
    package: `app/api/items.py` is `app/api/items`, `app/api/__init__.py` is the
    package `app/api`. A derived import root's `prefix` (D3) comes before it."""
    without = f"{prefix}/{relative}" if prefix else relative
    without = without.removesuffix(".py")
    if without == "__init__":
        return "", True
    if without.endswith("/__init__"):
        return without.removesuffix("/__init__"), True
    return without, False


def import_prefix(
    module_folder: Path,
    repository_root: Path,
    files: Sequence[Path],
    notes: list[str] | None = None,
) -> str | None:
    """The derived import root's dotted prefix (spec 2026-11-06 §3e, D3), or None: for a
    module folder F at `p1/.../pn` below the repository root, whose build files name no root
    (the caller's check: those rules come first), the ancestor k folders up is the root where
    an absolute import in F's `files` (its non-test files) reads `p(n-k+1). ... .pn.X`, X a
    file or package of F, and none imports a file of F by its short name (`import X`). Both
    spellings, or two ancestors, mean the module is run in two ways: F stays the root, and
    `notes` says why."""
    if not module_folder.is_relative_to(repository_root):
        return None
    path = module_folder.relative_to(repository_root).parts
    tops = {
        file.relative_to(module_folder).parts[0].removesuffix(".py")
        for file in files
        if file.relative_to(module_folder).as_posix() != "__init__.py"
    }
    if not path or not tops:
        return None
    # The first import of each spelling: the k of the ancestor it names, 0 for a short name.
    spellings: dict[int, str] = {}

    def read(file: Path, content: bytes) -> None:
        for dotted, line in _absolute_imports(file, content):
            parts = dotted.split(".")
            for k in range(1, len(path) + 1):
                if tuple(parts[:k]) == path[-k:] and len(parts) > k and parts[k] in tops:
                    break
            else:
                k = 0 if parts[0] in tops else -1
            if k >= 0:
                where = file.relative_to(repository_root).as_posix()
                spellings.setdefault(k, f"{where}:{line} imports `{dotted}`")

    # A full-path self-import names F's own folder, so only a file whose text holds that name
    # is parsed first; the others are parsed only where one is found (GUIDELINES §8.7).
    folder = path[-1].encode()
    others = []
    for file in files:
        content = _content(file)
        if folder in content:
            read(file, content)
        else:
            others.append(file)
    if not any(k > 0 for k in spellings):
        return None
    for file in others:
        read(file, _content(file))
    if len(spellings) > 1:
        if notes is not None:
            first, second = sorted(spellings.values())[:2]
            notes.append(
                f"{first}, {second}: the module's own files by two names, "
                "so the module folder stays its import root"
            )
        return None
    (k,) = spellings
    return ".".join(path[-k:])


def _content(file: Path) -> bytes:
    """A file's bytes; none where it cannot be read (the scan says so)."""
    try:
        return file.read_bytes()
    except OSError:
        return b""


def _absolute_imports(file: Path, content: bytes) -> list[tuple[str, int]]:
    """Each absolute import of a file as the dotted name it reads (`from a.b import c` is
    `a.b.c`), with its line; none where the file is not read as Python (the scan says so)."""
    try:
        tree = ast.parse(content, filename=str(file))
    except (SyntaxError, ValueError, RecursionError):
        return []
    found: list[tuple[str, int]] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            found.extend((alias.name, node.lineno) for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
            found.extend((f"{node.module}.{alias.name}", node.lineno) for alias in node.names)
    return found
