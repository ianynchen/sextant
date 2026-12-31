"""Reads the call that produced a value id."""

from collections.abc import Mapping
from dataclasses import replace
from typing import Any

from sextant.application.resolve.base.dispatch import DYNAMIC
from sextant.application.resolve.base.value_index import (
    ABSENT,
    ADDRESS,
    INIT,
    LITERAL,
    SYMBOL,
    Answer,
    Reached,
    Step,
    Trail,
)
from sextant.application.resolve.base.written_types import AWAIT
from sextant.application.resolve.values.class_reads import ClassReads
from sextant.application.resolve.values.decided import Decided
from sextant.application.resolve.values.elements import enumerated
from sextant.application.resolve.values.identity import CallIdentity
from sextant.application.resolve.values.own_object import OwnObject
from sextant.application.resolve.values.paths import combine, only, unresolved
from sextant.application.resolve.values.possible_classes import PossibleClasses
from sextant.application.resolve.values.returns import Returns
from sextant.application.resolve.values.rows import overload_of
from sextant.application.resolve.values.stated import StatedValues
from sextant.application.resolve.values.statements import StatedReturns
from sextant.application.resolve.values.terms import (
    ALL_STRINGS,
    EXTERNAL,
    NOT_READABLE,
    PRODUCED,
    READ_REACHED,
    RECEIVER,
    RETURN_OF,
    SLOT,
    Frames,
)
from sextant.application.resolve.values.walking import Walking
from sextant.application.resolve.values.windows import Windows, construction

# The static call a subscripted type form is read as (`ingress/extract/python/protocols.py`).
_SUBSCRIPTED = "__class_getitem__"


