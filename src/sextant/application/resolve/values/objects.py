"""Reads a field through the object it is read on."""

from collections.abc import Mapping
from collections.abc import Set as AbstractSet
from dataclasses import replace
from typing import Any, cast

from sextant.application.resolve.base.dispatch import superclasses
from sextant.application.resolve.base.value_index import (
    Code,
    Kept,
    Reached,
    Step,
    Trail,
    ValueIndex,
    constructed,
    unscanned,
)
from sextant.application.resolve.values import terms
from sextant.application.resolve.values.asker_frames import AskerFrames, frame_of
from sextant.application.resolve.values.class_reads import ClassReads
from sextant.application.resolve.values.identity import CallIdentity
from sextant.application.resolve.values.outside import OutsideReads
from sextant.application.resolve.values.own_object import OwnObject
from sextant.application.resolve.values.paths import (
    combine,
    ends_with_paths,
    entered_trail,
    only,
    unresolved,
)
from sextant.application.resolve.values.rows import constructs
from sextant.application.resolve.values.terms import (
    BINDING,
    EXTERNAL,
    LAST,
    NON_ENUMERABLE,
    OBJECT_OF,
    PRODUCED,
    READ_CALLED_AT,
    RECEIVER,
    WHOLE,
    WRITE_OF,
    End,
    Frames,
    Position,
    SetterCall,
    Writes,
)
from sextant.application.resolve.values.walking import OBJECT_WALK, PRODUCER_OBJECT, Walking
from sextant.application.resolve.values.writes import BindingWrites
from sextant.domain.symbols import bare_descriptor, method_descriptor, owner_of, with_descriptor


def _built_kept(index: ValueIndex) -> Kept[Any, Any]:
    """Which constructions a getter's receiver can be (`Objects._objects`), per (type, site,
    reads in progress) and the calling context as far as the walk read it, for as long as
    the index lives. The answer reads nothing but the index, and every site resolved asks
    it again: on `apollo-portal` one run asked 1,243 times for 463 distinct walks, each a
    full walk (GUIDELINES §8.7). Each answer is kept with the asker's frames and what the
    walk read of them (`Kept`'s `alike`)."""
    return Kept()


def _unseen_kept(index: ValueIndex) -> Kept[tuple[str, int], bool]:
    """Whether the object a getter is called on arrives from no code the module has
    (`Objects.unseen_object`), per call of the getter: the walk that says so starts from that
    call and nothing else, and every path to the read asks it again (weblate's `get_unit`:
    2,868 walks for one receiver)."""
    return Kept()


def _constructed_below(code: Code) -> dict[str, frozenset[str]]:
    """Every type -> the types in `constructed` that extend it, at any depth: a receiver of
    the type can be a construction of one of them (`Objects._objects`)."""
    above = code.workspace.once(superclasses)
    below: dict[str, set[str]] = {}
    for built in constructed(code):
        seen = {built}
        ancestor = above.get(built)
        while ancestor is not None and ancestor not in seen:
            seen.add(ancestor)
            below.setdefault(ancestor, set()).add(built)
            ancestor = above.get(ancestor)
    return {key: frozenset(value) for key, value in below.items()}


