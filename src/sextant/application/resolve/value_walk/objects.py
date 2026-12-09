"""Reads a field through the object it is read on."""

from collections.abc import Mapping
from collections.abc import Set as AbstractSet
from dataclasses import replace
from typing import TYPE_CHECKING, Any, cast

from sextant.application.resolve.value_index import Kept, ValueIndex, _Reached, _Step, _Trail
from sextant.application.resolve.value_walk import terms
from sextant.application.resolve.value_walk.class_reads import _namespace, _own_kept, _own_object
from sextant.application.resolve.value_walk.paths import _combine, _entered, _only, _unresolved
from sextant.application.resolve.value_walk.rows import _constructs
from sextant.application.resolve.value_walk.terms import (
    _BINDING,
    _FRAME,
    _LAST,
    _OBJECT_OF,
    _PRODUCED,
    _WHOLE,
    _WRITE_OF,
    EXTERNAL,
    NON_ENUMERABLE,
    READ_CALLED_AT,
    RECEIVER,
    _End,
    _Frames,
    _Position,
    _SetterCall,
    _Writes,
)
from sextant.domain.symbols import bare_descriptor, method_descriptor, owner_of, with_descriptor

if TYPE_CHECKING:
    from sextant.application.resolve.value_walk.core import _Walk


class Objects:
    """Reads a field through the object it is read on.

    One per walk: it reaches every other position through the `_Walk` it holds."""

    def __init__(
        self,
        walk: "_Walk",
        asking: frozenset[tuple[str, tuple[str, int]]],
        together: Mapping[tuple[str, Any], frozenset[str]] | None,
    ) -> None:
        self._walk = walk
        self._index = walk._index
        self._deps = walk._deps
        # The own-object reads by execution of their method (`_own_read`): those this walk
        # made, and those an earlier walk of the same resolve found read together, which this
        # one reads per class of the object.
        self._own_reads: dict[tuple[str, Any], set[str]] = {}
        self._together: Mapping[tuple[str, Any], frozenset[str]] = together or {}
        self._groups: dict[
            tuple[frozenset[str], frozenset[str]], tuple[tuple[str, frozenset[str]], ...]
        ] = {}
        # The object reads `(field, getter site)` the walks above this one are in the middle
        # of: a read that would ask one of them again answers as it did before ruling 1
        # rather than recurse.
        self._asking = asking
        # Set on an object walk (`_objects`) only: how many of the frames it was started in
        # are the asker's, and every read this walk made of those frames (`_frame_in`,
        # `_object_site`, `_object_writes`). What the walk answers depends on the asker's
        # frames through these reads and nothing else, so its answer serves every asker
        # whose frames read the same.
        self._base: int | None = None
        self._reads: list[tuple[Any, ...]] = []
        # Per field: each call of a method writing it, with the objects that call was made on
        # (`_Walk._setter_calls_of`), per field and reads in progress.
        self._setter_calls: Kept[
            tuple[str, frozenset[tuple[str, tuple[str, int]]]], tuple[_SetterCall, ...]
        ] = Kept()

    def _object_site(
        self, symbol: str, frames: "_Frames", reader: str | None
    ) -> tuple[str, int] | None:
        """The getter call the instance field `symbol` was read through, where the read can
        be placed on an object, and None everywhere else.

        It can be placed in the method that READS the field (`reader`), when that is the
        method the walk descended into through an instance call (`frames`' innermost),
        declared by the field's own type — a getter, `schedule.getCrontab()`. A read anywhere
        else is the method's own `this`, or a shape this does not place, and is answered as
        it always was. A field the facts mark `static` holds one value for every reader and
        is never placed."""
        if self._base is not None and len(frames) <= self._base:
            self._reads.append((_LAST, frames[-1] if frames else None))
        if not frames or reader is None or symbol in self._index.static_fields:
            return None
        callee, (caller, ordinal) = frames[-1]
        if callee != reader or owner_of(bare_descriptor(callee)) != owner_of(symbol):
            return None
        site = self._index.sites.get((caller, ordinal))
        if site is None or site.get("invoke_kind") == "static":
            return None
        return (caller, ordinal)

    def _own_read(
        self, symbol: str, reader: str, trail: _Trail, frames: "_Frames"
    ) -> tuple[_Reached, ...]:
        """A read of `symbol` in `reader` not placed on an object (`_plain_read`).

        **Two reads on the method's own object are read on one object** (rule 1, "the unit is
        the path, never the cross product"; ruled 2026-12-03). `requests.request(self.verb,
        self.url)` in `Base.go`, run on a `Base` and on a `B` that writes both again, is
        `GET a/p` and `POST b/q`, never `GET b/q`. Each own-object read is recorded per
        execution of its method (`reader` and the call that entered it, `_read_together`);
        where one resolve read two or more fields of one such object, it is read again with
        those reads taken per class of the object (`_object_groups`): one path each, on a step
        naming the class, so one class's value never pairs with another's. One read alone
        needs no such step. More classes than the path cap is `non_enumerable`."""
        position = _plain_read(self._index, symbol, reader)
        if len(position) == 2:
            return self._walk._resolve(position, trail, frames)
        key = (reader, _frame_of(frames, reader))
        self._own_reads.setdefault(key, set()).add(symbol)
        together = self._together.get(key)
        if together is None:
            return self._walk._resolve(position, trail, frames)
        groups = self._object_groups(position[2], together | {symbol})
        if len(groups) == 1:
            return self._walk._resolve(position, trail, frames)
        if len(groups) > terms.PATH_CAP:
            return _only(trail, _unresolved(NON_ENUMERABLE))
        reached: list[_Reached] = []
        for named, classes in groups:
            on_object = _combine(trail, (_Step((_OBJECT_OF, *key, ("self",)), named),))
            if on_object is not None:
                reached.extend(self._walk._resolve((_BINDING, symbol, classes), on_object, frames))
        return tuple(reached)

    def _object_groups(
        self, own: frozenset[str], symbols: AbstractSet[str]
    ) -> tuple[tuple[str, frozenset[str]], ...]:
        """The classes of `own`, those whose objects keep the same writes of every one of
        `symbols` as one (they read the same values on every path), each named after its
        first class."""
        key = (own, frozenset(symbols))
        found = self._groups.get(key)
        if found is not None:
            return found
        names = [one for symbol in sorted(symbols) for one in _namespace(self._index, symbol)[0]]
        by_kept: dict[tuple[Any, ...], set[str]] = {}
        for type_ in own:
            kept = tuple(_own_kept(self._index, one, frozenset((type_,))) for one in names)
            by_kept.setdefault(kept, set()).add(type_)
        found = self._groups[key] = tuple(
            sorted((min(classes), frozenset(classes)) for classes in by_kept.values())
        )
        return found

    def read_together(self) -> dict[tuple[str, Any], frozenset[str]]:
        """The executions of a method this walk read two or more own-object fields in
        (`_own_read`), with those fields."""
        return {key: frozenset(read) for key, read in self._own_reads.items() if len(read) > 1}

    def _unseen_object(self, symbol: str, frames: "_Frames", reader: str | None) -> bool:
        """Whether the instance field `symbol` is read on an object that arrives from no code
        this module has — a parameter of a method nothing here calls, through any number of
        locals, parameters and fields.

        Asked only where the read can be placed on an object (`_object_site`).

        The object is followed by the producer reader with every library call declared
        (`ValueIndex.unscanned`), so one a library call hands back — `List.get`, a mapper —
        ends at that call and is NOT unseen: it may be an object this module built and put
        there. Only every path ending `external` with no call at all is. Telling two objects
        the module builds apart is `_object_writes`, not this rule."""
        read_on = self._object_site(symbol, frames, reader)
        if read_on is None:
            return False
        site = self._index.sites[read_on]
        # Imported here: the walk's module imports this one.
        from sextant.application.resolve.values import producer_paths

        # Asked as WHICH OBJECT (`which_object`): a call made on it before the read — now read
        # inside the reading method too (fix round 1, C1) — does not make it another object.
        ends = [
            end
            for end, _ in producer_paths(
                self._index,
                site,
                RECEIVER,
                self._index.unscanned,
                which_object=True,
                deps=self._deps,
            )
        ]
        return bool(ends) and all(end.caller is None and end.reason == EXTERNAL for end in ends)

    def _object_writes(
        self, symbol: str, site: tuple[str, int], trail: _Trail, frames: "_Frames"
    ) -> tuple[_Reached, ...] | None:
        """A field read through the getter call `site` answers only the writes made on the
        object that call was made on (ruling 1, 2026-10-30), or None where the read cannot
        be held to one object and answers as it did before.

        `Row a = new Row(); a.setCron("A"); Row b = new Row(); b.setCron("B");
        one(a.getCron())` is `A`. Keyed on the field symbol alone, the read was `A` and `B`,
        both exact, and `pair(a.getCron(), a.getZone())` paired one object's cron with the
        other's zone.

        **Which objects.** The getter's receiver is followed to the constructions of the
        field's own type (`_objects`). An end that is not one — a parameter nothing binds, a
        library call — is an object from outside and answers as one (`_from_outside`,
        OI-250). An end at a construction of a SUBTYPE built here is not from outside: it
        answers every write of the field, as the read did before (final review, Minor 5).
        Only where no end is a construction is the read not placed, and it answers as
        before.

        **What each object holds.** For each construction `C`:

        * what the constructors write. A parameter write reads the argument at `C`, through
          the frame of the constructor `C` calls; a write without a parameter is every
          instance's.
        * what each CALL of another writing method writes, where that call was made on `C`:
          a setter's parameter is the argument at that call. A call made on an object the
          walk cannot place may be made on any object, so it stays for every `C`, INEXACT.
          A writing method nothing here calls is answered as before: whatever calls it is
          outside what was scanned.

        **Coherence.** Each answer is on the path its receiver took, and on two steps keyed on
        the receiver as the reading method holds it (`_receiver_of`): `_OBJECT_OF` names `C`
        and `_WRITE_OF` names the write. Two reads on one receiver are one object reading one
        write; two receivers are free to be two objects, which `pair(a.getCron(),
        b.getCron())` needs.

        **Recorded, not handled.** A constructor overload `C` does not call, and does not
        delegate to, still contributes its writes, as before.
        """
        owner = owner_of(symbol)
        if owner is None or (symbol, site) in self._asking:
            return None
        if str(owner) not in self._index.constructed:
            # Nothing here builds the type, so no end of the object walk could be a
            # construction: answered as before without walking (GUIDELINES §8.7).
            return None
        # **This read is in progress in every walk it starts**, the receiver's and each
        # setter call's: a setter called on an object read through a getter of the same field
        # (`a.getNext().setNext(…)`), or a cycle through two fields, reaches this read again,
        # and the walk that would ask it answers as it did before ruling 1 instead.
        asking = self._asking | {(symbol, site)}
        # `_base` is None outside an object walk, and 0 for one started with no frames of the
        # asker's: neither has asker's frames to record a read of.
        if self._base:
            # What follows reads the asker's frames whole (an object walk keyed on them, the
            # receiver's frame): this walk's answer serves only the very same frames.
            self._reads.append((_WHOLE,))
        outer = frames[:-1]
        read, cut = self._objects(symbol, site, outer, asking)
        if all(built is None for built, _, _, _ in read):
            # **A walk cut before it placed anything is no proof the object is unplaced**
            # (final review, Important 1): the cut path may have led to one construction, so
            # every writer's value would be a guess published `resolved`.
            return _only(trail, _unresolved(NON_ENUMERABLE)) if cut else None
        receiver = _receiver_of(self._index.sites[site], outer)
        groups = _writes_by(self._index, symbol)
        calls = self._setter_calls_of(symbol, asking)
        reached: list[_Reached] = []
        for built, crossed, entered, subtype in read:
            on_path = _combine(trail, crossed)
            if on_path is None:
                continue
            step = _Step(
                (_OBJECT_OF, *receiver), "-" if built is None else f"{built[0]}@{built[1]}"
            )
            on_object = _combine(on_path, (step,))
            if on_object is None:
                continue
            if subtype:
                # **A subtype built here is not an object from outside** (final review, Minor
                # 5): `new AdminProps()` where the field is `BaseProps`'s. Its own writes are
                # not told apart from the other objects' yet, so that end answers what the read
                # answered before ruling 1, every write of the field — never `external`.
                written, constants, produced = (
                    self._index.writers.get(symbol, ()),
                    self._index.constants.get(symbol, ()),
                    self._index.produced.get(symbol, ()),
                )
                reached.extend(
                    self._walk.writes._binding_writes(
                        written, constants, produced, symbol, on_object, frames
                    )
                )
                continue
            if built is None:
                # **One path from outside does not unplace the others** (OI-250): ruoyi's
                # `adminApi` is the object `WebProperties` builds, or whatever its `@Data`
                # setter, which nothing here calls, is handed. That second object is from
                # outside, and answers what one does (`_from_outside`), never the other
                # construction's `/app-api`.
                reached.extend(self._walk.bindings._from_outside(symbol, on_object, frames))
                continue
            constructed = self._index.sites[built]
            constructor = with_descriptor(
                frames[-1][0],
                method_descriptor(
                    str(constructed["owner"]),
                    str(constructed["name"]),
                    str(constructed["descriptor"]),
                ),
            )
            for writer, writes in groups.items():
                if writer is None or _constructs(writer, symbol):
                    entered_by = (constructor, built)
                    reached.extend(
                        self._written(
                            symbol, writer, "-", writes, on_object, receiver, frames, entered_by
                        )
                    )
                    continue
                self._walk._depends((READ_CALLED_AT, writer))
                if writer not in self._index.called_at:
                    # Called by nothing here, so by something outside what was scanned, on
                    # an object nothing says: what a call on an unplaced object writes.
                    reached.extend(
                        (path, replace(answer, inexact=True))
                        for path, answer in self._written(
                            symbol, writer, "-", writes, on_object, receiver, frames, None
                        )
                    )
                    continue
                for called, call, ends in calls:
                    if called != writer:
                        continue
                    for target, made, made_entered, _ in ends:
                        if target is not None and (
                            target != built or _combine(entered, made_entered) is None
                        ):
                            continue
                        merged = _combine(on_object, made)
                        if merged is None:
                            continue
                        answers = self._written(
                            symbol,
                            writer,
                            f"{call[0]}@{call[1]}",
                            writes,
                            merged,
                            receiver,
                            frames,
                            (writer, call),
                        )
                        reached.extend(
                            answers
                            if target is not None
                            else [(path, replace(answer, inexact=True)) for path, answer in answers]
                        )
        return self._walk.identity._distinct(reached)

    def _written(
        self,
        symbol: str,
        writer: str | None,
        at: str,
        writes: "_Writes",
        trail: _Trail,
        receiver: tuple[Any, ...],
        frames: "_Frames",
        entered_by: tuple[str, tuple[str, int]] | None,
    ) -> tuple[_Reached, ...]:
        """One writing method's writes of `symbol`, on the step naming that write for this
        receiver, answered in the frame of the call that ran it (`entered_by`) where there
        is one: its parameter is the argument at that call."""
        step = _Step((_WRITE_OF, symbol, *receiver), f"{writer or '-'}@{at}")
        merged = _combine(trail, (step,))
        if merged is None:
            return ()
        written, constants, produced = writes
        entered = frames if entered_by is None else frames + (entered_by,)
        return self._walk.writes._binding_writes(
            written, constants, produced, symbol, merged, entered
        )

    def _objects(
        self,
        symbol: str,
        site: tuple[str, int],
        frames: "_Frames",
        asking: frozenset[tuple[str, tuple[str, int]]],
    ) -> tuple[tuple["_End", ...], bool]:
        """Which constructions of the type declaring `symbol` the receiver of `site` can be:
        one end per path, the construction or None where the path ends anywhere else; and
        whether the work budget or the depth cap cut the walk (never kept, so only a fresh
        walk says so).

        The receiver is followed in `frames`, so a receiver that is a parameter of a helper
        the walk descended into is the argument at the call it came through. Every call
        made on the object is let past (`which_object`): a call on an object does not change
        which `new` built it, and the setter calls this rule is about are such calls.

        `asking` is every object read in progress, the one this serves included.

        Kept on the index (`ValueIndex.objects`): the walk below starts from nothing but
        these four, and reads `frames` only where it records doing so (`_Walk._reads`). An
        answer is reused for any frames that read the same, which is most of them: a receiver
        that never reaches a parameter of a framed method reads none."""
        owner = owner_of(symbol)
        held = self._index.objects.get(
            (owner, site, asking),
            self._deps,
            self._objects_walked,
            owner,
            site,
            frames,
            asking,
            alike=lambda held: _reads_alike(frames, held[0], held[1]),
        )
        return cast(tuple[_End, ...], held[2]), bool(held[3])

    def _objects_walked(
        self,
        owner: str | None,
        site: tuple[str, int],
        frames: "_Frames",
        asking: frozenset[tuple[str, tuple[str, int]]],
    ) -> tuple[tuple["_Frames", tuple[tuple[Any, ...], ...], tuple["_End", ...], bool], bool]:
        """`_objects`' walk, kept with `frames`, what it read of them, and whether it was cut."""
        declared = (str(owner), "<init>")
        # A construction of a subtype built here ends the walk too, so that end is told from
        # one the walk cannot read (final review, Minor 5).
        subtypes = frozenset(
            (below, "<init>") for below in self._index.constructed_below.get(str(owner), ())
        )
        # Imported here: the walk's module imports this one.
        from sextant.application.resolve.value_walk.core import _Walk

        walk = _Walk(
            self._index,
            declared=frozenset({declared}) | subtypes,
            which_object=True,
            asking=asking,
            deps=self._deps,
        )
        walk.objects._base = len(frames)
        ends: list[_End] = []
        walked = walk._of_site(self._index.sites[site], RECEIVER, (), frames)
        for crossed, answer in walked:
            entered = _entered(crossed, self._index)
            built: tuple[str, int] | None = None
            subtype = False
            if answer.kind == _PRODUCED and entered is not None:
                producer = answer.value
                if (
                    producer.identity == declared
                    and producer.caller is not None
                    and producer.ordinal is not None
                ):
                    built = (producer.caller, producer.ordinal)
                subtype = producer.identity in subtypes
            ends.append((built, crossed, crossed if entered is None else entered, subtype))
        return (
            (
                frames,
                tuple(dict.fromkeys(walk.objects._reads)),
                tuple(dict.fromkeys(ends)),
                walk._cuts != 0,
            ),
            walk._cuts == 0,
        )

    def _frame_in(self, frames: "_Frames", method: str) -> tuple[str, int] | None:
        """`_frame_of`, recording on an object walk which of the asker's frames it read."""
        if self._base is None:
            return _frame_of(frames, method)
        found = _frame_of(frames[self._base :], method)
        if found is None:
            found = _frame_of(frames[: self._base], method)
            self._reads.append((_FRAME, method, found))
        return found

    def _setter_calls_of(
        self, symbol: str, asking: frozenset[tuple[str, tuple[str, int]]]
    ) -> tuple["_SetterCall", ...]:
        """Every call of a method other than a constructor that writes `symbol`, with the
        objects it was made on — once per field and reads in progress per walk (GUIDELINES
        §8.7): the object walks are bounded by the calls of that field's writers, and every
        read of the field under the same reads in progress shares them. Keyed on `asking`
        too, because what a call's object walk answers depends on which reads it may not
        ask again."""
        return self._setter_calls.get(
            (symbol, asking), self._deps, self._setter_calls_read, symbol, asking
        )

    def _setter_calls_read(
        self, symbol: str, asking: frozenset[tuple[str, tuple[str, int]]]
    ) -> tuple[tuple["_SetterCall", ...], bool]:
        """`_setter_calls_of`' reading of `symbol`'s writers."""
        writing = sorted(
            writer
            for writer in _writes_by(self._index, symbol)
            if writer is not None and not _constructs(writer, symbol)
        )
        calls: list[_SetterCall] = []
        for writer in writing:
            self._walk._depends((READ_CALLED_AT, writer))
            for call in self._index.called_at.get(writer, ()):
                if call in self._index.sites:
                    calls.append((writer, call, self._objects(symbol, call, (), asking)[0]))
        return tuple(calls), True


