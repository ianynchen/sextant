"""The written-type readers of the value walk (`values/`): what a type the code writes (a
return, a parameter, a field, the overloads of a type header) names, read over a `ValueIndex` by
the scanner's rules (`type_solving`). Each reads the index only, never the state of a walk (no
memo, path, budget or depth of `Walk`). The declaration-row helpers (`implementations`,
`written_parameter_types`) are read by the receiver binding and the argument reader too."""

import json
from collections.abc import Mapping, Sequence
from functools import lru_cache
from typing import Any

from sextant.application.ports.workspace import Workspace
from sextant.application.resolve.base.argument_slots import (
    UNFILLED,
    UNPACKED_MAPPING,
    UNPACKED_SEQUENCE,
    parameter_slots,
)
from sextant.application.resolve.base.dispatch import Dispatch
from sextant.application.resolve.base.value_index import (
    INIT,
    LITERAL,
    SYMBOL,
    UNRESOLVED,
    Answer,
    ValueIndex,
)
from sextant.domain.facts import CallArgument, TypeRef
from sextant.domain.symbols import (
    TYPE_OF_TYPE,
    bare_descriptor,
    dotted_package,
    is_type_descriptor,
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
# A descriptor's method (`plain_attribute`).
GET = "__get__"


def implementations[R: Mapping[str, Any]](rows: Sequence[R]) -> list[R]:
    """The declaration rows that give a symbol's parameters and defaults (ruling R29): where a
    symbol has an implementation, its `@overload` stubs (`abstract`) give none, because Python
    runs the implementation and the stubs are for type checkers. Where only stubs exist (a
    library header, a `Protocol`), every row stays. A reader of returns reads every row."""
    implemented = {row["symbol"] for row in rows if not _abstract(row)}
    return [row for row in rows if not (_abstract(row) and row["symbol"] in implemented)]


def _abstract(row: Mapping[str, Any]) -> bool:
    """`modifiers.abstract`, from `method_declarations` (decoded) or `constructor_declarations`
    (JSON text)."""
    modifiers = row.get("modifiers")
    modifiers = json.loads(modifiers) if isinstance(modifiers, str) else modifiers
    return isinstance(modifiers, dict) and bool(modifiers.get("abstract"))


def written_parameter_types[R: Mapping[str, Any]](
    rows: Sequence[R],
) -> dict[tuple[str, int], Mapping[str, Any]]:
    """Each parameter's written type, by (symbol, position), from the rows `implementations`
    keeps. Where an implementation writes no type for a parameter (`Any`, or a type variable
    nothing fills), it is the union of what its `@overload` stubs write for the parameter of
    the same name (ruling R30): a keyword-only parameter at a stub's position 0 is not the
    implementation's position 0. A stub that writes no class (`Any`, a type variable) adds
    nothing."""
    stubs: dict[str, list[Mapping[str, Any]]] = {}
    for row in rows:
        if _abstract(row):
            stubs.setdefault(str(row["symbol"]), []).extend(_parameter_entries(row))
    found: dict[tuple[str, int], Mapping[str, Any]] = {}
    for row in implementations(rows):
        symbol = str(row["symbol"])
        for position, entry in enumerate(_parameter_entries(row)):
            held = entry.get("type")
            if not _abstract(row) and symbol in stubs and _writes_no_class(held):
                union = _stubs_union(stubs[symbol], entry.get("name"))
                held = held if union is None else union
            if isinstance(held, dict):
                found[(symbol, position)] = held
    return found


def _parameter_entries(row: Mapping[str, Any]) -> list[Mapping[str, Any]]:
    """A declaration row's parameter entries, its signature decoded or JSON text."""
    signature = row.get("signature")
    parsed = json.loads(signature) if isinstance(signature, str) else signature
    listed = parsed.get("parameters") if isinstance(parsed, dict) else None
    return [entry for entry in listed or [] if isinstance(entry, dict)]


def _writes_no_class(held: Any) -> bool:
    """A written type that names no class: none, `Any`, or a type variable."""
    named = held.get("symbol") if isinstance(held, dict) else None
    return not isinstance(named, str) or named == _ANY or not is_type_descriptor(named)


def _stubs_union(stubs: Sequence[Mapping[str, Any]], name: Any) -> Mapping[str, Any] | None:
    """The union of the types the stubs' parameters named `name` write (R30), None where none
    names a class."""
    members: dict[str, Mapping[str, Any]] = {}
    nullable = False
    for entry in stubs:
        held = entry.get("type")
        if entry.get("name") != name or not isinstance(held, dict) or _writes_no_class(held):
            continue
        nullable = nullable or bool(held.get("nullable"))
        listed = held.get("arguments") if held.get("symbol") == _UNION else [held]
        for one in listed or []:
            if isinstance(one, dict):
                members.setdefault(json.dumps(one, sort_keys=True), one)
    if not members:
        return None
    if len(members) == 1:
        (only,) = members.values()
        return {**only, "nullable": nullable or bool(only.get("nullable"))}
    return {"symbol": _UNION, "arguments": list(members.values()), "nullable": nullable}


def class_parameters(workspace: Workspace) -> dict[str, tuple[str, ...]]:
    """Each class's type parameters by name, in order, by bare class symbol: a module class's,
    and a library class's its type header writes (U1)."""
    found: dict[str, tuple[str, ...]] = {}
    for row in [*workspace.query("header_generics"), *workspace.query("type_parameters")]:
        bare = bare_descriptor(str(row["symbol"]))
        written = row["type_parameters"]
        listed = json.loads(str(written)) if isinstance(written, str) else written
        if is_type_descriptor(bare) and isinstance(listed, list):
            found[bare] = tuple(str(one.get("name")) for one in listed if isinstance(one, Mapping))
    return found


def generic_bases(workspace: Workspace) -> dict[str, tuple[Mapping[str, Any], ...]]:
    """Each class's written parents that carry type arguments, by bare class symbol: a module
    class's, and a library class's its type header writes (U1)."""
    found: dict[str, tuple[Mapping[str, Any], ...]] = {}
    for row in [*workspace.query("header_generics"), *workspace.query("generic_bases")]:
        bases: list[Mapping[str, Any]] = []
        for column in ("supertype", "generic_interfaces"):
            written = row[column]
            parsed = json.loads(str(written)) if isinstance(written, str) else written
            for one in parsed if isinstance(parsed, list) else [parsed]:
                if isinstance(one, Mapping) and one.get("symbol"):
                    bases.append(one)
        if bases:
            found[bare_descriptor(str(row["symbol"]))] = tuple(bases)
    return found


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


def argument_type(index: "ValueIndex", method: str, argument: Mapping[str, Any]) -> TypeRef | None:
    """The type of an argument of a call in `method` as it is written there, for filling the
    callee's own type variables (`solved`): an object constructed (`Session()`, also
    the static call that names another file's class, read as the construction it is); a
    class the file binds itself, named (`class` kind), as the class object it is, `type[X]`
    (A11: `type[T]` given it fills `T` with `X`, and a plain `T` holds the class); a
    function, as the callable it is (`Callable[R]`,
    `R` its written return); a list or tuple display of objects of one class, as that
    container of it. None for any other value: another file's class named is a `field` read
    of its import, which fills nothing (a lost type, never a wrong one)."""
    kind, symbol = argument.get("kind"), argument.get("symbol")
    if kind == "class" and isinstance(symbol, str) and is_type_descriptor(symbol):
        return TypeRef(symbol=TYPE_OF_TYPE, arguments=[TypeRef(symbol=symbol)])
    if kind == "instance" and isinstance(symbol, str) and is_type_descriptor(symbol):
        return TypeRef(symbol=symbol)
    source = argument.get("source")
    if kind == UNRESOLVED and source is not None:
        made = index.edges.producers.get((method, int(str(source))), ())
        row = index.calls.sites.get((method, min(made))) if made else None
        if (
            row is not None
            and row["name"] == INIT
            and row.get("invoke_kind") == "special"
            and row.get("owner") is not None
        ):
            return TypeRef(symbol=str(row["owner"]))
        return None
    if kind == "lambda" and isinstance(symbol, str):
        returned = index.declared.declared_returns.get(bare_descriptor(symbol))
        if returned is None:
            return None
        return TypeRef(symbol=CALLABLE_TYPE, arguments=[TypeRef.model_validate(returned)])
    if kind == "array" and isinstance(symbol, str):
        held = {
            None if typed is None or typed.arguments else typed.symbol
            for typed in (argument_type(index, method, e) for e in argument.get("elements") or [])
        }
        if len(held) == 1 and None not in held:
            return TypeRef(symbol=symbol, arguments=[TypeRef(symbol=str(held.pop()))])
    return None


def declared_classes_of(
    index: ValueIndex, written: Mapping[str, Any]
) -> tuple[tuple[str, bool, tuple[str, ...]], ...]:
    """`declared_classes` over `index`'s dispatch, kept per written reference for as long as
    the index lives (`ValueIndex.declared_memo`): the type reader asks it of one declaration on
    every path through it."""
    held = index.declared_memo.get(id(written))
    if held is not None and held[0] is written:
        return held[1]
    found = declared_classes(written, index.dispatch)
    index.declared_memo[id(written)] = (written, found)
    return found


def declared_classes(
    written: Mapping[str, Any], dispatch: Dispatch | None
) -> tuple[tuple[str, bool, tuple[str, ...]], ...]:
    """The classes a declared type reference (`TypeRef`, as a fact writes it) names: itself,
    or each member of a union, `None` aside, each with whether the value IS the class: a
    `type[X]`, kept as the scanner writes it (A11), so a call syntax makes on it reads the
    class object, and a plain `X` is an object of it; and with the type arguments written on
    it, as JSON text (A12, `Answer.arguments`). Empty where one names no class the
    workspace knows: `Any`, the root type every value is, a type variable, a type the file
    did not name, or a name no class of the module or type header carries (an alias another
    file assigns, `Logger = structlog.stdlib.BoundLogger`, is a field, not a class)."""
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
        and (m in dispatch.scanned or m in dispatch.headers)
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


def narrower_classes(
    index: ValueIndex, answer: Answer, written: tuple[Answer, ...], *, subclasses: bool = True
) -> tuple[Answer, ...]:
    """The classes a written return names (`written`) where each is a strict subclass of
    the declared class `answer` names (unless `subclasses` is False), or that class with
    its type arguments where `answer` leaves them open (`list[T]` with `T` unfilled
    against a written `list[Model]`); empty where one is neither."""
    dispatch = index.dispatch
    held = bound_owner(answer)
    if dispatch is None or held is None:
        return ()
    below = set(dispatch.subtypes.get(held, ()))
    # An argument is open where it names no class: a type variable, written bare (`T`) or,
    # imported from another module, as a symbol of it (`sqlalchemy/engine/_result_cy/_R#`).
    open_arguments = not answer.arguments or any(
        not is_type_descriptor(named := str(_parsed(one).get("symbol")))
        or (named not in dispatch.scanned and named not in dispatch.headers)
        for one in answer.arguments
    )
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


def admits_no_none(index: ValueIndex, callee: str) -> bool:
    """Whether `callee` writes a return type that holds no `None` (not `X | None`)."""
    written = index.declared.declared_returns.get(bare_descriptor(callee))
    # The scanner writes `X | None` and `Optional[X]` as `X` marked `nullable`.
    if not isinstance(written, Mapping) or written.get("nullable"):
        return False
    members = (
        [str(m.get("symbol")) for m in written.get("arguments") or [] if isinstance(m, Mapping)]
        if written.get("symbol") == _UNION
        else [str(written.get("symbol"))]
    )
    return _NONE not in members


def solved(
    index: ValueIndex, written: Mapping[str, Any], row: Mapping[str, Any], callee: str
) -> Mapping[str, Any]:
    """`written`, the return `callee` declares, with the function's own type variables
    filled by the types of the call's arguments (A5, `type_solving`, the scanner's rule):
    `def first[T](xs: list[T]) -> T` called with `[Session()]` gives a `Session`. An
    argument's type is what it is written as here (`argument_type`)."""
    if is_type_descriptor(str(written.get("symbol"))) and not written.get("arguments"):
        return written
    parameters = index.declared.call_parameters.get(callee)
    arguments = row.get("arguments") or []
    if not parameters or not arguments:
        return written
    written_parameters: list[TypeRef] = []
    actual: list[TypeRef] = []
    for position, slot in enumerate(parameter_slots(arguments, parameters)):
        declared = index.declared.declared_parameters.get((callee, position))
        typed = (
            None if slot == UNFILLED else argument_type(index, str(row["caller"]), arguments[slot])
        )
        if declared is not None and typed is not None:
            written_parameters.append(TypeRef.model_validate(declared))
            actual.append(typed)
    solved = solve_type_variables(
        written_parameters, actual, as_base=lambda actual, base: _as_base(index, actual, base)
    )
    if not solved:
        return written
    return substituted(
        written, {name: typed.model_dump(exclude_none=True) for name, typed in solved.items()}
    )


def _as_base(index: ValueIndex, actual: TypeRef, base: str) -> TypeRef | None:
    """`actual` as the class `base` of its lookup order, `base`'s type parameters filled
    through `actual`'s written parents (`_mapping`) and its own type arguments; None where
    `base` is not one of them or a parameter is left unfilled."""
    if actual.symbol == base:
        return actual
    mappings = _mapping(index, actual.symbol)
    through = None if mappings is None else mappings.get(base)
    parameters = index.class_parameters.get(base, ())
    own_parameters = index.class_parameters.get(actual.symbol, ())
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
    index: ValueIndex,
    written: Mapping[str, Any],
    owner: str,
    declaring: str | None,
    arguments: tuple[str, ...] = (),
) -> Mapping[str, Any] | None:
    """`written`, declared on `declaring`, as it reads on an `owner`: each type variable
    of `declaring` replaced by what `owner`'s written parents give it (`_mapping`), and
    `owner`'s own type variables by the receiver's type `arguments` (A12: `dict[str,
    Client]` gives `dict`'s `_VT` `Client`, by position as `_mapping` gives a parent's, the
    first ones where fewer are written). None where two parents give one variable two
    types: no one answer."""
    own: dict[str, Mapping[str, Any]] = {SELF: {"symbol": owner}}
    given = {
        name: _parsed(text)
        for name, text in zip(index.class_parameters.get(owner, ()), arguments, strict=False)
    }
    if declaring is None or declaring == owner:
        return substituted(written, {**given, **own})
    mappings = _mapping(index, owner)
    if mappings is None:
        return None
    through = {
        name: substituted(held, given) for name, held in (mappings.get(declaring) or {}).items()
    }
    return substituted(written, {**through, **own})