class Objects:
    """Reads a field through the object it is read on.

    One per walk: it holds its walk (`Walking`), which works out every position it reads and
    starts the object walks inside it (`inside`), the walk's `AskerFrames`, and `OwnObject`,
    `OutsideReads`, `BindingWrites` and `CallIdentity`."""

    def __init__(
        self,
        walk: Walking,
        asker_frames: AskerFrames,
        own_object: OwnObject,
        outside: OutsideReads,
        writes: BindingWrites,
        identity: CallIdentity,
        asking: frozenset[tuple[str, tuple[str, int]]],
        together: Mapping[tuple[str, Any], frozenset[str]] | None,
    ) -> None:
        self._walk = walk
        self._writes = writes
        self._identity = identity
        self._asker_frames = asker_frames
        self._own_object = own_object
        self._outside = outside
        self._index = walk.index
        self._deps = walk.deps
        self._classes = walk.index.code.fold(ClassReads)
        self._built = walk.index.fold(_built_kept)
        self._unseen = walk.index.fold(_unseen_kept)
        self._constructed = constructed(walk.index.code)
        self._unscanned = unscanned(walk.index)
        self._constructed_below = walk.index.code.fold(_constructed_below)
        # The own-object reads by execution of their method (`own_read`): those this walk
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
        # Per field: each call of a method writing it, with the objects that call was made on
        # (`Objects._setter_calls_of`), per field and reads in progress.
        self._setter_calls: Kept[
            tuple[str, frozenset[tuple[str, tuple[str, int]]]], tuple[SetterCall, ...]
        ] = Kept()

    def object_site(
        self, symbol: str, frames: "Frames", reader: str | None
    ) -> tuple[str, int] | None:
        """The getter call the instance field `symbol` was read through, where the read can
        be placed on an object, and None everywhere else.

        It can be placed in the method that READS the field (`reader`), when that is the
        method the walk descended into through an instance call (`frames`' innermost),
        declared by the field's own type — a getter, `schedule.getCrontab()`. A read anywhere
        else is the method's own `this`, or a shape this does not place, and is answered as
        it always was. A field the facts mark `static` holds one value for every reader and
        is never placed."""
        if self._asker_frames.base is not None and len(frames) <= self._asker_frames.base:
            self._asker_frames.reads.append((LAST, frames[-1] if frames else None))
        if not frames or reader is None or symbol in self._index.declared.static_fields:
            return None
        callee, (caller, ordinal) = frames[-1]
        if callee != reader or owner_of(bare_descriptor(callee)) != owner_of(symbol):
            return None
        site = self._index.calls.sites.get((caller, ordinal))
        if site is None or site.get("invoke_kind") == "static":
            return None
        return (caller, ordinal)

    def own_read(
        self, symbol: str, reader: str, trail: Trail, frames: "Frames"
    ) -> tuple[Reached, ...]:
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
        position = _plain_read(self._classes, symbol, reader)
        if len(position) == 2:
            return self._walk.resolve(position, trail, frames)
        on_path = self._own_object.narrowed(reader, trail, frames)
        if on_path is not None:
            position = (BINDING, symbol, on_path)
        written = self._own_object.written_as(symbol, reader, trail, frames)
        as_written = () if written is None else (written,)
        position = (*position, *as_written)
        key = (reader, frame_of(frames, reader))
        self._own_reads.setdefault(key, set()).add(symbol)
        together = self._together.get(key)
        if together is None:
            return self._walk.resolve(position, trail, frames)
        groups = self._object_groups(position[2], together | {symbol})
        if len(groups) == 1:
            return self._walk.resolve(position, trail, frames)
        if len(groups) > terms.PATH_CAP:
            return only(trail, unresolved(NON_ENUMERABLE))
        reached: list[Reached] = []
        for named, classes in groups:
            on_object = combine(trail, (Step((OBJECT_OF, *key, ("self",)), named),))
            if on_object is not None:
                reached.extend(
                    self._walk.resolve((BINDING, symbol, classes, *as_written), on_object, frames)
                )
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
        names = [one for symbol in sorted(symbols) for one in self._classes.namespace_of(symbol)[0]]
        by_kept: dict[tuple[Any, ...], set[str]] = {}
        for type_ in own:
            kept = tuple(self._classes.own_kept(one, frozenset((type_,))) for one in names)
            by_kept.setdefault(kept, set()).add(type_)
        found = self._groups[key] = tuple(
            sorted((min(classes), frozenset(classes)) for classes in by_kept.values())
        )
        return found

    def read_together(self) -> dict[tuple[str, Any], frozenset[str]]:
        """The executions of a method this walk read two or more own-object fields in
        (`own_read`), with those fields."""
        return {key: frozenset(read) for key, read in self._own_reads.items() if len(read) > 1}

    def unseen_object(self, symbol: str, frames: "Frames", reader: str | None) -> bool:
        """Whether the instance field `symbol` is read on an object that arrives from no code
        this module has — a parameter of a method nothing here calls, through any number of
        locals, parameters and fields.

        Asked only where the read can be placed on an object (`object_site`).

        The object is followed by the producer reader with every library call declared
        (`unscanned`), so one a library call hands back — `List.get`, a mapper —
        ends at that call and is NOT unseen: it may be an object this module built and put
        there. Only every path ending `external` with no call at all is. Telling two objects
        the module builds apart is `object_writes`, not this rule."""
        read_on = self.object_site(symbol, frames, reader)
        if read_on is None:
            return False
        return self._unseen.get(read_on, self._deps, self._unseen_walked, read_on)

    def _unseen_walked(self, read_on: tuple[str, int]) -> tuple[bool, bool]:
        """`unseen_object`'s walk from the getter call `read_on`; a cut one is not kept."""
        site = self._index.calls.sites[read_on]
        # Asked as WHICH OBJECT (`which_object`): a call made on it before the read — now read
        # inside the reading method too (fix round 1, C1) — does not make it another object.
        walk = self._walk.inside(replace(PRODUCER_OBJECT, declared=self._unscanned))
        ends = [end for end, _ in ends_with_paths(walk.at(site, RECEIVER), self._index)]
        unseen = all(end.caller is None and end.reason == EXTERNAL for end in ends)
        return bool(ends) and unseen, walk.cuts == 0

    def object_writes(
        self, symbol: str, site: tuple[str, int], trail: Trail, frames: "Frames"
    ) -> tuple[Reached, ...] | None:
        """A field read through the getter call `site` answers only the writes made on the
        object that call was made on (ruling 1, 2026-10-30), or None where the read cannot
        be held to one object and answers as it did before.

        `Row a = new Row(); a.setCron("A"); Row b = new Row(); b.setCron("B");
        one(a.getCron())` is `A`. Keyed on the field symbol alone, the read was `A` and `B`,
        both exact, and `pair(a.getCron(), a.getZone())` paired one object's cron with the
        other's zone.

        **Which objects.** The getter's receiver is followed to the constructions of the
        field's own type (`_objects`). An end that is not one — a parameter nothing binds, a
        library call — is an object from outside and answers as one (`from_outside`,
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
        the receiver as the reading method holds it (`_receiver_of`): `OBJECT_OF` names `C`
        and `WRITE_OF` names the write. Two reads on one receiver are one object reading one
        write; two receivers are free to be two objects, which `pair(a.getCron(),
        b.getCron())` needs.

        **Recorded, not handled.** A constructor overload `C` does not call, and does not
        delegate to, still contributes its writes, as before.
        """
        owner = owner_of(symbol)
        if owner is None or (symbol, site) in self._asking:
            return None
        if str(owner) not in self._constructed:
            # Nothing here builds the type, so no end of the object walk could be a
            # construction: answered as before without walking (GUIDELINES §8.7).
            return None
        # **This read is in progress in every walk it starts**, the receiver's and each
        # setter call's: a setter called on an object read through a getter of the same field
        # (`a.getNext().setNext(…)`), or a cycle through two fields, reaches this read again,
        # and the walk that would ask it answers as it did before ruling 1 instead.
        asking = self._asking | {(symbol, site)}
        # `base` is None outside an object walk, and 0 for one started with no frames of the
        # asker's: neither has asker's frames to record a read of.
        if self._asker_frames.base:
            # What follows reads the asker's frames whole (an object walk keyed on them, the
            # receiver's frame): this walk's answer serves only the very same frames.
            self._asker_frames.reads.append((WHOLE,))
        outer = frames[:-1]
        read, cut = self._objects(symbol, site, outer, asking)
        if all(built is None for built, _, _, _ in read):
            # **A walk cut before it placed anything is no proof the object is unplaced**
            # (final review, Important 1): the cut path may have led to one construction, so
            # every writer's value would be a guess published `resolved`.
            return only(trail, unresolved(NON_ENUMERABLE)) if cut else None
        receiver = _receiver_of(self._index.calls.sites[site], outer)
        groups = _writes_by(self._index, symbol)
        calls = self._setter_calls_of(symbol, asking)
        reached: list[Reached] = []
        for built, crossed, entered, subtype in read:
            on_path = combine(trail, crossed)
            if on_path is None:
                continue
            step = Step((OBJECT_OF, *receiver), "-" if built is None else f"{built[0]}@{built[1]}")
            on_object = combine(on_path, (step,))
            if on_object is None:
                continue
            if subtype:
                # **A subtype built here is not an object from outside** (final review, Minor
                # 5): `new AdminProps()` where the field is `BaseProps`'s. Its own writes are
                # not told apart from the other objects' yet, so that end answers what the read
                # answered before ruling 1, every write of the field — never `external`.
                written, constants, produced = (
                    self._index.edges.writers.get(symbol, ()),
                    self._index.writes.constants.get(symbol, ()),
                    self._index.writes.produced.get(symbol, ()),
                )
                reached.extend(
                    self._writes.binding_writes(
                        written, constants, produced, symbol, on_object, frames
                    )
                )
                continue
            if built is None:
                # **One path from outside does not unplace the others** (OI-250): ruoyi's
                # `adminApi` is the object `WebProperties` builds, or whatever its `@Data`
                # setter, which nothing here calls, is handed. That second object is from
                # outside, and answers what one does (`from_outside`), never the other
                # construction's `/app-api`.
                reached.extend(self._outside.from_outside(symbol, on_object, frames))
                continue
            constructed = self._index.calls.sites[built]
            constructor = with_descriptor(
                frames[-1][0],
                method_descriptor(
                    str(constructed["owner"]),
                    str(constructed["name"]),
                    str(constructed["descriptor"]),
                ),
            )
            for writer, writes in groups.items():
                if writer is None or constructs(writer, symbol):
                    entered_by = (constructor, built)
                    reached.extend(
                        self._written(
                            symbol, writer, "-", writes, on_object, receiver, frames, entered_by
                        )
                    )
                    continue
                self._walk.depends((READ_CALLED_AT, writer))
                if (
                    self._classes.on_another(writer, symbol)
                    or writer not in self._index.call_edges.called_at
                ):
                    # A write on an object the writer is handed (`hub.reg = v`), which its own
                    # call does not name. Or called by nothing here, so by something outside what was scanned, on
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
                            target != built or combine(entered, made_entered) is None
                        ):
                            continue
                        merged = combine(on_object, made)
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
        return self._identity.distinct(reached)

    def _written(
        self,
        symbol: str,
        writer: str | None,
        at: str,
        writes: "Writes",
        trail: Trail,
        receiver: tuple[Any, ...],
        frames: "Frames",
        entered_by: tuple[str, tuple[str, int]] | None,
    ) -> tuple[Reached, ...]:
        """One writing method's writes of `symbol`, on the step naming that write for this
        receiver, answered in the frame of the call that ran it (`entered_by`) where there
        is one: its parameter is the argument at that call."""
        step = Step((WRITE_OF, symbol, *receiver), f"{writer or '-'}@{at}")
        merged = combine(trail, (step,))
        if merged is None:
            return ()
        written, constants, produced = writes
        entered = frames if entered_by is None else frames + (entered_by,)
        return self._writes.binding_writes(written, constants, produced, symbol, merged, entered)

    def _objects(
        self,
        symbol: str,
        site: tuple[str, int],
        frames: "Frames",
        asking: frozenset[tuple[str, tuple[str, int]]],
    ) -> tuple[tuple["End", ...], bool]:
        """Which constructions of the type declaring `symbol` the receiver of `site` can be:
        one end per path, the construction or None where the path ends anywhere else; and
        whether the work budget or the depth cap cut the walk (never kept, so only a fresh
        walk says so).

        The receiver is followed in `frames`, so a receiver that is a parameter of a helper
        the walk descended into is the argument at the call it came through. Every call
        made on the object is let past (`which_object`): a call on an object does not change
        which `new` built it, and the setter calls this rule is about are such calls.

        `asking` is every object read in progress, the one this serves included.

        Kept for the index (`_built_kept`): the walk below starts from nothing but
        these four, and reads `frames` only where it records doing so (`AskerFrames.reads`). An
        answer is reused for any frames that read the same, which is most of them: a receiver
        that never reaches a parameter of a framed method reads none."""
        owner = owner_of(symbol)
        held = self._built.get(
            (owner, site, asking),
            self._deps,
            self._objects_walked,
            owner,
            site,
            frames,
            asking,
            alike=lambda held: _reads_alike(frames, held[0], held[1]),
        )
        return cast(tuple[End, ...], held[2]), bool(held[3])

    def _objects_walked(
        self,
        owner: str | None,
        site: tuple[str, int],
        frames: "Frames",
        asking: frozenset[tuple[str, tuple[str, int]]],
    ) -> tuple[tuple["Frames", tuple[tuple[Any, ...], ...], tuple["End", ...], bool], bool]:
        """`_objects`' walk, kept with `frames`, what it read of them, and whether it was cut."""
        declared = (str(owner), "<init>")
        # A construction of a subtype built here ends the walk too, so that end is told from
        # one the walk cannot read (final review, Minor 5).
        subtypes = frozenset(
            (below, "<init>") for below in self._constructed_below.get(str(owner), ())
        )
        walk = self._walk.inside(
            replace(OBJECT_WALK, declared=frozenset({declared}) | subtypes),
            asking=asking,
            base=len(frames),
        )
        ends: list[End] = []
        walked = walk.of_site(self._index.calls.sites[site], RECEIVER, (), frames)
        for crossed, answer in walked:
            entered = entered_trail(crossed, self._index)
            built: tuple[str, int] | None = None
            subtype = False
            if answer.kind == PRODUCED and entered is not None:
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
                tuple(dict.fromkeys(walk.asker_frames.reads)),
                tuple(dict.fromkeys(ends)),
                walk.cuts != 0,
            ),
            walk.cuts == 0,
        )

    def _setter_calls_of(
        self, symbol: str, asking: frozenset[tuple[str, tuple[str, int]]]
    ) -> tuple["SetterCall", ...]:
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
    ) -> tuple[tuple["SetterCall", ...], bool]:
        """`_setter_calls_of`' reading of `symbol`'s writers."""
        writing = sorted(
            writer
            for writer in _writes_by(self._index, symbol)
            if writer is not None and not constructs(writer, symbol)
        )
        calls: list[SetterCall] = []
        for writer in writing:
            self._walk.depends((READ_CALLED_AT, writer))
            for call in self._index.call_edges.called_at.get(writer, ()):
                if call in self._index.calls.sites:
                    calls.append((writer, call, self._objects(symbol, call, (), asking)[0]))
        return tuple(calls), True


