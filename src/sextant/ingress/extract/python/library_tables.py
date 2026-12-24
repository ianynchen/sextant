"""Reads the top-level bindings of a library module's tree."""

import ast
from collections.abc import Iterator
from dataclasses import dataclass, field

from sextant.ingress.extract.python.library_files import Source
from sextant.ingress.extract.python.name_sources import Target
from sextant.ingress.extract.python.typing_rules import TypeScope
from sextant.ingress.extract.python.version_tests import VersionTests, version_test

# One way a library module binds a name: `("own", kind)` for a definition, `("from", module,
# name)` for an imported name and `("module", path)` for an imported module.
type TableEntry = tuple[str, ...]


@dataclass
class Table:
    """The names one library module binds at its top level, without following them. A
    name that branches bind differently (a platform test, a `try` with an `except
    ImportError` fallback) has each binding, in written order: a closed list, as
    `imports.py` reads a name of the scanned module. Also the modules it star-imports,
    its `__all__` where it writes one, and the value of each name it assigns."""

    source: Source
    tree: ast.Module
    names: dict[str, tuple[TableEntry, ...]] = field(default_factory=dict)
    stars: list[str] = field(default_factory=list)
    # The submodules of this package its imports have loaded, read in order (`_bindings`).
    loaded: set[str] = field(default_factory=set)
    exports: frozenset[str] | None = None
    values: dict[str, list[ast.expr]] = field(default_factory=dict)
    # Read on first use: the names as the scanner binds them, for a written type.
    scope: TypeScope | None = None
    # Read on first use: the classes a header reads by their statement alone
    # (`headers.single_classes`), and the name of every class statement of the file.
    classes: tuple[dict[str, list[ast.ClassDef]], frozenset[str]] | None = None
    # How its version tests are decided (ruling R22), read with the tree.
    versions: VersionTests | None = None


def bind(body: list[ast.stmt], table: Table, package: str) -> None:
    table.names = _bound(body, {}, table, package)


def _bound(
    body: list[ast.stmt],
    names: dict[str, tuple[TableEntry, ...]],
    table: Table,
    package: str,
) -> dict[str, tuple[TableEntry, ...]]:
    """The names after `body` ran, read as `imports.py` reads a module: a later binding
    replaces an earlier one, and branches that bind a name differently add up. An `if` on
    the Python version is decided (`table.versions`)."""
    names = dict(names)
    for node in body:
        if isinstance(node, ast.If):
            decided = None if table.versions is None else version_test(node.test, table.versions)
            if decided is None:
                branches = [
                    _bound(node.body, names, table, package),
                    _bound(node.orelse, names, table, package),
                ]
                names = _either(names, branches)
            else:
                chosen = node.body if decided else node.orelse
                names = _bound(chosen, names, table, package)
        elif isinstance(node, ast.Try | ast.TryStar):
            tried = _bound(
                node.orelse,
                _bound(node.body, names, table, package),
                table,
                package,
            )
            handled = [_bound(h.body, names, table, package) for h in node.handlers]
            names = _bound(node.finalbody, _either(names, [tried, *handled]), table, package)
        else:
            for name, entry in _bindings(node, table, package):
                names[name] = (entry,)
    return names


def _bindings(node: ast.stmt, table: Table, package: str) -> list[tuple[str, TableEntry]]:
    if isinstance(node, ast.ClassDef):
        return [(node.name, ("own", "class"))]
    if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef):
        return [(node.name, ("own", "function"))]
    if isinstance(node, ast.Assign | ast.AnnAssign | ast.TypeAlias | ast.AugAssign):
        targets = node.targets if isinstance(node, ast.Assign) else [_alias_name(node)]
        found: list[tuple[str, TableEntry]] = []
        for target in targets:
            if not isinstance(target, ast.Name):
                continue
            if target.id == "__all__":
                table.exports = _listed(node.value, table.exports, isinstance(node, ast.AugAssign))
                continue
            if node.value is not None and not isinstance(node, ast.AugAssign):
                table.values.setdefault(target.id, []).append(node.value)
            found.append((target.id, ("own", "variable")))
        return found
    if isinstance(node, ast.Import):
        imported: list[tuple[str, TableEntry]] = [
            (alias.asname, ("module", alias.name.replace(".", "/")))
            if alias.asname is not None
            else (alias.name.partition(".")[0], ("module", alias.name.partition(".")[0]))
            for alias in node.names
        ]
        return imported
    if isinstance(node, ast.ImportFrom):
        base = from_base(node, package)
        if base is None:
            return []
        named: list[tuple[str, TableEntry]] = []
        if table.source.is_package and base.startswith(package + "/"):
            # Loading a submodule the first time sets the package's attribute of its name, before
            # the statement binds its own names (`from .late import y` makes `late` the module).
            loaded = base[len(package) + 1 :].partition("/")[0]
            if loaded not in table.loaded:
                table.loaded.add(loaded)
                if not any(alias.name == "*" for alias in node.names):
                    named.append((loaded, ("module", f"{package}/{loaded}")))
        for alias in node.names:
            if alias.name == "*":
                table.stars.append(base)
            else:
                named.append((alias.asname or alias.name, ("from", base, alias.name)))
        return named
    return []


