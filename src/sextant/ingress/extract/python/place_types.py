"""Gives the type written for the place an expression is put in.

A `lambda` writes no type for its parameters: the place that takes it does
(`value_fn: Callable[[Data], str]` given `lambda data: ...`). A place is a parameter of what is
called, a field a class's generated constructor takes by name, or a name, a default or a return
written with a type.
`expect` hands a place's type on to the parts of the value written there (a tuple's items, a
dict's values, the arms of a condition), down to each `lambda` and to each construction, whose
type arguments it states (`tuple[Desc[Data], ...]` given `(Desc(...),)`).
"""

import ast
from collections.abc import Mapping, Sequence

from sextant.domain.facts import CallArgument, Parameter, TypeRef
from sextant.domain.symbols import PY_SIGNATURE, member_type, method_descriptor
from sextant.domain.type_solving import CALLABLE_TYPES, bind_arguments, solve_type_variables
from sextant.ingress.extract.python.calls import (
    INIT,
    UNPACKED_KEYWORDS,
    UNPACKED_POSITIONAL,
    Callee,
)
from sextant.ingress.extract.python.class_hierarchy import (
    PYTHON_OBJECT,
    parameter_mapping,
    substitute,
)
from sextant.ingress.extract.python.frames import Scope
from sextant.ingress.extract.python.reading import FileState
from sextant.ingress.extract.python.type_refs import UNION
from sextant.ingress.extract.python.typing_rules import SELF, type_ref
from sextant.ingress.extract.python.written_attributes import WrittenAttributes
from sextant.ingress.extract.python.written_returns import WrittenReturns, members

_CONSTRUCTORS = ("__new__", "__init__")


def takes_a_type(node: ast.expr) -> bool:
    """Whether a `lambda` with parameters is in the value `node` where its place's type reaches."""
    return any(
        isinstance(one, ast.Lambda) and bool(one.args.posonlyargs or one.args.args)
        for one in ast.walk(node)
    )


def expect(node: ast.expr, typed: TypeRef | None, into: dict[int, TypeRef]) -> None:
    """Write to `into`, by node id, the type each `lambda` and each call in the value `node` is
    expected to be where `node`'s place is written `typed`."""
    if typed is None:
        return
    if isinstance(node, ast.Lambda | ast.Call):
        into[id(node)] = typed
    elif isinstance(node, ast.IfExp):
        expect(node.body, typed, into)
        expect(node.orelse, typed, into)
    elif isinstance(node, ast.BoolOp):
        for value in node.values:
            expect(value, typed, into)
    elif isinstance(node, ast.Dict | ast.DictComp):
        held = _only([one.arguments for one in _members(typed) if len(one.arguments) == 2])
        for value in node.values if isinstance(node, ast.Dict) else [node.value]:
            expect(value, None if held is None else held[1], into)
    elif isinstance(node, ast.List | ast.Set | ast.Tuple):
        held = _only([one.arguments for one in _members(typed) if one.arguments])
        if held is not None and len(held) in (1, len(node.elts)):
            for at, element in enumerate(node.elts):
                expect(element, held[at] if len(held) > 1 else held[0], into)
    elif isinstance(node, ast.ListComp | ast.SetComp | ast.GeneratorExp):
        held = _only([one.arguments for one in _members(typed) if len(one.arguments) == 1])
        expect(node.elt, None if held is None else held[0], into)


def listed_parameters(typed: TypeRef | None) -> list[TypeRef]:
    """The parameter types of the one callable `typed` is (`Callable[[A, B], R]`, or that or
    `None`); empty where it lists none."""
    held = _only([one for one in _members(typed) if one.symbol in CALLABLE_TYPES])
    return [] if held is None else held.arguments[:-1]


