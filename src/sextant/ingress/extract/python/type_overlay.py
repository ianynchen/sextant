"""Writes the types of a library module's type file into the module's source tree (design
2026-12-23-python-missed-calls §5.2): one tree that every reader of a library module reads.

- **The source says what exists and what runs:** every statement of it stays, a function's body
  and an attribute's value among them, and a class's parents keep the source's order.
- **The type file says the types:** a function's parameters and return, its overloads (before the
  implementation, as a typed library writes them), an attribute's annotation, a class's type
  parameters and its parents' type arguments. A parent the source writes as a call
  (`BaseManager.from_queryset(QuerySet)`) is the type file's.
- **What says nothing changes nothing:** `Any` in the type file keeps the type the source writes.
  A name the source assigns what a call or another object's attribute gives (`Match =
  type(pat.match(""))`) has no type there, so it is the class or function the type file defines;
  so is a name it gives a class of the language (`Held = dict`, `class Held(dict[str, One])`).
- **A name only the type file has** is added: what it needs to state its types, and a member the
  library makes when it runs. A member a class of the source inherits is not added: it would
  hide the one that runs. A name the source imports from a module that has no file (a compiled
  one, `from ._bcrypt import hashpw`), or from one of several (a compiled one or a Python one),
  is the type file's too, where that file states it. What `__all__` lists there is listed.
"""

import ast
import copy
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field

from sextant.domain.facts import AnnotationUse
from sextant.ingress.extract.python.generic_classes import is_property
from sextant.ingress.extract.python.imports import BUILTIN_CLASSES
from sextant.ingress.extract.python.library_tables import from_base, statements_of
from sextant.ingress.extract.python.version_tests import VersionTests

type _Function = ast.FunctionDef | ast.AsyncFunctionDef
_DEFINITIONS = (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)
# Whether the source class at a path (`Outer.Inner`) inherits a member of a name.
type Inherited = Callable[[str, str], bool]

_TYPING_MODULES = frozenset({"typing", "typing_extensions", "collections/abc"})
# The decorators that say how a member is read; any other in a type file is for a type checker
# (`type_check_only`, `deprecated`) and would read as a call that makes the member.
_KEPT_DECORATORS = frozenset(
    {"overload", "property", "cached_property", "classmethod", "staticmethod", "abstractmethod"}
)
_ACCESSORS = frozenset({"setter", "getter", "deleter"})
# What a type file's name is called where the source binds the name to something else.
_RENAMED = "_types_"
# The decorator of a class only a type checker sees.
CHECKER_ONLY = "type_check_only"
_OWN = ("own",)
_EXPORTS = "__all__"


@dataclass
class _Members:
    """What a type file's module or class body states, by name."""

    functions: dict[str, list[_Function]] = field(default_factory=dict)
    attributes: dict[str, ast.expr] = field(default_factory=dict)
    classes: dict[str, ast.ClassDef] = field(default_factory=dict)
    # An assignment with no annotation (`T = TypeVar("T")`, `__hash__ = None`).
    values: dict[str, ast.stmt] = field(default_factory=dict)


def with_types(
    source: ast.Module,
    types: ast.Module,
    *,
    source_package: str,
    types_package: str,
    inherited: Inherited,
    versions: VersionTests | None = None,
    has_file: Callable[[str], bool] = lambda module: True,
) -> ast.Module:
    """`source`, changed in place, with the types `types` states. The packages are the ones each
    file's relative imports start from; `versions` decides the type file's version tests, and
    `has_file` says whether a module the source imports from can be read."""
    stated = [_absolute(node, types_package) for node in statements_of(types.body, versions)]
    named = _bound(stated, types_package)
    own = {name for name, keys in named.items() if _OWN in keys}
    _drop_compiled(source.body, source_package, own, has_file)
    bound = _bound(statements_of(source.body, None), source_package)
    renamed = {
        name: _RENAMED + name
        for name, keys in named.items()
        if name in bound and _OWN not in keys and not keys & bound[name]
    }
    if renamed:
        _rename(stated, renamed)
    overlay = _Overlay(inherited, _typing_names(stated), versions)
    members = _members(stated)
    overlay.block(source.body, members, "")
    imports = [kept for node in stated if (kept := _import_of(node, set(bound))) is not None]
    source.body[:0] = [
        *imports,
        *_added(members, lambda name: name in bound or name == _EXPORTS),
    ]
    listed = members.values.get(_EXPORTS)
    if _EXPORTS in bound and isinstance(listed, ast.Assign):
        more = ast.AugAssign(ast.Name(_EXPORTS, ast.Store()), ast.Add(), listed.value)
        source.body.append(ast.copy_location(more, listed))
    return source


