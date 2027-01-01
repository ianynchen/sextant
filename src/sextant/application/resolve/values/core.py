"""Works out each position of one walk once, inside the walk's limits."""

from collections.abc import Mapping
from typing import Any
from weakref import proxy

from sextant.application.resolve.base.conditions import annotation_index
from sextant.application.resolve.base.settings_fields import settings_keys
from sextant.application.resolve.base.value_index import (
    ABSENT,
    EXPRESSION,
    GUARDS,
    LITERAL,
    STRING,
    SYMBOL,
    Answer,
    Code,
    Kept,
    Reached,
    Trail,
    ValueIndex,
)
from sextant.application.resolve.values.asker_frames import AskerFrames
from sextant.application.resolve.values.attribute_types import AttributeTypes
from sextant.application.resolve.values.bindings import Bindings
from sextant.application.resolve.values.decided import Decided
from sextant.application.resolve.values.elements import Elements
from sextant.application.resolve.values.identity import CallIdentity
from sextant.application.resolve.values.kept_decorators import KeptDecorators
from sextant.application.resolve.values.merges import Merges
from sextant.application.resolve.values.objects import Objects
from sextant.application.resolve.values.outside import OutsideReads
from sextant.application.resolve.values.own_object import OwnObject
from sextant.application.resolve.values.parameters import Parameters
from sextant.application.resolve.values.paths import (
    combine,
    only,
    unresolved,
)
from sextant.application.resolve.values.producers import Producers
from sextant.application.resolve.values.returns import Returns
from sextant.application.resolve.values.stated import StatedValues
from sextant.application.resolve.values.statements import StatedReturns
from sextant.application.resolve.values.terms import (
    ANSWER_KIND_OF,
    BINDING,
    CYCLE,
    DECLARATION_KINDS,
    NON_ENUMERABLE,
    NOT_READABLE,
    PARAMETER,
    READ_CALLEES,
    RECEIVER,
    RECIPE_PATHS,
    RECIPE_RUN,
    SLOT,
    UNSEEN,
    VALUE,
    Frames,
    Position,
    Window,
)
from sextant.application.resolve.values.type_tests import TypeTests
from sextant.application.resolve.values.walking import VALUE_READER, Reader
from sextant.application.resolve.values.windows import Windows
from sextant.application.resolve.values.writes import BindingWrites
from sextant.domain.config_keys import carries_expression
from sextant.domain.symbols import (
    bare_descriptor,
    member_name,
    owner_of,
    type_descriptor,
)

# The most position and window computes one root resolve (`Walk.at`) makes. A
# strongly-connected region of values has exponentially many distinct per-path answers, so no
# reuse bounds it (R39 amendment); nor does any bound the windows above a depth cut, which are
# not kept (R26). Past the budget every further compute answers `non_enumerable`, stated, never
# dropped, and the walk unwinds by returning. It counts computes, never time, so the same input
# gives the same rows. Sized at over 10x the
# measured max computes per root (2026-11-20): polar 727, dispatch 162, mealie 261, redash 161,
# ctfd 21, apollo-portal 2237, mall-admin not
# measured (the instrumentation did not cover its walk).
WALK_BUDGET = 25_000
# A position asked before this part of the budget is spent and cut by the budget needs more than
# the budget alone: its answer is kept, else each root that asks it spends the whole budget again
# (2026-12-31: Home Assistant's `coordinator.data`, of a thousand classes, on 200 sites).
_ALMOST_WHOLE = 0.01

# The most levels one resolve works out inside one another: positions, and the bodies a value is
# handed to whose windows are being read (`_window_entered`, R24). The real limit is Python's
# recursion limit (about 1000 frames): a position costs about 8 frames, and so does a window
# level (`entered_window`, `Kept.get`, `_window_entered`, `window`, `_events`,
# `handed_events`, `_handed_to`, `_window_at`), so 80 levels keep about 640 and leave room for
# the callers. A chain longer than the stack was `RecursionError`, failing the whole module
# (Home Assistant's `template`; then 62 positions with 66 window levels beside them, 982 frames,
# when the window levels were not counted). A walk started inside another one stands on its stack,
# so the levels of both count (apache_beam: 110 levels in walks that each counted from 0). Past it the position or window answers
# `non_enumerable`, as past the budget. Corpus max depth in positions, well under the cap: polar 44,
# dispatch 34, mealie 26, redash 22, apollo-portal 22, ctfd 14.
DEPTH_CAP = 80


