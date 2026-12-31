"""Reads what a called body returns."""

from collections.abc import Mapping
from dataclasses import replace
from typing import Any

from sextant.application.resolve.base.overloads import Overloads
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
)
from sextant.application.resolve.values.attribute_types import AttributeTypes
from sextant.application.resolve.values.decided import Decided
from sextant.application.resolve.values.kept_decorators import KeptDecorators
from sextant.application.resolve.values.own_object import OwnObject
from sextant.application.resolve.values.paths import an_arm_of_a_write, combine, unresolved
from sextant.application.resolve.values.possible_classes import PossibleClasses
from sextant.application.resolve.values.rows import (
    called_function,
    made_on_self,
)
from sextant.application.resolve.values.statements import StatedReturns
from sextant.application.resolve.values.terms import (
    CALL,
    EXTERNAL,
    NOT_READABLE,
    PASSED,
    READ_CALLEES,
    RECEIVER,
    RESULT_CALLS,
    RETURN_OF,
    RUNS_ON,
    SLOT,
    Frames,
)
from sextant.application.resolve.values.walking import Walking
from sextant.application.resolve.values.written_results import WrittenResults, made_on
from sextant.domain.symbols import (
    bare_descriptor,
    member_field,
    method_descriptor,
    method_name,
    owner_of,
    with_descriptor,
)


