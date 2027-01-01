"""Orders a generic class's bases and fills their type parameters.

Its written bases map the type arguments of a type written for it on to theirs (`class
Users(list[User])`): `substitute` and `Hierarchy`, the typing specification's rules for
generic classes, read by the scanner to type what a library method returns (OI-324).
"""

from collections.abc import Callable, Container, Iterable, Mapping
from dataclasses import dataclass

from sextant.domain.facts import TypeRef
from sextant.domain.symbols import names_a_type
from sextant.domain.type_solving import CALLABLE_TYPES
from sextant.ingress.extract.python.type_refs import (
    ANY,
    NONE,
    TUPLE,
    UNION,
    as_argument,
    known,
    one_class,
    union_of,
)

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
    # The written default of each of `parameters` (PEP 696), None where it writes none.
    defaults: tuple[TypeRef | None, ...] = ()
    # Whether the statement writes `Protocol` as a base: any class with its methods fits it.
    protocol: bool = False
    # The written limit of each of `parameters` (`T: Item`, `TypeVar("T", bound=Item)`).
    limits: tuple[TypeRef | None, ...] = ()


def is_variable(written: TypeRef) -> bool:
    return not names_a_type(written.symbol)


def variables(types: Iterable[TypeRef]) -> list[str]:
    """The type variables `types` name, each once, in the order they appear."""
    found: list[str] = []
    for written in types:
        found += [written.symbol] if is_variable(written) else variables(written.arguments)
    return list(dict.fromkeys(found))


@dataclass(frozen=True)
class Alias:
    """The type `typed` a name is written to be. `parameters` are the type variables its own
    statement declares, in order (`type Pair[K, V] = dict[V, K]`), None where it declares none
    (`Lists = list[T]`, a class)."""

    typed: TypeRef
    parameters: tuple[str, ...] | None = None

    def given(self, arguments: list[TypeRef]) -> TypeRef:
        """The type where the name is written with `arguments`: they fill the declared
        parameters, else the type variables in the order they appear (`Lists[One]`), and one
        with no argument is `Any` (the typing specification's generic aliases). A type with no
        variable that writes no arguments either (`Store = dict`) takes them itself."""
        free = variables([self.typed])
        if not free:
            plain = arguments and self.parameters is None and not self.typed.arguments
            return self.typed.model_copy(update={"arguments": arguments}) if plain else self.typed
        listed = free if self.parameters is None else self.parameters
        unknown = {name: TypeRef(symbol=ANY) for name in free}
        given = dict(zip(listed, arguments, strict=False))
        return substitute(self.typed, unknown | given) or self.typed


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
    if written.symbol in CALLABLE_TYPES:
        # Of its parameters and what calling it gives, one left unfilled says nothing of the
        # others. A callable that lists no parameters is what it gives alone.
        listed = len(arguments) > 1
        arguments = [one or TypeRef(symbol=ANY) if listed else one for one in arguments]
    if any(argument is None for argument in arguments):
        return written.model_copy(update={"arguments": []})
    arguments = [None if one is None else as_argument(one) for one in arguments]
    if all(new is old for new, old in zip(arguments, written.arguments, strict=True)):
        return written
    return written.model_copy(update={"arguments": arguments})


def fill_known(written: TypeRef, mapping: Mapping[str, TypeRef]) -> TypeRef:
    """`written` with each type argument `mapping` gives filled, the others the open variables
    they are written as."""
    kept = {one.symbol: one for one in written.arguments if is_variable(one)}
    return written if is_variable(written) else substitute(written, {**kept, **mapping}) or written


def parameter_mapping(instance: TypeRef, shape: ClassShape) -> dict[str, TypeRef]:
    """What a type written for a class gives each of its type parameters: its arguments by
    position. A tuple is the typing specification's own case: `tuple[A, B]` is a sequence of
    `A | B`. Fewer arguments than parameters fill the first ones: the rest take their written
    defaults (PEP 696, `Generator[Y]` is `Generator[Y, None, None]`), which may name the
    parameters before them; one with none stays unfilled. More fill none, and so does none
    (a bare `list` is `list[Any]`)."""
    arguments = list(instance.arguments)
    if 0 < len(arguments) <= len(shape.parameters):
        given = dict(zip(shape.parameters, arguments, strict=False))
        for parameter, default in zip(shape.parameters, shape.defaults, strict=False):
            if parameter not in given and default is not None:
                filled = substitute(default, given)
                if filled is not None:
                    given[parameter] = filled
        return given
    if instance.symbol == TUPLE and len(shape.parameters) == 1 and arguments:
        joined = union_of([*one_class(arguments)])
        return {} if joined is None else {shape.parameters[0]: joined}
    return {}


def completed(written: TypeRef, shape_of: Callable[[str], ClassShape | None]) -> TypeRef:
    """`written` with each type argument it leaves out that has a written default (PEP 696):
    `Generator[Y]` is `Generator[Y, None, None]`. The facts hold a type this way, so what reads
    them fills a class's parameters by position alone."""
    if not written.arguments:
        return written
    arguments = [completed(argument, shape_of) for argument in written.arguments]
    shape = shape_of(written.symbol) if names_a_type(written.symbol) else None
    if shape is not None and any(shape.defaults[len(arguments) :]):
        given = parameter_mapping(written.model_copy(update={"arguments": arguments}), shape)
        for parameter in shape.parameters[len(arguments) :]:
            if parameter not in given:
                break
            arguments.append(given[parameter])
    return written.model_copy(update={"arguments": arguments})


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

    def metaclass(self, symbol: str) -> str | None:
        """The metaclass the class or the first class of its lookup order that writes one
        writes; None where none does."""
        return next(
            (
                shape.metaclass
                for entry in [TypeRef(symbol=symbol), *(self.order(symbol) or [])]
                if (shape := self.shape_of(entry.symbol)) is not None
                and shape.metaclass is not None
            ),
            None,
        )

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
