"""Reads the type a class attribute has from the construction that makes it.

`owner = Link(C)` in a class body writes no type, and `Link`'s constructor states one: `def
__init__(self: Link[M, M], to: type[M])` makes a `Link[C, C]` (the typing specification: the
annotation of `self` is the type constructed). A read on an object has it only for a data
descriptor of a library, a class with `__get__` and `__set__`: a write on an object never replaces
it, so the class body's one write is what every read runs (`constructed`). A read on the class
itself has it for every class (`objects = OrderManager()`, `instance_made`).
"""

import ast
from dataclasses import dataclass

from sextant.domain.facts import CallArgument, TypeRef
from sextant.ingress.extract.python.class_objects import TYPE_OF
from sextant.ingress.extract.python.declared_types import class_bodies
from sextant.ingress.extract.python.frames import UNKNOWN, constant
from sextant.ingress.extract.python.imports import ModuleIndex
from sextant.ingress.extract.python.module_names import names
from sextant.ingress.extract.python.name_sources import LibraryNames, Target
from sextant.ingress.extract.python.named_classes import ClassHeaders, class_named, class_target
from sextant.ingress.extract.python.typing_rules import TypeScope, type_symbol


@dataclass(frozen=True)
class Construction:
    """A call of a name, which may be a class, and the names it is written with."""

    func: ast.Name | ast.Attribute
    call: ast.Call
    scope: TypeScope


def constructions(
    body: list[ast.stmt], here: str, types: TypeScope, *, is_package: bool, index: ModuleIndex
) -> dict[str, Construction]:
    """The call each class attribute of the file is written from, by field symbol, where its
    class body writes the name once."""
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
            call = node.value if isinstance(node, ast.Assign) else None
            made = (
                Construction(call.func, call, scope)
                if isinstance(call, ast.Call) and isinstance(call.func, ast.Name | ast.Attribute)
                else None
            )
            for name in (name for target in targets for name in names(target)):
                field = f"{owner}{name}."
                found[field] = None if field in found else made
    return {field: made for field, made in found.items() if made is not None}


def constructed(made: Construction, headers: ClassHeaders | None) -> TypeRef | None:
    """The type `made` gives the attribute on every object, where it constructs a data
    descriptor of a library; None for any other class."""
    libraries, target = made.scope.index.libraries, _constructed_class(made, headers)
    if libraries is None or target is None or made.scope.index.owns(target.module):
        return None
    symbol = type_symbol(target)
    return _library_made(symbol, made, headers) if _data_descriptor(symbol, libraries) else None


def instance_made(made: Construction, headers: ClassHeaders | None) -> TypeRef | None:
    """The type of what `made` constructs, of any class; None where it names no class."""
    target = _constructed_class(made, headers)
    if target is None:
        return None
    symbol = type_symbol(target)
    typed = None if made.scope.index.owns(target.module) else _library_made(symbol, made, headers)
    return typed or TypeRef(symbol=symbol)


def _library_made(symbol: str, made: Construction, headers: ClassHeaders | None) -> TypeRef | None:
    """The type the constructor of the library class `symbol` states for what it makes, each
    argument read as the class or the literal it is written as; None where the arguments choose
    no one."""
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
    return libraries.construct(symbol, arguments, types)


def _constructed_class(made: Construction, headers: ClassHeaders | None) -> Target | None:
    return class_target(made.scope.lookup(made.func), made.scope.index, headers)


def _data_descriptor(symbol: str, libraries: LibraryNames) -> bool:
    order = libraries.hierarchy.order(symbol)
    if order is None:
        return False
    shapes = [shape for one in order if (shape := libraries.shape_of(one.symbol)) is not None]
    written = frozenset[str]().union(*(shape.members for shape in shapes))
    return {"__get__", "__set__"} <= written