def _plain_read(classes: ClassReads, symbol: str, reader: str) -> Position:
    """The position of a read of `symbol` in `reader` that is not placed on an object:
    on the reading method's own object, its writes narrowed to that object's classes
    (`own_object`), where it is one."""
    own = classes.own_object(symbol, reader)
    return (BINDING, symbol) if own is None else (BINDING, symbol, own)


def _receiver_of(row: Mapping[str, Any], frames: "Frames") -> tuple[Any, ...]:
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
    return (caller, frame_of(frames, caller), held)


def _writes_by(index: ValueIndex, symbol: str) -> "dict[str | None, Writes]":
    """Every write of `symbol`, by the method that made it (None for a write naming no
    method), in the three shapes `binding_writes` answers."""
    groups: dict[str | None, tuple[list[Any], list[Any], list[Any]]] = {}
    for method, ordinal in index.edges.writers.get(symbol, ()):
        groups.setdefault(method, ([], [], []))[0].append((method, ordinal))
    for writer, entry in index.writes.constants.get(symbol, ()):
        groups.setdefault(writer, ([], [], []))[1].append((writer, entry))
    for method, entry in index.writes.produced.get(symbol, ()):
        groups.setdefault(method, ([], [], []))[2].append((method, entry))
    return {
        writer: (tuple(written), tuple(constants), tuple(produced))
        for writer, (written, constants, produced) in groups.items()
    }


def _reads_alike(frames: Frames, held: Frames, reads: tuple[tuple[Any, ...], ...]) -> bool:
    """Whether `frames` read as `held` did, at every read an object walk made of `held`."""
    for read in reads:
        if read[0] == WHOLE:
            return frames == held
        if read[0] == LAST:
            if (frames[-1] if frames else None) != read[1]:
                return False
        elif frame_of(frames, read[1]) != read[2]:
            return False
    return True
