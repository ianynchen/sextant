"""Reads what a call is written to give: the declared return of what it names, or the written
signature of a library method no body of which is read (`Returns` reads the bodies)."""

import json
from collections.abc import Mapping
from dataclasses import replace
from typing import Any

from sextant.application.resolve.base.declared_types import holds_no_none
from sextant.application.resolve.base.overloads import Overloads
from sextant.application.resolve.base.type_arguments import names_a_variable
from sextant.application.resolve.base.value_index import (
    ABSENT,
    LITERAL,
    SYMBOL,
    Answer,
    Kept,
    Reached,
    Step,
    Trail,
    ValueIndex,
)
from sextant.application.resolve.base.written_types import (
    AWAIT,
    TypeReads,
    bound_owner,
    type_argument,
)
from sextant.application.resolve.values.attribute_types import AttributeTypes
from sextant.application.resolve.values.getters import Getters
from sextant.application.resolve.values.kept_decorators import KeptDecorators
from sextant.application.resolve.values.paths import unresolved
from sextant.application.resolve.values.rows import (
    made_on_self,
    owner_and_name,
)
from sextant.application.resolve.values.terms import (
    ANEXT,
    ANSWER_KIND_OF,
    CALL,
    EXTERNAL,
    NOT_READABLE,
    READ_WRITTEN,
    RECEIVER,
    SLOT,
    WRITTEN_UNDER,
    Frames,
)
from sextant.application.resolve.values.walking import Walking
from sextant.domain.symbols import (
    ANY_TYPE,
    bare_descriptor,
    member_field,
    method_descriptor,
    method_name,
    owner_of,
)
from sextant.domain.type_solving import (
    AWAITABLES,
    CALLABLE_TYPES,
    GENERATOR,
    TYPED_DICTS,
)

# The reads of one item of a `TypedDict` by its key (`WrittenResults._item`).
_ITEMS = frozenset({"__getitem__", "get"})
_TUPLE = "builtins/tuple#"
# The function that reads the attribute its second argument names (`WrittenResults._named_read`).
_NAMED_READ = ("builtins#", "getattr")
# The kind of argument that writes each kind of value the walk reads.
_KIND_OF = {answer: kind for kind, answer in ANSWER_KIND_OF.items()}


