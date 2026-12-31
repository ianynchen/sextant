"""Reads a class statement's written head."""

import ast

from sextant.domain.closed_sets import ConstructKind
from sextant.domain.facts import ParentsUnread, TypeParameter
from sextant.ingress.extract.python.class_hierarchy import ClassShape
from sextant.ingress.extract.python.generic_classes import class_shape
from sextant.ingress.extract.python.imports import is_typing
from sextant.ingress.extract.python.name_sources import Binding, Target
from sextant.ingress.extract.python.type_refs import BUILTINS
from sextant.ingress.extract.python.typing_rules import (
    TypeScope,
    type_parameter_name,
    type_symbol,
    wire_projected,
    written_type,
)
from sextant.ingress.extract.python.version_tests import live_statements

# Two words of the general reason list (`application/resolve/values/terms.py` `REASONS`).
# An ingress module cannot import that layer, so they are spelled here; a test holds
# them to the list.
_NOT_READABLE = "not_readable"
_EXTERNAL = "external"

_ENUM_BASES = frozenset({"Enum", "IntEnum", "StrEnum", "Flag", "IntFlag"})


def class_shapes(
    body: list[ast.stmt], here: str, names: dict[str, Binding], types: TypeScope
) -> dict[str, ClassShape]:
    """The type parameters, written bases and members of each class the module body and
    its class bodies define, read before any body so a use above the class sees it. A name
    bound more than once (a class defined on two branches) is not one class: none. A
    library file's version tests are decided (`version_tests.live_statements`)."""
    found: dict[str, ClassShape] = {}
    seen: set[str] = set()
    pending: list[tuple[str | None, ast.ClassDef]] = [
        (None, node)
        for node in live_statements(body, types.index, here)
        if isinstance(node, ast.ClassDef)
    ]
    while pending:
        outer, node = pending.pop(0)
        path = f"{outer}.{node.name}" if outer else node.name
        symbol = type_symbol(Target(here, path))
        single = outer is not None or len(names.get(node.name, Binding(())).targets) == 1
        if symbol in seen or not single:
            found.pop(symbol, None)
            seen.add(symbol)
            continue
        seen.add(symbol)
        members = live_statements(node.body, types.index, here)
        found[symbol] = class_shape(node, types, members)
        pending += [(path, inner) for inner in members if isinstance(inner, ast.ClassDef)]
    return found


def type_parameters(written: list[ast.type_param], scope: TypeScope) -> list[TypeParameter]:
    """PEP 695 type parameters as the JVM's `type_parameters` (D00 §5a): the name, and
    the written bound where there is one. A constraint list is not a bound."""
    found = []
    for parameter in written:
        bound = getattr(parameter, "bound", None)
        bounds = (
            [wire_projected(written_type(bound, scope), scope)]
            if bound is not None and not isinstance(bound, ast.Tuple)
            else []
        )
        found.append(TypeParameter(name=type_parameter_name(parameter), bounds=bounds))
    return found


def formal_parameters(shape: ClassShape, scope: TypeScope | None = None) -> list[TypeParameter]:
    """The type parameters of `shape`, each with its written limit, as `type_parameters` writes
    those of PEP 695; its wire type where the module's own `scope` is given."""
    return [
        TypeParameter(
            name=name,
            bounds=[]
            if limit is None
            else [limit if scope is None else wire_projected(limit, scope)],
        )
        for name, limit in zip(shape.parameters, shape.limits, strict=False)
    ]


def parents(
    node: ast.ClassDef, types: TypeScope
) -> tuple[list[str], ParentsUnread | None, str | None]:
    """The written parents' symbols, in written order, up to the first one this file
    cannot name as a class: a value (`Base = declarative_base()`), a call, or a name
    it does not bind. Nothing after that one is written, so no later parent moves
    into its place. The class then carries `parents_unread` (`not_readable` for a
    value, a call or two different bindings; `external` for a name no statement of
    the file binds, as a star import leaves it), and the document says the class's
    parents were not all read: the third value is its line. `object` is the root every
    class has, and is not written, as the JVM's root is not (D00 §5 `superclass`).
    `Generic[...]` and `Protocol[...]` add no methods (the typing rule `class_shape` reads them
    for type parameters alone) and are not written either."""
    written: list[str] = []
    for position, base in enumerate(node.bases, 1):
        targets = types.lookup(_unsubscripted(base))
        if len(targets) == 1 and any(
            is_typing(targets[0], form) for form in ("Generic", "Protocol")
        ):
            # In `typing` itself the two are written as values (`Protocol: _SpecialForm`); they
            # are no parent wherever they are named (U1: typeshed's `Iterator` has a header).
            continue
        if len(targets) != 1 or targets[0].kind in ("variable", "function", "new_class"):
            text = ast.unparse(base)
            if not targets and isinstance(_unsubscripted(base), ast.Name | ast.Attribute):
                reason = _EXTERNAL
                detail = f"base {position} '{text}' is a name this file does not bind"
            elif len(targets) > 1:
                reason = _NOT_READABLE
                detail = f"base {position} '{text}' is bound two ways, so it names no one class"
            elif isinstance(_unsubscripted(base), ast.Call):
                reason = _NOT_READABLE
                detail = f"base {position} '{text}' is a call result, not a class name"
            else:
                reason = _NOT_READABLE
                detail = f"base {position} '{text}' is a value, not a class name"
            line = (
                f"{node.name}: base {position} '{text}' is not a class name "
                "this file can read; parents from here on are not read"
            )
            return (
                written,
                ParentsUnread(reason=reason, detail=f"{detail}; parents from here on are not read"),
                line,
            )
        if targets[0] != Target(BUILTINS, "object") and not any(
            is_typing(targets[0], form) for form in ("Generic", "Protocol")
        ):
            written.append(type_symbol(targets[0]))
    return written, None, None


def class_kind(node: ast.ClassDef, types: TypeScope) -> ConstructKind:
    """A protocol where a written base is `Protocol`, an enum where one is an `enum` base,
    else a class; the bases read where the class statement is."""
    if any(
        is_typing(target, "Protocol")
        for base_node in node.bases
        for target in types.lookup(_unsubscripted(base_node))
    ):
        return ConstructKind.PROTOCOL
    if any(
        target.module == "enum" and target.member in _ENUM_BASES
        for base_node in node.bases
        for target in types.lookup(_unsubscripted(base_node))
    ):
        return ConstructKind.ENUM
    return ConstructKind.CLASS


def _unsubscripted(node: ast.expr) -> ast.expr:
    return node.value if isinstance(node, ast.Subscript) else node