def _plain_read(index: ValueIndex, symbol: str, reader: str) -> _Position:
    """The position of a read of `symbol` in `reader` that is not placed on an object:
    on the reading method's own object, its writes narrowed to that object's classes
    (`_own_object`), where it is one."""
    own = _own_object(index, symbol, reader)
    return (_BINDING, symbol) if own is None else (_BINDING, symbol, own)


def _receiver_of(row: Mapping[str, Any], frames: "_Frames") -> tuple[Any, ...]:
    """The receiver of a getter call as the reading method holds it, in this calling
    context of that method: a value id, a parameter, or a static field. Two reads on one
    such receiver read one object."""
    caller = str(row["caller"])
    if row.get("receiver") is not None:
        held: tuple[str, Any] = ("value", int(str(row["receiver"])))
    elif row.get("receiver_parameter") is not None:
        held = ("parameter", int(str(row["receiver_parameter"])))
    else:
        held = ("field", row.get("receiver_field"))
    return (caller, _frame_of(frames, caller), held)


def _writes_by(index: ValueIndex, symbol: str) -> "dict[str | None, _Writes]":
    """Every write of `symbol`, by the method that made it (None for a write naming no
    method), in the three shapes `_binding_writes` answers."""
    groups: dict[str | None, tuple[list[Any], list[Any], list[Any]]] = {}
    for method, ordinal in index.writers.get(symbol, ()):
        groups.setdefault(method, ([], [], []))[0].append((method, ordinal))
    for writer, entry in index.constants.get(symbol, ()):
        groups.setdefault(writer, ([], [], []))[1].append((writer, entry))
    for method, entry in index.produced.get(symbol, ()):
        groups.setdefault(method, ([], [], []))[2].append((method, entry))
    return {
        writer: (tuple(written), tuple(constants), tuple(produced))
        for writer, (written, constants, produced) in groups.items()
    }


def _reads_alike(frames: _Frames, held: _Frames, reads: tuple[tuple[Any, ...], ...]) -> bool:
    """Whether `frames` read as `held` did, at every read an object walk made of `held`."""
    for read in reads:
        if read[0] == _WHOLE:
            return frames == held
        if read[0] == _LAST:
            if (frames[-1] if frames else None) != read[1]:
                return False
        elif _frame_of(frames, read[1]) != read[2]:
            return False
    return True


def _frame_of(frames: _Frames, method: str) -> tuple[str, int] | None:
    for framed, site in reversed(frames):
        if framed == method:
            return site
    return None