def _listed(
    value: ast.expr | None, before: frozenset[str] | None, added: bool
) -> frozenset[str] | None:
    """The names an `__all__` list or tuple of strings gives; None where it is not one."""
    if not isinstance(value, ast.List | ast.Tuple) or not all(
        isinstance(e, ast.Constant) and isinstance(e.value, str) for e in value.elts
    ):
        return None
    listed = frozenset(str(e.value) for e in value.elts if isinstance(e, ast.Constant))
    return (before or frozenset()) | listed if added else listed


def _either(
    before: dict[str, tuple[TableEntry, ...]], branches: list[dict[str, tuple[TableEntry, ...]]]
) -> dict[str, tuple[TableEntry, ...]]:
    """`imports._either` for a library's names: a name a branch did not touch keeps its
    binding from before on that branch; different bindings are a closed list."""
    merged: dict[str, tuple[TableEntry, ...]] = {}
    for name in dict.fromkeys(key for branch in branches for key in branch):
        entries: list[TableEntry] = []
        for branch in branches:
            for entry in branch.get(name, before.get(name, ())):
                if entry not in entries:
                    entries.append(entry)
        merged[name] = tuple(entries)
    return {**before, **merged}


def _alias_name(node: ast.AnnAssign | ast.TypeAlias | ast.AugAssign) -> ast.expr:
    return node.name if isinstance(node, ast.TypeAlias) else node.target


def from_base(node: ast.ImportFrom, package: str) -> str | None:
    written = (node.module or "").replace(".", "/")
    if node.level == 0:
        return written
    for _ in range(node.level - 1):
        if not package:
            return None
        package = package.rpartition("/")[0]
    return "/".join(part for part in (package, written) if part)


def statements_of(body: list[ast.stmt], versions: VersionTests | None) -> Iterator[ast.stmt]:
    """The statements of a module or class body that run: an `if` on the Python version
    is decided (`versions`, the module's), any other `if` gives both branches; a `try`
    gives its every block."""
    for node in body:
        if isinstance(node, ast.If):
            decided = None if versions is None else version_test(node.test, versions)
            if decided is None:
                yield from statements_of(node.body, versions)
                yield from statements_of(node.orelse, versions)
            else:
                yield from statements_of(node.body if decided else node.orelse, versions)
        elif isinstance(node, ast.Try | ast.TryStar):
            for block in (node.body, *(h.body for h in node.handlers), node.orelse):
                yield from statements_of(block, versions)
            yield from statements_of(node.finalbody, versions)
        else:
            yield node


def class_body(table: Table, target: Target) -> list[ast.stmt] | None:
    body: list[ast.stmt] = table.tree.body
    for part in (target.member or "").split("."):
        found = next(
            (
                node
                for node in statements_of(body, table.versions)
                if isinstance(node, ast.ClassDef) and node.name == part
            ),
            None,
        )
        if found is None:
            return None
        body = found.body
    return body


def class_node(table: Table, target: Target) -> ast.ClassDef | None:
    body: list[ast.stmt] = table.tree.body
    found: ast.ClassDef | None = None
    for part in (target.member or "").split("."):
        found = next(
            (
                node
                for node in statements_of(body, table.versions)
                if isinstance(node, ast.ClassDef) and node.name == part
            ),
            None,
        )
        if found is None:
            return None
        body = found.body
    return found
