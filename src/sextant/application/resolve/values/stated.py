"""Reads the value a catalog states for a call."""

from collections.abc import Mapping, Sequence
from dataclasses import replace
from typing import Any

from sextant.application.resolve.base.argument_slots import UNPACKED_SLOT, argument_slot
from sextant.application.resolve.base.value_index import (
    EXPRESSION,
    INIT,
    LITERAL,
    STRING,
    SYMBOL,
    UNRESOLVED,
    Answer,
    Reached,
    Trail,
)
from sextant.application.resolve.base.written_types import TypeReads, bound_owner
from sextant.application.resolve.values.class_reads import ClassReads
from sextant.application.resolve.values.elements import Elements
from sextant.application.resolve.values.paths import only, passing, unresolved
from sextant.application.resolve.values.rows import callable, is_tuple
from sextant.application.resolve.values.statements import StatedReturns
from sextant.application.resolve.values.terms import (
    ANSWER_KIND_OF,
    BINDING,
    CALL,
    INHERITED_FORMS,
    NON_ENUMERABLE,
    NOT_READABLE,
    PRODUCED,
    RECEIVER,
    RESULT_CALLS,
    RESULT_RETURNS,
    RETURNS,
    RETURNS_NEW,
    RETURNS_RECEIVER,
    SLOT,
    Frames,
)
from sextant.application.resolve.values.walking import Walking


