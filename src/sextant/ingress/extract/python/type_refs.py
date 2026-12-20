"""The type references the typing rules build: a known type, a union, and the builtins' symbols."""

import ast

from sextant.domain.facts import TypeRef
from sextant.domain.symbols import ANY_TYPE, UNION_TYPE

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
