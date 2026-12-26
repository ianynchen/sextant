"""Reads what a call is written to give: the declared return of what it names, or the written
signature of a library method no body of which is read (`Returns` reads the bodies)."""

import json
from collections.abc import Mapping
from dataclasses import replace
from typing import Any

from sextant.application.resolve.base.overloads import Overloads
from sextant.application.resolve.base.type_arguments import names_a_variable, substituted
from sextant.application.resolve.base.value_index import (
    LITERAL,
    SYMBOL,
    UNRESOLVED,
    Answer,
    Reached,
    Trail,
    ValueIndex,
)
from sextant.application.resolve.base.written_types import (
    AWAIT,
    TypeReads,
    bound_owner,
    same_type,
    type_argument,
)
from sextant.application.resolve.values.attribute_types import AttributeTypes
from sextant.application.resolve.values.getters import Getters
from sextant.application.resolve.values.rows import (
    owner_and_name,
)
from sextant.application.resolve.values.terms import (
    ANEXT,
    CALL,
    READ_CALLEES,
    RECEIVER,
    SLOT,
    Frames,
)
from sextant.application.resolve.values.walking import Walking
from sextant.domain.facts import TypeRef
from sextant.domain.symbols import (
    ANY_TYPE,
    TYPE_OF_TYPE,
    bare_descriptor,
    member_field,
    method_descriptor,
    owner_of,
    with_descriptor,
)
from sextant.domain.type_solving import (
    ASYNC_ITERATORS,
    AWAITABLES,
    CALLABLE_TYPE,
    CALLABLE_TYPES,
    COROUTINE,
    GENERATOR,
    TYPED_DICTS,
)

# The reads of one item of a `TypedDict` by its key (`WrittenResults._item`).
_ITEMS = frozenset({"__getitem__", "get"})
_TUPLE = "builtins/tuple#"
# The function that reads the attribute its second argument names (`WrittenResults._named_read`).
_NAMED_READ = ("builtins#", "getattr")


