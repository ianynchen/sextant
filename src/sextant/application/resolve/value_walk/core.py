"""Works out each position of one walk once, inside the walk's limits."""

from collections.abc import Mapping
from collections.abc import Set as AbstractSet
from typing import Any

from sextant.application.resolve.value_index import (
    ABSENT,
    EXPRESSION,
    LITERAL,
    SYMBOL,
    Answer,
    Kept,
    ValueIndex,
    _Reached,
    _Trail,
)
from sextant.application.resolve.value_walk.bindings import Bindings
from sextant.application.resolve.value_walk.decided import Decided
from sextant.application.resolve.value_walk.elements import Elements, _aggregate
from sextant.application.resolve.value_walk.identity import CallIdentity
from sextant.application.resolve.value_walk.merges import Merges
from sextant.application.resolve.value_walk.objects import Objects
from sextant.application.resolve.value_walk.parameters import Parameters
from sextant.application.resolve.value_walk.paths import (
    _combine,
    _only,
    _unresolved,
)
from sextant.application.resolve.value_walk.producers import Producers
from sextant.application.resolve.value_walk.returns import Returns
from sextant.application.resolve.value_walk.stated import StatedValues
from sextant.application.resolve.value_walk.terms import (
    _BINDING,
    _DECLARATION_KINDS,
    _LITERAL_KINDS,
    _PARAMETER,
    _RECIPE_PATHS,
    _RECIPE_RUN,
    _SLOT,
    _UNSEEN,
    _VALUE,
    CYCLE,
    NON_ENUMERABLE,
    NOT_READABLE,
    READ_CALLEES,
    RECEIVER,
    Ancestors,
    Counting,
    Identities,
    _Frames,
    _Position,
    _Window,
)
from sextant.application.resolve.value_walk.windows import Windows
from sextant.application.resolve.value_walk.writes import BindingWrites
from sextant.domain.symbols import (
    bare_descriptor,
    member_name,
    owner_of,
)

# The most position and window computes one root resolve (`_Walk.at`) makes. A
# strongly-connected region of values has exponentially many distinct per-path answers, so no
# reuse bounds it (R39 amendment); nor does any bound the windows above a depth cut, which are
# not kept (R26). Past the budget every further compute answers `non_enumerable`, stated, never
# dropped, and the walk unwinds by returning. It counts computes, never time, so the same input
# gives the same rows. Sized at over 10x the
# measured max computes per root (2026-11-20): polar 727, dispatch 162, mealie 261, redash 161,
# ctfd 21, apollo-portal 2237, mall-admin not
# measured (the instrumentation did not cover its walk).
WALK_BUDGET = 25_000

# The most levels one resolve works out inside one another: positions, and the bodies a value is
# handed to whose windows are being read (`_window_entered`, R24). The real limit is Python's
# recursion limit (about 1000 frames): a position costs about 8 frames, and so does a window
# level (`_entered_window`, `Kept.get`, `_window_entered`, `_window`, `_events`,
# `_handed_events`, `_handed_to`, `_window_at`), so 80 levels keep about 640 and leave room for
# the callers. A chain longer than the stack was `RecursionError`, failing the whole module
# (Home Assistant's `template`; then 62 positions with 66 window levels beside them, 982 frames,
# when the window levels were not counted). Past it the position or window answers
# `non_enumerable`, as past the budget. Corpus max depth in positions, well under the cap: polar 44,
# dispatch 34, mealie 26, redash 22, apollo-portal 22, ctfd 14.
DEPTH_CAP = 80


def _used_at(origin: _Position) -> int | None:
    """WHERE a value is used, which is what bounds the `escapes` window.

    A slot of a call site is a position in control flow (`ordinal`). A method's RETURN is
    not: `method_returns.ordinal` numbers the return instructions, not the call sites, so
    nothing there says which calls in that method ran before the `return`. `None` is that
    answer, and `_through` reads it as the whole tail of the method (T-6)."""
    return origin[2] if origin[0] == _SLOT else None


