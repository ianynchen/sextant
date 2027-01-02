"""Reads one project file's header from its tree.

A file is still read one at a time (M03), but what it imports from another file of the same
module is read the way a library is (`libraries.py`): that file's HEADER and nothing else of
its bodies — its module-level names (imports, re-exports and aliases, as `imports.py` binds
them), its classes' written bases and type parameters, the return each `def` declares, the
attribute each class body declares (`client: HttpClient`) and the type each module-level
type alias is (`DbSession = Annotated[Session, Depends(get_db)]` is `Session`).
"""

import ast
import hashlib
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from pathlib import Path

from sextant.domain.facts import TypeRef
from sextant.ingress.extract.python.class_hierarchy import Alias, ClassShape
from sextant.ingress.extract.python.constructed_attributes import Construction
from sextant.ingress.extract.python.imports import (
    ModuleIndex,
    bind_names,
    star_bases,
    star_exports,
    tested_star_bases,
)
from sextant.ingress.extract.python.name_sources import Binding, Target
from sextant.ingress.extract.python.own_sources import own_tree, type_file
from sextant.ingress.extract.python.typing_rules import TypeScope
from sextant.ingress.extract.python.version_tests import every_statement

# What a header says (`headers.header_types`): class shapes, declared returns, declared
# attributes, type aliases, the function each module-level name is written from, and the
# construction each class attribute is.
HeaderTypes = tuple[
    dict[str, ClassShape],
    dict[str, TypeRef],
    dict[str, TypeRef],
    dict[str, Alias],
    dict[str, tuple[Target, ...]],
    dict[str, Construction],
]


@dataclass(frozen=True)
class ModuleHeader:
    """What a file's header says, its symbols as the file writes them (by import path)."""

    names: dict[str, Binding]
    classes: dict[str, ClassShape]
    returns: dict[str, TypeRef]
    fields: dict[str, TypeRef]
    digest: str
    # The type each module-level type alias is (`DbSession = Annotated[Session, ...]`,
    # `X: TypeAlias = ...`, `type X = ...`), by name, read in the file's own scope.
    aliases: dict[str, Alias]
    # The function each module-level name is written from, where every write to it in the
    # file is a call of a named function (ruling R17), by name, as the file binds it.
    factories: dict[str, tuple[Target, ...]]
    # The call each class attribute is written from (`constructed_attributes.constructions`),
    # by field symbol.
    constructed: dict[str, Construction]
    # The modules its top-level `from m import *` statements read, in written order, and the
    # names its `__all__` lists (None where it writes none): what a star import takes from it.
    stars: tuple[str, ...] = ()
    exports: tuple[str, ...] | None = None
    # A `from m import *` the header does not read: one inside an `if` or a `try`
    # (`star_bases`' shortcut). What it binds is not known. Also set where the module body
    # runs a text as its own code (`_runs_a_text`): that binds names nothing here reads.
    stars_unread: bool = False
    # The names the module body binds with an assignment after its last top-level
    # `from m import *` (ruled 2026-11-26): what runs last binds the name, so no star the
    # header reads replaces them (`from .base import *`, then `DEBUG = False`).
    settled: frozenset[str] = frozenset()
    # The modules the `from m import *` statements in each arm of a top-level `if` read
    # (`tested_star_bases`): what such a star gives is a write under the arm's test.
    tested_stars: tuple[tuple[str, ...], ...] = ()


def header_digest(tree: ast.Module) -> str:
    """The digest of a file's header: its syntax tree with every function body and every
    statement that binds no name removed, so an edit inside a body leaves it unchanged. The
    tree is changed in place: a caller hands over a tree it no longer reads."""
    _strip(tree.body)
    text = ast.dump(tree, include_attributes=False)
    return "sha256:" + hashlib.sha256(text.encode()).hexdigest()