def _used_at(origin: Position) -> int | None:
    """WHERE a value is used, which is what bounds the `escapes` window.

    A slot of a call site is a position in control flow (`ordinal`). A method's RETURN is
    not: `method_returns.ordinal` numbers the return instructions, not the call sites, so
    nothing there says which calls in that method ran before the `return`. `None` is that
    answer, and `through` reads it as the whole tail of the method (T-6)."""
    return origin[2] if origin[0] == SLOT else None


def suffixes(index: ValueIndex) -> Kept[Any, tuple[Reached, ...]]:
    """**Each parameter's and each binding's paths upward, once** (ruling R39, OI-324 part 2
    round 2): `(reader, position, frames)` -> the paths from that position to where they end,
    each with its answer, computed on the empty path and joined onto every path that reaches
    the position (`Walk.resolve`). Shared by every site a reader walks over the index. A
    binding round keeps the ones its new edges cannot change (`suffixes_kept`): each is kept
    with what it read that a round can change (`Kept`), the callers of a method, the callees
    of a site, whether a site reached a body, the calls of a writer, whether a list changes."""
    return index.fold(_no_suffixes, carried=suffixes_kept)


def _no_suffixes(index: ValueIndex) -> Kept[Any, tuple[Reached, ...]]:
    """What `suffixes` starts from on an index no round made."""
    return Kept()


def suffixes_kept(
    upward: Kept[Any, tuple[Reached, ...]], changed: frozenset[Any]
) -> Kept[Any, tuple[Reached, ...]]:
    """The shared upward paths (`suffixes`) a binding round keeps, with their reads:
    every entry that read none of `changed`, what the round changed as reads (`(callers,
    method)`, `(callees, site)`, `(reached, site)`, `(called_at, writer)`, `(lists, field)`). An
    entry built on another records that one's reads too, so a changed caller anywhere beneath
    drops it."""
    return Kept(
        {
            key: held
            for key, held in upward.held.items()
            if all(reads.isdisjoint(changed) for _, reads in held)
        }
    )


def _settings_fields(code: Code) -> Mapping[str, Answer]:
    """Each field the configuration fills, by bare field symbol: the key expression it is read
    from. Read by `Walk.entry` before any write of the field (plan 3 Task 5, R24)."""
    return {**_annotated_fields(code), **_settings_class_fields(code)}


def _annotated_fields(code: Code) -> Mapping[str, Answer]:
    """Each field whose own annotation states its value (`Stated.value_annotations`, Spring's
    `@Value("${orders.topic}")`), as the annotation writes it. A value the container computes
    (`#{...}`) is left out: no code states what it gives."""
    annotations = frozenset(type_descriptor(name) for name in code.stated.value_annotations)
    if not annotations:
        return {}
    return {
        bare_descriptor(target): Answer(kind=EXPRESSION, value=written)
        if carries_expression(written)
        else Answer(kind=LITERAL, value=written, literal_kind=STRING)
        for target, uses in annotation_index(code.workspace).items()
        for annotation, args in uses
        if annotation in annotations
        and isinstance(written := args.get("value"), str)
        and "#{" not in written
    }


def _settings_class_fields(code: Code) -> Mapping[str, Answer]:
    """Each field of a settings class (`settings_fields.settings_keys`): its key expression, or
    `not_readable` where a name rule is no literal. Empty where the module has no config
    model, or its language has no settings objects."""
    model = code.fold(StatedReturns).model
    if model is None or not code.rules.settings_objects:
        return {}
    assert code.dispatch is not None
    return {
        field: (
            unresolved(NOT_READABLE)
            if expression is None
            else Answer(kind=EXPRESSION, value=expression)
        )
        for field, found in settings_keys(code.workspace, model, code.dispatch).items()
        for expression in (found.expression(model["placeholders"]),)
    }


# A position being worked out, with the call it was entered in: the innermost frame.
type Entry = tuple[Position, tuple[str, tuple[str, int]] | None]


