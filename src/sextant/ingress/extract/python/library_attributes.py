"""`LibraryAttributes` reads the type a library variable or class attribute is written to hold."""

import ast

from sextant.domain.facts import TypeRef
from sextant.domain.symbols import names_a_type
from sextant.ingress.extract.python.generic_classes import is_property
from sextant.ingress.extract.python.imports import Target
from sextant.ingress.extract.python.library_core import LibraryCore
from sextant.ingress.extract.python.library_files import LibraryFiles
from sextant.ingress.extract.python.library_tables import _class_node, _statements
from sextant.ingress.extract.python.typing_rules import written_type


class LibraryAttributes:
    """The types the library variables and class attributes of one scan are written to
    hold, read through the one `Libraries` object of the scan."""

    def __init__(self, core: LibraryCore, files: LibraryFiles) -> None:
        self._core = core
        self._files = files

    def variable_type(self, target: Target) -> TypeRef | None:
        """The class the module variable `target` is written to hold, read from the tree
        `_table` already parsed: its one annotated assignment (`environ: _Environ[str]`), where
        the library writes exactly one, whose written type names a class. The variable is
        looked up where the library defines it, as a member is (`member`)."""
        if target.member is None or "." in target.member:
            return None
        found = self._core.member(Target(target.module), target.member)
        if found is None or len(found) != 1 or found[0].member is None:
            return None
        (defined,) = found
        table = self._core._table(defined.module)
        if table is None:
            return None
        written = [
            node.annotation
            for node in _statements(table.tree.body, table.versions)
            if isinstance(node, ast.AnnAssign)
            and isinstance(node.target, ast.Name)
            and node.target.id == defined.member
        ]
        if len(written) != 1:
            return None
        recording, self._core._recording = self._core._recording, False
        inside, self._core._inside = self._core._inside, True
        try:
            typed = written_type(written[0], self._core._scope(table))
        finally:
            self._core._recording = recording
            self._core._inside = inside
        return typed if names_a_type(typed.symbol) else None

    def attribute_type(self, receiver: TypeRef, name: str) -> tuple[str, TypeRef | None] | None:
        """The class that defines the attribute `name` of a library class `receiver`, by its
        lookup order, and the type that class's file writes for it: a `@property` (or
        `cached_property`) return, a class-body annotation, or a parameter of `__init__` the
        attribute is assigned from. None where no class of the order declares it, the first
        that does declares it another way (a method, a plain assignment), or the type names no
        class. The read of an attribute is a producer of that type. A property that writes no
        return type is its class and no type: the read is still a call of the property."""
        order = self._core.hierarchy.order(receiver.symbol)
        if order is None or self._core.shape_of(receiver.symbol) is None:
            return None
        for symbol in (receiver.symbol, *(entry.symbol for entry in order)):
            target = self._files._target_of(symbol)
            table = None if target is None else self._core._table(target.module)
            node = None if table is None or target is None else _class_node(table, target)
            if table is None or node is None:
                return None
            inside, self._core._inside = self._core._inside, True
            try:
                scope = self._core._scope(table)
                written = _written_attribute(list(_statements(node.body, table.versions)), name)
                typed = (
                    None
                    if written in (None, _OTHER, _UNTYPED_PROPERTY)
                    else written_type(written, scope)
                )
            finally:
                self._core._inside = inside
            if written is None:
                continue
            if written is _UNTYPED_PROPERTY:
                return symbol, None
            if (
                typed is None
                or not names_a_type(typed.symbol)
                or self._core.shape_of(typed.symbol) is None
            ):
                return None
            return symbol, typed
        return None


# What `_written_attribute` answers for a name a class declares in a way that gives it no type.
_OTHER = ast.Constant(value=None)
# What it answers for a property that writes no return type (`def urls(self):`).
_UNTYPED_PROPERTY = ast.Constant(value=None)


def _written_attribute(body: list[ast.stmt], name: str) -> ast.expr | None:
    """The annotation a class body writes for the attribute `name`: a property's return, a
    class-level annotation, or the annotated parameter `__init__` assigns to `self.<name>`.
    None where the body does not declare it; `_OTHER` where it declares it without one."""
    for node in body:
        if isinstance(node, ast.FunctionDef) and node.name == name:
            return (node.returns or _UNTYPED_PROPERTY) if is_property(node) else _OTHER
        if isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
            if node.target.id == name:
                return node.annotation
        elif isinstance(node, ast.Assign) and any(
            isinstance(t, ast.Name) and t.id == name for t in node.targets
        ):
            return _OTHER
    init = next((n for n in body if isinstance(n, ast.FunctionDef) and n.name == "__init__"), None)
    if init is None or not init.args.args:
        return None
    this = init.args.args[0].arg
    targets: list[ast.expr]
    value: ast.expr | None
    for inner in ast.walk(init):
        if isinstance(inner, ast.Assign):
            targets, value = inner.targets, inner.value
        elif isinstance(inner, ast.AnnAssign):
            targets, value = [inner.target], inner.value
        else:
            continue
        if not any(
            isinstance(t, ast.Attribute)
            and t.attr == name
            and isinstance(t.value, ast.Name)
            and t.value.id == this
            for t in targets
        ):
            continue
        if isinstance(inner, ast.AnnAssign):
            return inner.annotation
        return next(
            (
                a.annotation
                for a in init.args.args + init.args.kwonlyargs
                if isinstance(value, ast.Name) and a.arg == value.id and a.annotation
            ),
            _OTHER,
        )
    return None