def checker_only(statement: ast.ClassDef) -> tuple[AnnotationUse, ...]:
    """The mark of a class only a type checker sees, which no program makes an object of."""
    marked = any(ast.unparse(d).endswith(CHECKER_ONLY) for d in statement.decorator_list)
    return (AnnotationUse(annotation=f"typing/{CHECKER_ONLY}#"),) if marked else ()


@dataclass(frozen=True)
class _Overlay:
    inherited: Inherited
    typing_names: frozenset[str]
    versions: VersionTests | None

    def block(self, body: list[ast.stmt], stated: _Members, path: str) -> None:
        """The definitions of one module or class body, through its `if` and `try` blocks."""
        merged: list[ast.stmt] = []
        defined = {n.name for n in body if isinstance(n, _DEFINITIONS)}
        for node in body:
            if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef):
                merged += _typed_function(node, stated)
            elif isinstance(node, ast.ClassDef):
                if node.name in stated.classes:
                    self._class(node, stated.classes[node.name], path)
                merged.append(node)
            else:
                for inner in _blocks(node):
                    self.block(inner, stated, path)
                merged += _typed_attribute(node, stated, defined)
        body[:] = merged

    def _class(self, node: ast.ClassDef, stated: ast.ClassDef, path: str) -> None:
        here = f"{path}.{node.name}" if path else node.name
        node.bases = _parents(node, stated, self.typing_names)
        node.type_params = node.type_params or stated.type_params
        written = {keyword.arg for keyword in node.keywords}
        node.keywords += [k for k in stated.keywords if k.arg == "metaclass" not in written]
        members = _members(list(statements_of(stated.body, self.versions)))
        bound = set(_bound(statements_of(node.body, None), ""))
        self.block(node.body, members, here)
        node.body += _added(members, lambda name: name in bound or self.inherited(here, name))


def _typed_function(node: _Function, stated: _Members) -> list[ast.stmt]:
    if _accessor(node):
        return [node]
    if node.name in stated.attributes and is_property(node):
        node.returns = stated.attributes[node.name]
    written = stated.functions.get(node.name, [])
    if len(written) != 1:
        # Overloads stand before the implementation, whose own parameters stay as written.
        return [*map(_undecorated, written), node]
    (one,) = written
    node.returns = _said(one.returns, node.returns)
    node.type_params = node.type_params or one.type_params
    given = {a.arg: a.annotation for a in (*one.args.posonlyargs, *one.args.args)}
    given |= {a.arg: a.annotation for a in one.args.kwonlyargs}
    for parameter in (*node.args.posonlyargs, *node.args.args, *node.args.kwonlyargs):
        parameter.annotation = _said(given.get(parameter.arg), parameter.annotation)
    for mine, theirs in ((node.args.vararg, one.args.vararg), (node.args.kwarg, one.args.kwarg)):
        if mine is not None and theirs is not None:
            mine.annotation = _said(theirs.annotation, mine.annotation)
    return [node]


def _said(stated: ast.expr | None, written: ast.expr | None) -> ast.expr | None:
    """The annotation of the type file, or the source's own where that says nothing."""
    silent = stated is None or _head(stated) == "Any"
    return written or stated if silent else stated


def _typed_attribute(node: ast.stmt, stated: _Members, defined: set[str]) -> list[ast.stmt]:
    """An assignment with the type the type file states for its name; the definitions the type
    file has of it, where the source makes the name with a call or reads it off an object, and
    does not define it itself (`run = classmethod(run)` after its `def`)."""
    if isinstance(node, ast.Assign) and len(node.targets) == 1:
        target = node.targets[0]
    elif isinstance(node, ast.AnnAssign):
        target = node.target
    else:
        return [node]
    if not isinstance(target, ast.Name):
        return [node]
    annotation = stated.attributes.get(target.id)
    if annotation is not None:
        written = node.annotation if isinstance(node, ast.AnnAssign) else None
        said = _said(annotation, written) or annotation
        return [_annotated(target.id, said, node.value, node)]
    if (
        isinstance(node, ast.Assign)
        and target.id not in defined
        and (
            isinstance(node.value, ast.Call | ast.Attribute)
            or (isinstance(node.value, ast.Name) and node.value.id in BUILTIN_CLASSES)
        )
    ):
        if target.id in stated.classes:
            class_ = stated.classes[target.id]
            if isinstance(node.value, ast.Name):
                # `Held = dict`: the program makes `dict`s, and the class types them.
                class_.decorator_list = [ast.Name(CHECKER_ONLY, ast.Load())]
            return [ast.copy_location(class_, node)]
        made = [_undecorated(one) for one in stated.functions.get(target.id, [])]
        return [ast.copy_location(one, node) for one in made] or [node]
    return [node]