class Walk:
    """One resolve's walk. Not reused across sites: the memo is keyed on (position, path)
    and both are meaningful only within the resolve that built them."""

    def __init__(
        self,
        index: ValueIndex,
        reader: Reader = VALUE_READER,
        *,
        deps: list[set[Any]],
        shared: Any = None,
        asking: frozenset[tuple[str, tuple[str, int]]] = frozenset(),
        together: Mapping[tuple[str, Any], frozenset[str]] | None = None,
    ) -> None:
        self._index = index
        # What a read of a settings field is (`_settings_fields`), and the objects whose
        # attribute read is a configuration key (`StatedReturns.key_reads`).
        self._settings_fields = index.code.fold(_settings_fields)
        self._key_reads = index.code.fold(StatedReturns).key_reads
        # The reader's key in the index's shared upward paths (`suffixes`, R39):
        # every walk of one reader over one index shares them. None, they are this walk's own.
        self._shared = shared
        self._suffixes: Kept[Any, tuple[Reached, ...]] = (
            suffixes(index) if shared is not None else Kept()
        )
        # What the positions being worked out read that a binding round can change, innermost
        # last (`depends`): each finished position hands its reads to the one that asked. A
        # walk started inside another walk is handed that walk's own stack, so whatever it reads
        # is read by the position that started it: required, so no walk can lose its reads. An
        # answer kept for another asker is kept with its reads, and hands them on (`Kept`).
        self._deps: list[set[Any]] = deps
        # The options of the kind of reader this walk serves (`Reader`), the same for every walk
        # of the reader. The default is the value walk's (`VALUE_READER`).
        self.reader = reader
        self._memo: Kept[tuple[Position, Trail, Frames], tuple[Reached, ...]] = Kept()
        # The position and window computes this root resolve has made (`WALK_BUDGET`, R26), and
        # the computes cut short (`DEPTH_CAP`, and every one past the budget). A cut answers
        # `non_enumerable`, and no compute that had one below it is kept: a kept answer would
        # carry the cut to another asker.
        # A walk started inside another one spends the budget of the root resolve it serves
        # (`inside`): one of its own let weblate's `unit.location` make 3 million computes.
        self._asker: Walk | None = None
        self._computes = 0
        self.cuts = 0
        # The getter call this walk says `Objects.unseen_object` of, and how often it was met
        # again below (`not_kept`).
        self.answers: tuple[str, int] | None = None
        self.own_cycles = 0
        # The positions the current path is IN THE MIDDLE OF resolving. §1d's `cycle` is
        # exactly a return to one of them in the call it was entered in: the innermost frame
        # each was entered under (`_guarded`; one helper entered again by another call of it
        # on one path is no cycle, OI-537).
        self._pending: set[Entry] = set()
        # The pending positions a result below has already answered `cycle` about. A
        # result that depends on one is true of THIS path and not of another that reaches
        # the same position by a different route, so it is not memoised.
        self._open: set[Entry] = set()
        # The positions each compute in progress has entered, innermost last, its own first:
        # the `D` an answer resting on `_open` is kept with (`Kept`).
        self._entered: list[set[Entry]] = []
        # The entered windows the current path is inside (`_window_entered`): each is a level
        # of the stack as a position is, so `DEPTH_CAP` counts both (R24).
        self._window_levels = 0
        # The levels the walks this one is started in are inside already (`inside`): one stack.
        self._outer_levels = 0
        # What a body does to the parameter a value was handed to (`entered_window`), per
        # `(callee, parameter)`: entering one again while it is read is `cycle`. An answer
        # holding a `cycle` is not kept, for `_open`'s reason above.
        self._windows: Kept[tuple[str, int], tuple[Window, ...]] = Kept()
        # The parts of the walk reach it through a weak reference: it owns them, so it lives
        # longer. A strong one is a circle, which keeps the walk, and the index it reads, in
        # memory until the garbage collector runs (`analyze` raises the collector's thresholds).
        walk: Walk = proxy(self)
        # Built from the bottom up: each part is handed the parts it uses, built before it.
        self.identity = CallIdentity(walk)
        # What an object walk read of its asker's frames (`AskerFrames`): this walk's own,
        # never its asker's or a sibling's.
        self.asker_frames = AskerFrames()
        self.own_object = own_object = OwnObject(walk.index, self.asker_frames)
        self.decided = Decided(walk, self.asker_frames)
        self._type_tests = TypeTests(walk)
        self.windows = Windows(walk, self.identity)
        self.elements = Elements(walk, self.windows)
        attributes = AttributeTypes(walk)
        kept = KeptDecorators(walk)
        self.returns = Returns(walk, self.decided, attributes, kept, own_object)
        self.stated = StatedValues(walk, self.elements)
        self.producers = Producers(
            walk, self.windows, self.returns, self.identity, self.stated, self.decided, own_object
        )
        self.merges = Merges(walk, self.producers, self.decided, self._type_tests)
        self.writes = BindingWrites(walk, self.decided, self.identity, self._type_tests)
        outside = OutsideReads(walk, self.writes)
        self.objects = Objects(
            walk,
            self.asker_frames,
            own_object,
            outside,
            self.writes,
            self.identity,
            asking,
            together,
        )
        self.bindings = Bindings(
            walk, outside, self.writes, self.objects, self.identity, attributes, own_object, kept
        )
        self.parameters = Parameters(walk, self.asker_frames, self.bindings)

    @property
    def index(self) -> ValueIndex:
        """The index this walk reads."""
        return self._index

    @property
    def deps(self) -> list[set[Any]]:
        """The read stack this walk records its reads on (`depends`)."""
        return self._deps

    @property
    def computes(self) -> int:
        """The computes the root resolve has made, this walk's and every walk's inside it."""
        return self._computes if self._asker is None else self._asker.computes

    @computes.setter
    def computes(self, made: int) -> None:
        if self._asker is None:
            self._computes = made
        else:
            self._asker.computes = made

    def _cut_short(self) -> bool:
        """Count one compute, and say whether the budget or the depth cap ends it. An answer
        cut short is kept by no walk above either: one with room to spare would answer it."""
        self.computes += 1
        if self.computes > WALK_BUDGET or self._depth() >= DEPTH_CAP:
            self.not_kept()
            return True
        return False

    def inside(
        self,
        reader: Reader,
        *,
        shared: Any = None,
        asking: frozenset[tuple[str, tuple[str, int]]] = frozenset(),
        base: int | None = None,
    ) -> "Walk":
        """A walk started inside this one, over the same index and handed this walk's read
        stack: whatever it reads is read by the position that started it, and what it
        computes is computed for the same root resolve (`WALK_BUDGET`). `base` is the depth
        of the frames an object walk is started in (`AskerFrames.base`); None for every other
        walk."""
        walk = Walk(self._index, reader, deps=self._deps, shared=shared, asking=asking)
        walk.asker_frames.base = base
        walk._asker = self
        walk._outer_levels = self._depth() + 1
        return walk

    def not_kept(self, question: tuple[str, int] | None = None) -> None:
        """What this walk and each walk above it is working out is not kept: the budget is
        spent, or `question` is met again below the walk that answers it (`answers`). Then it
        is true inside the question only, and the walks up to that one are all: the answer to
        the question itself rests on nothing open."""
        walk: Walk | None = self
        while walk is not None:
            walk.cuts += 1
            if question is not None and walk.answers == question:
                walk.own_cycles += 1
                return
            walk = walk._asker

    def at(self, site: Mapping[str, Any], slot: int | str) -> tuple[Reached, ...]:
        """One slot of the site the caller handed in, on the empty path."""
        if self._asker is None:
            self.computes = 0
        return self.of_site(site, slot, (), ())

    def resolve(self, position: Position, trail: Trail, frames: "Frames") -> tuple[Reached, ...]:
        """`position`, on `trail` — memoised, and terminating.

        **The memo key is (position, path) and never position alone** (§1c). A position's
        answer depends on the path that reached it — that is the whole M-1 ruling — so a
        per-position memo would hand `register`'s second caller the first caller's answer
        and call the pair a row.

        `frames` is part of the key: the path says which calls were entered, and the frames
        which of them the walk has not left (`AskerFrames.left`).
        """
        if self._upward(position):
            return self._joined_upward(position, trail, frames)
        return self._memo.get(
            (position, trail, frames),
            self._deps,
            self._guarded,
            position,
            trail,
            frames,
            pending=self._pending,
            rests=self._rests,
        )

    def _guarded(
        self, position: Position, trail: Trail, frames: "Frames"
    ) -> tuple[tuple[Reached, ...], Any]:
        """`position` worked out on `trail`, and whether its answer may be kept. A position the
        current path is in the middle of is `cycle` (§1d); an answer resting on a position
        still being worked out is true of this path only, and is kept provisionally with the
        back edges it rests on and the positions it entered (`Kept`). A cut answer is not kept, but
        for a region too large for the whole budget (`_ALMOST_WHOLE`)."""
        if self._cut_short():
            return only(trail, unresolved(NON_ENUMERABLE)), False
        # Entered again by another call on this path, a position is another one: its answer is
        # that call's, and what it rests on is told apart from the outer entry's.
        entry = (position, frames[-1] if frames else None)
        if entry in self._pending:
            self._open.add(entry)
            return only(trail, unresolved(CYCLE)), False
        self._pending.add(entry)
        self._entered.append({entry})
        cuts, began = self.cuts, self.computes
        outer, self._open = self._open, set()
        reached = self._compute(position, trail, frames)
        entered = self._entered.pop()
        if self._entered:
            self._entered[-1] |= entered
        unresolved_back_edges = self._open - {entry}
        self._open = outer | unresolved_back_edges
        self._pending.discard(entry)
        self._memo.release(entry)
        self._suffixes.release(entry)
        if self.cuts != cuts:
            spent = self.computes > WALK_BUDGET and began <= WALK_BUDGET * _ALMOST_WHOLE
            return reached, spent and not unresolved_back_edges
        if unresolved_back_edges:
            return reached, (frozenset(unresolved_back_edges), frozenset(entered))
        return reached, True

    def _depth(self) -> int:
        """How many levels deep the current path is: positions and entered windows, of
        this walk and of each it is started in (`DEPTH_CAP`)."""
        return self._outer_levels + len(self._entered) + self._window_levels

    def _rests(self, back: frozenset[Entry], entered: frozenset[Entry]) -> None:
        """A provisional answer taken from `Kept`: the position asking rests on its back edges
        and has entered what it entered, as if it had worked the answer out."""
        self._open |= back
        if self._entered:
            self._entered[-1] |= entered

    def depends(self, read: Any) -> None:
        """Record that the position being worked out read `read`, a part of the index a binding
        round can change (`Kept`, `suffixes_kept`)."""
        if self._deps:
            self._deps[-1].add(read)

    def depended(self, site: tuple[str, int]) -> tuple[str, ...]:
        """`site`'s callees, the read recorded (`depends`)."""
        self.depends((READ_CALLEES, site))
        return tuple(self._index.call_edges.callees.get(site, ()))

    def _upward(self, position: Position) -> bool:
        """Whether `position`'s answer is the same set of paths upward whatever path reached
        it (R39): a parameter, read through its callers, and a binding read plainly (not on an
        object, not unseen), outside an object walk, whose answers depend on the asker's
        frames through reads it records."""
        if self.asker_frames.base is not None:
            return False
        return position[0] in (PARAMETER, RECIPE_RUN, RECIPE_PATHS) or (
            position[0] == BINDING and (len(position) == 2 or isinstance(position[2], frozenset))
        )

    def _joined_upward(
        self, position: Position, trail: Trail, frames: "Frames"
    ) -> tuple[Reached, ...]:
        """`position`'s paths upward (ruling R39), each joined onto `trail` by the coherence
        rule: a path that chose another context than `trail` already chose is not on it, and
        is dropped, as the walk would have dropped it at that crossing. The paths are kept
        apart, never combined (ruling M-1). They are worked out once per `(position, frames)`
        on the empty path, which the prefix can change only through those refusals, so the
        work is bounded by the positions, not by the paths through them: polar's
        `self.session` was 833,097 paths over 4,655 parameters. An answer resting on a
        position still being worked out (a cycle) is kept only for an asker that would work it
        out the same (`Kept`)."""
        upward = self._suffixes.get(
            (self._shared, position, frames),
            self._deps,
            self._guarded,
            position,
            (),
            frames,
            pending=self._pending,
            rests=self._rests,
        )
        found: list[Reached] = []
        for path, answer in upward:
            merged = combine(trail, path)
            if merged is not None:
                found.append((merged, answer))
        return tuple(found)

    def _compute(self, position: Position, trail: Trail, frames: "Frames") -> tuple[Reached, ...]:
        kind = position[0]
        if kind == SLOT:
            site = self._index.calls.sites.get((position[1], position[2]))
            if site is None:
                return only(trail, unresolved(NOT_READABLE))
            return self.of_site(site, position[3], trail, frames)
        if kind == VALUE:
            return self.producers.value(position[1], position[2], trail, frames)
        if kind == PARAMETER:
            on = position[3] if len(position) > 3 else None
            return self.parameters.parameter(position[1], position[2], trail, frames, on)
        if kind == RECIPE_RUN:
            return self.parameters.recipe_returns(position[1], trail, frames)
        if kind == RECIPE_PATHS:
            return self.parameters.recipe_paths(position[1], position[2], trail, frames)
        # `(BINDING, symbol)` — the symbol the `field` argument carried, which the sixth
        # edge is keyed on — marked `UNSEEN`, or carrying the getter site the read was made
        # through (`Objects.object_site`), or the classes of the object it is made on and what that
        # object is written as (`Objects.own_read`).
        mark = position[2] if len(position) > 2 else None
        return self.bindings.binding(
            position[1],
            trail,
            frames,
            unseen=mark == UNSEEN,
            read_on=mark if isinstance(mark, tuple) else None,
            own=mark if isinstance(mark, frozenset) else None,
            written_as=position[3] if len(position) > 3 else None,
        )

    def of_site(
        self, site: Mapping[str, Any], slot: int | str, trail: Trail, frames: "Frames"
    ) -> tuple[Reached, ...]:
        method, ordinal = str(site["caller"]), int(str(site["ordinal"]))
        if slot == RECEIVER:
            return self._type_tests.on_receiver(self._receiver(site, trail, frames), site)
        arguments = site["arguments"] or []
        if not isinstance(slot, int) or not 0 <= slot < len(arguments):
            # A slot this site does not have, and **this is the guard that holds the
            # projection boundary** — so what reaches it is worth stating exactly. The
            # back-crossing DOES arrive here: a `bound_to_parameter` edge carries a raw
            # slot index, so at a bridge site there is an edge for the receiver shift, for
            # each mask and for the marker — indices past the projected row's arity. They
            # are unreachable only because nothing ASKS for them: an index comes from the
            # callee's own `{kind: parameter, value: N}` facts, and a method never names a
            # parameter past its own arity. If a future edge ever carries an index from
            # anywhere else, this refusal is what keeps it from reading a neighbouring
            # slot — which is the Critical, and the reason the branch is a refusal rather
            # than an exception a consumer cannot act on.
            return only(trail, unresolved(NOT_READABLE))
        found = self.entry(arguments[slot], method, (SLOT, method, ordinal, slot), trail, frames)
        return self._type_tests.on_argument(found, site.get("guards"), arguments[slot])

    def _receiver(
        self, site: Mapping[str, Any], trail: Trail, frames: "Frames"
    ) -> tuple[Reached, ...]:
        method, ordinal = str(site["caller"]), int(str(site["ordinal"]))
        several = site.get("receiver_value")
        if several is not None:
            # One of several values: read as the same `merge` read as an argument is.
            here = (SLOT, method, ordinal, RECEIVER)
            stated = self._type_tests.with_subclassed(several, site.get("narrowed_exact"))
            return self.entry(stated, method, here, trail, frames)
        # A receiver read from a static field, or from a field of `this`, is that field
        # (D00 §5's `receiver_field`), resolved as the same field read as an ARGUMENT is: the
        # read's own value id names nothing any other fact joins to.
        field = site.get("receiver_field")
        if field is not None:
            on_object = self._object_read(method, site.get("receiver"))
            if on_object is not None:
                return self.windows.through(method, on_object, ordinal, trail, frames)
            return self.objects.own_read(str(field), method, trail, frames)
        # A receiver that is the method's parameter is that parameter, whether or not the
        # facts also name a value id for it: a call left for the resolver to bind must name
        # a receiver (D00 §5), so a call on an untyped parameter carries both, and the id
        # is produced by nothing. A JVM site never names both (`receiver_parameter` is the
        # other half of a null `receiver` there), so for it the order is no change.
        parameter = site.get("receiver_parameter")
        if parameter is not None:
            return self._own_parameter(method, int(str(parameter)), ordinal, trail, frames)
        receiver = site.get("receiver")
        if receiver is None:
            return only(trail, unresolved(NOT_READABLE))
        return self.windows.through(method, int(str(receiver)), ordinal, trail, frames)

    def entry(
        self,
        argument: Mapping[str, Any],
        method: str,
        origin: Position,
        trail: Trail,
        frames: "Frames",
    ) -> tuple[Reached, ...]:
        """One entry of D00 §5's argument grammar, resolved in `method`'s own frame.

        `origin` is where the entry was read — a slot of a site, or a return of a method —
        and is what names the choice when an entry branches, and what says where a value
        is USED when one has to be followed back. A write or a return carries its own tests.
        """
        found = self._entry(argument, method, origin, trail, frames)
        return self._type_tests.on_argument(found, argument.get(GUARDS), argument)

    def _entry(
        self,
        argument: Mapping[str, Any],
        method: str,
        origin: Position,
        trail: Trail,
        frames: "Frames",
    ) -> tuple[Reached, ...]:
        kind = str(argument.get("kind"))
        literal_kind = ANSWER_KIND_OF.get(kind)
        if literal_kind is not None:
            value = argument.get("value")
            if value is None:
                return only(trail, unresolved(NOT_READABLE))
            return only(trail, Answer(kind=LITERAL, value=value, literal_kind=literal_kind))
        if kind == "concat":
            # W4: an address the code ASSEMBLES, whose `value` is the TEMPLATE with a hole
            # per runtime value.
            #
            # **Joined where every hole's operand is a literal the SOURCE states, and
            # carried verbatim otherwise** — ruling 1, granted by the user 2026-10-17 in
            # these words: *"join them when every single piece is a fixed string typed
            # into the source code. If any piece comes from a config file, a method
            # parameter, or anything that changes at runtime — don't join, behave exactly
            # as today."* That amends §6, which forbade evaluating a concatenation at all;
            # the default is unchanged and the exception is exactly the sentence above.
            #
            # Nothing is reverse-engineered. javac emits one `invokedynamic` plus a recipe
            # of literal text, `ArgumentJson.concatTemplate` already turns that into this
            # template — already SUBSTITUTING the bootstrap's own constants, because
            # "that constant IS known" — and the operands are the concat site's own
            # arguments, reached exactly as `domain/facts.py` says: "What FILLS the hole is
            # the concat site's own call-site fact, reached by `source` -> `result`."
            #
            # §8.2 is untouched: a `${...}` operand answers `expression`, not `literal`.
            # `joined` may print its text into a hole, and then marks the result
            # `expression` (never `literal`), so no deployment hole is ever filled in.
            template = argument.get("value")
            if not isinstance(template, str):
                return only(trail, unresolved(NOT_READABLE))
            joined = self.elements.joined(template, argument, method, trail, frames)
            if joined is not None:
                return joined
            return only(trail, Answer(kind=EXPRESSION, value=template))
        if kind in DECLARATION_KINDS:
            # **An identified CONSTRUCTION is answered before the type symbol, and the
            # order is the whole of the fix** (review round 1, 2026-09-23). An `instance`
            # entry carries both a `symbol` (the concrete type a `NEW` built) and a
            # `source` (the constructed value). Answering the symbol first meant a
            # constructed value never reached `value`, where the identity arm lives — so
            # **no entry naming an initialiser could ever fire**: a value BUILT from an
            # address answered with the symbol of the type it was built from, while the same
            # address handed to that type's static factory answered with the address.
            # ELEVEN of the twenty-five shipped entries name an initialiser and FOUR of
            # those are reachable here at all — the other seven carry a `role` or a
            # rule-valued `arg`, which `identified` passes over for its own reasons.
            #
            # **Why this does not break what T-3's symbol answer is for.** That ruling
            # exists so a consumer is never handed a symbol dressed as a string, and that
            # is untouched: an identity answer is a real value and a consumer testing
            # `literal_kind` reads it the same way either way. What the two statements
            # differ in is strength. "The concrete type a value was built from" is true of
            # EVERY constructed value and is a fallback; an `identified_by` entry is a
            # measured claim about ONE producer, carrying the probe row §7b requires. Where
            # both are available the measured one answers; where no entry matches — which
            # is every constructed type in this estate but TWO (`URI`'s one-string
            # constructor, 8 values, and `Queue`'s, 2 — the other two reachable entries
            # match no construction anywhere; four is the count of reachable ENTRIES, which
            # is not a count of types) — the symbol answer stands
            # unchanged, byte for byte. A `class` or an `enum` reference has no
            # construction to find at all and is never affected.
            #
            # The consumers that want the TYPE out of such a slot — a handler's
            # implementing class, a payload's declared type — read types nobody has
            # declared an identity for, and a roled entry (`HttpEntity#<init>`,
            # `ProducerRecord#<init>`) is passed over by `identified` in any case.
            built = self.windows.identified_construction(argument, method)
            if built is not None:
                return self.windows.through(method, built, _used_at(origin), trail, frames)
            symbol = argument.get("symbol")
            if symbol is None:
                return only(trail, unresolved(NOT_READABLE))
            return only(
                trail,
                Answer(
                    kind=LITERAL,
                    value=str(symbol),
                    literal_kind=SYMBOL,
                    class_object=kind == "class",
                ),
            )
        if kind == "field":
            symbol = argument.get("symbol")
            if symbol is None:
                return only(trail, unresolved(NOT_READABLE))
            # A settings field is its configuration key, whatever its class body writes
            # (plan 3 Task 5, R24): the deployment decides the value.
            setting = self._settings_fields.get(bare_descriptor(str(symbol)))
            if setting is not None:
                return only(trail, setting)
            # A read on an object a value model states is read by key (`key_reads`, ruling
            # R3 of 2026-11-25) is that key, as an environment read is: `${NAME}`.
            read = bare_descriptor(str(symbol))
            if owner_of(read) in self._key_reads:
                return only(trail, Answer(kind=EXPRESSION, value="${" + member_name(read) + "}"))
            on_object = self._object_read(method, argument.get("source"))
            if on_object is not None:
                return self.windows.through(method, on_object, _used_at(origin), trail, frames)
            # The unseen-object rule (`binding`, OI-222) is decided HERE, where the reading
            # method is known, and marks the position only when it applies: every other read
            # keeps the one position a binding has always had, so memo and cycle detection
            # are unchanged wherever the rule does not fire.
            if self.objects.unseen_object(str(symbol), frames, method):
                return self.resolve((BINDING, str(symbol), UNSEEN), trail, frames)
            # A read placed on an object carries the getter site in its position: what it
            # answers depends on that site's receiver (ruling 1), so two reads of one field
            # through two sites are two positions, for the memo and for cycle detection.
            read_on = self.objects.object_site(str(symbol), frames, method)
            if read_on is not None:
                return self.resolve((BINDING, str(symbol), read_on), trail, frames)
            return self.objects.own_read(str(symbol), method, trail, frames)
        if kind == "parameter":
            index = argument.get("value")
            if index is None:
                return only(trail, unresolved(NOT_READABLE))
            on = self.own_object.on_path(method, trail, frames)
            return self._own_parameter(method, int(str(index)), _used_at(origin), trail, frames, on)
        if kind == "array":
            if self.reader.declared_types and self.reader.which_object and argument.get("elements"):
                return self.elements.aggregate(argument, method, trail)
            return self.elements.elements(argument, method, origin, trail, frames)
        if kind == "map" and self.reader.entries:
            return self.elements.entries(argument, method, origin, trail, frames)
        if kind == "merge":
            return self.merges.merged(argument, method, origin, trail, frames)
        if kind == "lambda":
            # It carries a `source` and a body `symbol`, so it would fit both shapes
            # above, and it is left out of both on MEANING (`value_edges.sql`'s
            # `names_declaration` arm, ruled 2026-09-22): it names a body, not a value.
            # The one reader asking what a CALL of the value runs is answered that body
            # (ruling R29): calling a function runs it, as a lambda on the JVM.
            if self.reader.functions and argument.get("symbol") is not None:
                stood = self.elements.runs_captured(argument, method, origin, trail, frames)
                if stood is not None:
                    return stood
                return only(
                    trail, Answer(kind=LITERAL, literal_kind=SYMBOL, value=str(argument["symbol"]))
                )
            return only(trail, unresolved(NOT_READABLE))
        if kind == "null":
            # The code STATES there is no value (D00 §5's `null` kind). That is an answer
            # and not a miss, so it is `absent` rather than a reason: a consumer told
            # `not_readable` would look for a value that is not there to be found, which is
            # a different and false claim about the code.
            return only(trail, Answer(kind=ABSENT, null=True))
        source = argument.get("source")
        if source is None:
            return only(trail, unresolved(NOT_READABLE))
        return self.windows.through(method, int(str(source)), _used_at(origin), trail, frames)

    def _own_parameter(
        self,
        method: str,
        index: int,
        used_at: int | None,
        trail: Trail,
        frames: "Frames",
        on: frozenset[str] | None = None,
    ) -> tuple[Reached, ...]:
        """Parameter `index` of `method`, which `method` reads at `used_at`."""
        found = self.windows.through_parameter(method, index, used_at, trail, frames, on)
        return self.bindings.at_limit(method, index, trail, frames, found)

    def _object_read(self, method: str, value: object) -> int | None:
        """The `value` of a field that a read on an object gives (`config.url`): what it holds is
        that object's. None for a field read with no such site (`self.url`, a JVM GETFIELD), and
        for the type reader, to which the field's own type is the answer on every object."""
        if value is None or self.reader.declared_types:
            return None
        made = self._index.edges.producers.get((method, int(str(value))), ())
        sites = self._index.calls.sites
        return int(str(value)) if any(sites[method, one].get("read") for one in made) else None

    def entered_window(self, callee: str, parameter: int) -> tuple[Window, ...]:
        """What `callee` does to its `parameter` over its whole body — the window of a value
        handed to it, since the body runs to its end before the caller's next call. Entering
        one already being read on this path is `cycle`."""
        return self._windows.get(
            (callee, parameter),
            self._deps,
            self._window_entered,
            callee,
            parameter,
            cycle=((((), CYCLE),),),
        )

    def _window_entered(self, callee: str, parameter: int) -> tuple[tuple[Window, ...], bool]:
        """`entered_window`'s reading of `callee`, kept where it holds no `cycle` and nothing
        below it was cut. Past `DEPTH_CAP` or `WALK_BUDGET` the window is one path ending
        `non_enumerable`, as a position past them is (R24, R26)."""
        if self._cut_short():
            return (((), NON_ENUMERABLE),), False
        cuts = self.cuts
        self._window_levels += 1
        found = self.windows.window(callee, (PARAMETER, parameter), -1, None, in_body=True)
        self._window_levels -= 1
        return found, self.cuts == cuts and all(outcome != CYCLE for _, outcome in found)
