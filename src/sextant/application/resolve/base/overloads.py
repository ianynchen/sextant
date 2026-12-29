"""Which overload a call runs, chosen as a type checker does: by what the call's arguments are
written to be. The overloads are those a library's type header lists, and the `@overload` stubs
of the project's own code."""

import builtins
import json
import typing
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from sextant.application.resolve.base.argument_slots import UNPACKED_MAPPING, UNPACKED_SEQUENCE
from sextant.application.resolve.base.declared_types import own_overloads
from sextant.application.resolve.base.type_arguments import left_open, substituted
from sextant.application.resolve.base.value_index import UNRESOLVED, Answer, Code
from sextant.application.resolve.base.written_types import TypeReads, bound_owner, same_type
from sextant.domain.facts import CallArgument, TypeRef
from sextant.domain.symbols import (
    ANY_TYPE,
    LITERAL_TYPES,
    TYPE_OF_TYPE,
    UNION_TYPE,
    bare_descriptor,
    dotted_package,
    is_type_descriptor,
    simple_name,
)
from sextant.domain.type_solving import (
    CALLABLE_TYPE,
    CALLABLE_TYPES,
    TYPED_DICTS,
    argument_value,
    bind_arguments,
)

_NONE = "builtins/None#"
# Parents a class statement writes that declare nothing a value is checked against.
_FORMS = frozenset({"typing/Protocol#", "typing_extensions/Protocol#", "typing/Generic#"})
_BUILTINS = "builtins"
_TYPING = "typing"
# The kinds of an argument the call itself writes, whose class is certain.
_WRITTEN = frozenset({"string", "number", "null"})
# The number types a value of each is accepted for (the typing specification's promotions).
_PROMOTED = {
    int: (float, complex),
    bool: (float, complex),
    float: (complex,),
}
# A type argument left open where the overloads that are left differ on it (`_agreed`): it
# names no class, as a type variable nothing fills does.
_OPEN = "?"
# The item type of an empty list or tuple display, which fits every item type.
_NEVER = "typing/Never#"


@dataclass(frozen=True)
class _Left:
    """An overload the call may run: its parameters, the type it wants of each argument, whether
    each is known to fit, and what it gives."""

    parameters: tuple[Any, ...]
    wanted: Mapping[int, Mapping[str, Any] | None]
    fits: Mapping[int, bool | None]
    returned: Mapping[str, Any] | None