class WrittenResults:
    """Answers a call with the type its written signature gives. One per walk."""

    def __init__(self, walk: Walking, attributes: AttributeTypes, kept: KeptDecorators) -> None:
        self._walk = walk
        self._attributes = attributes
        self._index = walk.index
        self._types = walk.index.code.fold(TypeReads)
        self._overloads = walk.index.code.fold(Overloads)
        self._getters = walk.index.code.fold(Getters)
        self._kept = kept
        # `declared_answers`' memo: a call is asked once for each path its object is reached by.
        self._typed: Kept[tuple[Any, ...], tuple[Answer, ...]] = Kept()
        # The arguments whose value the walk must read to choose a call's overload.
        self._asked: Kept[tuple[Any, ...], tuple[int, ...]] = Kept()

    def result(
        self, site: tuple[str, int], row: Mapping[str, Any], trail: Trail, frames: "Frames"
    ) -> tuple[Reached, ...]:
        """What the call `row`, whose method has no body read, is written to give, with the type
        arguments of the object it is made on: those written on a parameter or an attribute,
        else, for an object another call gives (`d["a"][0]`, `iter(xs)`), those the walk reads
        on each path. Empty where a path names no class."""
        owner = str(row["owner"])
        if (owner, row["name"]) == _NAMED_READ and self._walk.reader.declared_types:
            return self._named_read(site, row, trail, frames)
        if not self._read_on_the_walk(row):
            given = self._types.receiver_arguments(row)
            return self.called(site, row, owner, trail, frames, given)
        found: list[Reached] = []
        for path, answer in self._walk.resolve((SLOT, *site, RECEIVER), trail, frames):
            held = self._types.arguments_as(answer, owner)
            declared = self.called(site, row, owner, path, frames, held)
            if not declared:
                return ()
            found.extend(declared)
        return tuple(found)

    def called(
        self,
        site: tuple[str, int],
        row: Mapping[str, Any],
        owner: str,
        trail: Trail,
        frames: "Frames",
        arguments: tuple[str, ...],
        *,
        on_class: bool = False,
    ) -> tuple[Reached, ...]:
        """`declared_answers` of the call `row` made on an `owner`, on each path the values that
        choose its overload are read by. A path that names no class says so beside those that
        do; empty where none does."""
        if not self._walk.reader.declared_types:
            return ()
        own = self._on_own_object(row, frames)
        found = [
            (
                path,
                self.declared_answers(
                    one,
                    owner,
                    None,
                    arguments=arguments,
                    on_class=on_class,
                    values=values,
                    own_object=own,
                ),
            )
            for path, one, values in self._with_values(site, row, owner, trail, frames, arguments)
        ]
        if not any(answers for _, answers in found):
            return ()
        nothing = (replace(unresolved(EXTERNAL), made_by=site),)
        return tuple((path, one) for path, answers in found for one in answers or nothing)

    def _with_values(
        self,
        site: tuple[str, int],
        row: Mapping[str, Any],
        owner: str,
        trail: Trail,
        frames: "Frames",
        arguments: tuple[str, ...],
    ) -> list[tuple[Trail, Mapping[str, Any], tuple[str, ...]]]:
        """The call `row` on each path to the values that choose its overload, with each value
        written in it as the call itself would write it, and those values."""
        calls: list[tuple[Trail, Mapping[str, Any], tuple[str, ...]]] = [(trail, row, ())]
        for at in self._asked.get(
            (*site, row["name"], owner, arguments),
            self._walk.deps,
            lambda: (self._asked_values(row, owner, arguments), True),
        ):
            calls = [
                (beyond, one, (*values, repr(one["arguments"][at])))
                for path, called, values in calls
                for beyond, answer in self._walk.resolve((SLOT, *site, at), path, frames)
                for one in (_written_in(called, at, answer),)
            ]
        return calls

    def _asked_values(
        self, row: Mapping[str, Any], owner: str, arguments: tuple[str, ...]
    ) -> tuple[int, ...]:
        listed = _listed(self._index, self._types, owner, str(row["name"]))
        if listed is None:
            return ()
        return self._overloads.asks_values(listed, row, owner, arguments, self_type=made_on(row))

    def _named_read(
        self, site: tuple[str, int], row: Mapping[str, Any], trail: Trail, frames: "Frames"
    ) -> tuple[Reached, ...]:
        """What `getattr(hub, "one")` gives: the attribute `one` of `hub`, by the type its class
        writes for it, as `hub.one` is. Empty for a name that is no written text, for an
        attribute some class of `hub` does not write, and for a default that is not `None`,
        which may be another type."""
        arguments = row.get("arguments") or []
        kinds = [one.get("kind") for one in arguments]
        if kinds[1:] not in (["string"], ["string", "null"]):
            return ()
        found: list[Reached] = []
        for path, answer in self._walk.resolve((SLOT, *site, 0), trail, frames):
            held = bound_owner(answer)
            if held is None or answer.class_object:
                return ()
            field = member_field(held, str(arguments[1].get("value")))
            declared = self._attributes.declared(field, read_on=(held, answer.arguments))
            if not declared:
                return ()
            found.extend((path, one) for one in declared)
        return tuple(found)

    def arguments_of(
        self,
        site: tuple[str, int],
        row: Mapping[str, Any] | None,
        trail: Trail,
        frames: "Frames",
    ) -> tuple[str, ...]:
        """The type arguments of the object the call `row` is made on, where every path to it
        gives the same: a `Rows[One]` that another call gives (`rows.same().get()`)."""
        if row is None or row.get("owner") is None or not self._read_on_the_walk(row):
            return () if row is None else self._types.receiver_arguments(row)
        owner = str(row["owner"])
        given = {
            self._types.arguments_as(answer, owner)
            for _, answer in self._walk.resolve((SLOT, *site, RECEIVER), trail, frames)
        }
        return given.pop() if len(given) == 1 else ()

    def form_arguments(
        self, site: tuple[str, int], row: Mapping[str, Any], trail: Trail, frames: "Frames"
    ) -> tuple[str, ...]:
        """The type arguments the subscript `site` of a class writes (`Rows[One]`), each read as
        the class its value is; `Any` for one that names no class."""
        if not self._walk.reader.declared_types:
            return ()
        given: list[str] = []
        for slot in range(len(row.get("arguments") or [])):
            read = {answer for _, answer in self._walk.resolve((SLOT, *site, slot), trail, frames)}
            one = read.pop() if len(read) == 1 else None
            named = bound_owner(one) if one is not None and one.class_object else None
            given.append(
                type_argument(ANY_TYPE)
                if one is None or named is None
                else type_argument(named, one.arguments)
            )
        return tuple(given)

    def _read_on_the_walk(self, row: Mapping[str, Any]) -> bool:
        """Whether the walk says more of the type arguments of the call's object than is written
        at the call: another call gives the object, or what is written names a type variable of
        the caller's class (`kept: list[T]`), which the caller's own object fills."""
        if not self._walk.reader.declared_types or not self._types.class_parameters.get(
            str(row["owner"])
        ):
            return False
        given = self._types.receiver_arguments(row)
        if not given:
            return row.get("receiver") is not None and row.get("receiver_field") is None
        return self._types.names_variable_of(owner_of(bare_descriptor(str(row["caller"]))), given)

    def first(
        self,
        row: Mapping[str, Any] | None,
        callee: str,
        trail: Trail,
        frames: "Frames",
        owner: str | None = None,
        *,
        through_value: bool = False,
        arguments: tuple[str, ...] = (),
        on_class: bool = False,
    ) -> tuple[Reached, ...]:
        """What the call `row` of `callee` gives by the return `callee` itself writes, for the
        reader that takes it before the body (`Reader.written_first`). Empty where none is written
        that names a class, and for a written `Callable` or `Protocol`: which function it is, or
        which class (none writes that it is one), the body says. `-> X | None` gives a `None`
        beside the `X`, under a test the body makes (ruling R21)."""
        if (
            not self._walk.reader.written_first
            or row is None
            or not self._index.returned.values.get(callee)
            or not self._writes_its_own(row, callee, owner)
        ):
            return ()
        written = self.of_callee(row, callee, frames, owner, through_value, arguments, on_class)
        if not written or any(
            (named := bound_owner(one)) in CALLABLE_TYPES or named in self._overloads.protocols
            for one in written
        ):
            return ()
        self._walk.depends(READ_WRITTEN)
        found = tuple((trail, one) for one in written)
        returns = self._index.declared.declared_returns.get(bare_descriptor(callee))
        if returns is None or holds_no_none(returns):
            return found
        tested = Step((WRITTEN_UNDER, callee, "[]"), f"{callee} returned under a test")
        under = trail if tested in trail else (*trail, tested)
        return (*found, (under, Answer(kind=ABSENT, null=True)))

    def _writes_its_own(self, row: Mapping[str, Any], callee: str, owner: str | None) -> bool:
        """Whether the return written for the call is the one `callee` writes, and not that of a
        parent's method `callee` overrides with none written."""
        body, dispatch = bare_descriptor(callee), self._index.dispatch
        named = owner if owner is not None else row.get("owner")
        if named is None or dispatch is None or body in self._index.declared.declared_returns:
            return True
        declaring, _ = dispatch.resolve(str(named), str(row["name"]), str(row["descriptor"]))
        return declaring is None or declaring == owner_of(body)

    def _on_own_object(self, row: Mapping[str, Any], frames: "Frames") -> bool:
        """Whether the call `row` is made on the caller's own object, and nothing says which
        object that is: a caller entered by a call runs on the object of that call, whose class
        may fill a type variable (`class SubRepo(Repo[Sub])`)."""
        return (
            made_on_self(row)
            and self._walk.asker_frames.frame_in(frames, str(row["caller"])) is None
        )

    def of_callee(
        self,
        row: Mapping[str, Any],
        callee: str,
        frames: "Frames",
        owner: str | None,
        through_value: bool,
        arguments: tuple[str, ...],
        on_class: bool,
    ) -> tuple[Answer, ...]:
        """`declared_answers` of a call that names `callee`, or reaches it `through_value` (A4);
        empty for any other."""
        if not through_value and str(row["name"]) != method_name(bare_descriptor(callee)):
            return ()
        named = owner if owner is not None else row.get("owner")
        return self.declared_answers(
            row,
            None if named is None else str(named),
            bare_descriptor(callee),
            callee,
            arguments=arguments or self._types.receiver_arguments(row),
            on_class=on_class,
            own_object=self._on_own_object(row, frames),
        )

    def awaited(self, row: Mapping[str, Any], answer: Answer) -> tuple[Answer, ...]:
        """What `await` gives on `answer`, from written signatures only (U8): what the
        class's `__await__`, found through its lookup order and headers, writes its
        `Generator` to return (`typing.Awaitable[X]`'s and `Coroutine[..., X]`'s is their
        `X`), its type variables filled by the answer's type arguments. Never the awaitable
        class itself: where no such type is written, no type (`not_readable`). A class that defines no
        `__await__` is what the `async def` that gave it writes it returns (the facts'
        reading of `async def`): it stays, as does a class whose order is not read."""
        owner = bound_owner(answer)
        if answer.kind != LITERAL or owner is None or answer.class_object:
            return (answer,)
        if self._types.is_awaitable(owner) is not True:
            return (answer,)
        return self.declared_answers(
            {**row, "name": AWAIT, "arguments": []}, owner, None, arguments=answer.arguments
        ) or (unresolved(NOT_READABLE),)

    def declared_answers(
        self,
        row: Mapping[str, Any],
        owner: str | None,
        body: str | None,
        callee: str | None = None,
        *,
        arguments: tuple[str, ...] = (),
        on_class: bool = False,
        values: tuple[str, ...] = (),
        own_object: bool = False,
    ) -> tuple[Answer, ...]:
        """The types a call's result is DECLARED to be, for the type reader: what `body`
        (the method a return path came from, `callee` with its coordinates) declares, its
        own type variables filled by the call's arguments (`solved`), else what the method
        the call names on `owner` declares (its lookup order's first declaration). One answer
        per class of a written union; none where the type names no class: `Any`, the root
        type, `None`, a type variable left unfilled, a type the file did not name. The class's
        own type variables are filled by the receiver's type `arguments` (A12, `mapped`), and in a
        call on the class itself (`on_class`) by the call's arguments, as a function's own; a
        library method written as overloads that return different types takes the one the
        call's arguments choose (`Overloads`). `values` are those `called` wrote in `row`.
        `own_object`: a type variable nothing fills is its limit (`_on_own_object`)."""
        if not self._walk.reader.declared_types or self._index.dispatch is None:
            return ()
        site = (row["caller"], row["ordinal"], row["name"])
        key = (*site, values, owner, body, callee, arguments, on_class, own_object)
        return self._typed.get(
            key,
            self._walk.deps,
            lambda: (
                self._written_answers(row, owner, body, callee, arguments, on_class, own_object),
                True,
            ),
        )

    def _written_answers(
        self,
        row: Mapping[str, Any],
        owner: str | None,
        body: str | None,
        callee: str | None,
        arguments: tuple[str, ...],
        on_class: bool,
        own_object: bool,
    ) -> tuple[Answer, ...]:
        """`declared_answers`, worked out."""
        dispatch = self._index.dispatch
        assert dispatch is not None
        name = str(row["name"])
        unfilled = None
        if not arguments and (on_class or row.get("invoke_kind") == "static"):
            unfilled, arguments = owner, self._types.own_variables(owner or "")
        if body is None and owner is not None and name in _ITEMS:
            item = self._item(row, owner, arguments)
            if item:
                return item
        written = None if body is None else self._chosen(body, row, owner, arguments)
        if written is None and body is not None:
            written = self._index.declared.declared_returns.get(body)
            if written is not None and owner is not None:
                written = self._types.mapped(
                    written,
                    owner,
                    owner_of(body),
                    arguments,
                    self_type=made_on(row),
                    own_object=own_object,
                )
            if written is not None and callee is not None:
                written = self._types.solved(written, row, callee)
        if written is None and owner is not None:
            declaring, _ = dispatch.resolve(owner, name, str(row["descriptor"]))
            if declaring is not None:
                if self._overloads.refuse((declaring, name), row, owner, arguments):
                    return ()
                body = method_descriptor(declaring, name, str(row["descriptor"]))
                chosen = self._chosen(body, row, owner, arguments)
                written = self._index.declared.declared_returns.get(body)
            else:
                # No body read: the return a library's type header writes (ruled 2026-12-02,
                # a written return is the result's type).
                listed = _listed(self._index, self._types, owner, name)
                if (
                    listed is None
                    or (row.get("read") and self._getters.hands_out(listed))
                    or self._overloads.refuse(listed, row, owner, arguments)
                ):
                    return ()
                declaring, name = listed
                body = method_descriptor(declaring, name, str(row["descriptor"]))
                written = self._types.function_returns.get(listed)
                chosen = (
                    self._chosen(body, row, owner, arguments)
                    if written is None or names_a_variable(written) or on_class
                    else None
                )
            if chosen is not None:
                written = chosen
            elif written is not None:
                written = self._types.mapped(
                    written,
                    owner,
                    declaring,
                    arguments,
                    self_type=made_on(row),
                    own_object=own_object,
                )
        if body is None:
            return ()
        decorated = self._decorated_answers(row, body, name)
        if decorated is not None:
            return decorated
        if written is None:
            return ()
        held = written.get("arguments") or []
        if (name == ANEXT and written.get("symbol") in AWAITABLES and held) or (
            name == AWAIT and written.get("symbol") == GENERATOR and len(held) == 3
        ):
            # `async for` awaits what `__anext__` returns: the element is the awaited type,
            # as the scanner reads the step (`Awaits.await_type`); `await` gives what
            # `__await__`'s generator returns, its last argument (U8, `awaited`).
            written = held[-1]
        return tuple(
            replace(one, arguments=())
            if self._types.names_variable_of(unfilled, one.arguments)
            else one
            for one in self._answers_of(written)
        )

    def _chosen(
        self, method: str, row: Mapping[str, Any], owner: str | None, arguments: tuple[str, ...]
    ) -> Mapping[str, Any] | None:
        """What the overload of `method` that the call runs gives on an `owner`
        (`Overloads.returned`); None where the method has none, or which one is not known."""
        listed = owner_and_name(method)
        return self._overloads.returned(
            listed, row, owner or listed[0], arguments, self_type=made_on(row)
        )

    def _item(
        self, row: Mapping[str, Any], owner: str, arguments: tuple[str, ...]
    ) -> tuple[Answer, ...]:
        """What `d["one"]` and `d.get("one")` give where the class `owner` of `d` is a
        `TypedDict`: the type it writes for the key `one`, as an attribute's. Empty for a key
        that is no written text or that no class writes, for any other class, and for a default
        that is not `None`, which may be another type. `t[1]` on a `tuple[A, B]` is a `B`."""
        dispatch = self._index.dispatch
        given = row.get("arguments") or []
        if (
            owner == _TUPLE
            and len(arguments) > 1
            and [one.get("kind") for one in given] == ["number"]
        ):
            at = given[0]["value"]
            inside = isinstance(at, int) and -len(arguments) <= at < len(arguments)
            return self._answers_of(json.loads(arguments[at])) if inside else ()
        if (
            dispatch is None
            or not given
            or given[0].get("kind") != "string"
            or any(one.get("kind") != "null" for one in given[1:])
            or TYPED_DICTS.isdisjoint(dispatch.order_through_headers(owner)[0])
        ):
            return ()
        key = member_field(owner, str(given[0].get("value")))
        return self._attributes.declared(key, read_on=(owner, arguments))

    def _decorated_answers(
        self, row: Mapping[str, Any], body: str, name: str
    ) -> tuple[Answer, ...] | None:
        """What a call of the decorated name `name` gives by the type the name holds; None where
        the function's own declaration describes the call."""
        decorated = f"{owner_of(body)}{name}."
        if (
            decorated not in self._index.declared.static_fields
            or self._kept.keeps_type(decorated)
            # A read on an object runs the getter, which its own declaration describes.
            or (row.get("read") and self._getters.runs(body))
        ):
            return None
        # A decorated name holds what its decorators made (`f = dec(f)`, design
        # 2026-11-06-reading-decorators §3e): its call is that value's, which the
        # function's own declaration does not describe. The type the decorators' written
        # signatures give it (its field's, `_lru_cache_wrapper[Session]`, U4) does: the
        # call is that type's `__call__`, or what a plain callable is written to give
        # (`contextmanager`'s `Callable[_GeneratorContextManager[T]]`).
        holds = self._index.declared.declared_fields.get(decorated)
        if holds is None or name == CALL:
            return ()
        if holds.get("symbol") in CALLABLE_TYPES:
            return self._answers_of((holds.get("arguments") or [{}])[-1])
        return tuple(
            one
            for member, of_class, given in self._types.declared_classes_of(holds)
            if not of_class
            for one in self.declared_answers({**row, "name": CALL}, member, None, arguments=given)
        )

    def _answers_of(self, written: Mapping[str, Any]) -> tuple[Answer, ...]:
        """One declared answer per class the written type names."""
        return tuple(
            Answer(
                kind=LITERAL,
                value=member,
                literal_kind=SYMBOL,
                declared=True,
                class_object=of_class,
                arguments=given,
            )
            for member, of_class, given in self._types.declared_classes_of(written)
        )