def overload(
    index: ValueIndex, listed: tuple[str, str], row: Mapping[str, Any]
) -> Mapping[str, Any] | None:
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
    unpacked = any(argument.keyword in (UNPACKED_SEQUENCE, UNPACKED_MAPPING) for argument in given)
    matches: list[tuple[list[bool | None], Mapping[str, Any] | None]] = []
    for parameters, returns in index.header_overloads.get(listed, ()):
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
            _fits(given[position], parameters[at].get("type")) for position, at in places.items()
        ]
        if False not in fits:
            matches.append((fits, returns))
    if not matches:
        return None
    if all(fit is True for fit in matches[0][0]) or all(
        same_type(returns or {}, matches[0][1] or {}) for _, returns in matches
    ):
        return matches[0][1]
    return _one_class(index, [returns for _, returns in matches], bool(row.get("awaited")))


def _one_class(
    index: ValueIndex, returns: list[Mapping[str, Any] | None], awaited: bool = False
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
        or (awaitable := is_awaitable(index, symbol)) is None
        or (awaitable and not awaited)
    ):
        return None
    return {
        "symbol": symbol,
        "nullable": any(bool((one or {}).get("nullable")) for one in returns),
        "arguments": _agreed([one or {} for one in returns]),
    }


def is_awaitable(index: ValueIndex, owner: str) -> bool | None:
    """Whether `await` runs on an `owner`: a type of its lookup order is one of
    `type_solving.AWAITABLES` or lists or defines `__await__`; None where the order is not
    all read (a header with no body read, a parent not read). An awaitable class is never
    what an awaited call gives (`awaited`, U8), nor a one-class answer for a call that is
    not awaited (`_one_class`; fix round 5)."""
    dispatch = index.dispatch
    assert dispatch is not None
    order, unread = dispatch.order_through_headers(owner)
    if unread is not None or any(
        type_ not in index.header_bodies and type_ not in dispatch.scanned for type_ in order
    ):
        return None
    return any(
        type_ in AWAITABLES
        or (type_, AWAIT) in index.header_methods
        or AWAIT in dispatch.declared_names.get(type_, ())
        for type_ in order
    )