class Overloads:
    """The overload each call runs. A fold of `Code`, as the written types it reads are."""

    def __init__(self, code: Code) -> None:
        self._dispatch = code.dispatch
        self._types = code.fold(TypeReads)
        self._protocols: frozenset[str] = frozenset()
        self._listed = {**self._types.header_overloads}
        if code.rules.type_headers:
            self._protocols = frozenset(
                bare_descriptor(str(row["symbol"])) for row in code.workspace.query("protocols")
            )
            self._listed |= own_overloads(code.workspace)
        # Each question answered once for one call with one set of arguments: every path to it
        # and every walk asks again, and a client library writes several hundred overloads.
        # It reads the facts alone, which no binding round changes.
        self._answers: dict[tuple[Any, ...], Any] = {}
        # The methods with an overload that takes one value alone (`Literal[...]`).
        self._by_value = frozenset(
            listed
            for listed, overloads in self._listed.items()
            if len(overloads) > 1
            and any(_takes_values(p.get("type")) for taken, _ in overloads for p in taken)
        )

    def returned(
        self,
        listed: tuple[str, str],
        row: Mapping[str, Any],
        owner: str,
        arguments: tuple[str, ...] = (),
        *,
        self_type: str | None = None,
    ) -> Mapping[str, Any] | None:
        """What the method `listed` (the class that writes it, its name) gives at the call `row`
        on an `owner` with the type `arguments`: the return of the overload the call's
        arguments fit, its type variables filled. The overloads the arguments cannot bind to or
        do not fit are out; the first whose every argument fits is the one, else all those left
        must give one type (`_one_class`). None where the method has no overloads or several are
        left."""
        return self._once(
            "returned",
            lambda: self._returned(listed, row, owner, arguments, self_type),
            (listed, owner, arguments, self_type),
            row,
        )

    def _returned(
        self,
        listed: tuple[str, str],
        row: Mapping[str, Any],
        owner: str,
        arguments: tuple[str, ...],
        self_type: str | None,
    ) -> Mapping[str, Any] | None:
        """`returned`, worked out."""
        left, unpacked = self._left(listed, row, owner, arguments, self_type)
        returned = [one.returned for one in left] if unpacked else _first_that_fits(left)
        if not returned:
            return None
        if all(same_type(one or {}, returned[0] or {}) for one in returned):
            return returned[0]
        return self._one_class(returned, bool(row.get("awaited")))

    def asks_values(
        self,
        listed: tuple[str, str],
        row: Mapping[str, Any],
        owner: str,
        arguments: tuple[str, ...] = (),
        *,
        self_type: str | None = None,
    ) -> tuple[int, ...]:
        """The arguments of the call `row` whose value decides which overload of `listed` it runs,
        and is not written at the call (`make(self.kind)`): an overload the other arguments leave
        takes some values alone there. None where those left give one class whatever it is."""
        if listed not in self._by_value or self.returned(
            listed, row, owner, arguments, self_type=self_type
        ):
            return ()

        def asked() -> tuple[int, ...]:
            left, _ = self._left(listed, row, owner, arguments, self_type)
            found = {
                position
                for one in left
                for position, wanted in one.wanted.items()
                if one.fits.get(position) is None and _takes_values(wanted)
            }
            return tuple(sorted(found))

        return self._once("asked", asked, (listed, owner, arguments, self_type), row)

    def refuse(
        self,
        listed: tuple[str, str],
        row: Mapping[str, Any],
        owner: str,
        arguments: tuple[str, ...],
    ) -> bool:
        """Whether no overload of the method `listed` takes the arguments the call `row` writes as
        literals (`d["one"]` on a `str`): the object of the call is of another class. Any other
        argument decides nothing: the type the code writes for one may be wrong for a library's
        parameter, which no checker compared."""
        if len(self._listed.get(listed, ())) < 2:
            return False
        given = [
            one if one.get("kind") in _WRITTEN else {**one, "kind": UNRESOLVED, "source": None}
            for one in row.get("arguments") or []
            if isinstance(one, Mapping)
        ]
        written = {**row, "arguments": given}
        return self._once(
            "refuse",
            lambda: not self._left(listed, written, owner, arguments, None)[0],
            (listed, owner, arguments),
            written,
        )

    def _once[T](
        self,
        question: str,
        work: Callable[[], T],
        on: tuple[Any, ...],
        row: Mapping[str, Any],
    ) -> T:
        """`work`'s answer to `question` for the call `row`, kept in `_answers` where the method
        (the first of `on`) has an overload chosen by a value; other methods have few overloads."""
        if on[0] not in self._by_value:
            return work()
        call = (row["caller"], row.get("ordinal"), bool(row.get("awaited")))
        key = (question, *on, *call, json.dumps(row.get("arguments"), default=str))
        if key not in self._answers:
            self._answers[key] = work()
        found: T = self._answers[key]
        return found

    def _left(
        self,
        listed: tuple[str, str],
        row: Mapping[str, Any],
        owner: str,
        arguments: tuple[str, ...],
        self_type: str | None,
    ) -> tuple[list[_Left], bool]:
        """The overloads of `listed` that the arguments of the call `row` may run, and whether
        one of them is a `*` or `**` argument: what that fills is not known, so the first that
        fits is not surely the one."""
        given = [
            CallArgument.model_validate(one)
            for one in row.get("arguments") or []
            if isinstance(one, Mapping)
        ]
        typed = [self._type_of(str(row["caller"]), one) for one in row.get("arguments") or []]
        unpacked = any(one.keyword in (UNPACKED_SEQUENCE, UNPACKED_MAPPING) for one in given)
        # A call on the class itself leaves its variables for the arguments to fill.
        own = self._types.class_parameters.get(owner, ())
        filled = own if arguments == self._types.own_variables(owner) else ()
        every = (*own, *self._types.class_parameters.get(listed[0], ()))
        open_ = tuple(one for one in every if one not in filled)

        def on_owner(written: Mapping[str, Any]) -> Mapping[str, Any] | None:
            return self._types.mapped(written, owner, listed[0], arguments, self_type=self_type)

        left: list[_Left] = []
        for parameters, returns in self._listed.get(listed, ()):
            result = None if returns is None else on_owner(returns)
            places = bind_arguments(
                [
                    (p.get("name"), p.get("kind"), bool(p.get("declares_default")))
                    for p in parameters
                ],
                given,
            )
            if places is None:
                continue
            wanted: dict[int, Mapping[str, Any] | None] = {}
            for position, at in places.items():
                held = parameters[at].get("type")
                held = on_owner(held) if isinstance(held, Mapping) else None
                wanted[position] = None if held is None else left_open(held, open_)
            fits = {p: self._fits(typed[p], one) for p, one in wanted.items()}
            if False not in fits.values():
                result = None if result is None else self._filled(result, wanted, typed)
                left.append(_Left(parameters, wanted, fits, result))
        return left, unpacked

    def _type_of(self, method: str, argument: Mapping[str, Any]) -> Mapping[str, Any] | None:
        """The written type of an argument; a function with no written return is a callable, and
        an empty display a container of no item."""
        typed = self._types.argument_type(method, argument)
        if argument.get("kind") == "array" and not argument.get("elements"):
            return {"symbol": argument.get("symbol"), "arguments": [{"symbol": _NEVER}]}
        if typed is not None:
            held = typed.model_dump(exclude_none=True)
            value = argument_value(CallArgument.model_validate(argument))
            stated = value is None or isinstance(value, str | int)
            return {**held, "literals": [value]} if stated else held
        return {"symbol": CALLABLE_TYPE} if argument.get("kind") == "lambda" else None

    def _filled(
        self,
        returned: Mapping[str, Any],
        wanted: Mapping[int, Mapping[str, Any] | None],
        typed: Sequence[Mapping[str, Any] | None],
    ) -> Mapping[str, Any]:
        """`returned` with the overload's own type variables filled by the arguments."""
        pairs = [
            (TypeRef.model_validate(held), TypeRef.model_validate(_unmarked(one)))
            for position, held in wanted.items()
            if held is not None and (one := typed[position]) is not None
        ]
        solved = self._types.type_variables([p for p, _ in pairs], [a for _, a in pairs])
        return substituted(
            returned, {name: one.model_dump(exclude_none=True) for name, one in solved.items()}
        )

    def _fits(
        self, given: Mapping[str, Any] | None, wanted: Mapping[str, Any] | None
    ) -> bool | None:
        """Whether a value written `given` fits a parameter written `wanted`: True, False, or
        None where the written types do not say (a protocol, a type variable, a class not read,
        a value of a parent class, which a check in the code may have narrowed)."""
        root = None if self._dispatch is None else self._dispatch.root
        if wanted is None:
            return None
        if wanted.get("symbol") in (ANY_TYPE, root):
            return True
        if given is None or given.get("symbol") in (ANY_TYPE, root):
            return None
        members = _members(given)
        if len(members) > 1:
            # One that does not fit may be out here by a test (`if key is not None:`).
            found = {self._fits(one, wanted) for one in members}
            return found.pop() if len(found) == 1 else None
        choices = _members(wanted)
        if len(choices) > 1:
            fits = [self._fits(given, one) for one in choices]
            return True if True in fits else None if None in fits else False
        if not members or not choices:
            return None
        given, wanted = members[0], choices[0]
        if LITERAL_TYPES & {given.get("symbol"), wanted.get("symbol")}:
            # A `Literal[...]` whose values the facts do not hold (an enum's member).
            return None
        if value := wanted.get("literals"):
            if known := given.get("literals"):
                return type(known[0]) is type(value[0]) and known == value
            # Of the value's class: which value it is, is not known.
            of_class = self.is_a(str(given.get("symbol")), str(wanted.get("symbol")))
            return None if of_class else of_class
        held, asked = str(given.get("symbol")), str(wanted.get("symbol"))
        if not is_type_descriptor(held) or not is_type_descriptor(asked):
            return None
        below = self.is_a(held, asked)
        return self._arguments_fit(given, wanted) if below else below

    def is_a(self, held: str, asked: str) -> bool | None:
        """Whether an object of the class `held` is an object of the class `asked`."""
        dispatch = self._dispatch
        if held == asked:
            return True
        if held in CALLABLE_TYPES:
            return False if dotted_package(asked) == _BUILTINS else None
        if dotted_package(held) == dotted_package(asked) == _BUILTINS:
            return _builtin_is_a(simple_name(held), simple_name(asked))
        if dotted_package(held) == _BUILTINS and dotted_package(asked) == _TYPING:
            found = _builtin_has(simple_name(held), simple_name(asked))
            if found is not None:
                return found
        if dispatch is None:
            return None
        if held != _NONE:
            order, unread = dispatch.order_through_headers(held)
            if asked in order:
                return True
            if unread is not None and unread not in _FORMS:
                return _typed_dict_is(unread, asked)
        if asked == _NONE:
            return False
        if asked not in dispatch.scanned and asked not in dispatch.headers:
            return None
        above, unread = dispatch.order_through_headers(asked)
        if unread is not None and unread not in _FORMS:
            return _typed_dict_is(unread, held)
        if held in above:
            return None
        return None if asked in self._protocols else False

    def rules_out(self, written: tuple[Answer, ...], answer: Answer) -> bool:
        """Whether the class `answer` names is surely none of the `written` types nor below one:
        what a body gives on a path the call cannot take (`pick(k, two=False)`, whose overload is
        written `-> One`, does not give the `Two` its body returns for `two=True`). A class the
        body makes when it runs (`type(name, bases, {})`) is the one it is written to return
        (`-> type[Self]`)."""
        held = bound_owner(answer)
        if held == TYPE_OF_TYPE and not answer.class_object and written:
            return all(one.class_object for one in written)
        return bool(written) and all(
            held is not None
            and one.class_object == answer.class_object
            and self.is_a(held, str(bound_owner(one))) is False
            and self.is_a(str(bound_owner(one)), held) is False
            for one in written
        )

    def _arguments_fit(self, given: Mapping[str, Any], wanted: Mapping[str, Any]) -> bool | None:
        """Whether `given`, of the class `wanted` names or of one below it, has type arguments
        that fit. Nothing says how a class treats a class below its argument (`list[Below]`
        for a `list[One]`), but for `type[Below]`, a `type[One]`: None there."""
        asked = wanted.get("arguments") or []
        if not asked or _is_empty(given):
            return True
        read = self._types.as_base(TypeRef.model_validate(given), str(wanted.get("symbol")))
        held = [] if read is None else [a.model_dump(exclude_none=True) for a in read.arguments]
        if len(held) != len(asked):
            return None

        def fit(one: Mapping[str, Any], other: Mapping[str, Any]) -> bool | None:
            fits = self._fits(one, other)
            if wanted.get("symbol") == TYPE_OF_TYPE or same_type(one, other):
                return fits
            return False if fits is False and self._fits(other, one) is False else None

        return _all(fit(one, other) for one, other in zip(held, asked, strict=True))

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
            or symbol == UNION_TYPE
            or not is_type_descriptor(symbol)
            or (awaitable := self._types.is_awaitable(symbol)) is None
            or (awaitable and not awaited)
        ):
            return None
        return {
            "symbol": symbol,
            "nullable": any(bool((one or {}).get("nullable")) for one in returns),
            "arguments": _agreed([one or {} for one in returns]),
        }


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


