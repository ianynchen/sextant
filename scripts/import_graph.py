"""Which module of `sextant` imports which, the import circles, and the wide functions.

    python scripts/import_graph.py [SRC]

Read from source, so an import under `TYPE_CHECKING` and one inside a function count as any
other does: each is a module that cannot be read, tested or moved without the one it names.
`tests/architecture/test_import_circles.py` and `test_parameter_count.py` hold what this
measures (SEXTANT-603).
"""

import ast
import sys
from collections import defaultdict
from pathlib import Path

_FUNCTIONS = (ast.FunctionDef, ast.AsyncFunctionDef)
# The name of an edge that takes the module itself (`from sextant.pkg import module`).
MODULE = "<module>"


def modules(src: Path) -> dict[str, Path]:
    """Each module's dotted name to its file; a package is its `__init__.py`."""
    return {
        ".".join(path.relative_to(src).with_suffix("").parts).removesuffix(".__init__"): path
        for path in (src / "sextant").rglob("*.py")
    }


def edges(src: Path) -> dict[str, dict[str, set[str]]]:
    """Importer to imported module to the names it takes. A name a package re-exports is taken
    from the module that defines it."""
    files = modules(src)
    taken = {name: _taken(ast.parse(path.read_text("utf-8"))) for name, path in files.items()}
    re_exported = {
        (package, name): module
        for package, names in taken.items()
        if files[package].name == "__init__.py"
        for module, name in names
        if module.startswith(f"{package}.")
    }
    found: dict[str, dict[str, set[str]]] = {name: defaultdict(set) for name in files}
    for importer, names in taken.items():
        for module, name in names:
            if f"{module}.{name}" in files:
                module, name = f"{module}.{name}", MODULE
            while (module, name) in re_exported:
                module = re_exported[module, name]
            if module in files and module != importer:
                found[importer][module].add(name)
    return {importer: dict(imported) for importer, imported in found.items()}


def _taken(tree: ast.AST) -> list[tuple[str, str]]:
    """Each `(module, name)` the file imports, wherever the import is written."""
    found = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            found += [(alias.name, MODULE) for alias in node.names]
        elif isinstance(node, ast.ImportFrom):
            assert node.level == 0, "a relative import: this graph reads absolute ones"
            found += [(str(node.module), alias.name) for alias in node.names]
    return found


def circles(src: Path) -> list[frozenset[str]]:
    """Each set of two or more modules that reach one another, the largest first."""
    graph = edges(src)
    reached = {name: _reached(graph, name) for name in graph}
    found = {
        frozenset(other for other in reached[name] if name in reached[other])
        for name in graph
        if name in reached[name]
    }
    return sorted(found, key=lambda circle: (-len(circle), sorted(circle)))


def _reached(graph: dict[str, dict[str, set[str]]], start: str) -> set[str]:
    """Every module `start` imports, through any number of others; itself only in a circle."""
    seen: set[str] = set()
    pending = list(graph[start])
    while pending:
        name = pending.pop()
        if name not in seen:
            seen.add(name)
            pending += graph[name]
    return seen


def wide_functions(src: Path, limit: int = 8) -> dict[str, int]:
    """`path::qualified name` to its number of parameters, for each function over `limit`.
    `self` and `cls` are not counted: the caller does not write them."""
    return {
        f"{path.relative_to(src.parent).as_posix()}::{name}": count
        for path in modules(src).values()
        for name, count in _parameters(ast.parse(path.read_text("utf-8")), "")
        if count > limit
    }


def _parameters(tree: ast.AST, inside: str) -> list[tuple[str, int]]:
    found = []
    for node in ast.iter_child_nodes(tree):
        name = inside
        if isinstance(node, (ast.ClassDef, *_FUNCTIONS)):
            name = f"{inside}{node.name}."
        if isinstance(node, _FUNCTIONS):
            positional = [one.arg for one in (*node.args.posonlyargs, *node.args.args)]
            own = positional[:1] in (["self"], ["cls"])
            found.append((name[:-1], len(positional) - own + len(node.args.kwonlyargs)))
        found += _parameters(node, name)
    return found


if __name__ == "__main__":
    source = Path(sys.argv[1] if len(sys.argv) > 1 else "src")
    for circle in circles(source):
        print(len(circle), *sorted(circle))
    for function, count in sorted(wide_functions(source).items(), key=lambda one: -one[1]):
        print(count, function)