def _mapping(index: ValueIndex, owner: str) -> dict[str, dict[str, Mapping[str, Any]]] | None:
    """What each generic ancestor of `owner`'s type parameters are on an `owner`, by
    the typing specification: a written parent `RepositoryBase[Product]` gives
    `RepositoryBase`'s parameters its arguments by position, read through the mapping of
    the class that writes it, up every parent with type arguments. None where two paths
    give one class different arguments."""
    memo = index.mappings
    if owner in memo:
        return memo[owner]
    found: dict[str, dict[str, Mapping[str, Any]]] = {owner: {}}
    pending = [owner]
    conflict = False
    while pending and not conflict:
        current = pending.pop(0)
        for base in index.generic_bases.get(current, ()):
            parent = bare_descriptor(str(base.get("symbol")))
            parameters = index.class_parameters.get(parent, ())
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


def descriptor_of(index: ValueIndex, held: str) -> tuple[Mapping[str, Any] | None, bool] | None:
    """The `__get__` of `held`'s nearest ancestor declaring one (`held` first), None where
    none does."""
    dispatch = index.dispatch
    seen: set[str] = set()
    pending = [held]
    while pending:
        current = pending.pop(0)
        if current in seen:
            continue
        seen.add(current)
        descriptor = index.descriptors.get(current)
        if descriptor is not None:
            return descriptor
        if dispatch is not None:
            pending.extend(parent for parent, _, _ in dispatch.ancestors.get(current, []))
    return None


def plain_attribute(index: ValueIndex, declared: str) -> bool:
    """Whether reading an attribute declared `declared` gives a `declared`, by the
    scanner's rule on a direct read (`WrittenReturns._is_descriptor`): every type of its lookup
    order, placed through the type headers, had what it declares read (a class of the
    module, or a library class whose header read its body), and none defines `__get__`.
    A descriptor's read runs `__get__` (SQLAlchemy's `Mapped[T]` gives a `T`), and a type
    whose body is not read may be one."""
    dispatch = index.dispatch
    if dispatch is None:
        return False
    order, unread = dispatch.order_through_headers(declared)
    if unread is not None:
        return False
    return all(
        (type_ in dispatch.scanned or type_ in index.header_bodies)
        and GET not in dispatch.declared_names.get(type_, ())
        and (type_, GET) not in index.header_methods
        for type_ in order
    )