class PlaceTypes:
    """Reads the type written for each place a call puts an argument in."""

    def __init__(
        self, state: FileState, returns: WrittenReturns, attributes: WrittenAttributes
    ) -> None:
        self._state = state
        self._returns = returns
        self._attributes = attributes

    def of_arguments(
        self,
        node: ast.Call,
        callee: Callee,
        arguments: Sequence[CallArgument],
        types: Sequence[TypeRef | None],
        scope: Scope,
    ) -> Mapping[int, TypeRef]:
        """The type written for the parameter or the field each argument of the call `node`
        fills, by the argument's position; the call's other arguments and its receiver fill the
        type variables in it. An argument whose place this file cannot name has none."""
        made = self._made(node, callee, scope)
        if made is not None:
            return self._of_constructor(made, arguments, types)
        owner, name = callee.target.owner, callee.target.name
        if name is None:
            return {}
        if callee.invoke_kind == "static" and owner is not None:
            own = self._own_parameters(method_descriptor(owner, name, PY_SIGNATURE))
            if own:
                return self._bound(own, arguments, types, {})
        receiver = callee.typed
        if receiver is None or (owner is not None and receiver.symbol != owner):
            receiver = None if owner is None else TypeRef(symbol=owner)
        if receiver is None or receiver.symbol == UNION:
            return {}
        return self._of_method(receiver, (name,), arguments, types)

    def _made(self, node: ast.Call, callee: Callee, scope: Scope) -> TypeRef | None:
        """The object the call constructs, with the type arguments the call itself
        (`Desc[Data](...)`), or else the place the object is put in, states; None for a call
        that constructs none."""
        if isinstance(node.func, ast.Subscript):
            typed = type_ref(node.func, scope.types)
            known = typed is not None and self._shape_known(typed.symbol)
            return typed if known else None
        owner, name = callee.target.owner, callee.target.name
        if owner is None or name is None:
            return None
        if name == INIT:
            symbol = owner
        elif callee.invoke_kind == "static":
            named = member_type(owner, name)
            if named is None or not self._shape_known(named):
                return None
            symbol = named
        else:
            return None
        if callee.typed is not None and callee.invoke_kind == "special":
            # `super().__init__(...)`: the parent as the calling class writes it.
            order = self._state.hierarchy.order(callee.typed.symbol) or ()
            return next((one for one in order if one.symbol == symbol), TypeRef(symbol=symbol))
        placed = _members(self._state.expected.get(id(node)))
        return next((one for one in placed if one.symbol == symbol), TypeRef(symbol=symbol))

    def _shape_known(self, symbol: str) -> bool:
        return self._state.hierarchy.shape_of(symbol) is not None

    def _of_constructor(
        self, made: TypeRef, arguments: Sequence[CallArgument], types: Sequence[TypeRef | None]
    ) -> Mapping[int, TypeRef]:
        """The places of a construction: the parameters of the `__init__` the project writes,
        else the declared field each keyword names (a dataclass's or a model's generated
        constructor), else a library constructor's parameters."""
        order = self._state.hierarchy.order(made.symbol) or [made]
        writes = next(
            (
                entry.symbol
                for entry in order
                if entry.symbol != PYTHON_OBJECT
                and "__init__" in members(self._state.hierarchy.shape_of(entry.symbol))
            ),
            None,
        )
        if writes is not None and self._returns.project_shape(writes) is not None:
            return self._of_method(made, ("__init__",), arguments, types)
        found = {
            at: typed
            for at, argument in enumerate(arguments)
            if argument.keyword not in (None, UNPACKED_POSITIONAL, UNPACKED_KEYWORDS)
            and (typed := self._field(made, str(argument.keyword))) is not None
        }
        return found or self._of_method(made, _CONSTRUCTORS, arguments, types)

    def _field(self, made: TypeRef, name: str) -> TypeRef | None:
        if self._returns.project_shape(made.symbol) is not None:
            found = self._attributes.written_on(made, name)
        else:
            libraries = self._state.context.index.libraries
            found = None if libraries is None else libraries.attribute_type(made, name)
        return None if found is None else found[1]

    def _of_method(
        self,
        receiver: TypeRef,
        names: tuple[str, ...],
        arguments: Sequence[CallArgument],
        types: Sequence[TypeRef | None],
    ) -> Mapping[int, TypeRef]:
        """The places of a call of the first of `names` that a class of the receiver's lookup
        order defines, or of the library module's function."""
        hierarchy, libraries = self._state.hierarchy, self._state.context.index.libraries
        shape = hierarchy.shape_of(receiver.symbol)
        given = {} if shape is None else parameter_mapping(receiver, shape)
        for entry in hierarchy.order(receiver.symbol) or [receiver]:
            held = members(hierarchy.shape_of(entry.symbol))
            name = names[0] if shape is None else next((n for n in names if n in held), None)
            if name is None or entry.symbol == PYTHON_OBJECT:
                continue
            instance = substitute(entry, given) or TypeRef(symbol=entry.symbol)
            defining = self._returns.project_shape(entry.symbol)
            if defining is not None:
                written = INIT if name == "__init__" else name
                own = self._own_parameters(method_descriptor(entry.symbol, written, PY_SIGNATURE))
                filled = {**parameter_mapping(instance, defining), SELF: receiver}
                return self._bound(own, arguments, types, filled)
            if libraries is None:
                return {}
            return _agreed(
                libraries.place_types(
                    entry.symbol, name, arguments, types, receiver=instance, self_type=receiver
                )
            )
        return {}

    def _own_parameters(self, descriptor: str) -> Sequence[Sequence[Parameter]]:
        """The parameters of each `def` of the module that `descriptor` names."""
        headers = self._state.context.index.headers
        own = self._state.own_parameters().get(descriptor)
        if own is None and headers is not None:
            own = headers.parameters(descriptor)
        return own or ()

    def _bound(
        self,
        written: Sequence[Sequence[Parameter]],
        arguments: Sequence[CallArgument],
        types: Sequence[TypeRef | None],
        given: Mapping[str, TypeRef],
    ) -> Mapping[int, TypeRef]:
        """The places of a call of a `def` of the module: of each of its overloads the
        arguments fit, where they agree."""
        found: list[dict[int, TypeRef]] = []
        for parameters in written:
            bound = _bound_by_place(parameters, arguments)
            if bound is None:
                continue
            places = {at: parameters[to].type for at, to in bound.items()}
            solved = solve_type_variables(
                list(places.values()),
                [types[at] if at < len(types) else None for at in places],
                as_base=self._as_base,
            )
            filled = {at: substitute(one, {**solved, **given}) for at, one in places.items()}
            found.append({at: one for at, one in filled.items() if one is not None})
        return _agreed(found)

    def _as_base(self, actual: TypeRef, base: str) -> TypeRef | None:
        """`actual` as the class `base` of its lookup order."""
        shape = self._state.hierarchy.shape_of(actual.symbol)
        order = self._state.hierarchy.order(actual.symbol)
        entry = next((one for one in order or () if one.symbol == base), None)
        if shape is None or entry is None:
            return None
        return substitute(entry, parameter_mapping(actual, shape))


