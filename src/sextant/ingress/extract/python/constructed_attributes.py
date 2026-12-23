"""Reads the type a class attribute has from the construction that makes it.

`owner = Link(C)` in a class body writes no type, and `Link`'s constructor states one: `def
__init__(self: Link[M, M], to: type[M])` makes a `Link[C, C]` (the typing specification: the
annotation of `self` is the type constructed). Read only for a data descriptor of a library, a
class with `__get__` and `__set__`: a write on an object never replaces it, so the class body's
one write is what every read runs.
"""

import ast
from dataclasses import dataclass

from sextant.domain.facts import CallArgument, TypeRef
from sextant.ingress.extract.python.class_objects import TYPE_OF
from sextant.ingress.extract.python.declared_types import class_bodies
from sextant.ingress.extract.python.frames import UNKNOWN, constant
from sextant.ingress.extract.python.imports import ModuleIndex
from sextant.ingress.extract.python.module_names import names
from sextant.ingress.extract.python.named_classes import ClassHeaders, class_named
from sextant.ingress.extract.python.typing_rules import TypeScope


@dataclass(frozen=True)
class Construction:
    """A call that constructs the library class `made`, and the names it is written with."""

    made: str
    call: ast.Call
    scope: TypeScope


def constructions(
    body: list[ast.stmt], here: str, types: TypeScope, *, is_package: bool, index: ModuleIndex
) -> dict[str, Construction]:
    """The construction each class attribute of the file is written from, by field symbol, where
    its class body writes the name once and it is a data descriptor of a library."""
    found: dict[str, Construction | None] = {}
    for path, owner, statements, scope in class_bodies(
        body, here, types, is_package=is_package, index=index
    ):
        if path is None:
            continue
        for node in statements:
            if not isinstance(node, ast.Assign | ast.AnnAssign):
                continue
            targets = node.targets if isinstance(node, ast.Assign) else [node.target]
            made = _descriptor_made(node, scope, index)
            for name in (name for target in targets for name in names(target)):
                field = f"{owner}{name}."
                found[field] = None if field in found else made
    return {field: made for field, made in found.items() if made is not None}


def constructed(made: Construction, headers: ClassHeaders | None) -> TypeRef | None:
    """The type the construction `made` states for what it makes, each argument read as the
    class or the literal it is written as; None where the arguments choose no one."""
    libraries = made.scope.index.libraries
    if libraries is None:
        return None
    arguments: list[CallArgument] = []
    types: list[TypeRef | None] = []
    for keyword, node in [
        *(
            (("*", one.value) if isinstance(one, ast.Starred) else (None, one))
            for one in made.call.args
        ),
        *((one.arg or "**", one.value) for one in made.call.keywords),
    ]:
        value, typed = constant(node.value) if isinstance(node, ast.Constant) else UNKNOWN, None
        if isinstance(node, ast.Name | ast.Attribute):
            named = class_named(made.scope.lookup(node), made.scope.index, headers)
            if named is not None:
                value = CallArgument(kind="class", symbol=named)
                typed = TypeRef(symbol=TYPE_OF, arguments=[TypeRef(symbol=named)])
        arguments.append(value.model_copy(update={"keyword": keyword}))
        types.append(typed)
    return libraries.construct(made.made, arguments, types)


def _descriptor_made(
    node: ast.Assign | ast.AnnAssign, scope: TypeScope, index: ModuleIndex
) -> Construction | None:
    call, libraries = node.value, index.libraries
    if (
        not isinstance(node, ast.Assign)
        or not isinstance(call, ast.Call)
        or not isinstance(call.func, ast.Name | ast.Attribute)
        or libraries is None
    ):
        return None
    targets = scope.lookup(call.func)
    made = (
        None if not targets or index.owns(targets[0].module) else class_named(targets, index, None)
    )
    order = None if made is None else libraries.hierarchy.order(made)
    if made is None or order is None:
        return None
    shapes = [shape for one in order if (shape := libraries.shape_of(one.symbol)) is not None]
    written = frozenset[str]().union(*(shape.members for shape in shapes))
    return Construction(made, call, scope) if {"__get__", "__set__"} <= written else None
