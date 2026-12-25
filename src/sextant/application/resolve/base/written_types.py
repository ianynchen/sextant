"""The written-type readers of the value walk (`values/`): what a type the code writes (a
return, a parameter, a field, the overloads of a type header) names, read by the scanner's rules
(`type_solving`) over what a `Code` holds and the type headers state (`declared_types.py`). Each
reads these alone, never the state of a walk (no memo, path, budget or depth of `Walk`)."""

import json
from collections.abc import Mapping, Sequence
from functools import lru_cache
from typing import Any

from sextant.application.resolve.base.argument_slots import (
    UNFILLED,
    UNPACKED_MAPPING,
    UNPACKED_SEQUENCE,
    parameter_slots,
)
from sextant.application.resolve.base.class_names import class_names
from sextant.application.resolve.base.declared_types import (
    GET,
    class_parameters,
    descriptor_tables,
    generic_bases,
    holds_no_none,
)
from sextant.application.resolve.base.dispatch import Dispatch
from sextant.application.resolve.base.value_index import (
    INIT,
    LITERAL,
    SYMBOL,
    UNRESOLVED,
    Answer,
    Code,
)
from sextant.domain.facts import CallArgument, TypeRef
from sextant.domain.symbols import (
    TYPE_OF_TYPE,
    bare_descriptor,
    dotted_package,
    is_type_descriptor,
    method_descriptor,
    root_package,
    simple_name,
)
from sextant.domain.type_solving import (
    AWAITABLES,
    CALLABLE_TYPE,
    UNKNOWN_VALUE,
    argument_value,
    bind_arguments,
    fits_builtin,
    solve_type_variables,
)

# The written types that name no one class (D00 §5a): a union's members are each a type,
# `Any` is every type, and `None` has no method.
_UNION = "typing/Union#"
_ANY = "typing/Any#"
_NONE = "builtins/None#"
# A return written `Self` (D00 §5a): the class the call was made through.
SELF = "Self"
# A type argument left open where the overloads Option A reads differ on it (`_agreed`): it
# names no class, as a type variable nothing fills does.
_OPEN = "?"


def substituted(
    written: Mapping[str, Any], mapping: Mapping[str, Mapping[str, Any]]
) -> Mapping[str, Any]:
    """`written` with each type variable in it, at its top or in its type arguments (a
    member of its union, the class of its `type[...]`, the element of an `Iterator[_T]`, A12),
    replaced by what `mapping` gives it; one `mapping` does not fill is left as it is."""
    symbol = str(written.get("symbol"))
    if not is_type_descriptor(symbol) and symbol in mapping:
        return mapping[symbol]
    held = written.get("arguments")
    if not held:
        return written
    filled = [substituted(m, mapping) if isinstance(m, Mapping) else m for m in held]
    # The same reference where nothing changed: `declared_classes_of` keeps its answer by it.
    if all(new is old for new, old in zip(filled, held, strict=True)):
        return written
    return {**written, "arguments": filled}


# What `await` runs on its operand (`is_awaitable`).
AWAIT = "__await__"
# The module of Python's builtin classes (`builtins/int#`).
_BUILTINS = "builtins"


@lru_cache(maxsize=4096)
def _parsed(text: str) -> Mapping[str, Any]:
    """A type argument as `Answer.arguments` holds it (JSON text), read back."""
    parsed: Mapping[str, Any] = json.loads(text)
    return parsed


def _fits(argument: CallArgument, parameter: Any) -> bool | None:
    """Whether an argument fits a parameter's written type, by the scanner's rule for a
    literal against a builtin class (`type_solving.fits_builtin`) and for `None` against a
    type that holds it (`None`, `X | None`); None where that rule cannot say (a protocol, a
    class it does not read, a value not written)."""
    symbol = parameter.get("symbol") if isinstance(parameter, Mapping) else None
    value = argument_value(argument)
    if value is None and isinstance(parameter, Mapping) and parameter.get("nullable"):
        return True
    if (
        value is UNKNOWN_VALUE
        or not isinstance(symbol, str)
        or not is_type_descriptor(symbol)
        or dotted_package(symbol) != _BUILTINS
    ):
        return None
    return fits_builtin(value, simple_name(symbol))