def _written_in(row: Mapping[str, Any], at: int, answer: Answer) -> Mapping[str, Any]:
    """The call `row` with the value `answer` written as its argument `at`; `row` itself where
    the answer is no one value."""
    if answer.inexact or answer.narrowed or answer.replaceable:
        return row
    if answer.kind == ABSENT and answer.null:
        written: dict[str, Any] = {"kind": "null"}
    elif answer.kind == LITERAL and answer.literal_kind in _KIND_OF:
        written = {"kind": _KIND_OF[answer.literal_kind], "value": answer.value}
    else:
        return row
    arguments = list(row["arguments"])
    arguments[at] = {"keyword": arguments[at].get("keyword"), **written}
    return {**row, "arguments": arguments}


def made_on(row: Mapping[str, Any]) -> str | None:
    """The class of the object `super().m()` runs its parent's `m` on, the one that makes the
    call; None for any other call, made on an object of the class it names."""
    special = row.get("invoke_kind") == "special" and row.get("receiver") is None
    return owner_of(bare_descriptor(str(row["caller"]))) if special else None


def _listed(index: ValueIndex, types: TypeReads, owner: str, name: str) -> tuple[str, str] | None:
    """The function a call of `name` on `owner` runs where no body of it is read: the
    first type in `owner`'s lookup order whose header lists `name`, or whose class
    attribute `name` holds one function (`b = a`: the attribute is that function). None
    where no type read in the order has it, or the attribute holds anything else."""
    assert index.dispatch is not None
    order, _ = index.dispatch.order_through_headers(owner)
    for type_ in order:
        if (type_, name) in types.header_methods:
            return type_, name
        attribute = f"{type_}{name}."
        if index.edges.writers.get(attribute) or index.writes.produced.get(attribute):
            return None
        held = index.writes.constants.get(attribute, ())
        if not held:
            continue
        functions = {str(entry.get("symbol")) for _, entry in held}
        if len(functions) != 1 or any(entry.get("kind") != "lambda" for _, entry in held):
            return None
        return owner_and_name(bare_descriptor(functions.pop()))
    return None
