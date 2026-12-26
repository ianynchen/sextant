"""The one class a type names, and the class objects (`type[X]`, ruling R17) the scanner
holds: what `callees.py` and `narrowing.py` read a call's owner from."""

import ast

from sextant.domain.facts import CallArgument, TypeRef
from sextant.domain.symbols import names_a_type
from sextant.domain.type_solving import CALLABLE_TYPE
from sextant.ingress.extract.python.frames import ModuleType, Part, Scope
from sextant.ingress.extract.python.type_refs import ANY, NONE, UNION
from sextant.ingress.extract.python.typing_rules import type_ref

# The type of a class object: `type[X]`, as the scanner holds a value written `type[X]` or
# `Type[X]` (a written type reads it as `X`, for a call through the class).
TYPE_OF = "builtins/type#"


def class_object_held(typed: TypeRef | None) -> TypeRef | None:
    """What a class object (`type[X]`) holds: `X`; for a union of class objects
    (`type[A] | type[B]`), the union of what each holds. None for any other type."""
    if typed is None:
        return None
    if typed.symbol == TYPE_OF and len(typed.arguments) == 1:
        return typed.arguments[0]
    if typed.symbol == UNION and typed.arguments:
        held = [class_object_held(member) for member in typed.arguments]
        if all(one is not None for one in held):
            return typed.model_copy(update={"arguments": held})
    return None


def class_object(typed: TypeRef | None) -> TypeRef | None:
    """`type[X]` for one class `X`, as a module-level name holding the class object is
    typed; None for anything else."""
    if typed is None or typed.symbol != TYPE_OF or len(typed.arguments) != 1:
        return None
    held = class_of(typed.arguments[0])
    return None if held is None else TypeRef(symbol=TYPE_OF, arguments=[TypeRef(symbol=held)])


def class_of(typed: TypeRef | None) -> str | None:
    """The one class a type names, as the owner of a call on a value of it. A union,
    `Any` or a type variable gives none. A class object's (`type[X]`) is `X`: a call
    through the class, as the scanner has always read it."""
    if typed is not None and typed.symbol == TYPE_OF and len(typed.arguments) == 1:
        return class_of(typed.arguments[0])
    if typed is None or not names_a_type(typed.symbol) or typed.symbol in (UNION, ANY):
        return None
    return typed.symbol


def type_of(value: CallArgument, scope: Scope) -> "ModuleType | None":
    """The type of a value this body made: a constructed object's class, or the class or
    callable a call's written signature gives. A call written to give `type[X]` gives the
    class object `X` (ruling R17): a function of this file that declares it too, since the
    written type fixes the class, where an instance type it declares names no owner
    (`Callee.hinted`). None for any other value."""
    if value.kind == "instance":
        return value.symbol
    if isinstance(value, Part):
        return class_of(value._typed)
    if value.kind == "unresolved" and value.source is not None:
        typed = scope.body.returned.get(value.source)
        if typed is None:
            held = class_object(scope.body.declared.get(value.source))
            return held or scope.body.callables.get(value.source)
        return class_object(typed) or class_of(typed)
    return None


def function_type(returned: TypeRef | None) -> TypeRef | None:
    """A function's value as the callable it is, `Callable[R]`, where the return `R` its
    `def` writes names a class (`type_solving.solve_type_variables` reads it); None
    otherwise."""
    held = a_class(returned)
    return None if held is None else TypeRef(symbol=CALLABLE_TYPE, arguments=[held])


def a_class(typed: TypeRef | None) -> TypeRef | None:
    """`typed` where it names a class, a class object or a union of them; None for a type
    variable left unfilled, `Any`, an unnamed type or `None` itself."""
    if typed is None or typed.symbol in (ANY, NONE):
        return None
    if typed.symbol == UNION:
        return typed if all(class_of(member) for member in typed.arguments) else None
    return typed if class_of(typed) is not None else None


def class_object_form(node: ast.expr, scope: Scope) -> TypeRef | None:
    """The type of a type expression that names one class, as the annotation reader reads
    it (a forward reference `"Client"`, `Client | None`, `list[Client]`): the class object
    `type[C]` (`cast(Client, v)` is `cast(typ: type[_T], ...)` given `type[Client]`). None
    for any other form."""
    named = type_ref(node, scope.types)
    if named is None or class_of(named) is None:
        return None
    return TypeRef(
        symbol=TYPE_OF, arguments=[TypeRef(symbol=named.symbol, arguments=named.arguments)]
    )