def _agreed(written: Sequence[Mapping[str, Any]]) -> list[Mapping[str, Any]]:
    """The type arguments every one of `written` (types of one class) agrees on, by position
    (Option A per position): an argument written the same in all, or, where all name one
    class, that class with the arguments they agree on; any other is `_OPEN`, an argument
    that names no class. None at all where they write different numbers of arguments."""
    lists = [list(one.get("arguments") or []) for one in written]
    if not lists or any(len(held) != len(lists[0]) for held in lists):
        return []
    agreed: list[Mapping[str, Any]] = []
    for position in zip(*lists, strict=True):
        first = position[0]
        symbols = {one.get("symbol") for one in position}
        if all(same_type(one, first) for one in position):
            agreed.append(first)
        elif len(symbols) == 1 and is_type_descriptor(str(first.get("symbol"))):
            agreed.append({"symbol": first.get("symbol"), "arguments": _agreed(position)})
        else:
            agreed.append({"symbol": _OPEN})
    return agreed


def same_type(one: Mapping[str, Any], other: Mapping[str, Any]) -> bool:
    """Whether two written types name the same type, type arguments and all."""
    if one.get("symbol") != other.get("symbol"):
        return False
    first, second = one.get("arguments") or [], other.get("arguments") or []
    return len(first) == len(second) and all(
        same_type(a, b) for a, b in zip(first, second, strict=True)
    )


def declared_classes(
    written: Mapping[str, Any],
    dispatch: Dispatch | None,
    packages: frozenset[str] = frozenset(),
) -> tuple[tuple[str, bool, tuple[str, ...]], ...]:
    """The classes a declared type reference (`TypeRef`, as a fact writes it) names: itself,
    or each member of a union, `None` aside, each with whether the value IS the class: a
    `type[X]`, kept as the scanner writes it (A11), so a call syntax makes on it reads the
    class object, and a plain `X` is an object of it; and with the type arguments written on
    it, as JSON text (A12, `Answer.arguments`). Empty where one names no class the
    workspace knows: `Any`, the root type every value is, a type variable, a type the file
    did not name, or a name no class of the module or type header carries (an alias another
    file assigns, `Logger = structlog.stdlib.BoundLogger`, is a field, not a class). A type of a
    package none of which was read (`packages` names those that were, where the reader has them:
    a library that is not installed) is the class it is written as: no code says otherwise."""
    if dispatch is None:
        return ()

    def members(one: Mapping[str, Any]) -> list[Mapping[str, Any]]:
        if one.get("symbol") != _UNION:
            return [one]
        return [m for m in one.get("arguments") or [] if isinstance(m, Mapping)]

    def given(one: Mapping[str, Any]) -> tuple[str, ...]:
        return tuple(
            json.dumps(argument, sort_keys=True)
            for argument in one.get("arguments") or []
            if isinstance(argument, Mapping)
        )

    named: list[tuple[str, bool, tuple[str, ...]]] = []
    for member in members(written):
        held = member.get("arguments") or []
        if member.get("symbol") == TYPE_OF_TYPE and len(held) == 1 and isinstance(held[0], Mapping):
            named.extend((str(one.get("symbol")), True, given(one)) for one in members(held[0]))
        else:
            named.append((str(member.get("symbol")), False, given(member)))
    named = [one for one in named if one[0] != _NONE]
    if not named or not all(
        is_type_descriptor(m)
        and m not in (_ANY, dispatch.root)
        and (
            m in dispatch.scanned
            or m in dispatch.headers
            or (bool(packages) and root_package(m) not in packages)
        )
        for m, _, _ in named
    ):
        return ()
    return tuple(dict.fromkeys(named))


def bound_owner(answer: Answer) -> str | None:
    """The type a receiver answer binds a call to (spec 2026-11-06 §3b): a `symbol` literal
    naming a TYPE — the class a value was built from, or the class itself — and nothing
    else. A symbol naming a member is no owner."""
    if answer.kind != LITERAL or answer.literal_kind != SYMBOL:
        return None
    named = str(answer.value)
    return named if is_type_descriptor(named) else None


