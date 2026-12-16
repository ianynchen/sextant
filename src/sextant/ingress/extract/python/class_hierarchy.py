"""Orders a generic class's bases and fills their type parameters.

Its written bases map the type arguments of a type written for it on to theirs (`class
Users(list[User])`): `substitute` and `Hierarchy`, the typing specification's rules for
generic classes, read by the scanner to type what a library method returns (OI-324).
"""

from collections.abc import Callable, Container, Mapping
from dataclasses import dataclass

from sextant.domain.facts import TypeRef
from sextant.domain.symbols import names_a_type
from sextant.ingress.extract.python.type_refs import NONE, TUPLE, UNION, known, union_of

PYTHON_OBJECT = "builtins/object#"


@dataclass(frozen=True)
class ClassShape:
    """What a class's written definition says of its type parameters and methods:
    `parameters` in order, its `bases` written in those parameters (None where one is not
    read, so its lookup order is not known), the names its body defines, and which of
    them are methods."""

    parameters: tuple[str, ...]
    bases: tuple[TypeRef, ...] | None
    members: frozenset[str]
    methods: frozenset[str] = frozenset()
    # The metaclass the class statement writes (`class Enum(metaclass=EnumMeta)`), by its
    # symbol; None where none is written. A base's is the class's too (`metaclass_of`).
    metaclass: str | None = None
    # The members read by running a getter (`@property`, `cached_property`): the read of one
    # is what the getter returns, never the function.
    properties: frozenset[str] = frozenset()


def is_variable(written: TypeRef) -> bool:
    return not names_a_type(written.symbol)


def substitute(written: TypeRef, mapping: Mapping[str, TypeRef]) -> TypeRef | None:
    """`written` with each type variable replaced, at once, by the type `mapping` gives it.
    None where a type variable is left at the top or in a union: what it is depends on
    more than is known. An argument left unfilled drops every argument, as an erased type
    does (`_subscript`)."""
    if is_variable(written):
        found = mapping.get(written.symbol)
        if found is None:
            return None
        return union_of([found, known(NONE, nullable=True)]) if written.nullable else found
    if written.symbol == UNION:
        members: list[TypeRef | None] = []
        for member in written.arguments:
            filled = substitute(member, mapping)
            if filled is not None and filled.symbol == UNION:
                members += filled.arguments
                if filled.nullable:
                    members.append(known(NONE, nullable=True))
            else:
                members.append(filled)
        if written.nullable:
            members.append(known(NONE, nullable=True))
        return union_of(members)
    if not written.arguments:
        return written
    arguments = [substitute(argument, mapping) for argument in written.arguments]
    if any(argument is None for argument in arguments):
        return written.model_copy(update={"arguments": []})
    if all(new is old for new, old in zip(arguments, written.arguments, strict=True)):
        return written
    return written.model_copy(update={"arguments": arguments})


def parameter_mapping(instance: TypeRef, shape: ClassShape) -> dict[str, TypeRef]:
    """What a type written for a class gives each of its type parameters: its arguments by
    position. A tuple is the typing specification's own case: `tuple[A, B]` is a sequence of
    `A | B`. Fewer arguments than parameters fill the first ones: the rest take their
    defaults (PEP 696, `_lru_cache_wrapper[_T]` of `Generic[_T_co, _CacheArgT_contra =
    Hashable]`), which are not read, so they stay unfilled. More fill none, and so does none
    (a bare `list` is `list[Any]`)."""
    arguments = list(instance.arguments)
    if 0 < len(arguments) <= len(shape.parameters):
        return dict(zip(shape.parameters, arguments, strict=False))
    if instance.symbol == TUPLE and len(shape.parameters) == 1 and arguments:
        joined = union_of(list(arguments))
        return {} if joined is None else {shape.parameters[0]: joined}
    return {}


class Hierarchy:
    """Each class's lookup order, C3 linearization as Python's own (the resolver's `c3`
    rule, spec §3b), each entry the class as the first one's type parameters fill it:
    `list` is `list[_T]`, `MutableSequence[_T]`, ..., `Iterable[_T]`, `object`. Worked out
    once per class (GUIDELINES §8.7); None where a class or a base is not read."""

    def __init__(
        self,
        shape_of: Callable[[str], ClassShape | None],
        shared: "Hierarchy | None" = None,
        own: Container[str] = frozenset(),
    ) -> None:
        self.shape_of = shape_of
        self._orders: dict[str, list[TypeRef] | None] = {}
        # Where a class not in `own` is ordered: the libraries' orders, worked out once for
        # the whole scan, not once per file.
        self._shared = shared
        self._own = own

    def order(self, symbol: str) -> list[TypeRef] | None:
        if self._shared is not None and symbol not in self._own:
            return self._shared.order(symbol)
        if symbol in self._orders:
            return self._orders[symbol]
        # A class being worked out names itself through its bases: no order.
        self._orders[symbol] = None
        self._orders[symbol] = self._linear(symbol)
        return self._orders[symbol]

    def _linear(self, symbol: str) -> list[TypeRef] | None:
        shape = self.shape_of(symbol)
        if shape is None or shape.bases is None:
            return None
        own = TypeRef(symbol=symbol, arguments=[TypeRef(symbol=p) for p in shape.parameters])
        bases = list(shape.bases) or (
            [] if symbol == PYTHON_OBJECT else [TypeRef(symbol=PYTHON_OBJECT)]
        )
        sequences: list[list[TypeRef]] = []
        for base in bases:
            order = self.order(base.symbol)
            base_shape = self.shape_of(base.symbol)
            if order is None or base_shape is None:
                return None
            mapping = parameter_mapping(base, base_shape)
            entries = [substitute(entry, mapping) for entry in order]
            sequences.append([entry for entry in entries if entry is not None])
        sequences.append(bases)
        merged = _c3(sequences)
        return None if merged is None else [own, *merged]


def _c3(sequences: list[list[TypeRef]]) -> list[TypeRef] | None:
    """C3's merge, by class: None where the classes cannot be ordered (Python refuses such
    a class)."""
    pending = [list(sequence) for sequence in sequences if sequence]
    merged: list[TypeRef] = []
    while pending:
        for sequence in pending:
            head = sequence[0].symbol
            if not any(head in [t.symbol for t in other[1:]] for other in pending):
                break
        else:
            return None
        merged.append(sequence[0])
        pending = [[t for t in other if t.symbol != head] for other in pending]
        pending = [other for other in pending if other]
    return merged