def _parents(
    node: ast.ClassDef, stated: ast.ClassDef, typing_names: frozenset[str]
) -> list[ast.expr]:
    """The source's parents in the source's order, each as the type file writes it (with its type
    arguments), a call as the parents the type file has beside them; then the typing forms the
    type file adds (`Generic[T]`, `Iterable[T]`)."""
    by_name = {name: base for base in stated.bases if (name := _head(base)) is not None}
    own = {_head(base) for base in node.bases}
    extra = {n: base for n, base in by_name.items() if n not in own and n in typing_names}
    # shortcut: a parent only the type file has is left out where the source's parents are
    # all read, with any type variable only it names; add `Generic` when a library needs it.
    made = [base for n, base in by_name.items() if n not in own and n not in typing_names]
    merged: list[ast.expr] = []
    for base in node.bases:
        name = _head(base)
        if name is not None:
            merged.append(by_name.get(name, base))
        else:
            merged += made or [base]
            made = []
    return [*merged, *extra.values()]


def _head(base: ast.expr) -> str | None:
    """The last name a parent is written by, before `_rename`; None for a call or any other
    expression."""
    if isinstance(base, ast.Subscript):
        base = base.value
    if isinstance(base, ast.Attribute):
        return base.attr
    return base.id.removeprefix(_RENAMED) if isinstance(base, ast.Name) else None


def _members(stated: Iterable[ast.stmt]) -> _Members:
    found = _Members()
    for node in stated:
        if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef):
            if not _accessor(node):
                found.functions.setdefault(node.name, []).append(node)
        elif isinstance(node, ast.ClassDef):
            found.classes.setdefault(node.name, node)
        elif isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
            found.attributes.setdefault(node.target.id, node.annotation)
            if node.value is not None:
                found.values.setdefault(node.target.id, node)
        elif isinstance(node, ast.Assign | ast.TypeAlias):
            for name in _assigned(node):
                found.values.setdefault(name, node)
    for name, functions in found.functions.items():
        # What a property gives is what an attribute the source assigns holds.
        if is_property(functions[0]) and functions[0].returns is not None:
            found.attributes.setdefault(name, functions[0].returns)
    return found


def _added(stated: _Members, taken: Callable[[str], bool]) -> list[ast.stmt]:
    """What the type file has and the source does not (`taken`): a property as the attribute it
    is read as, since no getter runs."""
    added: dict[str, list[ast.stmt]] = {}
    for name, value in stated.values.items():
        added[name] = [value]
    for name, class_ in stated.classes.items():
        added[name] = [class_]
    for name, functions in stated.functions.items():
        added[name] = [_undecorated(one) for one in functions]
    for name, annotation in stated.attributes.items():
        if name not in stated.values:
            added[name] = [_annotated(name, annotation, None, annotation)]
    kept = [node for name, nodes in added.items() if not taken(name) for node in nodes]
    return list(dict.fromkeys(kept))


def _annotated(name: str, annotation: ast.expr, value: ast.expr | None, at: ast.AST) -> ast.stmt:
    target = ast.copy_location(ast.Name(name, ast.Store()), at)
    return ast.copy_location(ast.AnnAssign(target, annotation, value, simple=1), at)


def _undecorated(node: _Function) -> _Function:
    """A type file's function with only the decorators that say how it is read."""
    kept = copy.copy(node)
    kept.decorator_list = [d for d in node.decorator_list if _head(d) in _KEPT_DECORATORS]
    return kept


def _accessor(node: _Function) -> bool:
    """`@x.setter`, `@x.deleter` or `@x.getter`: another member than the property `x`."""
    return any(isinstance(d, ast.Attribute) and d.attr in _ACCESSORS for d in node.decorator_list)