class Producers:
    """Reads the call that produced a value id.

    One per walk: it holds its walk (`Walking`), which works out every position it reads, and
    `Windows`, `Returns`, `CallIdentity`, `StatedValues`, `Decided` and
    `OwnObject`."""

    def __init__(
        self,
        walk: Walking,
        windows: Windows,
        returns: Returns,
        identity: CallIdentity,
        stated: StatedValues,
        decided: Decided,
        own_object: OwnObject,
    ) -> None:
        self._walk = walk
        self._windows = windows
        self._returns = returns
        self._identity = identity
        self._stated = stated
        self._decided = decided
        self._own_object = own_object
        self._index = walk.index
        self._classes = walk.index.code.fold(ClassReads)
        self._possible = walk.index.code.fold(PossibleClasses)
        self._statements = walk.index.code.fold(StatedReturns)

    def value(self, method: str, value: int, trail: Trail, frames: "Frames") -> tuple[Reached, ...]:
        """Where a value in `method` came from (`_produced`); for the type reader, a value the
        code reads through `await` (its producing call `awaited`, U8) is what awaiting it
        gives (`awaited`)."""
        reached = self._produced(method, value, trail, frames)
        producers = self._index.edges.producers.get((method, value), ())
        site = (method, min(producers)) if producers else None
        row = None if site is None else self._index.calls.sites.get(site)
        if (
            not self._walk.reader.declared_types
            or site is None
            or row is None
            or not row.get("awaited")
        ):
            return reached
        if str(row["name"]) == AWAIT:
            # `await <name>`: the protocol call stands for the await of its receiver's value,
            # read as an awaited call's result is; the receiver's own producer decides U9.
            reached = self._walk.resolve((SLOT, method, site[1], RECEIVER), trail, frames)
            held = row.get("receiver")
            inner = () if held is None else self._index.edges.producers.get((method, int(held)), ())
            site = (method, min(inner)) if inner else None
        if site is not None and self._returns.runs_coroutines(site):
            # The call runs `async def`s (U9): each already gives its written return, the
            # awaited value, so `await` reads nothing further.
            return reached
        return tuple(
            (path, one)
            for path, answer in reached
            for one in self._returns.written.awaited(row, answer)
        )

    def _read_before_body(
        self, made: tuple[str, int], value: int, trail: Trail, frames: "Frames"
    ) -> tuple[Reached, ...] | None:
        """What the call at `made`, whose result is `value`, hands back where its callee's body
        is not what says it. None where the body does."""
        row = self._index.calls.sites.get(made)
        if row is None:
            return None
        row = self._stated.named(made[0], row, trail, frames)
        # **What a value model states of a call on the stated type itself is read before
        # that library method's body**: the body is read where a module class extends the
        # library class, and the entry is the measured statement of what it hands back
        # (`BaseRouter.urls`, a property whose body builds a list no fact names).
        if self._statements.of(row) is not None:
            stated = self._stated.stated_value(made, row, trail, frames)
            if stated is not None:
                return stated
        # **A subscripted class is the class** (D5, as type erasure has it): `C[T]` is read
        # as `C#__class_getitem__`, and calling what it hands back constructs `C` (R37).
        if (
            row["name"] != _SUBSCRIPTED
            or row.get("owner") is None
            or not self._walk.reader.functions
        ):
            return self._attribute_read(made, value, trail, frames)
        owner = str(row["owner"])
        return only(
            trail,
            Answer(
                kind=LITERAL,
                value=owner,
                literal_kind=SYMBOL,
                class_object=True,
                arguments=self._returns.written.form_arguments(made, row, trail, frames),
            ),
        )

    def _run_here(
        self, method: str, value: int, trail: Trail, frames: "Frames"
    ) -> list[tuple[int, str, Mapping[str, Any] | None, tuple[str, ...]]]:
        """Each call `method` makes for `value`: `(ordinal, callee, its row, the type arguments of
        the object it is made on)`. Where the path says which classes the object `method` runs on
        can be (`OwnObject`), a call on that object runs no other class's override; nor does a
        call on an object whose type arguments that class does not have (`PossibleClasses`)."""
        on = self._own_object.narrowed(method, trail, frames)
        if on is None and self._walk.reader.on_one_object:
            on = self._classes.own_classes(method)
        found: list[tuple[int, str, Mapping[str, Any] | None, tuple[str, ...]]] = []
        for ordinal, callee in self._index.edges.returns.get((method, value), ()):
            row = self._index.calls.sites.get((method, ordinal))
            if on is not None and row is not None and not self._classes.run_by(row, callee, on):
                continue
            given = self._returns.written.arguments_of((method, ordinal), row, trail, frames)
            if row is None or self._possible.runs(callee, str(row["owner"]), given):
                found.append((ordinal, callee, row, given))
        return found

    def _produced(
        self, method: str, value: int, trail: Trail, frames: "Frames"
    ) -> tuple[Reached, ...]:
        """Where a value in `method` came from.

        `returned_by` first: the edge names the callee and stops there, as §1a does ("a
        callee symbol; read its returns"), and a callee with two `return` statements is
        two facts — two PATHS, kept as `method_return` keeps them, on the stated ground
        that picking one would be a fact about code that may never run.

        A callee's return is resolved in the CALLEE's frame, with the site the walk
        descended through pushed as that frame: a callee that hands back its own parameter
        is answered by the argument at this site, never by every caller the callee has.
        Doing it the other way is M-1 again, one edge along.

        **A DECLARED producer ends the path before anything else is read** — the one stop
        `producers_of` adds to this walk, checked ahead of the returns because that reader
        asks for the call and not for what its body hands back. The value walk declares
        nothing, so for it both checks below answer None and nothing else changes.
        """
        walk, reader = self._walk, self._walk.reader
        producers = self._index.edges.producers.get((method, value), ())
        if producers:
            stopped = self._identity.declared_producer((method, min(producers)))
            if stopped is not None:
                return self._along(stopped, trail, frames)
        reached: list[Reached] = []
        if producers:
            first = self._read_before_body((method, min(producers)), value, trail, frames)
            if first is not None:
                return first
        for ordinal, callee, row, given in self._run_here(method, value, trail, frames):
            selfish = self._returns.itself((method, value), row, callee, trail, given)
            if selfish is not None:
                reached.extend(selfish)
                continue
            written = self._returns.written.first(row, callee, trail, frames, arguments=given)
            if written:
                reached.extend(new for new in written if new not in reached)
                continue
            for return_ordinal, entry in self._index.returned.values.get(callee, ()):
                step = Step((RETURN_OF, method, value), f"{callee} returns {return_ordinal}")
                merged = combine(trail, (step,))
                if merged is None:
                    continue
                inner = frames + ((callee, (method, ordinal)),)
                # A return under a test decided false on this path does not run (`ran`).
                for ran in self._decided.ran(entry, callee, merged, inner, returned=True):
                    reached.extend(
                        self._returns.typed_returns(
                            walk.entry(
                                entry, callee, (RETURN_OF, callee, return_ordinal), ran, inner
                            ),
                            (method, ordinal),
                            callee,
                            frames,
                            arguments=given,
                        )
                    )
        if reached:
            return tuple(reached)
        if not producers:
            # No call handed this value back. A CONSTRUCTION is still a producer — one the
            # `produced_by` edge cannot carry, because `call_sites.result` is null for an
            # initialiser — so an identity entry naming it answers here (review round 1,
            # and `construction` says how the site is found). Where nothing identifies the
            # construction the answer is exactly what it was before: this branch exists to
            # reach a MEASURED claim about one producer, not to give constructed values a
            # second reading of their own.
            constructed = construction(self._index, method, value)
            if constructed is not None:
                stopped = self._identity.declared_producer((method, constructed))
                if stopped is not None and reader.along_receivers:
                    # A construction is a chain's first call (ruling 5, spec 2026-10-30):
                    # nothing is called before the object exists, so the chain is whole.
                    # Its `receiver` is the object it builds, which `_along` would read
                    # as a value the chain was called on.
                    here = (method, constructed)
                    return only(
                        trail,
                        replace(stopped, value=replace(stopped.value, chain=(here,), rooted=True)),
                    )
                if stopped is not None:
                    return only(trail, stopped)
            slot = None if constructed is None else self._identity.identified((method, constructed))
            if constructed is None or slot is None:
                return only(trail, unresolved(NOT_READABLE))
            return self._identity.with_class(
                (method, constructed),
                slot,
                walk.resolve((SLOT, method, constructed, slot), trail, frames),
                trail,
                frames,
            )
        site = (method, min(producers))
        # **A call that returns its own receiver hands back that same object** (ruling 4,
        # spec 2026-10-30), for the reader asking which object a value is (`which_object`):
        # `router.errorHandler(500, h)` IS `router`, so the walk goes on through its receiver.
        # The value walk declares no such call and never reaches this.
        row = self._index.calls.sites.get(site)
        if reader.which_object and row is not None and overload_of(row) in reader.configuring:
            return walk.resolve((SLOT, site[0], site[1], RECEIVER), trail, frames)
        # **A stated library call hands back one of its arguments** (design
        # 2026-11-06-reading-decorators §3d, §3e): the value is that argument, read on.
        stated = None if row is None else self._stated.stated_value(site, row, trail, frames)
        if stated is not None:
            return stated
        # **A call that reads a deployment-set key by name is that key's expression**, never
        # the default it carries (plan 3 Task 3, N1).
        read = None if row is None else self._stated.environment_read(site, row, trail, frames)
        if read is not None:
            return read
        # **The producer is a call, and this is where the walk used to be stuck** (§0b,
        # and it is the correction that design says it made three times before it stuck).
        # A backward walk reaching `session.createQueue("raw-audit")` has a `Queue` object
        # and nothing in the facts says what string identifies one; only framework
        # knowledge does. So `identified_by` answers here, and the answer is the producer's
        # OWN slot, resolved by the same walk — which is what keeps §1e's line where it is:
        # the walk found the producing call (distance), the table said which argument of it
        # is the value (meaning), and no framework is named in this module either way.
        slot = self._identity.identified(site)
        if slot is not None:
            identified = self._identity.with_class(
                site, slot, walk.resolve((SLOT, *site, slot), trail, frames), trail, frames
            )
            # **A RENDERING carries one KIND of identity and stamps none** (`OI-138` cause
            # 3, CP-39). `String.valueOf(x)` returns `x.toString()` — the TEXT of whatever
            # `x` stands for — so an entry over it may propagate an identity and must never
            # mint one. `OI-142` refused such an entry outright and was right about the
            # danger: for a JMS `Queue` identified as `"orders"` the text is a vendor debug
            # string, and carrying it would publish an address that never existed.
            #
            # `preserves: authority` is the bound. An identity that yields an AUTHORITY
            # names WHO is called, and who is called does not change when the value is
            # rendered; an identity that yields an `address` is dropped here and reaches no
            # further. Where nothing survives, the answer is the one a site with no entry
            # gets — for a JDK method `external`, its body being outside what was scanned,
            # which stays true.
            preserved = self._identity.preserved_kind(site)
            if preserved is not None:
                # **A path this entry cannot carry is REPLACED, never dropped**, and that
                # distinction is the whole soundness of the key. Filtering the pairs let a
                # second path vanish, and a reader of the result then saw ONE answer where
                # the code had two — which is how `authority_of`'s "several peers for one
                # call is not a peer" refusal was defeated without ever being reached.
                #
                # MEASURED, on the most ordinary shape there is: a private helper
                # `fetch(URI host)` whose concat is the address, called once with a
                # discovery lookup and once with a `URI` its own caller supplied. The
                # parameter is two calling contexts, so the operand answers on two paths —
                # `customers-service` yielding an authority, and `external` from the
                # unbound parameter. The filter kept the first, and the row published peer
                # `customers-service` for a helper half of whose calls go somewhere the
                # code never states.
                #
                # `external` is the right word for the replacement and not a stand-in: an
                # identity that yields an `address` says the TEXT of this value is a vendor
                # string rather than a destination, so what this rendering produces is a
                # value no fact in the workspace reads — which is what `unresolved` says.
                # The same word the no-answer case below used, now said per path.
                unreadable = unresolved(self._unidentified(site))
                return tuple(
                    (crossed, answer if answer.yields == preserved else unreadable)
                    for crossed, answer in identified
                ) or only(trail, unreadable)
            # The ENTRY says what kind of thing this producer yields, so it is stamped here
            # rather than carried by the slot's own answer: argument 0 of
            # `getInstances("customers-service")` is an ordinary string literal, and what
            # makes it an AUTHORITY is the entry, not the string.
            kind = self._identity.identified_yields(site)
            if kind == ADDRESS:
                return identified
            return tuple(
                (crossed, replace(answer, yields=kind) if answer.kind == LITERAL else answer)
                for crossed, answer in identified
            )
        # **The PLURAL identity, and the reason it belongs beside the singular one rather
        # than in a reader of its own.** `consumer.subscribe(List.of("t1", "t2"))` reaches
        # here exactly as `createQueue` does — a producing call whose body is a JDK method
        # the scan never read — and answered `external` until this arm existed. That answer
        # was wrong on its own terms: `external` means "a producer outside what was scanned"
        # (§3a), true of `List.of`'s BODY, but the value does not come from the body. It
        # comes from arguments sitting in the facts at the call site, and claiming we could
        # not see them when we can is the one thing §8's anti-fabrication rule forbids in
        # the negative direction (§8's "exclude only on proof": a miss asserted, not read).
        if self._identity.identified_rule(site) == ALL_STRINGS:
            return self._all_arguments(site, trail, frames)
        # **The identity its RECEIVER carries** (`OI-142`), for a call that hands back
        # something still standing for the same thing. Below the two arms above because
        # they are more specific: a call naming its own identifying argument answers from
        # that argument, never from what it was invoked on.
        if self._identity.preserves_receiver(site):
            return self._through_receiver(site, trail, frames)
        # **A construction that hands its object back is that object** (spec 2026-11-06 §3b):
        # a call of a class, read as its `<init>` by the projection (`effective_calls`), with
        # the `result` a JVM construction never has, holds an instance of the class it names —
        # what an `instance` entry answers for a `new`. After every identity arm, as a `new`'s
        # symbol answer is after its identified construction (`entry`).
        if (
            row is not None
            and row["name"] == INIT
            and row.get("invoke_kind") == "special"
            and row.get("owner") is not None
        ):
            return only(trail, Answer(kind=LITERAL, value=str(row["owner"]), literal_kind=SYMBOL))
        # **A class object called is a construction of the class it was called through**
        # (ruling R37): `cls()` in a classmethod, or `c()` with `c: type[X]`, written as a
        # `virtual` `<init>` on `X`. Which class that is is the closed list of `X` and its
        # subtypes, one answer each, with `external` beside them where a type in their lookup
        # orders was not read and may be one more (the shape R33 reads an attribute by).
        if (
            row is not None
            and row["name"] == INIT
            and row.get("invoke_kind") == "virtual"
            and row.get("owner") is not None
        ):
            return self._returns.constructs(site, row, trail, frames)
        # **A call whose owner the facts left to the resolver returns what the method its
        # receiver's type runs returns**, on each path the receiver is read by.
        if row is not None and row.get("owner") is None and row.get("invoke_kind") != DYNAMIC:
            return self._returns.bound_returns(site, row, value, trail, frames)
        # **A method with no body read here answers with the type it declares** (OI-324 part
        # 2), for the type reader: a `Protocol` or abstract method, whose declaration is the
        # only answer the code gives.
        if row is not None and row.get("owner") is not None:
            declared = self._returns.written.result(site, row, trail, frames)
            if declared:
                return declared
        # Nothing identifies it. Whether its BODY was read is what separates the two
        # reasons, and `call_edges` is the table that says so — it writes a row per site
        # with a NULL callee at the third-party boundary. MEASURED on `mall-admin`: 1,411
        # of 2,065 value-producing sites are that boundary, so `external` is the common
        # answer and not the corner case.
        if self._unidentified(site) == NOT_READABLE:
            return only(trail, unresolved(NOT_READABLE))
        return only(trail, replace(unresolved(EXTERNAL), made_by=site))

    def _attribute_read(
        self, site: tuple[str, int], value: int, trail: Trail, frames: "Frames"
    ) -> tuple[Reached, ...] | None:
        """What the attribute that `site`, a read, names gives: its type for the type reader
        (`AttributeTypes`), the value the object holds for every other (`Returns.attribute`). Asked
        before what a method of that name returns: a read runs none but a getter. None for a
        call, and where nothing says what the attribute holds."""
        row = self._index.calls.sites.get(site)
        if row is None or not row.get("read"):
            return None
        if row.get("owner") is None:
            return self._returns.bound_returns(site, row, value, trail, frames)
        return self._returns.attribute(site, row, value, trail, frames)

    def _unidentified(self, site: tuple[str, int]) -> str:
        """Why the value a call nothing identifies gives is not known: `not_readable` where
        its body was read, else `external`."""
        self._walk.depends((READ_REACHED, site))
        return NOT_READABLE if site in self._index.call_edges.reached else EXTERNAL

    def _through_receiver(
        self, site: tuple[str, int], trail: Trail, frames: "Frames"
    ) -> tuple[Reached, ...]:
        """The receiver's own identity, handed on as this call's — or `not_readable` where
        the receiver does not resolve to exactly one.

        **EXACTLY ONE, and that single condition is what makes an entry on `List.get` safe.**
        It is the user's own argument of 2026-10-17: element access on a list of a service's
        instances yields the same service, because every instance of a service IS that
        service. What makes it sound in general is that the identity table already separates
        the two cases, and the walk's multiplicity separates them again at resolve time:

        * a SINGLE-VALUED identity resolves to one answer, and an element of a collection
          identified as one thing is that thing. MEASURED over the shipped table: of 23
          entries, the only single-valued one producing a collection is
          `Collections.singletonList` at `arg: 0` — and `singletonList("x").get(0)` IS `x`,
          so propagating is right there too;
        * an ENUMERATING identity (`all_strings`) resolves to several, and an element of a
          collection identified as MANY things is one of them, which one being unknowable.
          MEASURED: all three such entries are topic lists — `List.of`, `Arrays.asList`,
          `Subscriptions.topics` — and propagating would answer every topic for one element,
          a wrong answer at `resolved`, which is the one failure §7 names.

        So the refusal is not caution about a case nobody has: it is the exact line between
        the three entries that must not propagate and the rest. A future entry that breaks
        it would have to declare a single-valued identity on a producer whose elements differ
        from it, and `by:` means no entry lands without a measurement saying otherwise.
        """
        row = self._index.calls.sites.get(site)
        receiver = None if row is None else row.get("receiver")
        if receiver is None:
            # A static or unreadable receiver. `not_readable` rather than `external`: the
            # call IS in what was scanned, and the thing that is missing is the value it
            # was invoked on.
            return only(trail, unresolved(NOT_READABLE))
        reached = self._windows.through(site[0], int(str(receiver)), site[1], trail, frames)
        if len(reached) != 1:
            return only(trail, unresolved(NOT_READABLE))
        # Handed back WHOLE, which is what carries `yields` along the chain: a value that
        # stands for a service still stands for one after `.get(0)` and after `.getUri()`.
        return reached

    def _all_arguments(
        self, site: tuple[str, int], trail: Trail, frames: "Frames"
    ) -> tuple[Reached, ...]:
        """`all_strings` at a producing call: EVERY one of its arguments, each its own path.

        **The two spellings of one topic list answer alike, through machinery that already
        exists.** `List.of("t1", "t2")` binds the FIXED-ARITY `of(Object, Object)` overload,
        so its strings arrive as two positional arguments; `Subscriptions.topics("a", "b")`
        and `Arrays.asList("a", "b")` are genuine varargs and arrive as ONE `array`
        argument. Resolving every slot covers the first directly, and for the second hands
        the single array slot to `elements`, which has expanded an array into its elements
        since D00. So no expander is written here, and nothing in this module learns what a
        varargs call is.

        **Multiplicity and the half-read rule are `enumerated`'s**, stated there once for
        both aggregates that have known membership rather than twice here (§0a's disease).
        A producing call's argument list is the clearer of the two: fixed, positional and
        complete at the call site, so `List.of("orders.placed", field)` is a COMPLETE list
        of two with one unnameable member, and `orders.placed` survives.

        An EMPTY argument list is `absent`, the same statement `elements` makes for an
        empty array and for the same reason: "called with no values" is a fact the facts
        record, and calling it ambiguous would contradict them. This one DOES still diverge
        from the engines' reader, which never returns zero rows and answers one unresolved
        tuple instead; `absent` is a resolved answer in this walk's vocabulary and stays
        distinguishable, which is the ruling of 2026-09-23.
        """
        row = self._index.calls.sites.get(site)
        arguments = (row["arguments"] or []) if row is not None else []
        if not arguments:
            return only(trail, Answer(kind=ABSENT))
        return enumerated(
            [
                (index, self._walk.resolve((SLOT, site[0], site[1], index), trail, frames))
                for index in range(len(arguments))
            ],
            (SLOT, site[0], site[1]),
            trail,
            "argument",
        )

    def _along(self, stopped: Answer, trail: Trail, frames: "Frames") -> tuple[Reached, ...]:
        """A declared producer, as the reader asked for it: the end of the path, or — for the
        chain reader — the last call of a chain followed on through its receiver.

        The receiver is resolved on THIS path, in THIS frame stack, so a receiver that is a
        parameter of a helper the walk descended into is the argument at the call it came
        through. Each receiver answer that is itself a declared chain gets this call
        appended; anything else (an unread value, a parameter nothing binds) leaves this
        call as the first one found, not rooted.
        """
        producer = stopped.value
        if (
            not self._walk.reader.along_receivers
            or producer.caller is None
            or producer.ordinal is None
        ):
            return only(trail, stopped)
        here = (producer.caller, producer.ordinal)
        row = self._index.calls.sites.get(here)
        if row is None or (
            row.get("receiver") is None
            and row.get("receiver_parameter") is None
            and row.get("receiver_field") is None
        ):
            return only(
                trail, replace(stopped, value=replace(producer, chain=(here,), rooted=True))
            )
        reached: list[Reached] = []
        for crossed, answer in self._walk.resolve(
            (SLOT, here[0], here[1], RECEIVER), trail, frames
        ):
            if answer.kind == PRODUCED and answer.value.chain:
                chained = replace(
                    producer, chain=(*answer.value.chain, here), rooted=answer.value.rooted
                )
                reached.append((crossed, replace(stopped, value=chained, inexact=answer.inexact)))
            else:
                reached.append((crossed, replace(stopped, value=replace(producer, chain=(here,)))))
        return tuple(reached) or only(
            trail, replace(stopped, value=replace(producer, chain=(here,)))
        )

    def passed_through(
        self,
        candidates: "list[Mapping[str, Any]]",
        method: str,
        trail: Trail,
        frames: "Frames",
    ) -> tuple[Reached, ...] | None:
        """For the chain reader only: a merge whose every candidate is the result of a
        DECLARED call on one shared receiver — `c ? b.stepA() : b.stepB()` — is that
        receiver's chain, followed on the same path, `inexact` because which step ran is not
        known. None for any other merge, and always for every other reader, whose answers are
        unchanged.

        This is `merged`'s shared-root rule one step further out: there the root is one of
        the candidates (`x` beside `f(x)`); here it is what every candidate is a call ON. A
        reader asking for the call that BUILT a value cannot be given the receiver's producer
        in its place, so the rule stays with the reader that asked for the chain.
        """
        if not self._walk.reader.along_receivers:
            return None
        sites: list[tuple[str, int]] = []
        for candidate in candidates:
            source = candidate.get("source")
            ordinals = (
                self._index.edges.producers.get((method, int(str(source))), ())
                if source is not None
                else ()
            )
            if not ordinals or self._identity.declared_producer((method, min(ordinals))) is None:
                return None
            sites.append((method, min(ordinals)))
        receivers = {
            (
                self._index.calls.sites[site].get("receiver"),
                self._index.calls.sites[site].get("receiver_parameter"),
                self._index.calls.sites[site].get("receiver_field"),
            )
            for site in sites
        }
        if len(receivers) != 1 or receivers == {(None, None, None)}:
            return None
        return tuple(
            (crossed, replace(answer, inexact=True))
            for crossed, answer in self._walk.resolve(
                (SLOT, sites[0][0], sites[0][1], RECEIVER), trail, frames
            )
        )
