"""The type references the typing rules build: a known type, a union, and the builtins' symbols."""

import ast

from sextant.domain.facts import TypeRef
from sextant.domain.symbols import ANY_TYPE, TYPE_OF_TYPE, UNION_TYPE

BUILTINS = "builtins"
UNION = UNION_TYPE
ANY = ANY_TYPE
NONE = "builtins/None#"
TUPLE = "builtins/tuple#"
# The class a literal builds (OI-324 part 2).
LITERAL_CLASSES: dict[type[ast.expr], str] = {
    ast.List: "builtins/list#",
    ast.Tuple: TUPLE,
    ast.Set: "builtins/set#",
    ast.Dict: "builtins/dict#",
}
# The type a Python value has where no type is written: the typing specification's own
# rule for an unannotated parameter.
UNANNOTATED = TypeRef(symbol=ANY)

# The nullability of a type that the code writes.
NULLABILITY_RESOLVED = "resolved"


def known(symbol: str, *, nullable: bool = False) -> TypeRef:
    return TypeRef(symbol=symbol, nullable=nullable, nullable_resolution=NULLABILITY_RESOLVED)


def constant_type(node: ast.Constant) -> TypeRef | None:
    """The class of a literal the code writes; None for `...`."""
    if node.value is None:
        return TypeRef(symbol=NONE, nullable=True)
    literal = type(node.value)
    if literal in (str, int, float, bool, bytes, complex):
        return TypeRef(symbol=f"{BUILTINS}/{literal.__name__}#")
    return None


def one_class(types: list[TypeRef]) -> list[TypeRef]:
    """`types` with those of one class that differ in their type arguments as that class alone
    (`dict[str, str]` and `dict` are a `dict`): what a call on any of them names. A union and a
    class object (`type[X]`) are what their arguments say, so each stays."""
    held: dict[str, list[TypeRef]] = {}
    for typed in types:
        held.setdefault(typed.symbol, []).append(typed)
    found: list[TypeRef] = []
    for symbol, same in held.items():
        if symbol in (UNION, TYPE_OF_TYPE) or all(one == same[0] for one in same):
            found += [one for at, one in enumerate(same) if one not in same[:at]]
            continue
        nullable = next((one for one in same if one.nullable), None)
        found.append(
            TypeRef(symbol=symbol)
            if nullable is None
            else nullable.model_copy(update={"arguments": []})
        )
    return found


def union_of(members: list[TypeRef | None]) -> TypeRef | None:
    """One type for several: `None` among them is `nullable`, one other is itself, and
    several others are the arguments of `typing/Union#`. A member the file does not name
    makes the whole union unknown: a union missing a member would be a smaller claim
    presented as the whole."""
    if any(member is None for member in members):
        return None
    named = [member for member in members if member is not None]
    nullable = any(member.symbol == NONE for member in named)
    rest: list[TypeRef] = []
    for member in named:
        if member.symbol != NONE and member not in rest:
            rest.append(member)
    if not rest:
        return known(NONE, nullable=True)
    if len(rest) == 1:
        return (
            rest[0].model_copy(
                update={"nullable": nullable, "nullable_resolution": NULLABILITY_RESOLVED}
            )
            if nullable
            else rest[0]
        )
    return TypeRef(
        symbol=UNION, arguments=rest, nullable=nullable, nullable_resolution=NULLABILITY_RESOLVED
    )


def as_argument(typed: TypeRef) -> TypeRef:
    """`typed` as a type argument (`E[Literal["a"]]`), where it keeps no `literals`: the values
    choose an overload by the parameter's own type, and two types that differ in the values
    of an argument alone are one class, which every reader compares whole."""
    if typed.symbol == UNION and any(one.literals for one in typed.arguments):
        members: list[TypeRef | None] = [as_argument(one) for one in typed.arguments]
        return (
            union_of([*members, known(NONE, nullable=True)] if typed.nullable else members) or typed
        )
    return typed.model_copy(update={"literals": None}) if typed.literals else typed
