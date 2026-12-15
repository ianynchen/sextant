"""Models a generic class: its type parameters, its lookup order.

A generic class's type parameters (`class C[T]`, `Generic[T]`, else the type variables of
its written bases in order) take the type arguments of a type written for it, and its
written bases map them on to theirs (`class Users(list[User])`): `substitute` and
`Hierarchy`, the typing specification's rules for generic classes, read by the scanner to
type what a library method returns (OI-324).
"""

import ast
from collections.abc import Callable, Container, Mapping
from dataclasses import dataclass

from sextant.domain.facts import TypeRef
from sextant.domain.symbols import names_a_type
from sextant.ingress.extract.python.imports import is_typing
from sextant.ingress.extract.python.typing_rules import (
    NONE,
    TUPLE,
    UNION,
    TypeScope,
    known,
    type_parameter_name,
    type_ref,
    union_of,
)

OBJECT = "builtins/object#"
# The forms whose type arguments are a class's own type parameters, and nothing else.
_PARAMETER_FORMS = ("Generic", "Protocol")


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


# The decorator names of a property (by the name written, as
# `library_attributes._written_attribute`).
PROPERTIES = frozenset({"property", "cached_property"})


def is_property(node: ast.FunctionDef | ast.AsyncFunctionDef) -> bool:
    """Whether a `def` is decorated as a property, by the name the decorator writes."""
    return any(
        (d.attr if isinstance(d, ast.Attribute) else getattr(d, "id", None)) in PROPERTIES
        for d in node.decorator_list
    )


def class_shape(node: ast.ClassDef, scope: TypeScope, body: list[ast.stmt]) -> ClassShape:
    """A class's shape, by the typing specification: the PEP 695 parameters; else those
    `Generic[...]` or `Protocol[...]` lists; else every type variable of its written bases,
    in the order they appear. `Generic` and `Protocol` add no methods and are not bases
    here; a base this file does not name leaves the bases unread."""
    generic = scope.with_type_parameters(node.type_params)
    listed: list[str] | None = (
        [type_parameter_name(p) for p in node.type_params] if node.type_params else None
    )
    bases: list[TypeRef] | None = []
    for base in node.bases:
        head = base.value if isinstance(base, ast.Subscript) else base
        targets = generic.lookup(head) if isinstance(head, ast.Name | ast.Attribute) else ()
        if len(targets) == 1 and any(is_typing(targets[0], f) for f in _PARAMETER_FORMS):
            if listed is None and isinstance(base, ast.Subscript):
                written = base.slice.elts if isinstance(base.slice, ast.Tuple) else [base.slice]
                found = [type_ref(part, generic) for part in written]
                listed = [t.symbol for t in found if t is not None and _is_variable(t)]
            continue
        named = type_ref(base, generic)
        if named is None or not names_a_type(named.symbol) or bases is None:
            bases = None
            continue
        bases.append(named)
    if listed is None:
        listed = list(dict.fromkeys(_variables(bases or [])))
    methods = frozenset(
        n.name for n in body if isinstance(n, ast.FunctionDef | ast.AsyncFunctionDef)
    )
    properties = frozenset(
        n.name
        for n in body
        if isinstance(n, ast.FunctionDef | ast.AsyncFunctionDef) and is_property(n)
    )
    held = None if bases is None else tuple(bases)
    metaclass = next(
        (
            written.symbol
            for keyword in node.keywords
            if keyword.arg == "metaclass"
            for written in [type_ref(keyword.value, generic)]
            if written is not None and names_a_type(written.symbol)
        ),
        None,
    )
    return ClassShape(tuple(listed), held, class_members(body), methods, metaclass, properties)


def class_members(body: list[ast.stmt]) -> frozenset[str]:
    """The names a class body defines: its methods and its assigned attributes."""
    names: set[str] = set()
    for node in body:
        if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef):
            names.add(node.name)
        elif isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
            names.add(node.target.id)
        elif isinstance(node, ast.Assign):
            names.update(t.id for t in node.targets if isinstance(t, ast.Name))
    return frozenset(names)


def _variables(types: list[TypeRef]) -> list[str]:
    found: list[str] = []
    for written in types:
        if _is_variable(written):
            found.append(written.symbol)
        found += _variables(list(written.arguments))
    return found


def _is_variable(written: TypeRef) -> bool:
    return not names_a_type(written.symbol)


def substitute(written: TypeRef, mapping: Mapping[str, TypeRef]) -> TypeRef | None:
    """`written` with each type variable replaced, at once, by the type `mapping` gives it.
    None where a type variable is left at the top or in a union: what it is depends on
    more than is known. An argument left unfilled drops every argument, as an erased type
    does (`_subscript`)."""
    if _is_variable(written):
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
        bases = list(shape.bases) or ([] if symbol == OBJECT else [TypeRef(symbol=OBJECT)])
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