class StatedValues:
    """Reads the value a catalog states for a call.

    One per walk: it holds its walk (`Walking`), which works out every position it reads, and
    `Elements`."""

    def __init__(self, walk: Walking, elements: Elements) -> None:
        self._walk = walk
        self._elements = elements
        self._index = walk.index
        self._classes = walk.index.code.fold(ClassReads)
        self._types = walk.index.code.fold(TypeReads)
        self._statements = walk.index.code.fold(StatedReturns)

    def named(
        self, method: str, row: Mapping[str, Any], trail: Trail, frames: "Frames"
    ) -> Mapping[str, Any]:
        """`row` with the owner a value model states its method on, where the facts do not
        give that owner: a call on another file's object names none (the owner the binding
        gives it, else the one type every path of its receiver ends at, so it is known during
        the binding too), and a call on a subclass names the subclass (its lookup order is
        searched)."""
        name = str(row["name"])
        if row.get("receiver") is None or name not in self._statements.methods:
            return row
        site = (method, int(str(row["ordinal"])))
        owner = row.get("owner") or self._index.calls.bound_owners.get(site)
        if owner is None:
            receiver = (SLOT, *site, RECEIVER)
            owners = {bound_owner(a) for _, a in self._walk.resolve(receiver, trail, frames)}
            owner = owners.pop() if len(owners) == 1 else None
        if owner is None:
            return row
        stated = self._statement_owner(str(owner), name)
        return row if stated == row.get("owner") else {**row, "owner": stated}

    def _statement_owner(self, owner: str, name: str) -> str:
        """The type whose decorator statement a call of `name` on `owner` is read by:
        `owner`, or the first ancestor in its lookup order that states one, where no type
        nearer in the order defines the method. The other forms are `_stated_on_ancestor`'s."""
        stated, dispatch = self._statements.by_call, self._index.dispatch
        if (owner, name) in stated or dispatch is None or not self._index.rules.c3_order:
            return owner
        for type_ in dispatch.order_through_headers(owner)[0]:
            own = stated.get((type_, name))
            if own is not None:
                return type_ if own[0] in (RESULT_CALLS, RESULT_RETURNS) else owner
            if (
                self._classes.named_functions.get((type_, name))
                or (
                    type_,
                    name,
                )
                in self._types.header_methods
            ):
                break
        return owner

    def stated_value(
        self,
        site: tuple[str, int],
        row: Mapping[str, Any],
        trail: Trail,
        frames: "Frames",
    ) -> tuple[Reached, ...] | None:
        """The value a call a value model states makes (`StatedReturns.by_call`, design
        2026-11-06-reading-decorators §3d and §3e), or None where no statement applies:

        - `returns: N` on the call: the value is its argument N (`Objects.requireNonNull`);
        - `returns_receiver` on the call: the value is its receiver (`Client.__enter__`);
        - `result_returns: N` on the call that made this call's RECEIVER, in this method: this
          call applies a decorator that hands its argument back, so the value is this call's
          argument N (click's `option(...)` applied to a function is the function);
        - `result_calls: N` on the call, for the reader asking what a CALL of the value runs
          (`functions`): calling the wrapper runs the call's argument N, so the value stands
          for that function (`functools.cache(f)` runs `f`). Only an answer naming a function
          is kept: a factory spelling whose argument N is no function (`lru_cache(128)`)
          states nothing here, and the call ends as any library call does.

        Positions count positional arguments only (`argument_slot`); an argument the call does
        not write, or one an unpacked value may be, is `not_readable`. The decorator's receiver
        is matched in the same method because that is where a decorator stack is written: the
        decorator expression is evaluated beside the `def`."""
        stated = self._statements.by_call
        if not stated:
            return None
        method = site[0]
        row = self.named(method, row, trail, frames)
        own = self._statements.of(row)
        if own is None and row["name"] in self._statements.names:
            inherited = self._stated_on_ancestor(site, row, trail, frames)
            if inherited is not None:
                return inherited
        if own is not None and own[0] == RETURNS_NEW:
            # The call returns a new object of the stated type, as a construction of it does.
            new = self._statements.new[(str(row.get("owner")), str(row["name"]))]
            return only(trail, Answer(kind=LITERAL, value=new, literal_kind=SYMBOL))
        if own is not None and own[0] == RETURNS:
            element = self._statements.elements.get((str(row.get("owner")), str(row["name"])))
            return self._stated_slot(site, row, own[1], passing(trail, site), frames, element)
        if own is not None and own[0] == RETURNS_RECEIVER:
            # The call returns the object it is called on (`with httpx.Client() as c`: `c` is
            # the client `__enter__` was called on, plan 3 R13): the value is its receiver,
            # the call passed on the way (`as_view(http_method_names=...)` changes the view).
            return self._walk.resolve(
                (SLOT, site[0], site[1], RECEIVER), passing(trail, site), frames
            )
        if own is not None and own[0] == RESULT_CALLS and self._walk.reader.functions:
            # A path of the argument that was not read stays beside the functions read: the
            # wrapper runs one of them, or what was not read. A class is called as a function
            # is (`login_required(Items.as_view())`, the class a value model says `as_view`
            # stands for), so it is kept as what the call of the class runs.
            runs = tuple(
                reached
                for reached in self._stated_slot(site, row, own[1], passing(trail, site), frames)
                if callable(reached[1]) or reached[1].kind == UNRESOLVED
            )
            return runs if any(callable(answer) for _, answer in runs) else None
        receiver = row.get("receiver")
        # Whatever class the scanner typed the call on (`functools.wraps(f)(inner)` is a
        # `functools/_Wrapper#__call__`), applying what a stated call made is read by it.
        if row["name"] != CALL or receiver is None:
            return None
        made = self._index.edges.producers.get((method, int(str(receiver))))
        maker = self._index.calls.sites.get((method, min(made))) if made else None
        maker = None if maker is None else self.named(method, maker, trail, frames)
        applied = None if maker is None else self._statements.of(maker)
        if maker is None or applied is None or applied[0] != RESULT_RETURNS:
            return self._applied_elsewhere(site, row, trail, frames)
        passed = passing(trail, (method, int(str(maker["ordinal"]))))
        return self._stated_slot(site, row, applied[1], passed, frames)

    def _applied_elsewhere(
        self,
        site: tuple[str, int],
        row: Mapping[str, Any],
        trail: Trail,
        frames: "Frames",
    ) -> tuple[Reached, ...] | None:
        """`result_returns` where the decorator was made in ANOTHER method than the one that
        applies it (`d = user_passes_test(test)` in a helper, `d(view)` in its caller): the
        receiver, read on each path, ends at the library call that made it (`made_by`), and
        where a value model states that call hands back what its result is applied to, the
        value is this call's argument. None unless every path of the receiver ends at such a
        call: any other receiver is read as it always has been."""
        reached: list[Reached] = []
        for path, answer in self._walk.resolve((SLOT, site[0], site[1], RECEIVER), trail, frames):
            made = answer.made_by if answer.kind == UNRESOLVED else None
            maker = None if made is None else self._index.calls.sites.get(made)
            applied = None if maker is None else self._statements.of(maker)
            if made is None or applied is None or applied[0] != RESULT_RETURNS:
                return None
            reached.extend(self._stated_slot(site, row, applied[1], passing(path, made), frames))
        return tuple(reached) or None

    def environment_read(
        self,
        site: tuple[str, int],
        row: Mapping[str, Any],
        trail: Trail,
        frames: "Frames",
    ) -> tuple[Reached, ...] | None:
        """`${KEY}` for a call `StatedReturns.environment_reads` states, KEY being the string its
        key argument stands for; `non_enumerable` where that argument is anything else (an open
        set of keys). The call's default argument is never read: a default the code carries is
        not what a deployment has, so it cannot reach the answer (D00's `getenv ?: default`
        war story). None where the call is no stated read."""
        reads = self._statements.environment_reads
        if row["name"] not in self._statements.environment_names:
            return None
        owner = row.get("owner") or self._index.calls.bound_owners.get(site)
        if owner is None and row.get("receiver") is not None:
            # A method on an object (`os.environ.get`): the facts name no owner, so the
            # receiver, read on this path, names the type whose method runs (`bound_owner`).
            reached: list[Reached] = []
            for path, answer in self._walk.resolve(
                (SLOT, site[0], site[1], RECEIVER), trail, frames
            ):
                bound = bound_owner(answer)
                stated = None if bound is None else reads.get((bound, str(row["name"])))
                if stated is not None:
                    reached.extend(self._environment_key(site, row, stated, path, frames))
            return tuple(reached) or None
        stated = reads.get((str(owner), str(row["name"])))
        if stated is None:
            return None
        return self._environment_key(site, row, stated, trail, frames)

    def _environment_key(
        self,
        site: tuple[str, int],
        row: Mapping[str, Any],
        stated: tuple[Any, Any],
        trail: Trail,
        frames: "Frames",
    ) -> tuple[Reached, ...]:
        """The expression of the key argument `stated[0]` names, or `non_enumerable` (see
        `environment_read`), a literal default at `stated[1]` rendered into it."""
        arguments = row["arguments"] or []
        slot = argument_slot(arguments, stated[0])
        if slot is None or slot == UNPACKED_SLOT:
            return only(trail, unresolved(NON_ENUMERABLE))
        given = None if stated[1] is None else argument_slot(arguments, stated[1])
        written = None if given is None or given == UNPACKED_SLOT else arguments[given]
        default = (
            written.get("value")
            if written is not None and written.get("kind") in ANSWER_KIND_OF
            else None
        )
        # R25: where the module's config model is known, a literal default renders after its
        # separator, as a settings field's does; the key alone otherwise.
        marks = self._statements.placeholders
        rendered = (
            "" if marks is None or default is None else marks["default_separator"] + str(default)
        )
        return tuple(
            (
                reached_trail,
                Answer(
                    kind=EXPRESSION,
                    value="${" + str(answer.value) + rendered + "}",
                    default_at=None
                    if written is None or default is not None or given is None
                    else (site[0], site[1], given),
                )
                if answer.kind == LITERAL and answer.literal_kind == STRING
                else unresolved(NON_ENUMERABLE),
            )
            for reached_trail, answer in self._walk.resolve(
                (SLOT, site[0], site[1], slot), trail, frames
            )
        )

    def _stated_on_ancestor(
        self,
        site: tuple[str, int],
        row: Mapping[str, Any],
        trail: Trail,
        frames: "Frames",
    ) -> tuple[Reached, ...] | None:
        """A stated call made on a SUBCLASS of the class the value model names
        (`Sub.as_view()` for an entry on `View`): the language's own lookup. The receiver, read
        on each path, names the type; its lookup order (`Dispatch.order_through_headers`) is
        searched for the first type the entry is stated on, and a type nearer in the order
        that defines that method, its body read or its header listing it (OI-521), wins over
        the entry (None: the call is followed as any call is). Where the order meets a type not read first, the one stated type among
        the ancestors read beyond it, with no other body of the name there, gives the value,
        `inexact`: the type not read may define the method (OI-541). `returns`,
        `returns_receiver` and `returns_new` alone; None where no path's receiver reaches a stated type. Python modules only (`lookup` `c3`): the JVM's order is not
        searched here."""
        dispatch = self._index.dispatch
        if dispatch is None or not self._index.rules.c3_order:
            return None
        if row.get("receiver") is None and row.get("owner") is None:
            return None
        stated, name = self._statements.by_call, str(row["name"])
        named, listed = self._classes.named_functions, self._types.header_methods

        def defined(key: tuple[str, str]) -> bool:
            """Whether the type defines the method: a body read, or a header that lists it."""
            return bool(named.get(key)) or key in listed

        def entry_of(owner: str) -> tuple[str, tuple[str, int], bool] | None:
            """The type the entry is stated on, the entry, and whether a type not read comes
            before it in the order (it may define the method: OI-541); None where a body
            wins."""
            order, unread = dispatch.order_through_headers(owner)
            for type_ in order:
                own = stated.get((type_, name))
                if own is not None:
                    return (type_, own, False) if own[0] in INHERITED_FORMS else None
                if defined((type_, name)):
                    return None
            if unread is None:
                return None
            # Past the type not read, the order is not known: the ancestors read beyond it
            # stand for it, one stated type among them and no other body of the name.
            beyond: set[str] = set()
            pending = [owner]
            while pending:
                for ancestor, _, _ in dispatch.ancestors.get(pending.pop(), ()):
                    if ancestor not in beyond and ancestor not in order:
                        beyond.add(ancestor)
                        pending.append(ancestor)
            found = {type_ for type_ in beyond if (type_, name) in stated}
            if len(found) != 1 or any(
                defined((type_, name)) for type_ in beyond if type_ not in found
            ):
                return None
            (type_,) = found
            own = stated[(type_, name)]
            return (type_, own, True) if own[0] in INHERITED_FORMS else None

        def stated_slot(
            found: tuple[str, tuple[str, int], bool], path: Trail
        ) -> tuple[Reached, ...]:
            element = self._statements.elements.get((found[0], name))
            return self._stated_slot(site, row, found[1][1], path, frames, element)

        def marked(
            found: tuple[str, tuple[str, int], bool], reached: Sequence[Reached]
        ) -> tuple[Reached, ...]:
            return tuple(
                (path, replace(answer, inexact=True) if found[2] else answer)
                for path, answer in reached
            )

        def made(found: tuple[str, tuple[str, int], bool], path: Trail) -> tuple[Reached, ...]:
            """`returns_new`: a new object of the stated type, on the path the call is on."""
            new = self._statements.new[(found[0], name)]
            return only(path, Answer(kind=LITERAL, value=new, literal_kind=SYMBOL))

        if row.get("owner") is not None:
            found = entry_of(str(row["owner"]))
            if found is None:
                return None
            if found[1][0] == RETURNS_NEW:
                return marked(found, made(found, trail))
            passed = passing(trail, site)
            if found[1][0] == RETURNS:
                return marked(found, stated_slot(found, passed))
            if row.get("receiver") is None and site in self._index.calls.class_receivers:
                if any(
                    full in self._index.declared.instance_methods
                    for method in named.get((found[0], name), ())
                    for full in dispatch.bodies.get(method, ())
                ):
                    # Through the class to a method that takes `self` (`Api.__enter__(c)`):
                    # its receiver is the first argument, as `call_slots` binds it (OI-522).
                    return marked(found, self._stated_slot(site, row, 0, passed, frames))
                # Called through the class (`Sub.as_view()`): its receiver is that class.
                return marked(
                    found,
                    only(
                        passed,
                        Answer(
                            kind=LITERAL,
                            value=str(row["owner"]),
                            literal_kind=SYMBOL,
                            class_object=True,
                        ),
                    ),
                )
            return marked(found, self._walk.resolve((SLOT, *site, RECEIVER), passed, frames))
        reached: list[Reached] = []
        matched = False
        for path, answer in self._walk.resolve((SLOT, site[0], site[1], RECEIVER), trail, frames):
            owner = bound_owner(answer)
            if owner is None and answer.kind == PRODUCED:
                # The producer reader stopped at the construction that made the receiver
                # (a declared stop): the class it constructs is the receiver's type.
                maker = self._index.calls.sites.get((answer.value.caller, answer.value.ordinal))
                if maker is not None and maker["name"] == INIT and maker.get("owner"):
                    owner = str(maker["owner"])
            found = None if owner is None else entry_of(owner)
            if found is None:
                return None
            matched = True
            if found[1][0] == RETURNS_NEW:
                reached.extend(marked(found, made(found, path)))
            elif found[1][0] == RETURNS:
                reached.extend(marked(found, stated_slot(found, passing(path, site))))
            else:
                reached.extend(marked(found, ((passing(path, site), answer),)))
        return tuple(reached) if matched else None

    def _stated_slot(
        self,
        site: tuple[str, int],
        row: Mapping[str, Any],
        position: int,
        trail: Trail,
        frames: "Frames",
        element: int | None = None,
    ) -> tuple[Reached, ...]:
        """The value of `row`'s positional argument `position`, read on this path. With
        `element`, where that argument is a written tuple, the value of that element of it;
        so too where it is a name every write of which is a written tuple (`named = (patterns,
        "app")`, `include(named)`: the shape Django's documentation shows)."""
        slot = argument_slot(row["arguments"] or [], position)
        if slot is None or slot == UNPACKED_SLOT:
            return only(trail, unresolved(NOT_READABLE))
        written = (row["arguments"] or [])[slot]
        origin = (SLOT, site[0], site[1], slot)
        if element is not None and is_tuple(written):
            return self._elements.tuple_element(written, element, site[0], origin, trail, frames)
        if element is not None and written.get("kind") == "field" and written.get("symbol"):
            symbol = str(written["symbol"])
            writes = self._index.writes.constants.get(symbol, ())
            if writes and all(by is not None and is_tuple(entry) for by, entry in writes):
                reached: list[Reached] = []
                for by, entry in writes:
                    held = (BINDING, symbol, by)
                    reached.extend(
                        self._elements.tuple_element(entry, element, str(by), held, trail, frames)
                    )
                return tuple(reached)
        return self._walk.resolve(origin, trail, frames)