def _blocks(node: ast.stmt) -> list[list[ast.stmt]]:
    if isinstance(node, ast.If):
        return [node.body, node.orelse]
    if isinstance(node, ast.Try | ast.TryStar):
        return [node.body, *(h.body for h in node.handlers), node.orelse, node.finalbody]
    return []


# -- names ------------------------------------------------------------------------------------


def _drop_compiled(
    body: list[ast.stmt], package: str, own: set[str], has_file: Callable[[str], bool]
) -> None:
    """Takes the names in `own` out of the source's imports from a module that has no file, and
    out of all its imports where they are from several modules."""
    given: dict[str, set[str]] = {}
    imports = [(node, from_base(node, package)) for node in _imports(body)]
    for node, base in imports:
        for alias in node.names:
            given.setdefault(alias.asname or alias.name, set()).add(base or "")
    several = {name for name in own if len(given.get(name, ())) > 1}
    for node, base in imports:
        dropped = own if base and not has_file(base) else several
        node.names = [a for a in node.names if (a.asname or a.name) not in dropped]


def _imports(body: list[ast.stmt]) -> Iterable[ast.ImportFrom]:
    """The `from` imports a module runs, in a `with` block too."""
    for node in statements_of(body, None):
        if isinstance(node, ast.ImportFrom):
            yield node
        elif isinstance(node, ast.With):
            yield from _imports(node.body)


def _absolute(node: ast.stmt, package: str) -> ast.stmt:
    """A relative import as the absolute one it is: the merged tree is the source's module."""
    if not isinstance(node, ast.ImportFrom) or node.level == 0:
        return node
    base = from_base(node, package)
    if base is None:
        return node
    return ast.copy_location(ast.ImportFrom(base.replace("/", "."), node.names, 0), node)


def _bound(body: Iterable[ast.stmt], package: str) -> dict[str, set[tuple[str, ...]]]:
    """Each name a body binds, with what each binding is: an import, by what it names, or the
    body's own."""
    found: dict[str, set[tuple[str, ...]]] = {}
    for node in body:
        if isinstance(node, ast.Import):
            for alias in node.names:
                full = alias.name if alias.asname else alias.name.partition(".")[0]
                found.setdefault(alias.asname or full, set()).add(("module", full))
        elif isinstance(node, ast.ImportFrom):
            base = from_base(node, package) or ""
            for alias in node.names:
                found.setdefault(alias.asname or alias.name, set()).add(("from", base, alias.name))
        elif isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef):
            found.setdefault(node.name, set()).add(_OWN)
        else:
            for name in _assigned(node):
                found.setdefault(name, set()).add(_OWN)
    return found


def _assigned(node: ast.stmt) -> list[str]:
    targets: list[ast.expr] = []
    if isinstance(node, ast.Assign):
        targets = node.targets
    elif isinstance(node, ast.AnnAssign | ast.AugAssign):
        targets = [node.target]
    elif isinstance(node, ast.TypeAlias):
        targets = [node.name]
    return [target.id for target in targets if isinstance(target, ast.Name)]


def _import_of(node: ast.stmt, bound: set[str]) -> ast.stmt | None:
    """An import of the type file, without the names the source binds itself."""
    if not isinstance(node, ast.Import | ast.ImportFrom):
        return None
    if isinstance(node, ast.ImportFrom) and node.module == "__future__":
        return None
    names = [
        alias
        for alias in node.names
        if alias.name != "*" and (alias.asname or alias.name.partition(".")[0]) not in bound
    ]
    if not names:
        return None
    kept = copy.copy(node)
    kept.names = names
    return kept


def _typing_names(stated: Iterable[ast.stmt]) -> frozenset[str]:
    return frozenset(
        (alias.asname or alias.name).removeprefix(_RENAMED)
        for node in stated
        if isinstance(node, ast.ImportFrom)
        and (node.module or "").replace(".", "/") in _TYPING_MODULES
        for alias in node.names
    )


def _rename(stated: list[ast.stmt], names: dict[str, str]) -> None:
    """Renames a type file's imported names where they are bound and where they are read."""
    for node in (inner for outer in stated for inner in ast.walk(outer)):
        if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Load):
            node.id = names.get(node.id, node.id)
        elif isinstance(node, ast.Import | ast.ImportFrom):
            for alias in node.names:
                bound = alias.asname or alias.name
                alias.asname = names.get(bound, alias.asname)