class WrittenResults:
    """Answers a call with the type its written signature gives. One per walk."""

    def __init__(self, walk: Walking, attributes: AttributeTypes) -> None:
        self._walk = walk
        self._attributes = attributes
        self._index = walk.index
        self._types = walk.index.code.fold(TypeReads)
        self._overloads = walk.index.code.fold(Overloads)
        self._getters = walk.index.code.fold(Getters)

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
            return tuple(
                (trail, one) for one in self.declared_answers(row, owner, None, arguments=given)
            )
        found: list[Reached] = []
        for path, answer in self._walk.resolve((SLOT, *site, RECEIVER), trail, frames):
            held = self._types.arguments_as(answer, owner)
            declared = self.declared_answers(row, owner, None, arguments=held)
            if not declared:
                return ()
            found.extend((path, one) for one in declared)
        return tuple(found)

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

    def declared_answers(
        self,
        row: Mapping[str, Any],
        owner: str | None,
        body: str | None,
        callee: str | None = None,
        *,
        arguments: tuple[str, ...] = (),
        on_class: bool = False,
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
        call's arguments choose (`Overloads`)."""
        dispatch = self._index.dispatch
        if not self._walk.reader.declared_types or dispatch is None:
            return ()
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
                    written, owner, owner_of(body), arguments, self_type=made_on(row)
                )
            if written is not None and callee is not None:
                written = self._types.solved(written, row, callee)
        if written is None and owner is not None:
            declaring, _ = dispatch.resolve(owner, name, str(row["descriptor"]))
            if declaring is not None:
                body = method_descriptor(declaring, name, str(row["descriptor"]))
                chosen = self._chosen(body, row, owner, arguments)
                written = self._index.declared.declared_returns.get(body)
            else:
                # No body read: the return a library's type header writes (ruled 2026-12-02,
                # a written return is the result's type).
                listed = _listed(self._index, self._types, owner, name)
                if listed is None or (row.get("read") and self._getters.hands_out(listed)):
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
                    written, owner, declaring, arguments, self_type=made_on(row)
                )
        if body is None:
            return ()
        decorated = f"{owner_of(body)}{name}."
        if (
            decorated in self._index.declared.static_fields
            and not self._keeps_type(decorated)
            # A read on an object runs the getter, which its own declaration describes.
            and not (row.get("read") and self._getters.runs(body))
        ):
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
                for one in self.declared_answers(
                    {**row, "name": CALL}, member, None, arguments=given
                )
            )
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
            and self._overloads.is_a(held, str(bound_owner(one))) is False
            and self._overloads.is_a(str(bound_owner(one)), held) is False
            for one in written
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

    def _keeps_type(self, decorated: str) -> bool:
        """Whether every write of the decorated name `decorated` is a decorator call whose
        decorator's written signature, its type variables filled by what it takes (ruled
        2026-12-02; `type_solving`), gives a callable whose call gives what the function
        declares (`def d[F](f: F) -> F`, `def d[**P, T](f: Callable[P, T]) -> Callable[P,
        T]`, a factory's `singleton(key)(f)` returning such a `d`), applied to the function or
        to another such call: the function's own declaration still describes the name's
        call."""
        if self._index.edges.writers.get(decorated) or self._index.writes.constants.get(decorated):
            return False
        produced = self._index.writes.produced.get(decorated, ())
        return bool(produced) and all(
            self._kept_return(writer, entry) is not None for writer, entry in produced
        )

    def _kept_return(self, method: str, entry: Mapping[str, Any]) -> Mapping[str, Any] | None:
        """What a call of the value `entry` gives where every decorator call that made it
        keeps it: a function's written return, or what a decorator call on a value that
        keeps one gives, where its written signature gives the same. None for anything
        else."""
        if entry.get("kind") == "lambda":
            function = bare_descriptor(str(entry.get("symbol")))
            written = self._index.declared.declared_returns.get(function)
            if (
                written is None
                or with_descriptor(method, function) not in self._index.declared.coroutines
                or written.get("symbol") in ASYNC_ITERATORS
            ):
                return written
            # A call of an `async def` gives a coroutine of what it writes.
            unknown = {"symbol": ANY_TYPE}
            return {"symbol": COROUTINE, "arguments": [unknown, unknown, written]}
        if entry.get("kind") != UNRESOLVED:
            return None
        source = entry.get("source")
        ordinals = (
            () if source is None else self._index.edges.producers.get((method, int(source)), ())
        )
        site = None if not ordinals else self._index.calls.sites.get((method, min(ordinals)))
        if site is not None:
            self._walk.depends((READ_CALLEES, (method, min(ordinals))))
        callees = (
            () if site is None else self._index.call_edges.callees.get((method, min(ordinals)), ())
        )
        arguments = [] if site is None else site.get("arguments") or []
        if not callees or len(arguments) != 1:
            return None
        (argument,) = arguments
        given = self._kept_return(method, argument)
        if given is None:
            return None
        taken = TypeRef(symbol=CALLABLE_TYPE, arguments=[TypeRef.model_validate(given)])
        for callee in callees:
            written = self._index.declared.declared_returns.get(bare_descriptor(callee))
            parameter = self._index.declared.declared_parameters.get((callee, 0))
            if written is None or parameter is None:
                return None
            solved = {
                name: typed.model_dump(exclude_none=True)
                for name, typed in self._types.type_variables(
                    [TypeRef.model_validate(parameter)], [taken]
                ).items()
            }
            # The decorator's result, and what calling it gives: a callable's last argument.
            made = substituted(written, solved)
            held = made.get("arguments") or []
            gives = (
                substituted(held[-1], solved)
                if made.get("symbol") in CALLABLE_TYPES and held
                else None
            )
            if gives is None or not same_type(_awaited(gives), _awaited(given)):
                return None
        return given


def _awaited(written: Mapping[str, Any]) -> Mapping[str, Any]:
    """`written`, each awaitable of a type as one: a decorator that takes `Awaitable[R]` and
    gives `Coroutine[Any, Any, R]` keeps what awaiting the function's call gives."""
    held = written.get("arguments") or []
    if written.get("symbol") not in AWAITABLES or not held:
        return written
    return {"symbol": COROUTINE, "arguments": [held[-1]]}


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
