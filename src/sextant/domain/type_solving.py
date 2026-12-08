"""A function's own type variables, filled from the types of a call's arguments as the typing
specification solves them: the role javac's inference has for `<T> T getBean(Class<T>)`. One
rule on the facts' `TypeRef`s, for the scanner's library calls and the resolver's written
returns alike (design 2026-12-03-python-written-types §4c.2, A3 and A5)."""

import builtins
from collections.abc import Callable, Mapping, Sequence

from sextant.domain.facts import CallArgument, TypeRef
from sextant.domain.symbols import ANY_TYPE, TYPE_OF_TYPE, UNION_TYPE, names_a_type

# The typing specification's callable type, in each spelling a file may name it. A function
# value is one too, written `Callable[R]` with `R` the return its `def` writes (the written
# parameters are not read: `Callable[..., R]` drops `...`).
CALLABLE_TYPE = "typing/Callable#"
CALLABLE_TYPES = frozenset(
    {
        CALLABLE_TYPE,
        "typing_extensions/Callable#",
        "collections/abc/Callable#",
        "_collections_abc/Callable#",
    }
)
# A bound on how deep a written type is matched against an argument's type.
_DEPTH = 16
# The awaitables whose awaited value is their last type argument, as `async for` awaits
# what `__anext__` returns: the scanner's step and the resolver's alike.
AWAITABLES = frozenset({"typing/Awaitable#", "typing/Coroutine#"})

# What the overload choice reads of an argument (`argument_value`), for the scanner's library
# calls and the resolver's header methods alike (U1): the call-argument kinds that state a
# value, and the values that stand for one not known.
LITERAL_KINDS = frozenset({"string", "int", "long", "boolean", "null", "concat"})
UNKNOWN_VALUE = object()
# A text argument whose value is not known (an f-string): it is a `str`, of no one literal.
SOME_TEXT = object()
# A function (a `lambda` argument) and a class (a `class` argument): callable values whose
# own type is not read, so they fit a `Callable`, `object` and `Any`, and no literal type.
FUNCTION_VALUE = object()
CLASS_VALUE = object()
# The builtin classes a literal argument is checked against, and the literal types each
# accepts (`bool` is a subtype of `int`, and `int` is accepted where `float` is written).
_ACCEPTS: dict[str, tuple[type, ...]] = {
    "bool": (bool,),
    "int": (int,),
    "float": (int, float),
    "complex": (int, float, complex),
    "str": (str,),
    "bytes": (bytes,),
}


def argument_value(argument: CallArgument) -> object:
    """The Python value of an argument whose type the call site states."""
    if argument.kind == "lambda":
        return FUNCTION_VALUE
    if argument.kind == "class":
        return CLASS_VALUE
    if argument.kind not in LITERAL_KINDS:
        return UNKNOWN_VALUE
    if argument.kind == "null":
        return None
    if argument.kind == "concat":
        return SOME_TEXT
    return argument.value


def fits_builtin(value: object, name: str) -> bool | None:
    """A literal against a builtin class: by Python's own class of the value, with the
    typing specification's promotions (`int` where `float` is written)."""
    if name == "object":
        return True
    if value is FUNCTION_VALUE:
        return False
    if value is CLASS_VALUE:
        # A class is an instance of its metaclass, a `type`.
        return name == "type"
    if value is SOME_TEXT:
        value = ""
    accepted = _ACCEPTS.get(name)
    if accepted is not None:
        return isinstance(value, accepted)
    written = getattr(builtins, name, None)
    if isinstance(written, type):
        return isinstance(value, written)
    return None


def _no_base(actual: TypeRef, base: str) -> TypeRef | None:
    return None


def solve_type_variables(
    parameters: Sequence[TypeRef | None],
    arguments: Sequence[TypeRef | None],
    *,
    as_base: Callable[[TypeRef, str], TypeRef | None] = _no_base,
) -> Mapping[str, TypeRef]:
    """A function's own type variables, each the type of the argument whose parameter writes
    it, parameter and argument by position: the parameter itself (`x: _T`), a class of the
    argument's lookup order (`Iterable[_T]` for a `list[User]`, through `as_base`: the
    argument as that class of its order, its type parameters filled, else None), the class
    object (`type[_T]` given `type[C]`), or a callable's return (`Callable[..., _T]` given a
    function written `-> C`). A variable two arguments fill differently is left unfilled."""
    found: dict[str, TypeRef] = {}
    clashes: set[str] = set()
    for written, actual in zip(parameters, arguments, strict=False):
        if written is not None and actual is not None:
            _match(written, actual, found, clashes, _DEPTH, as_base)
    return {name: typed for name, typed in found.items() if name not in clashes}


def _match(
    written: TypeRef,
    actual: TypeRef,
    found: dict[str, TypeRef],
    clashes: set[str],
    depth: int,
    as_base: Callable[[TypeRef, str], TypeRef | None],
) -> None:
    if depth == 0 or actual.symbol in (ANY_TYPE, UNION_TYPE):
        return
    if not names_a_type(written.symbol):
        bare = actual.model_copy(update={"nullable": None, "nullable_resolution": None})
        if found.setdefault(written.symbol, bare) != bare:
            clashes.add(written.symbol)
        return
    if not written.arguments:
        return
    if written.symbol == actual.symbol == TYPE_OF_TYPE and len(written.arguments) == 1:
        # `type[_T]` given the class object `type[C]` is `_T = C` (the typing
        # specification); typeshed's `type` writes no parameter to read it through.
        if len(actual.arguments) == 1:
            _match(written.arguments[0], actual.arguments[0], found, clashes, depth - 1, as_base)
        return
    if written.symbol in CALLABLE_TYPES and actual.symbol in CALLABLE_TYPES:
        # `Callable[..., _T]` or `Callable[P, _T]` given a callable: `_T` is what calling it
        # gives, its last argument.
        if actual.arguments:
            _match(written.arguments[-1], actual.arguments[-1], found, clashes, depth - 1, as_base)
        return
    filled = as_base(actual, written.symbol)
    if filled is not None and len(filled.arguments) == len(written.arguments):
        for part, held in zip(written.arguments, filled.arguments, strict=True):
            _match(part, held, found, clashes, depth - 1, as_base)