class _Walk:
    """One resolve's walk. Not reused across sites: the memo is keyed on (position, path)
    and both are meaningful only within the resolve that built them."""

    def __init__(
        self,
        index: ValueIndex,
        identities: Identities = (),
        declared: AbstractSet[tuple[str, str]] = frozenset(),
        branches: bool = True,
        along_receivers: bool = False,
        past_accessors: Ancestors | None = None,
        which_object: bool = False,
        configuring: AbstractSet[tuple[str, str, str]] = frozenset(),
        asking: frozenset[tuple[str, tuple[str, int]]] = frozenset(),
        stop_at_parameters_of: AbstractSet[str] = frozenset(),
        parameters_apart: bool = False,
        counting: Counting = None,
        read_sites: AbstractSet[tuple[str, int]] = frozenset(),
        functions: bool = False,
        declared_sites: AbstractSet[tuple[str, int]] = frozenset(),
        declared_types: bool = False,
        shared: Any = None,
        together: Mapping[tuple[str, Any], frozenset[str]] | None = None,
        *,
        deps: list[set[Any]],
    ) -> None:
        self._index = index
        # The reader's key in the index's shared upward paths (`ValueIndex.suffixes`, R39):
        # every walk of one reader over one index shares them. None, they are this walk's own.
        self._shared = shared
        self._suffixes: Kept[Any, tuple[_Reached, ...]] = (
            index.suffixes if shared is not None else Kept()
        )
        # What the positions being worked out read that a binding round can change, innermost
        # last (`_depends`): each finished position hands its reads to the one that asked. A
        # walk started inside another walk is handed that walk's own stack, so whatever it reads
        # is read by the position that started it: required, so no walk can lose its reads. An
        # answer kept for another asker is kept with its reads, and hands them on (`Kept`).
        self._deps: list[set[Any]] = deps
        # The type reader (`producer_paths(..., declared_types=True)`): where a body gives a
        # call's result no type, the callee's declared return does. False for every other
        # reader, which never reads a declaration as a value.
        self._declared_types = declared_types
        # The producer reader's stop set by site, `(method, ordinal)`: a call that makes an
        # object although its `(owner, name)` names no type (a mount's chain result, design
        # 2026-11-06-reading-decorators §4). Empty for every other reader.
        self._declared_sites = frozenset(declared_sites)
        # The call reader (`producer_paths(..., functions=True)`): a function value ends its
        # path naming the function's body. False for every other reader.
        self._functions = functions
        # The calls the reader itself reads, by `(method, ordinal)` (the forward chain walk's
        # declared steps, for the execute-join `chains._joined_through_values` reads): one made
        # on the value, or handed the value, does not open `escapes`, since what it does is
        # read where the reader reads it. Empty for every other reader.
        self._read_sites = frozenset(read_sites)
        # False answers a branch between literals `non_enumerable`, as before ruling 7 — for
        # the one reader that can carry a single address and must not lose the one it had
        # (`fluent`'s assembled url, OI-134). Every other reader takes the default.
        self._branches = branches
        self._identities = tuple(identities)
        # The producer reader's stop set (`producers_of`). Empty for the value walk, which is
        # what keeps its answers exactly what they were: `_declared_producer` matches nothing.
        self._declared = frozenset(declared)
        # The chain reader (`producers_of(..., along_receivers=True)`): a declared call is
        # followed on through its receiver rather than ending the path.
        self._along_receivers = along_receivers
        # The producer-identity reader (`producers_of(..., past_accessors=...)`): an accessor
        # on the value does not open `escapes`. None for every other reader.
        self._past_accessors = past_accessors
        # The calls that return the object they were called on (ruling 4, spec 2026-10-30),
        # as `(owner, name, descriptor)`: one made on the value does not open `escapes`, and
        # the chain reader gathers it into the chain (`_configured_on`). Empty for every other
        # reader.
        self._configuring = frozenset(configuring)
        # The methods whose parameters END a path (`producers_of(..., stop_at_parameters_of=)`)
        # rather than cross to their callers. Empty for every other reader.
        self._stop_at_parameters_of = frozenset(stop_at_parameters_of)
        # The producer reader (`producers_of`, `producer_paths`): two ends that differ only in
        # the parameter an `external` answer ended at are two ends (`_distinct`). False for
        # every other reader, whose answers stay exactly what they were.
        self._parameters_apart = parameters_apart
        # Which splits count for the reader's row (`counts_split`); None, every one.
        self._counting = counting
        # The object reader (`_Walk._objects`): which construction a receiver IS. No call made
        # on an object changes which `new` built it, so the `escapes` window does not apply.
        self._which_object = which_object
        self._memo: Kept[tuple[_Position, _Trail], tuple[_Reached, ...]] = Kept()
        # The position and window computes this root resolve has made (`WALK_BUDGET`, R26), and
        # the computes cut short (`DEPTH_CAP`, and every one past the budget). A cut answers
        # `non_enumerable`, and no compute that had one below it is kept: a kept answer would
        # carry the cut to another asker.
        self._computes = 0
        self._cuts = 0
        # The positions the current path is IN THE MIDDLE OF resolving. §1d's `cycle` is
        # exactly a return to one of them in the call it was entered in: the innermost frame
        # each was entered under (`_guarded`; one helper entered again by another call of it
        # on one path is no cycle, OI-537).
        self._pending: set[_Position] = set()
        self._pending_in: dict[_Position, list[tuple[str, tuple[str, int]] | None]] = {}
        # The pending positions a result below has already answered `cycle` about. A
        # result that depends on one is true of THIS path and not of another that reaches
        # the same position by a different route, so it is not memoised.
        self._open: set[_Position] = set()
        # The positions each compute in progress has entered, innermost last, its own first:
        # the `D` an answer resting on `_open` is kept with (`Kept`).
        self._entered: list[set[_Position]] = []
        # The entered windows the current path is inside (`_window_entered`): each is a level
        # of the stack as a position is, so `DEPTH_CAP` counts both (R24).
        self._window_levels = 0
        # What a body does to the parameter a value was handed to (`_entered_window`), per
        # `(callee, parameter)`: entering one again while it is read is `cycle`. An answer
        # holding a `cycle` is not kept, for `_open`'s reason above.
        self._windows: Kept[tuple[str, int], tuple[_Window, ...]] = Kept()
        self.identity = CallIdentity(self)
        self.decided = Decided(self)
        self.windows = Windows(self)
        self.elements = Elements(self)
        self.merges = Merges(self)
        self.stated = StatedValues(self)
        self.returns = Returns(self)
        self.producers = Producers(self)
        self.parameters = Parameters(self)
        self.writes = BindingWrites(self)
        self.bindings = Bindings(self)
        self.objects = Objects(self, asking, together)

    def at(self, site: Mapping[str, Any], slot: int | str) -> tuple[_Reached, ...]:
        """One slot of the site the caller handed in, on the empty path."""
        self._computes = 0
        return self._of_site(site, slot, (), ())

    def _resolve(
        self, position: _Position, trail: _Trail, frames: "_Frames"
    ) -> tuple[_Reached, ...]:
        """`position`, on `trail` — memoised, and terminating.

        **The memo key is (position, path) and never position alone** (§1c). A position's
        answer depends on the path that reached it — that is the whole M-1 ruling — so a
        per-position memo would hand `register`'s second caller the first caller's answer
        and call the pair a row.

        `frames` is not part of the key because it is a function of the path: a frame is
        pushed only by a return crossing, and that crossing is on the path with the callee
        and the return it chose.
        """
        if self._upward(position):
            return self._joined_upward(position, trail, frames)
        return self._memo.get(
            (position, trail),
            self._deps,
            self._guarded,
            position,
            trail,
            frames,
            pending=self._pending,
            rests=self._rests,
        )

    def _guarded(
        self, position: _Position, trail: _Trail, frames: "_Frames"
    ) -> tuple[tuple[_Reached, ...], Any]:
        """`position` worked out on `trail`, and whether its answer may be kept. A position the
        current path is in the middle of is `cycle` (§1d); an answer resting on a position
        still being worked out is true of this path only, and is kept provisionally with the
        back edges it rests on and the positions it entered (`Kept`)."""
        self._computes += 1
        if self._computes > WALK_BUDGET or self._depth() >= DEPTH_CAP:
            self._cuts += 1
            return _only(trail, _unresolved(NON_ENUMERABLE)), False
        call = frames[-1] if frames else None
        calls = self._pending_in.setdefault(position, [])
        if call in calls:
            self._open.add(position)
            return _only(trail, _unresolved(CYCLE)), False
        # Entered again by another call on this path: its answer is that call's alone, and a
        # cycle below it may rest on the outer entry, so it is not kept.
        again = bool(calls)
        calls.append(call)
        self._pending.add(position)
        self._entered.append({position})
        cuts = self._cuts
        outer, self._open = self._open, set()
        reached = self._compute(position, trail, frames)
        entered = self._entered.pop()
        if self._entered:
            self._entered[-1] |= entered
        unresolved_back_edges = self._open - ({position} if not again else set())
        self._open = outer | unresolved_back_edges
        calls.pop()
        if again:
            return reached, False
        del self._pending_in[position]
        self._pending.discard(position)
        self._memo.release(position)
        self._suffixes.release(position)
        if self._cuts != cuts:
            return reached, False
        if unresolved_back_edges:
            return reached, (frozenset(unresolved_back_edges), frozenset(entered))
        return reached, True

    def _depth(self) -> int:
        """How many levels deep the current path is: positions and entered windows (`DEPTH_CAP`)."""
        return len(self._entered) + self._window_levels

    def _rests(self, back: frozenset[_Position], entered: frozenset[_Position]) -> None:
        """A provisional answer taken from `Kept`: the position asking rests on its back edges
        and has entered what it entered, as if it had worked the answer out."""
        self._open |= back
        if self._entered:
            self._entered[-1] |= entered

    def _depends(self, read: Any) -> None:
        """Record that the position being worked out read `read`, a part of the index a binding
        round can change (`Kept`, `suffixes_kept`)."""
        if self._deps:
            self._deps[-1].add(read)

    def _depended(self, site: tuple[str, int]) -> tuple[str, ...]:
        """`site`'s callees, the read recorded (`_depends`)."""
        self._depends((READ_CALLEES, site))
        return tuple(self._index.callees.get(site, ()))

    def _upward(self, position: _Position) -> bool:
        """Whether `position`'s answer is the same set of paths upward whatever path reached
        it (R39): a parameter, read through its callers, and a binding read plainly (not on an
        object, not unseen), outside an object walk, whose answers depend on the asker's
        frames through reads it records."""
        if self.objects._base is not None:
            return False
        return position[0] in (_PARAMETER, _RECIPE_RUN, _RECIPE_PATHS) or (
            position[0] == _BINDING and (len(position) == 2 or isinstance(position[2], frozenset))
        )

    def _joined_upward(
        self, position: _Position, trail: _Trail, frames: "_Frames"
    ) -> tuple[_Reached, ...]:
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
        found: list[_Reached] = []
        for path, answer in upward:
            merged = _combine(trail, path)
            if merged is not None:
                found.append((merged, answer))
        return tuple(found)

    def _compute(
        self, position: _Position, trail: _Trail, frames: "_Frames"
    ) -> tuple[_Reached, ...]:
        kind = position[0]
        if kind == _SLOT:
            site = self._index.sites.get((position[1], position[2]))
            if site is None:
                return _only(trail, _unresolved(NOT_READABLE))
            return self._of_site(site, position[3], trail, frames)
        if kind == _VALUE:
            return self.producers._value(position[1], position[2], trail, frames)
        if kind == _PARAMETER:
            return self.parameters._parameter(position[1], position[2], trail, frames)
        if kind == _RECIPE_RUN:
            return self.parameters._recipe_returns(position[1], trail, frames)
        if kind == _RECIPE_PATHS:
            return self.parameters._recipe_paths(position[1], position[2], trail, frames)
        # `(_BINDING, symbol)` — the symbol the `field` argument carried, which the sixth
        # edge is keyed on — marked `_UNSEEN`, or carrying the getter site the read was made
        # through (`_Walk._object_site`).
        mark = position[2] if len(position) > 2 else None
        return self.bindings._binding(
            position[1],
            trail,
            frames,
            unseen=mark == _UNSEEN,
            read_on=mark if isinstance(mark, tuple) else None,
            own=mark if isinstance(mark, frozenset) else None,
        )

    def _of_site(
        self, site: Mapping[str, Any], slot: int | str, trail: _Trail, frames: "_Frames"
    ) -> tuple[_Reached, ...]:
        method, ordinal = str(site["caller"]), int(str(site["ordinal"]))
        if slot == RECEIVER:
            # A receiver read from a static field, or from a field of `this`, is that field
            # (D00 §5's `receiver_field`), resolved as the same field read as an ARGUMENT is: the
            # read's own value id names nothing any other fact joins to.
            field = site.get("receiver_field")
            if field is not None:
                return self.objects._own_read(str(field), method, trail, frames)
            # A receiver that is the method's parameter is that parameter, whether or not the
            # facts also name a value id for it: a call left for the resolver to bind must name
            # a receiver (D00 §5), so a call on an untyped parameter carries both, and the id
            # is produced by nothing. A JVM site never names both (`receiver_parameter` is the
            # other half of a null `receiver` there), so for it the order is no change.
            parameter = site.get("receiver_parameter")
            if parameter is not None:
                return self.windows._through_parameter(
                    method, int(str(parameter)), ordinal, trail, frames
                )
            receiver = site.get("receiver")
            if receiver is None:
                return _only(trail, _unresolved(NOT_READABLE))
            return self.windows._through(method, int(str(receiver)), ordinal, trail, frames)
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
            return _only(trail, _unresolved(NOT_READABLE))
        return self._entry(arguments[slot], method, (_SLOT, method, ordinal, slot), trail, frames)

    def _entry(
        self,
        argument: Mapping[str, Any],
        method: str,
        origin: _Position,
        trail: _Trail,
        frames: "_Frames",
    ) -> tuple[_Reached, ...]:
        """One entry of D00 §5's argument grammar, resolved in `method`'s own frame.

        `origin` is where the entry was read — a slot of a site, or a return of a method —
        and is what names the choice when an entry branches, and what says where a value
        is USED when one has to be followed back.
        """
        kind = str(argument.get("kind"))
        literal_kind = _LITERAL_KINDS.get(kind)
        if literal_kind is not None:
            value = argument.get("value")
            if value is None:
                return _only(trail, _unresolved(NOT_READABLE))
            return _only(trail, Answer(kind=LITERAL, value=value, literal_kind=literal_kind))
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
            # of literal text, `MethodFlow.concatTemplate` already turns that into this
            # template — already SUBSTITUTING the bootstrap's own constants, because
            # "that constant IS known" — and the operands are the concat site's own
            # arguments, reached exactly as `domain/facts.py` says: "What FILLS the hole is
            # the concat site's own call-site fact, reached by `source` -> `result`."
            #
            # §8.2 is untouched: a `${...}` operand answers `expression`, not `literal`.
            # `_joined` may print its text into a hole, and then marks the result
            # `expression` (never `literal`), so no deployment hole is ever filled in.
            template = argument.get("value")
            if not isinstance(template, str):
                return _only(trail, _unresolved(NOT_READABLE))
            joined = self.elements._joined(template, argument, method, trail, frames)
            if joined is not None:
                return joined
            return _only(trail, Answer(kind=EXPRESSION, value=template))
        if kind in _DECLARATION_KINDS:
            # **An identified CONSTRUCTION is answered before the type symbol, and the
            # order is the whole of the fix** (review round 1, 2026-09-23). An `instance`
            # entry carries both a `symbol` (the concrete type a `NEW` built) and a
            # `source` (the constructed value). Answering the symbol first meant a
            # constructed value never reached `_value`, where the identity arm lives — so
            # **no entry naming an initialiser could ever fire**: a value BUILT from an
            # address answered with the symbol of the type it was built from, while the same
            # address handed to that type's static factory answered with the address.
            # ELEVEN of the twenty-five shipped entries name an initialiser and FOUR of
            # those are reachable here at all — the other seven carry a `role` or a
            # rule-valued `arg`, which `_identified` passes over for its own reasons.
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
            # `ProducerRecord#<init>`) is passed over by `_identified` in any case.
            built = self.windows._identified_construction(argument, method)
            if built is not None:
                return self.windows._through(method, built, _used_at(origin), trail, frames)
            symbol = argument.get("symbol")
            if symbol is None:
                return _only(trail, _unresolved(NOT_READABLE))
            return _only(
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
                return _only(trail, _unresolved(NOT_READABLE))
            # A settings field is its configuration key, whatever its class body writes
            # (plan 3 Task 5, R24): the deployment decides the value.
            setting = self._index.settings_fields.get(bare_descriptor(str(symbol)))
            if setting is not None:
                return _only(trail, setting)
            # A read on an object a value model states is read by key (`key_reads`, ruling
            # R3 of 2026-11-25) is that key, as an environment read is: `${NAME}`.
            read = bare_descriptor(str(symbol))
            if owner_of(read) in self._index.key_reads:
                return _only(trail, Answer(kind=EXPRESSION, value="${" + member_name(read) + "}"))
            # The unseen-object rule (`_binding`, OI-222) is decided HERE, where the reading
            # method is known, and marks the position only when it applies: every other read
            # keeps the one position a binding has always had, so memo and cycle detection
            # are unchanged wherever the rule does not fire.
            if self.objects._unseen_object(str(symbol), frames, method):
                return self._resolve((_BINDING, str(symbol), _UNSEEN), trail, frames)
            # A read placed on an object carries the getter site in its position: what it
            # answers depends on that site's receiver (ruling 1), so two reads of one field
            # through two sites are two positions, for the memo and for cycle detection.
            read_on = self.objects._object_site(str(symbol), frames, method)
            if read_on is not None:
                return self._resolve((_BINDING, str(symbol), read_on), trail, frames)
            return self.objects._own_read(str(symbol), method, trail, frames)
        if kind == "parameter":
            index = argument.get("value")
            if index is None:
                return _only(trail, _unresolved(NOT_READABLE))
            return self.windows._through_parameter(
                method, int(str(index)), _used_at(origin), trail, frames
            )
        if kind == "array":
            if self._declared_types and self._which_object and argument.get("elements"):
                return _aggregate(self._index, argument, method, trail)
            return self.elements._elements(argument, method, origin, trail, frames)
        if kind == "merge":
            return self.merges._merged(argument, method, origin, trail, frames)
        if kind == "lambda":
            # It carries a `source` and a body `symbol`, so it would fit both shapes
            # above, and it is left out of both on MEANING (`value_edges.sql`'s
            # `names_declaration` arm, ruled 2026-09-22): it names a body, not a value.
            # The one reader asking what a CALL of the value runs is answered that body
            # (ruling R29): calling a function runs it, as a lambda on the JVM.
            if self._functions and argument.get("symbol") is not None:
                stood = self.elements._runs_captured(argument, method, origin, trail, frames)
                if stood is not None:
                    return stood
                return _only(
                    trail, Answer(kind=LITERAL, literal_kind=SYMBOL, value=str(argument["symbol"]))
                )
            return _only(trail, _unresolved(NOT_READABLE))
        if kind == "null":
            # The code STATES there is no value (D00 §5's `null` kind). That is an answer
            # and not a miss, so it is `absent` rather than a reason: a consumer told
            # `not_readable` would look for a value that is not there to be found, which is
            # a different and false claim about the code.
            return _only(trail, Answer(kind=ABSENT, null=True))
        source = argument.get("source")
        if source is None:
            return _only(trail, _unresolved(NOT_READABLE))
        return self.windows._through(method, int(str(source)), _used_at(origin), trail, frames)

    def _entered_window(self, callee: str, parameter: int) -> tuple[_Window, ...]:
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

    def _window_entered(self, callee: str, parameter: int) -> tuple[tuple[_Window, ...], bool]:
        """`_entered_window`'s reading of `callee`, kept where it holds no `cycle` and nothing
        below it was cut. Past `DEPTH_CAP` or `WALK_BUDGET` the window is one path ending
        `non_enumerable`, as a position past them is (R24, R26)."""
        self._computes += 1
        if self._computes > WALK_BUDGET or self._depth() >= DEPTH_CAP:
            self._cuts += 1
            return (((), NON_ENUMERABLE),), False
        cuts = self._cuts
        self._window_levels += 1
        found = self.windows._window(callee, (_PARAMETER, parameter), -1, None, in_body=True)
        self._window_levels -= 1
        return found, self._cuts == cuts and all(outcome != CYCLE for _, outcome in found)