class Returns:
    """Reads what a called body returns.

    One per walk: it holds its walk (`Walking`), which works out every position it reads,
    `Decided`, `AttributeTypes` and `OwnObject`."""

    def __init__(
        self,
        walk: Walking,
        decided: Decided,
        attributes: AttributeTypes,
        kept: KeptDecorators,
        own_object: OwnObject,
    ) -> None:
        self._walk = walk
        self._attributes = attributes
        self._decided = decided
        self._own_object = own_object
        self._index = walk.index
        self._types = walk.index.code.fold(TypeReads)
        self._statements = walk.index.code.fold(StatedReturns)
        self._possible = walk.index.code.fold(PossibleClasses)
        self._overloads = walk.index.code.fold(Overloads)
        self.written = WrittenResults(walk, attributes, kept)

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
        return self.written.declared_answers(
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
                wrapped = _wrapped(self._index, self._statements, path)
                for callee in bodies:
                    written = (
                        ()
                        if wrapped
                        else self.written.first(row, callee, path, frames, through_value=True)
                    )
                    if written:
                        entered = True
                        reached.extend(written)
                        continue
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
                                if wrapped
                                else self.typed_returns(
                                    read, site, callee, frames, through_value=True
                                )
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
                            arguments=answer.arguments,
                        ),
                    )
                )
                continue
            if owner is None or dispatch is None:
                reached.append(
                    (path, answer if answer.kind == UNRESOLVED else unresolved(NOT_READABLE))
                )
                continue
            held = self._read_on(site, row, value, owner, path, frames, answer)
            if held is not None:
                reached.extend(held)
                continue
            read_from = self._bodies(
                site,
                value,
                path,
                frames,
                owner,
                answer.arguments,
                on_class=answer.class_object,
            )
            if read_from is not None:
                reached.extend(read_from)
            else:
                declared = self.written.called(
                    site,
                    row,
                    owner,
                    path,
                    frames,
                    answer.arguments,
                    on_class=answer.class_object,
                )
                if declared:
                    reached.extend(declared)
                    continue
                unread = dispatch.boundary(owner, str(row["name"]), str(row["descriptor"]))
                reached.append((path, unresolved(NOT_READABLE if unread is None else EXTERNAL)))
        return tuple(reached)

    def _bodies(
        self,
        site: tuple[str, int],
        value: int,
        path: Trail,
        frames: "Frames",
        owner: str,
        arguments: tuple[str, ...],
        only: frozenset[str] | None = None,
        *,
        on_class: bool = False,
    ) -> tuple[Reached, ...] | None:
        """What each body the call `site` can run on an `owner`, or on that class itself
        (`on_class`), gives, those of `only` where it is given; None where none was read."""
        dispatch, method, ordinal = self._index.dispatch, *site
        assert dispatch is not None
        row = self._index.calls.sites[site]
        own = self._called_on(row, method, path, frames)
        reached: list[Reached] = []
        found = False
        for callee in dispatch.candidates({**row, "owner": owner}):
            if only is not None and bare_descriptor(callee) not in only:
                continue
            if not self._possible.runs(callee, owner, arguments):
                continue
            selfish = self.self_answers(row, callee, owner, arguments)
            if selfish:
                found = True
                reached.extend((path, answer) for answer in selfish)
                continue
            written = self.written.first(
                row, callee, path, frames, owner, arguments=arguments, on_class=on_class
            )
            if written:
                found = True
                reached.extend(new for new in written if new not in reached)
                continue
            classes = self._possible.of(owner, arguments)
            classes = classes if own is None else classes & own or classes
            on = Step((RUNS_ON, callee, site, classes, (owner, arguments)), RUNS_ON)
            for return_ordinal, entry in self._index.returned.values.get(callee, ()):
                found = True
                step = Step((RETURN_OF, method, value), f"{callee} returns {return_ordinal}")
                merged = combine(path, (step,))
                if merged is None:
                    continue
                inner = frames + ((callee, (method, ordinal)),)
                for ran in self._decided.ran(entry, callee, merged, inner, returned=True):
                    # The body runs on the object this path found, which its facts do not name.
                    found_on = (*ran, on)
                    read = self._walk.entry(
                        entry, callee, (RETURN_OF, callee, return_ordinal), found_on, inner
                    )
                    reached.extend(
                        self.typed_returns(
                            tuple(
                                (tuple(step for step in one if step != on), answer)
                                for one, answer in read
                            ),
                            site,
                            callee,
                            frames,
                            owner,
                            arguments=arguments,
                            on_class=on_class,
                        )
                    )
        return tuple(reached) if found else None

    def _called_on(
        self, row: Mapping[str, Any], method: str, path: Trail, frames: "Frames"
    ) -> frozenset[str] | None:
        """`OwnObject.called_on`, for the reader that asks it of every call (`on_one_object`)."""
        if not self._walk.reader.on_one_object:
            return None
        return self._own_object.called_on(row, method, path, frames)

    def constructs(
        self, site: tuple[str, int], row: Mapping[str, Any], trail: Trail, frames: "Frames"
    ) -> tuple[Reached, ...]:
        """The objects a call of the class object the facts name (`kind()`) may make, with the
        type arguments the class is written with (`kind: type[Rows[One]]`)."""
        given = self.written.arguments_of(site, row, trail, frames)
        return constructed_through(self._index, str(row["owner"]), trail, given)

    def attribute(
        self,
        site: tuple[str, int],
        row: Mapping[str, Any],
        value: int,
        trail: Trail,
        frames: "Frames",
    ) -> tuple[Reached, ...] | None:
        """What the attribute read `row` gives on the class its facts name (`AttributeTypes`), and
        on each class below it that runs a getter there. Where a descriptor gives the class another
        value than an object, the receiver's own paths say which of the two is read."""
        given = self.written.arguments_of(site, row, trail, frames)
        owner = str(row["owner"])
        if not self._walk.reader.declared_types:
            return self._held(site, row, value, owner, trail, frames, given)
        if self._attributes.differs_on_class(row, owner, given) and any(
            answer.class_object
            for _, answer in self._walk.resolve((SLOT, *site, RECEIVER), trail, frames)
        ):
            return self.bound_returns(site, row, value, trail, frames)
        held = self._attributes.answers(row, owner, trail, frames, given)
        if held is None:
            return None
        return self._with_getters(held, site, row, value, trail, frames, owner, given)

    def _read_on(
        self,
        site: tuple[str, int],
        row: Mapping[str, Any],
        value: int,
        owner: str,
        path: Trail,
        frames: "Frames",
        on: Answer,
    ) -> tuple[Reached, ...] | None:
        """What the attribute read `row` gives on the object `on`, an `owner` the path found: its
        type for the type reader, the value the object holds for every other. None for a call."""
        if not self._walk.reader.declared_types:
            if on.class_object:
                return None
            return self._held(site, row, value, owner, path, frames, on.arguments)
        held = self._attributes.answers(row, owner, path, frames, on.arguments, on.class_object)
        if held is None:
            return None
        return self._with_getters(held, site, row, value, path, frames, owner, on.arguments)

    def _held(
        self,
        site: tuple[str, int],
        row: Mapping[str, Any],
        value: int,
        owner: str,
        path: Trail,
        frames: "Frames",
        arguments: tuple[str, ...],
    ) -> tuple[Reached, ...] | None:
        """The value the attribute read `row` gives on an `owner`: `config.url` is what
        `config.getUrl()` gives, so it is read as a call of a method `return self.url` on that
        object, and what the class's own getter returns where it runs one. None for a call, for
        the type reader, and where no code read here writes the attribute."""
        if self._walk.reader.declared_types or not row.get("read"):
            return None
        own = self._called_on(row, site[0], path, frames)
        getters, on = self._attributes.split(row, owner, arguments, own)
        symbol = member_field(owner, str(row["name"]))
        if not self._attributes.assigning(symbol) and not self._attributes.declares(symbol):
            on = frozenset()
        if not getters and not on:
            return None
        reached: list[Reached] = []
        if on:
            reader = with_descriptor(site[0], method_descriptor(owner, str(row["name"]), "()"))
            step = Step((RUNS_ON, reader, site, on, (owner, arguments)), RUNS_ON)
            read = self._walk.entry(
                {"kind": "field", "symbol": symbol},
                reader,
                (RETURN_OF, reader, 0),
                (*path, step),
                (*frames, (reader, site)),
            )
            reached.extend(
                (tuple(each for each in one if each != step), answer) for one, answer in read
            )
        if getters:
            ran = self._bodies(site, value, path, frames, owner, arguments, frozenset(getters))
            reached.extend(ran or ())
        return tuple(reached)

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
            self._bodies(site, value, path, frames, owner, arguments, unwritten)
            if unwritten
            else None
        )
        return (*held, *((path, one) for one in written if one not in known), *(read or ()))

    def itself(
        self,
        produced: tuple[str, int],
        row: Mapping[str, Any] | None,
        callee: str,
        trail: Trail,
        arguments: tuple[str, ...],
    ) -> tuple[Reached, ...] | None:
        """`self_answers` of a call whose class the facts name, on the path they are reached by;
        None where there is none."""
        answers = () if row is None else self.self_answers(row, callee, row["owner"], arguments)
        if not answers:
            return None
        merged = combine(trail, (Step((RETURN_OF, *produced), f"{callee} returns Self"),))
        return () if merged is None else tuple((merged, answer) for answer in answers)

    def self_answers(
        self,
        row: Mapping[str, Any],
        callee: str,
        owner: object,
        arguments: tuple[str, ...] = (),
    ) -> tuple[Answer, ...]:
        """For the type reader, what a call of a method declared `-> Self` gives on this
        path: the class the call was made through, `owner` with its type `arguments` — exactly, where the walk bound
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
        named = made_on(row) or str(owner)
        if made_on_self(row):
            return tuple(
                replace(answer, declared=True) if answer.kind == LITERAL else answer
                for _, answer in constructed_through(self._index, named, ())
            )
        given = arguments if named == owner else ()
        return (
            Answer(kind=LITERAL, value=named, literal_kind=SYMBOL, declared=True, arguments=given),
        )

    def typed_returns(
        self,
        reached: tuple[Reached, ...],
        site: tuple[str, int],
        callee: str,
        frames: "Frames",
        owner: str | None = None,
        *,
        through_value: bool = False,
        arguments: tuple[str, ...] = (),
        on_class: bool = False,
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
        once: list[tuple[Answer, ...]] = []

        def written() -> tuple[Answer, ...]:
            # The written return is one answer for every path: asked once (review 2).
            if not once:
                once.append(
                    self.written.of_callee(
                        row, callee, frames, owner, through_value, arguments, on_class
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
            if bound_owner(answer) and (answer.declared or self._types.leaves_open(answer)):
                # Two written types hold for the result, the type a declaration in the body
                # gives (`for p in self.prices` over `Sequence[Price]`) and the function's
                # written return: where the return names subclasses of it (a `TypeIs` test
                # chose them, `-> SeatPrice | None`), those are the result (fix round 2). An
                # object the body makes is of its own class, and takes the type arguments the
                # return writes for that class (`return Rows(One)` in `-> Rows[One]`).
                narrower = self._types.narrower_classes(
                    answer, written(), subclasses=answer.declared
                )
                if narrower:
                    found.extend(
                        (path, one if answer.declared else replace(answer, arguments=one.arguments))
                        for one in narrower
                    )
                    continue
            if (
                answer.kind != UNRESOLVED
                and not (
                    answer.kind == ABSENT
                    and answer.null
                    and an_arm_of_a_write(path, callee)
                    and self._types.admits_no_none(callee)
                )
                and not (bound_owner(answer) and self._overloads.rules_out(written(), answer))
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


def constructed_through(
    index: ValueIndex, owner: str, trail: Trail, arguments: tuple[str, ...] = ()
) -> tuple[Reached, ...]:
    """The classes a call of the class object `owner`, written with the type `arguments`
    (`type[Rows[One]]`), may construct: `owner` and each of its subtypes that can be one, one
    answer each, and `external` where one of their lookup orders left the scanned code."""
    dispatch = index.dispatch
    below = () if dispatch is None else dispatch.subtypes.get(owner, ())
    if arguments:
        possible = index.code.fold(PossibleClasses).of(owner, arguments)
        below = [one for one in below if one in possible]
    types = [owner, *below]
    reached: list[Reached] = [
        (
            trail,
            Answer(
                kind=LITERAL,
                value=type_,
                literal_kind=SYMBOL,
                arguments=arguments if type_ == owner else (),
            ),
        )
        for type_ in types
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