def _bound_by_place(
    parameters: Sequence[Parameter], arguments: Sequence[CallArgument]
) -> dict[int, int] | None:
    """`bind_arguments` for a call that may unpack: which parameters an unpacked argument
    fills is not known, so none is taken for left out, and a positional argument after one
    unpacked has no known place."""
    known: list[int] = []
    unpacked = False
    for at, argument in enumerate(arguments):
        unpacked = unpacked or argument.keyword == UNPACKED_POSITIONAL
        if argument.keyword == UNPACKED_KEYWORDS or (argument.keyword is None and unpacked):
            continue
        if argument.keyword != UNPACKED_POSITIONAL:
            known.append(at)
    bound = bind_arguments(
        [(one.name, one.kind, True) for one in parameters], [arguments[at] for at in known]
    )
    if bound is None:
        return None
    # `*many: C` and `**named: C` state the type of each argument they gather, as any does.
    return {known[at]: to for at, to in bound.items()}


def _agreed(several: Sequence[Mapping[int, TypeRef]]) -> dict[int, TypeRef]:
    """Each place's type where every overload in reach gives it the same one; callables are the
    same where their parameters are."""
    found: dict[int, TypeRef] = {}
    for at in {at for one in several for at in one}:
        written = [one[at] for one in several if at in one]
        same = [listed_parameters(one) or one for one in written]
        if all(one == same[0] for one in same):
            found[at] = written[0]
    return found


def _members(typed: TypeRef | None) -> list[TypeRef]:
    if typed is None:
        return []
    return list(typed.arguments) if typed.symbol == UNION else [typed]


def _only[T](several: list[T]) -> T | None:
    return several[0] if len(several) == 1 else None
