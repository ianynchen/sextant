"""Reads what a called body returns."""

from collections.abc import Mapping
from dataclasses import replace
from typing import Any

from sextant.application.resolve.base.type_arguments import substituted
from sextant.application.resolve.base.value_index import (
    ABSENT,
    LITERAL,
    SYMBOL,
    UNRESOLVED,
    Answer,
    Reached,
    Step,
    Trail,
    ValueIndex,
)
from sextant.application.resolve.base.written_types import (
    AWAIT,
    SELF,
    TypeReads,
    bound_owner,
    same_type,
)
from sextant.application.resolve.values.attribute_types import AttributeTypes
from sextant.application.resolve.values.decided import Decided
from sextant.application.resolve.values.paths import an_arm_of_a_write, combine, unresolved
from sextant.application.resolve.values.rows import (
    called_function,
    made_on_self,
    owner_and_name,
)
from sextant.application.resolve.values.statements import StatedReturns
from sextant.application.resolve.values.terms import (
    ANEXT,
    CALL,
    EXTERNAL,
    NOT_READABLE,
    PASSED,
    READ_CALLEES,
    RECEIVER,
    RESULT_CALLS,
    RETURN_OF,
    SLOT,
    Frames,
)
from sextant.application.resolve.values.walking import Walking
from sextant.domain.facts import TypeRef
from sextant.domain.symbols import (
    ANY_TYPE,
    bare_descriptor,
    method_descriptor,
    method_name,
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
)