def _first_that_fits(left: Sequence[_Left]) -> list[Mapping[str, Any] | None]:
    """What the overloads `left` give, up to the first one that every argument fits. An argument
    of which every overload wants the same type decides nothing. Two overloads with the same
    parameters differ in what they write for `self`, which the facts do not hold: both stay."""
    deciding = {
        position
        for one in left
        for position, wanted in one.wanted.items()
        if (wanted or {}) != (left[0].wanted.get(position) or {})
    }
    for at, one in enumerate(left):
        if all(one.fits.get(position) for position in deciding & set(one.fits)):
            twins = [other for other in left[at + 1 :] if other.parameters == one.parameters]
            return [other.returned for other in [*left[: at + 1], *twins]]
    return [one.returned for one in left]


def _all(fits: Iterable[bool | None]) -> bool | None:
    """True where every one fits, False where one does not, None where one is not known."""
    found = list(fits)
    return False if False in found else None if None in found else True


def _is_empty(written: Mapping[str, Any]) -> bool:
    return [one.get("symbol") for one in written.get("arguments") or []] == [_NEVER]


def _unmarked(written: Mapping[str, Any]) -> Mapping[str, Any]:
    """A written value's type as its class alone; an empty display's says nothing of an item."""
    plain = {**written, "literals": None}
    return {**plain, "arguments": []} if _is_empty(written) else plain