def _runs_a_text(node: ast.AST) -> bool:
    """Whether a statement is the built-in `exec` (`exec(code)`, `exec(code, globals())`): in
    a module body it runs that text in the module's own names, so it may bind any of them, as
    a star import of a file that is not read may (the approved note of R3, 2026-11-25). The
    names a second argument holds are not read, so every form is the door."""
    return (
        isinstance(node, ast.Expr)
        and isinstance(node.value, ast.Call)
        and isinstance(node.value.func, ast.Name)
        and node.value.func.id == "exec"
    )


def _settled(body: list[ast.stmt]) -> frozenset[str]:
    """The names a module body assigns, in a statement of its own top level, after its last
    top-level `from m import *` (`ModuleHeader.settled`)."""
    last = max(
        (
            at
            for at, node in enumerate(body)
            if isinstance(node, ast.ImportFrom) and any(a.name == "*" for a in node.names)
        ),
        default=-1,
    )
    found: set[str] = set()
    for node in body[last + 1 :]:
        if isinstance(node, ast.Assign):
            targets = node.targets
        elif isinstance(node, ast.AnnAssign) and node.value is not None:
            targets = [node.target]
        else:
            continue
        found.update(target.id for target in targets if isinstance(target, ast.Name))
    return frozenset(found)


def module_statements(body: list[ast.stmt]) -> Iterator[ast.AST]:
    """Every statement the module body itself runs: `every_statement`, not into a function
    or a class."""
    for node in body:
        yield node
        if not isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef):
            for field in ("body", "orelse", "finalbody", "handlers"):
                yield from module_statements(getattr(node, field, None) or [])


def _strip(body: list[ast.stmt]) -> None:
    kept: list[ast.stmt] = []
    for node in body:
        # A text run as the module's code stays: the header says so (`stars_unread`).
        if isinstance(
            node, ast.Expr | ast.Pass | ast.Raise | ast.Return | ast.Delete
        ) and not _runs_a_text(node):
            continue
        if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef):
            node.body = [ast.Pass()]
        elif isinstance(node, ast.ClassDef):
            _strip(node.body)
        elif isinstance(node, ast.If | ast.For | ast.AsyncFor | ast.While):
            _strip(node.body)
            _strip(node.orelse)
        elif isinstance(node, ast.With | ast.AsyncWith):
            _strip(node.body)
        elif isinstance(node, ast.Try | ast.TryStar):
            _strip(node.body)
            _strip(node.orelse)
            _strip(node.finalbody)
            for handler in node.handlers:
                _strip(handler.body)
        kept.append(node)
    body[:] = kept


def read_module(
    module: str, path: Path, is_package: bool, plain: ModuleIndex
) -> tuple[ast.Module, TypeScope] | None:
    """A module file's tree and the names it is read against; None where it does not parse."""
    try:
        package = module if is_package else module.rpartition("/")[0]
        tree = plain.named(own_tree(path.read_bytes(), type_file(path), str(path), package), module)
    except (OSError, SyntaxError, ValueError, RecursionError):
        return None
    names = bind_names(tree.body, module, is_package=is_package, index=plain)
    return tree, TypeScope(names=names, here=module, index=plain)


def read_header(
    module: str,
    path: Path,
    is_package: bool,
    plain: ModuleIndex,
    read: Callable[[ast.Module, str, TypeScope, bool], HeaderTypes],
) -> ModuleHeader | None:
    found = read_module(module, path, is_package, plain)
    if found is None:
        return None
    tree, types = found
    classes, returns, fields, aliases, factories, constructed = read(
        tree, module, types, is_package
    )
    # Read before the digest: it strips the tree.
    bases = star_bases(tree.body, module, is_package=is_package)
    settled = _settled(tree.body)
    tested = tested_star_bases(tree.body, module, is_package=is_package)
    exports = star_exports(tree.body)
    written = sum(
        alias.name == "*"
        for node in every_statement(tree.body)
        if isinstance(node, ast.ImportFrom)
        for alias in node.names
    )
    return ModuleHeader(
        types.names,
        classes,
        returns,
        fields,
        header_digest(tree),
        aliases,
        factories,
        constructed,
        bases,
        exports,
        written != len(bases) or any(map(_runs_a_text, module_statements(tree.body))),
        settled,
        tested,
    )