class Returns:
    """Reads what a called body returns.

    One per walk: it holds its walk (`Walking`), which works out every position it reads,
    `Decided` and `AttributeTypes`."""

    def __init__(self, walk: Walking, decided: Decided, attributes: AttributeTypes) -> None:
        self._walk = walk
        self._attributes = attributes
        self._decided = decided
        self._index = walk.index
        self._types = walk.index.code.fold(TypeReads)
        self._statements = walk.index.code.fold(StatedReturns)

    def runs_coroutines(self, site: tuple[str, int]) -> bool:
        """Whether every callee of the call `site` is written `async def` (U9)."""
        self._walk.depends((READ_CALLEES, site))
        callees = self._index.call_edges.callees.get(site, ())
        return bool(callees) and all(
            callee in self._index.declared.coroutines for callee in callees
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

    def bound_returns(
        self,
        site: tuple[str, int],
        row: Mapping[str, Any],
        value: int,
        trail: Trail,
        frames: "Frames",
    ) -> tuple[Reached, ...]:
        """What a call with no owner in its facts hands back (spec 2026-11-06 §3b): its
        receiver, read on this path, names the type whose method runs (`bound_owner`); the
        answer is that method's returns, read in its frame, on the receiver's own path — so
        a helper called with a `Session` on one path and a `Client` on another returns what
        `Session`'s method returns on the first and `Client`'s on the second, never both on
        either (ruling M-1). The step written is a return crossing's, as `value` writes for
        a call `return_flows` names. A receiver path naming no type answers its own reason;
        a type whose method has no body read here answers `external` where the lookup left
        the scanned code, and `not_readable` where it did not."""
        method, ordinal = site
        dispatch = self._index.dispatch
        reached: list[Reached] = []
        for path, answer in self._walk.resolve((SLOT, method, ordinal, RECEIVER), trail, frames):
            # **Calling a function value runs that function** (ruling R29): the call returns
            # what its body returns, read in its frame — a decorator factory's inner
            # `decorator(endpoint)` hands back the function it was applied to. The body is the
            # one `call_edges` bound this call to, named by the value.
            function = called_function(answer) if row["name"] == CALL else None
            bodies = [
                callee
                for callee in self._walk.depended(site)
                if function is not None and bare_descriptor(callee) == function
            ]
            if bodies:
                entered = False
                for callee in bodies:
                    for return_ordinal, entry in self._index.returned.values.get(callee, ()):
                        step = Step(
                            (RETURN_OF, method, value), f"{callee} returns {return_ordinal}"
                        )
                        merged = combine(path, (step,))
                        if merged is None:
                            continue
                        entered = True
                        inner = frames + ((callee, (method, ordinal)),)
                        for ran in self._decided.ran(entry, callee, merged, inner, returned=True):
                            read = self._walk.entry(
                                entry, callee, (RETURN_OF, callee, return_ordinal), ran, inner
                            )
                            # The value called IS that `def`'s function, so its written return
                            # is the call's type (A4), unless a value model's wrapper stands
                            # for it (`result_calls`: `contextmanager`'s call is the manager).
                            reached.extend(
                                read
                                if _wrapped(self._index, self._statements, path)
                                else self.typed_returns(read, site, callee, through_value=True)
                            )
                if not entered:
                    # A body that states no return this path can enter (none written, or every
                    # one on another path): the value is not read, and the path says so.
                    reached.append((path, unresolved(NOT_READABLE)))
                continue
            owner = bound_owner(answer)
            if owner is not None and row["name"] == CALL and answer.class_object:
                # Calling a class constructs it (ruling R37): an instance of that class, as
                # declared as the class was (`type[X]`, A11).
                reached.append(
                    (
                        path,
                        Answer(
                            kind=LITERAL,
                            value=owner,
                            literal_kind=SYMBOL,
                            declared=answer.declared,
                        ),
                    )
                )
                continue
            if owner is None or dispatch is None:
                reached.append(
                    (path, answer if answer.kind == UNRESOLVED else unresolved(NOT_READABLE))
                )
                continue
            held = self._attributes.answers(row, owner, path, frames, answer.arguments)
            if held is not None:
                reached.extend(
                    self._with_getters(
                        held, site, row, value, path, frames, owner, answer.arguments
                    )
                )
                continue
            read_from = self._bodies(site, row, value, path, frames, owner, answer.arguments)
            if read_from is not None:
                reached.extend(read_from)
            else:
                declared = self.declared_answers(row, owner, None, arguments=answer.arguments)
                if declared:
                    reached.extend((path, answer) for answer in declared)
                    continue
                unread = dispatch.boundary(owner, str(row["name"]), str(row["descriptor"]))
                reached.append((path, unresolved(NOT_READABLE if unread is None else EXTERNAL)))
        return tuple(reached)

    def _bodies(
        self,
        site: tuple[str, int],
        row: Mapping[str, Any],
        value: int,
        path: Trail,
        frames: "Frames",
        owner: str,
        arguments: tuple[str, ...],
        only: frozenset[str] | None = None,
    ) -> tuple[Reached, ...] | None:
        """What each body the call `row` can run on an `owner` gives, those of `only` where it is
        given; None where none was read."""
        dispatch, method, ordinal = self._index.dispatch, *site
        assert dispatch is not None
        reached: list[Reached] = []
        found = False
        for callee in dispatch.candidates({**row, "owner": owner}):
            if only is not None and bare_descriptor(callee) not in only:
                continue
            selfish = self.self_answers(row, callee, owner)
            if selfish:
                found = True
                reached.extend((path, answer) for answer in selfish)
                continue
            for return_ordinal, entry in self._index.returned.values.get(callee, ()):
                found = True
                step = Step((RETURN_OF, method, value), f"{callee} returns {return_ordinal}")
                merged = combine(path, (step,))
                if merged is None:
                    continue
                inner = frames + ((callee, (method, ordinal)),)
                for ran in self._decided.ran(entry, callee, merged, inner, returned=True):
                    reached.extend(
                        self.typed_returns(
                            self._walk.entry(
                                entry, callee, (RETURN_OF, callee, return_ordinal), ran, inner
                            ),
                            site,
                            callee,
                            owner,
                            arguments=arguments,
                        )
                    )
        return tuple(reached) if found else None

    def attribute(
        self,
        site: tuple[str, int],
        row: Mapping[str, Any],
        value: int,
        trail: Trail,
        frames: "Frames",
    ) -> tuple[Reached, ...] | None:
        """What the attribute read `row` gives on the class its facts name (`AttributeTypes`), and
        on each class below it that runs a getter there."""
        given, owner = self._types.receiver_arguments(row), str(row["owner"])
        held = self._attributes.answers(row, owner, trail, frames, given)
        if held is None:
            return None
        return self._with_getters(held, site, row, value, trail, frames, owner, given)

    def _with_getters(
        self,
        held: tuple[Reached, ...],
        site: tuple[str, int],
        row: Mapping[str, Any],
        value: int,
        path: Trail,
        frames: "Frames",
        owner: str,
        arguments: tuple[str, ...],
    ) -> tuple[Reached, ...]:
        """`held`, what the attribute read `row` gives on the classes that hold a value, and what
        the getters it runs on the others give: the type each is written to return, once (the
        path cap counts each answer), and its body's answers where none is written."""
        written, unwritten = self._attributes.got(row, owner, arguments)
        known = {answer for _, answer in held}
        read = (
            self._bodies(site, row, value, path, frames, owner, arguments, unwritten)
            if unwritten
            else None
        )
        return (*held, *((path, one) for one in written if one not in known), *(read or ()))

    def self_answers(
        self, row: Mapping[str, Any], callee: str, owner: object
    ) -> tuple[Answer, ...]:
        """For the type reader, what a call of a method declared `-> Self` gives on this
        path: the class the call was made through, `owner` — exactly, where the walk bound
        it; where the call is made on the method's own receiver (`self.m()`, `cls.m()`, no
        receiver in the facts), that class or any subclass, one answer each (ruling R37's
        list). The body is not read for it: what it builds (`cls()`) is that same class.
        Empty where the method does not declare `Self`, or nothing named the class."""
        if not self._walk.reader.declared_types or owner is None:
            return ()
        written = self._index.declared.declared_returns.get(bare_descriptor(callee))
        if written is None or written.get("symbol") != SELF:
            return ()
        if str(row["name"]) != method_name(bare_descriptor(callee)):
            return ()
        if (
            f"{owner_of(bare_descriptor(callee))}{row['name']}."
            in self._index.declared.static_fields
        ):
            return ()
        named = _made_on(row) or str(owner)
        if made_on_self(row):
            return tuple(
                replace(answer, declared=True) if answer.kind == LITERAL else answer
                for _, answer in constructed_through(self._index, named, ())
            )
        return (Answer(kind=LITERAL, value=named, literal_kind=SYMBOL, declared=True),)

    def typed_returns(
        self,
        reached: tuple[Reached, ...],
        site: tuple[str, int],
        callee: str,
        owner: str | None = None,
        *,
        through_value: bool = False,
        arguments: tuple[str, ...] = (),
    ) -> tuple[Reached, ...]:
        """For the type reader, each return path of `callee` the body answers with no type
        answered instead with the type the method declares (`declared_answers`), an
        `external` path too (ruled 2026-12-02: a written return is the result's type): the
        body's own answer stays wherever it names a type, a function or `None`. Every other reader
        gets `reached` as it is. A call that names the method takes its declaration; so does a
        `__call__` that reaches the function's body through a value (`through_value`, A4: the
        value called is that `def`'s function, ruling R29): a wrapper a decorator made is the
        wrapper's `def`, whose own written return applies. `arguments` are the receiver's type
        arguments (A12, `mapped`)."""
        if not self._walk.reader.declared_types:
            return reached
        row = self._index.calls.sites.get(site)
        if row is None or (
            not through_value and str(row["name"]) != method_name(bare_descriptor(callee))
        ):
            return reached
        found: list[Reached] = []
        named = owner if owner is not None else row.get("owner")
        given = arguments or self._types.receiver_arguments(row)
        once: list[tuple[Answer, ...]] = []

        def written() -> tuple[Answer, ...]:
            # The written return is one answer for every path: asked once (review 2).
            if not once:
                once.append(
                    self.declared_answers(
                        row,
                        None if named is None else str(named),
                        bare_descriptor(callee),
                        callee,
                        arguments=given,
                    )
                )
            return once[0]

        for path, answer in reached:
            # A `None` the body gives where the written return admits no `None` (ruling R21:
            # a written return is the type, `-> PublisherClient` over a field that is `None`
            # until a test fills it) is answered with the type, as an open path is. Only the
            # `None` arm of a name written under a test: a `None` handed in and returned under
            # a test (`if t is not None: return t`) stays, as R21 does not cover it (cost:
            # the type a library writes there opens every class under it).
            if answer.declared and bound_owner(answer) is not None:
                # Two written types hold for the result, the type a declaration in the body
                # gives (`for p in self.prices` over `Sequence[Price]`) and the function's
                # written return: where the return names subclasses of it (a `TypeIs` test
                # chose them, `-> SeatPrice | None`), those are the result (fix round 2).
                narrower = self._types.narrower_classes(answer, written())
                if narrower:
                    found.extend((path, one) for one in narrower)
                    continue
            if answer.kind != UNRESOLVED and not (
                answer.kind == ABSENT
                and answer.null
                and an_arm_of_a_write(path, callee)
                and self._types.admits_no_none(callee)
            ):
                found.append((path, answer))
                continue
            declared = written()
            # A written return is the result's type for the owner of a call (ruled
            # 2026-12-02): it replaces the open path, `external` included.
            if declared:
                found.extend((path, one) for one in declared)
            else:
                found.append((path, answer))
        return tuple(found)

    def declared_answers(
        self,
        row: Mapping[str, Any],
        owner: str | None,
        body: str | None,
        callee: str | None = None,
        *,
        arguments: tuple[str, ...] = (),
    ) -> tuple[Answer, ...]:
        """The types a call's result is DECLARED to be, for the type reader: what `body`
        (the method a return path came from, `callee` with its coordinates) declares, its
        own type variables filled by the call's arguments (`solved`), else what the method
        the call names on `owner` declares (its lookup order's first declaration). One answer
        per class of a written union; none where the type names no class: `Any`, the root
        type, `None`, a type variable left unfilled, a type the file did not name. The class's
        own type variables are filled by the receiver's type `arguments` (A12, `mapped`); a
        library method written as overloads that return different types takes the one the
        call's arguments choose (`overload`)."""
        dispatch = self._index.dispatch
        if not self._walk.reader.declared_types or dispatch is None:
            return ()
        name = str(row["name"])
        written = None if body is None else self._index.declared.declared_returns.get(body)
        if written is not None and body is not None and owner is not None:
            written = self._types.mapped(
                written, owner, owner_of(body), arguments, self_type=_made_on(row)
            )
        if written is not None and callee is not None:
            written = self._types.solved(written, row, callee)
        if written is None and owner is not None:
            declaring, _ = dispatch.resolve(owner, name, str(row["descriptor"]))
            if declaring is not None:
                written = self._index.declared.declared_returns.get(
                    method_descriptor(declaring, name, str(row["descriptor"]))
                )
            else:
                # No body read: the return a library's type header writes (ruled 2026-12-02,
                # a written return is the result's type).
                listed = _listed(self._index, self._types, owner, name)
                if listed is None:
                    return ()
                declaring, name = listed
                written = self._types.function_returns.get(listed) or self._types.overload(
                    listed, row
                )
            body = method_descriptor(declaring, name, str(row["descriptor"]))
            if written is not None:
                written = self._types.mapped(
                    written, owner, declaring, arguments, self_type=_made_on(row)
                )
        if body is None:
            return ()
        decorated = f"{owner_of(body)}{name}."
        if decorated in self._index.declared.static_fields and not self._keeps_type(decorated):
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
        return self._answers_of(written)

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


def constructed_through(index: ValueIndex, owner: str, trail: Trail) -> tuple[Reached, ...]:
    """The classes a call of the class object `owner` may construct: `owner` and each of
    its subtypes, one answer each, and `external` where one of their lookup orders left
    the scanned code."""
    dispatch = index.dispatch
    types = [owner, *(() if dispatch is None else dispatch.subtypes.get(owner, ()))]
    reached: list[Reached] = [
        (trail, Answer(kind=LITERAL, value=type_, literal_kind=SYMBOL)) for type_ in types
    ]
    if dispatch is not None and any(dispatch.order_boundary(t) is not None for t in types):
        reached.append((trail, unresolved(EXTERNAL)))
    return tuple(reached)


def _wrapped(index: ValueIndex, statements: StatedReturns, path: Trail) -> bool:
    """Whether `path` read its function value through a call a value model states runs
    its argument (`result_calls`): the value stands for a wrapper, not the `def`."""
    for step in path:
        if step.context[0] != PASSED:
            continue
        row = index.calls.sites.get((str(step.context[1]), int(str(step.context[2]))))
        stated = None if row is None else statements.of(row)
        if stated is not None and stated[0] == RESULT_CALLS:
            return True
    return False


def _made_on(row: Mapping[str, Any]) -> str | None:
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