class TypeReads:
    """What the types a module writes name. A fold of `Code`: it reads nothing a binding round
    changes, so its answers stay for as long as the `Code`. Every table of the type headers is
    empty for a JVM module, for which none is read (`CallRules.type_headers`)."""

    def __init__(self, code: Code) -> None:
        self._dispatch = code.dispatch
        self._sites = code.calls.sites
        self._edges = code.edges
        self._declared = code.declared
        workspace, headers = code.workspace, code.rules.type_headers
        tables = descriptor_tables(workspace) if headers else {}
        # Python's attribute lookup (task 9c re-review N1): each class that declares `__get__`,
        # a module class's or a header-read library class's, to what its `__get__` is written to
        # return and whether its constructor takes a callable; the module types, whose
        # attributes no descriptor reads; and each function's written return by `(owner, name)`,
        # a library class's off its type header too. Read by `bindings._through_descriptors`.
        self.descriptors: Mapping[str, tuple[Mapping[str, Any] | None, bool]] = tables.get(
            "descriptors", {}
        )
        self.module_types: frozenset[str] = tables.get("module_types", frozenset())
        self.function_returns: Mapping[tuple[str, str], Mapping[str, Any]] = tables.get(
            "function_returns", {}
        )
        # Each library method's overloads its type header lists, `(owner, name)`, as written:
        # each `(parameters, returns)`, the receiver taken, each parameter as the `method` symbol
        # fact writes it (`overload`, A12).
        self.header_overloads: Mapping[
            tuple[str, str], tuple[tuple[tuple[Any, ...], Mapping[str, Any] | None], ...]
        ] = tables.get("header_overloads", {})
        # Each method a library class's type header lists, `(owner, name)`, its body read or not:
        # a method the class defines, which a stated entry on an ancestor does not reach past
        # (`StatedValues._stated_on_ancestor`, OI-521).
        self.header_methods: frozenset[tuple[str, str]] = tables.get("header_methods", frozenset())
        # The library classes whose type header read their body (`methods` written, even empty):
        # what they declare is known, `__get__` among it (`plain_attribute`).
        self.header_bodies: frozenset[str] = tables.get("header_bodies", frozenset())
        # Each class's type parameters by name, in order (D00 §5a `type_parameters`), and its
        # written parents with their type arguments (`supertype`, `generic_interfaces`), by bare
        # class symbol: what a generic class's parameters are on a subclass
        # (`class ProductRepository(RepositoryBase[Product])`), across files (`_mapping`).
        self.class_parameters = class_parameters(workspace) if headers else {}
        self.generic_bases = generic_bases(workspace) if headers else {}
        # Which names another file imports are classes (`argument_type`).
        self._class_names = class_names(workspace) if headers else None
        # The packages of which any class was read (`declared_classes`).
        self._packages = (
            frozenset(map(root_package, {*self._dispatch.scanned, *self._dispatch.headers}))
            if headers and self._dispatch is not None
            else frozenset()
        )
        # `_mapping`'s answers, per class.
        self._mappings: dict[str, dict[str, dict[str, Mapping[str, Any]]] | None] = {}
        # `declared_classes_of`'s answers, by the written reference's identity (the reference kept
        # beside its answer, so an identity is never read for another).
        self._classes_of: dict[int, tuple[Any, tuple[tuple[str, bool, tuple[str, ...]], ...]]] = {}

    def argument_type(self, method: str, argument: Mapping[str, Any]) -> TypeRef | None:
        """The type of an argument of a call in `method` as it is written there, for filling the
        callee's own type variables (`solved`): an object constructed (`Session()`, also
        the static call that names another file's class, read as the construction it is); a
        class named, of the file itself (`class` kind) or imported from another (a read of that
        file's name, `class_names`), as the class object it is, `type[X]`
        (A11: `type[T]` given it fills `T` with `X`, and a plain `T` holds the class); a
        function, as the callable it is (`Callable[R]`,
        `R` its written return); a list or tuple display of objects of one class, as that
        container of it; a parameter or the result of a function of the module, as the type
        written for it. None for any other value."""
        kind, symbol = argument.get("kind"), argument.get("symbol")
        if kind == "field" and isinstance(symbol, str) and self._class_names is not None:
            symbol = self._class_names.named(bare_descriptor(symbol))
            kind = "class"
        if kind == "class" and isinstance(symbol, str) and is_type_descriptor(symbol):
            return TypeRef(symbol=TYPE_OF_TYPE, arguments=[TypeRef(symbol=symbol)])
        if kind == "instance" and isinstance(symbol, str) and is_type_descriptor(symbol):
            return TypeRef(symbol=symbol)
        source = argument.get("source")
        if kind == UNRESOLVED and source is not None:
            made = self._edges.producers.get((method, int(str(source))), ())
            row = self._sites.get((method, min(made))) if made else None
            if (
                row is not None
                and row["name"] == INIT
                and row.get("invoke_kind") == "special"
                and row.get("owner") is not None
            ):
                return TypeRef(symbol=str(row["owner"]))
            return None if row is None else self._function_return(row)
        if kind == "parameter" and argument.get("value") is not None:
            written = self._declared.declared_parameters.get((method, int(str(argument["value"]))))
            return None if written is None else TypeRef.model_validate(written)
        if kind == "lambda" and isinstance(symbol, str):
            returned = self._declared.declared_returns.get(bare_descriptor(symbol))
            if returned is None:
                return None
            return TypeRef(symbol=CALLABLE_TYPE, arguments=[TypeRef.model_validate(returned)])
        if kind == "array" and isinstance(symbol, str):
            held = {
                None if typed is None or typed.arguments else typed.symbol
                for typed in (self.argument_type(method, e) for e in argument.get("elements") or [])
            }
            if len(held) == 1 and None not in held:
                return TypeRef(symbol=symbol, arguments=[TypeRef(symbol=str(held.pop()))])
        return None

    def _function_return(self, row: Mapping[str, Any]) -> TypeRef | None:
        """The written return of the module's function the static call `row` names, where no
        decorator replaced the name."""
        owner, name = str(row.get("owner")), str(row["name"])
        if row.get("invoke_kind") != "static" or f"{owner}{name}." in self._declared.static_fields:
            return None
        written = self._declared.declared_returns.get(
            method_descriptor(owner, name, str(row["descriptor"]))
        )
        return None if written is None else TypeRef.model_validate(written)

    def receiver_arguments(self, row: Mapping[str, Any]) -> tuple[str, ...]:
        """The type arguments written on the parameter the call `row` is made on, as
        `Answer.arguments` holds them (`def f(repo: Repo[User])`: `repo.get()` gives a `User`),
        where its written class is the class the call names."""
        position = row.get("receiver_parameter")
        if position is None or row.get("receiver_field") is not None:
            return ()
        written = self._declared.declared_parameters.get((str(row["caller"]), int(str(position))))
        if written is None or written.get("symbol") != row.get("owner"):
            return ()
        return next((given for _, _, given in self.declared_classes_of(written)), ())

    def declared_classes_of(
        self, written: Mapping[str, Any]
    ) -> tuple[tuple[str, bool, tuple[str, ...]], ...]:
        """`declared_classes` over the module's dispatch, kept per written reference: the type
        reader asks it of one declaration on every path through it."""
        held = self._classes_of.get(id(written))
        if held is not None and held[0] is written:
            return held[1]
        found = declared_classes(written, self._dispatch, self._packages)
        self._classes_of[id(written)] = (written, found)
        return found

    def narrower_classes(
        self, answer: Answer, written: tuple[Answer, ...], *, subclasses: bool = True
    ) -> tuple[Answer, ...]:
        """The classes a written return names (`written`) where each is a strict subclass of
        the declared class `answer` names (unless `subclasses` is False), or that class with
        its type arguments where `answer` leaves them open (`list[T]` with `T` unfilled
        against a written `list[Model]`); empty where one is neither."""
        dispatch = self._dispatch
        held = bound_owner(answer)
        if dispatch is None or held is None:
            return ()
        below = set(dispatch.subtypes.get(held, ()))
        open_arguments = self._open_arguments(answer, dispatch)
        if not written or not all(
            one.class_object == answer.class_object
            and (
                (subclasses and bound_owner(one) in below)
                or (bound_owner(one) == held and open_arguments and bool(one.arguments))
            )
            for one in written
        ):
            return ()
        return written

    def leaves_open(self, answer: Answer) -> bool:
        """Whether `answer` is an object of a generic class whose type arguments it does not
        say (`Hub[T]`, `Hub` of `class Hub(Generic[T])`): another value may say them."""
        return (
            self._dispatch is not None
            and bool(self.class_parameters.get(bound_owner(answer) or ""))
            and self._open_arguments(answer, self._dispatch)
        )

    @staticmethod
    def _open_arguments(answer: Answer, dispatch: Dispatch) -> bool:
        # An argument is open where it names no class: a type variable, written bare (`T`) or,
        # imported from another module, as a symbol of it (`sqlalchemy/engine/_result_cy/_R#`).
        return not answer.arguments or any(
            not is_type_descriptor(named := str(_parsed(one).get("symbol")))
            or (named not in dispatch.scanned and named not in dispatch.headers)
            for one in answer.arguments
        )

    def admits_no_none(self, callee: str) -> bool:
        """Whether `callee` writes a return type that holds no `None` (not `X | None`)."""
        return holds_no_none(self._declared.declared_returns.get(bare_descriptor(callee)))

    def solved(
        self, written: Mapping[str, Any], row: Mapping[str, Any], callee: str
    ) -> Mapping[str, Any]:
        """`written`, the return `callee` declares, with the function's own type variables
        filled by the types of the call's arguments (A5, `type_solving`, the scanner's rule):
        `def first[T](xs: list[T]) -> T` called with `[Session()]` gives a `Session`. An
        argument's type is what it is written as here (`argument_type`)."""
        if is_type_descriptor(str(written.get("symbol"))) and not written.get("arguments"):
            return written
        parameters = self._declared.call_parameters.get(callee)
        arguments = row.get("arguments") or []
        if not parameters or not arguments:
            return written
        written_parameters: list[TypeRef] = []
        actual: list[TypeRef] = []
        for position, slot in enumerate(parameter_slots(arguments, parameters)):
            declared = self._declared.declared_parameters.get((callee, position))
            typed = (
                None
                if slot == UNFILLED
                else self.argument_type(str(row["caller"]), arguments[slot])
            )
            if declared is not None and typed is not None:
                written_parameters.append(TypeRef.model_validate(declared))
                actual.append(typed)
        solved = solve_type_variables(
            written_parameters, actual, as_base=lambda actual, base: self._as_base(actual, base)
        )
        if not solved:
            return written
        return substituted(
            written, {name: typed.model_dump(exclude_none=True) for name, typed in solved.items()}
        )

    def _as_base(self, actual: TypeRef, base: str) -> TypeRef | None:
        """`actual` as the class `base` of its lookup order, `base`'s type parameters filled
        through `actual`'s written parents (`_mapping`) and its own type arguments; None where
        `base` is not one of them or a parameter is left unfilled."""
        if actual.symbol == base:
            return actual
        mappings = self._mapping(actual.symbol)
        through = None if mappings is None else mappings.get(base)
        parameters = self.class_parameters.get(base, ())
        own_parameters = self.class_parameters.get(actual.symbol, ())
        if through is None or not parameters or len(own_parameters) != len(actual.arguments):
            return None
        own = {
            name: typed.model_dump(exclude_none=True)
            for name, typed in zip(own_parameters, actual.arguments, strict=True)
        }
        filled = [substituted(through[p], own) if p in through else None for p in parameters]
        if any(f is None for f in filled):
            return None
        return TypeRef(symbol=base, arguments=[TypeRef.model_validate(f) for f in filled])

    def mapped(
        self,
        written: Mapping[str, Any],
        owner: str,
        declaring: str | None,
        arguments: tuple[str, ...] = (),
        *,
        self_type: str | None = None,
    ) -> Mapping[str, Any] | None:
        """`written`, declared on `declaring`, as it reads on an `owner` (`Self` as
        `self_type`, where the object is of another class): each type variable
        of `declaring` replaced by what `owner`'s written parents give it (`_mapping`), and
        `owner`'s own type variables by the receiver's type `arguments` (A12: `dict[str,
        Client]` gives `dict`'s `_VT` `Client`, by position as `_mapping` gives a parent's, the
        first ones where fewer are written). None where two parents give one variable two
        types: no one answer."""
        own: dict[str, Mapping[str, Any]] = {SELF: {"symbol": self_type or owner}}
        given = {
            name: _parsed(text)
            for name, text in zip(self.class_parameters.get(owner, ()), arguments, strict=False)
        }
        if declaring is None or declaring == owner:
            return substituted(written, {**given, **own})
        mappings = self._mapping(owner)
        if mappings is None:
            return None
        through = {
            name: substituted(held, given) for name, held in (mappings.get(declaring) or {}).items()
        }
        return substituted(written, {**through, **own})

    def overload(self, listed: tuple[str, str], row: Mapping[str, Any]) -> Mapping[str, Any] | None:
        """What a library method written as overloads returns at this call: the overloads the
        call's arguments bind to and fit, by the scanner's rules (`type_solving.bind_arguments`:
        by place and by name, no parameter without a default left out; `fits_builtin`: the
        literal `0` is no `slice`), the first where every argument's fit is decided or all
        those left return one type; None where they leave several (A12). A `*` or `**`
        argument binds to no one parameter, so every overload is left (the scanner's rule):
        only one type every overload returns answers (`path.open(**kw)` is no
        `TextIOWrapper`)."""
        given = [
            CallArgument.model_validate(one)
            for one in row.get("arguments") or []
            if isinstance(one, Mapping)
        ]
        unpacked = any(
            argument.keyword in (UNPACKED_SEQUENCE, UNPACKED_MAPPING) for argument in given
        )
        matches: list[tuple[list[bool | None], Mapping[str, Any] | None]] = []
        for parameters, returns in self.header_overloads.get(listed, ()):
            if unpacked:
                matches.append(([None], returns))
                continue
            places = bind_arguments(
                [
                    (one.get("name"), one.get("kind"), bool(one.get("declares_default")))
                    for one in parameters
                ],
                given,
            )
            if places is None:
                continue
            fits = [
                _fits(given[position], parameters[at].get("type"))
                for position, at in places.items()
            ]
            if False not in fits:
                matches.append((fits, returns))
        if not matches:
            return None
        if all(fit is True for fit in matches[0][0]) or all(
            same_type(returns or {}, matches[0][1] or {}) for _, returns in matches
        ):
            return matches[0][1]
        return self._one_class([returns for _, returns in matches], bool(row.get("awaited")))

    def _one_class(
        self, returns: list[Mapping[str, Any] | None], awaited: bool = False
    ) -> Mapping[str, Any] | None:
        """The class every overload left returns, with the type arguments they agree on by
        position, and the same again inside an argument whose class they agree on; an argument
        they differ on is left open (`_OPEN`; `datetime.now(tz=tz)`: a `datetime[None]` or a
        `datetime[tzinfo]` is a `datetime[?]`; `ws_connect`'s `Manager[Response[Literal[True]]]`
        and `Manager[Response[bool]]` are a `Manager[Response[?]]`): each one is that class, and
        the class decides dispatch. None where two classes are left, a return is not a class,
        or the class is awaitable (`is_awaitable`) and the call is not `awaited`: an awaited one
        is read on by `awaited`, never answered as itself."""
        symbols = {(one or {}).get("symbol") for one in returns}
        if len(symbols) != 1 or any(one is None for one in returns):
            return None
        symbol = symbols.pop()
        if (
            not isinstance(symbol, str)
            or symbol == _UNION
            or not is_type_descriptor(symbol)
            or (awaitable := self.is_awaitable(symbol)) is None
            or (awaitable and not awaited)
        ):
            return None
        return {
            "symbol": symbol,
            "nullable": any(bool((one or {}).get("nullable")) for one in returns),
            "arguments": _agreed([one or {} for one in returns]),
        }

    def is_awaitable(self, owner: str) -> bool | None:
        """Whether `await` runs on an `owner`: a type of its lookup order is one of
        `type_solving.AWAITABLES` or lists or defines `__await__`; None where the order is not
        all read (a header with no body read, a parent not read). An awaitable class is never
        what an awaited call gives (`awaited`, U8), nor a one-class answer for a call that is
        not awaited (`_one_class`; fix round 5)."""
        dispatch = self._dispatch
        assert dispatch is not None
        order, unread = dispatch.order_through_headers(owner)
        if unread is not None or any(
            type_ not in self.header_bodies and type_ not in dispatch.scanned for type_ in order
        ):
            return None
        return any(
            type_ in AWAITABLES
            or (type_, AWAIT) in self.header_methods
            or AWAIT in dispatch.declared_names.get(type_, ())
            for type_ in order
        )

    def _mapping(self, owner: str) -> dict[str, dict[str, Mapping[str, Any]]] | None:
        """What each generic ancestor of `owner`'s type parameters are on an `owner`, by
        the typing specification: a written parent `RepositoryBase[Product]` gives
        `RepositoryBase`'s parameters its arguments by position, read through the mapping of
        the class that writes it, up every parent with type arguments. None where two paths
        give one class different arguments."""
        memo = self._mappings
        if owner in memo:
            return memo[owner]
        found: dict[str, dict[str, Mapping[str, Any]]] = {owner: {}}
        pending = [owner]
        conflict = False
        while pending and not conflict:
            current = pending.pop(0)
            for base in self.generic_bases.get(current, ()):
                parent = bare_descriptor(str(base.get("symbol")))
                parameters = self.class_parameters.get(parent, ())
                arguments = [
                    substituted(a, found[current])
                    for a in base.get("arguments") or []
                    if isinstance(a, Mapping)
                ]
                if not parameters or len(parameters) != len(arguments):
                    continue
                given = dict(zip(parameters, arguments, strict=True))
                if parent in found and found[parent] != given:
                    conflict = True
                    break
                if parent not in found:
                    found[parent] = given
                    pending.append(parent)
        memo[owner] = None if conflict else found
        return memo[owner]

    def descriptor_of(self, held: str) -> tuple[Mapping[str, Any] | None, bool] | None:
        """The `__get__` of `held`'s nearest ancestor declaring one (`held` first), None where
        none does."""
        declaring = self._declares_get(held)
        return None if declaring is None else self.descriptors[declaring]

    def object_read(
        self, held: str, arguments: tuple[str, ...], reader: str
    ) -> tuple[tuple[str, bool, tuple[str, ...]], ...]:
        """The classes a read of an attribute declared `held` gives on an object of the class
        `reader`: what `held`'s `__get__` overloads (its type header's) state for one, the first
        whose `instance` a `reader` is, its type variables filled by `held`'s type `arguments`
        (Python's lookup: `Link[C, C]` read on an `Order` is a `C`). Empty where which one runs
        is not known, or it names no class."""
        declaring = self._declares_get(held)
        dispatch = self._dispatch
        if declaring is None or dispatch is None:
            return ()
        order, unread = dispatch.order_through_headers(reader)
        for parameters, returns in self.header_overloads.get((declaring, GET), ()):
            instance = (parameters[0].get("type") or {}) if parameters else {}
            symbol = instance.get("symbol")
            if symbol == _NONE:
                continue
            if symbol not in (_ANY, dispatch.root, *order):
                if unread is not None or not is_type_descriptor(str(symbol)):
                    return ()
                continue
            given = None if returns is None else self.mapped(returns, held, declaring, arguments)
            return () if given is None else declared_classes(given, dispatch, self._packages)
        return ()

    def _declares_get(self, held: str) -> str | None:
        dispatch = self._dispatch
        seen: set[str] = set()
        pending = [held]
        while pending:
            current = pending.pop(0)
            if current in seen:
                continue
            seen.add(current)
            if current in self.descriptors:
                return current
            if dispatch is not None:
                pending.extend(parent for parent, _, _ in dispatch.ancestors.get(current, []))
        return None

    def plain_attribute(self, declared: str) -> bool:
        """Whether reading an attribute declared `declared` gives a `declared`, by the
        scanner's rule on a direct read (`WrittenReturns._is_descriptor`): every type of its lookup
        order, placed through the type headers, had what it declares read (a class of the
        module, or a library class whose header read its body), and none defines `__get__`.
        A descriptor's read runs `__get__` (SQLAlchemy's `Mapped[T]` gives a `T`), and a type
        whose body is not read may be one."""
        dispatch = self._dispatch
        if dispatch is None:
            return False
        order, unread = dispatch.order_through_headers(declared)
        if unread is not None:
            return False
        return all(
            (type_ in dispatch.scanned or type_ in self.header_bodies)
            and GET not in dispatch.declared_names.get(type_, ())
            and (type_, GET) not in self.header_methods
            for type_ in order
        )