def _members(written: Mapping[str, Any]) -> list[Mapping[str, Any]]:
    """The types a value written `written` may be, `None` among them, and each value a
    `Literal[...]` lists, as a type of the value's own class."""
    named: list[Mapping[str, Any]] = [{**written, "nullable": None}]
    if written.get("symbol") == UNION_TYPE:
        listed = [one for one in written.get("arguments") or [] if isinstance(one, Mapping)]
        named = [member for one in listed for member in _members(one)]
    elif written.get("symbol") in LITERAL_TYPES and written.get("literals"):
        named = [{"symbol": _class_of(one), "literals": [one]} for one in written["literals"]]
    return [*named, {"symbol": _NONE}] if written.get("nullable") else named


def _takes_values(written: Mapping[str, Any] | None) -> bool:
    return any(one.get("literals") for one in _members(written or {}))


def _class_of(value: object) -> str:
    return _NONE if value is None else f"{_BUILTINS}/{type(value).__name__}#"


def _typed_dict_is(unread: str, other: str) -> bool | None:
    """`Overloads.is_a` for a class whose order ends at `unread`, which nothing read, and the class
    `other`: an object of a `TypedDict` is a `dict`, so none of any other builtin class."""
    is_open = unread not in TYPED_DICTS or dotted_package(other) != _BUILTINS
    return None if is_open or simple_name(other) in ("dict", "object") else False


def _builtin(name: str) -> object:
    return type(None) if name == "None" else getattr(builtins, name, None)


def _builtin_has(held: str, protocol: str) -> bool | None:
    """`Overloads.is_a` for a builtin class and a protocol of `typing` that Python can check
    (`SupportsIndex`: an `int` is one, a `str` is not), by the classes themselves."""
    one = _builtin(held)
    other: Any = getattr(typing, protocol, None)
    if not isinstance(one, type) or not getattr(other, "_is_runtime_protocol", False):
        return None
    return issubclass(one, other)


def _builtin_is_a(held: str, asked: str) -> bool | None:
    """`Overloads.is_a` for two builtin classes, by the classes themselves."""
    one, other = _builtin(held), _builtin(asked)
    if not isinstance(one, type) or not isinstance(other, type):
        return None
    return issubclass(one, (other,)) or other in _PROMOTED.get(one, ())
