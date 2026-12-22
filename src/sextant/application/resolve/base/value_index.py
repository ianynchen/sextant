"""The value walk's data (`values/`): what a slot holds on one path (`Answer`, with the
vocabulary of §1b and §1d), the crossings a path makes (`Step`), and the index the walk reads
(`ValueIndex`, over the `Code` no binding round changes, with `Kept`, the one way an answer is
kept). The walk and the builder of the index stay in `values/`; `index_records.py` has the
records the index holds, `argument_slots.py` the rule that binds a call's arguments to its
callee's parameters, and `written_types.py` reads written types over the `Code`."""

from collections.abc import Callable, Mapping
from collections.abc import Set as AbstractSet
from dataclasses import dataclass
from dataclasses import field as dataclass_field
from typing import Any

from sextant.application.ports.workspace import Workspace
from sextant.application.resolve.base.argument_slots import UNFILLED, call_slots
from sextant.application.resolve.base.call_rules import CallRules
from sextant.application.resolve.base.dispatch import Dispatch
from sextant.application.resolve.base.index_records import (
    CallEdges,
    CallSites,
    Declarations,
    FieldWrites,
    MethodReturns,
    Stated,
    ValueEdges,
)

LITERAL = "literal"
EXPRESSION = "expression"
# **The code STATES there is no value here** — an explicit null, and a zero-length varargs
# call. A resolved answer, not a miss, and it has to be tellable from both: D00 §5 draws
# exactly this line for the empty element list ("the empty list is the FACT, and it is the
# one place in this grammar where an empty value says something an absent key would not,
# because 'called with no values' is a different statement from 'the array could not be
# read'"), so answering `non_enumerable` there would call a known-empty thing ambiguous and
# contradict the facts. Carries no value and no reason (ruled 2026-09-23).
ABSENT = "absent"
UNRESOLVED = "unresolved"


STRING = "string"
NUMBER = "number"
BOOL = "bool"
# **The fourth `literal_kind` — and `kind` is still the set the spec pins.** §1b's answer
# kinds are what they were; this is the `literal_kind` vocabulary gaining a member, and the
# distinction matters to a reader checking the spec against the code. It earns its place by
# what it PREVENTS. A declaration reference (`OrderWorker.class`, a named constant, the
# concrete type a value was built from) IS the value — `value_edges.sql`'s
# `names_declaration` arm says the walk stops there with an answer — and the answer has to
# carry the symbol. Carrying it as a `string` would hand `com/acme/OrderWorker#` to a
# catalog reading a destination out of that slot, which publishes a symbol as an address: a
# fabrication at `resolved`, which is the one failure §7 says this whole work risks. A
# consumer that wants text tests for `string` (approved 2026-09-23).
SYMBOL = "symbol"


# A construction's name at a call site (D00 §5).
INIT = "<init>"


def object_of(row: Mapping[str, Any]) -> Any:
    """The value id a call row's object is held under (OI-341, follow-the-object): a
    construction's own `receiver` where it has one (the JVM's `<init>` is void), else its
    `result` (the virtual `<init>` the Python scanner writes); any other call's `result`.
    None where the row names neither, so nothing is keyed by a guess."""
    if row["name"] == INIT and row.get("receiver") is not None:
        return row["receiver"]
    return row.get("result")


GUARDS = "guards"


# WHAT KIND OF THING an identity yields, and why a closed pair rather than a flag.
#
# A URL has parts: `http://customers-service/owners` is a SCHEME, an AUTHORITY (who you
# are calling) and a PATH (what you are asking for). Almost every identity in the table
# yields a whole address — `URI.create("https://…/x")` — and the consumer splits it with
# CP-2's rule. A service-discovery lookup yields only the AUTHORITY: the chain
# `getInstances("customers-service").get(0).getUri()` resolves to `customers-service`,
# which is who, with no scheme and no what.
#
# **Nothing about the STRING says which it is, which is why this is a declared property
# and not a test.** `customers-service` and `/api/v1` both lack a scheme; the first is a
# service and the second is a path prefix, and reading either as the other publishes a
# wrong column at `resolved`. What tells them apart is where the value came from, so the
# entry says it (`OI-142`, ruling 2 — "peer and path from separate evidence").
YIELDS = "yields"
ADDRESS = "address"
AUTHORITY = "authority"


@dataclass(frozen=True)
class Answer:
    """What a slot holds, on one path (§1b).

    `kind` is `literal`, `expression`, `absent` or `unresolved`. A literal is a value the
    code states and `literal_kind` says which sort (`string`, `int`, `bool`, or `symbol`
    for a declaration reference — see `SYMBOL`); `value` carries it. An expression is a
    `${…}` or a composed address, carried **verbatim with its holes unfilled** — §6 as
    amended 2026-09-23 refuses to EVALUATE a concatenation, and §8.2 keeps this repository
    out of guessing deployed values, so no hole is ever filled in and no literal is ever
    minted from one. `absent` is the code stating there is no value (see `ABSENT`). An
    `unresolved` answer carries one of `REASONS` and no value.
    """

    kind: str
    value: Any = None
    literal_kind: str | None = None
    reason: str | None = None
    # `address` (the default, and what every value the code states is) or `authority` — WHO
    # is being called, with no scheme and no path. Set only by an identity entry declaring
    # `yields: authority`, and carried through every hop after it, because a value that
    # stands for a service still stands for one after an accessor hands it on. A consumer
    # reads it to decide which COLUMN the value belongs in; see `joined`.
    yields: str = ADDRESS
    # **"Derived from this value; its exact rendering was not read"** (spec 2026-10-21
    # merged values, §3b). Set only by `merged`, when a merge's candidates share a root —
    # `x` beside a call ON `x` — and the walk answers `x` without knowing what the call did
    # to it. Carried through every hop after, like `yields`; `url_of_answer` publishes an
    # inexact address at `partial`, `channel_of_answer` refuses one, and `joined` makes a
    # template filled from one an `expression`. Never set on an exact answer.
    inexact: bool = False
    # **"One of these runs; which one is not known"** (ruling 7, spec 2026-10-28 quartz §3c) —
    # D00's `narrowed`, the word `dispatch.py` uses for several bodies. Set only by `merged`,
    # on each candidate of a merge with no root whose candidates are ALL literals, and
    # carried through every hop after, like `inexact`. The candidates are the complete set,
    # but no one of them is the value: `url_of_answer` publishes one at `narrowed`,
    # `channel_of_answer` refuses it, and `joined` marks a template filled from one.
    narrowed: bool = False
    # **The class the identifying call names beside this value** (spec 2026-11-05 §2): set only
    # by an identity entry declaring `class_arg`, from that SAME producing call's argument,
    # read on the same path in the same walk (`CallIdentity.with_class`), so a key and the class of
    # what it addresses (`create(Command.class, "stock")`) are never paired afterwards. The
    # class literal's symbol; None where the entry names no class or the argument is not a
    # class literal on any path agreeing with the value's. Carried through every hop after,
    # like `yields`. Part of what the answer is: two keys named alike that address two
    # classes are two answers.
    carried_class: str | None = None
    # **Which parameter an `external` answer ended at**, `(method, index)` — set only by
    # `Parameters.parameter` where nothing in the module binds it, for the producer reader to
    # hand on (`Producer.parameter`). Not part of what the answer IS, so it is outside
    # equality: two `external` answers at two parameters are still one answer to every
    # reader that deduplicates them, exactly as before it existed.
    parameter: tuple[str, int] | None = dataclass_field(default=None, compare=False, repr=False)
    # **Which library call an `external` answer ended at**, `(method, ordinal)` — set only by
    # `Producers.value` where a value's producer is a call whose body was not read, for the
    # producer reader to hand on (`Producer.made_by`), so a reader can name the decorator a
    # walk stopped at. Outside equality, as `parameter` is.
    made_by: tuple[str, int] | None = dataclass_field(default=None, compare=False, repr=False)
    # **Where an environment read's default is written, `(method, ordinal, argument)`, when
    # the expression does not state it** (it is no literal: `None`, a list, another read) —
    # set only by `StatedValues._environment_key`, for the reader of a configuration row to state
    # the default itself (ruled 2026-11-27). The expression stays the key alone: an address
    # resolved from it must never take such a default for a text. Outside equality.
    default_at: tuple[str, int, int] | None = dataclass_field(
        default=None, compare=False, repr=False
    )
    # **The value IS the class (or module) the symbol names, not an object built from it**
    # (ruling R37): set on a `class` reference and on a name read as the type it is
    # (`named_type_in`). A `symbol` answer is both "the class" and "the type a value was built
    # from"; a protocol call Python looks up on the value's type (`xs[i]`, `for x in xs`)
    # differs between the two, so the reader of a receiver tells them apart. Part of what
    # the answer is: a class and an object of it are two values.
    class_object: bool = False
    # **The type a method DECLARES it returns, not one its body was read to give** (OI-324
    # part 2): set only by the type reader (`producer_paths(..., TYPE)`), on a
    # return path the body answers with no type, or for a method with no body. Its evidence
    # is `declared`, beside the `syntax` of a type the walk reached. A written `type[X]` is the
    # class (`class_object`) and a written `X` an object of it (A11), so a reader of syntax
    # calls takes either as it takes a type the walk reached (`receiver_binding`).
    declared: bool = False
    # **The type arguments a written type gives the class** (A12): `dict[str, Client]`'s `str`
    # and `Client`, each a written type as JSON text, set by the type reader on a `declared`
    # answer and on what a method of such a class is written to give, so a method of the
    # class reads its type variables through them (`_VT` is `Client`,
    # `TypeReads.mapped`). Part of what the answer is: a `dict` of clients and a `dict` of
    # texts are two values.
    arguments: tuple[str, ...] = ()
    # **The `absent` value is the code's `null` (`None`)**, D00 §5's `null` kind: set only
    # there. An empty array or an empty argument list is `absent` too, and is not `null`; a
    # reader saying which one the code holds tells them apart by this (`receiver_binding`).
    # Part of what the answer is: no value and an empty collection are two values.
    null: bool = False
    # **A star import can replace the name this value was written to** (ruling R10 of
    # 2026-11-25, D00 §5 `field_write.replaceable`): set only where the walk reads such a
    # write (`BindingWrites.binding_writes`), and carried through every hop after. Read by the step
    # that decides a test alone (`truth_of`). Not part of what the answer IS, so it is outside
    # equality, as `parameter` is: every other reader sees the answer it saw before.
    replaceable: bool = dataclass_field(default=False, compare=False, repr=False)


class Kept[K, V]:
    """**The one way an answer worked out inside a walk is kept for another asker** (task 8
    re-review R3-1). Each answer is held beside every read working it out made that a binding
    round can change (`Walk.depends`), and every hit hands those reads to the position
    asking, as a fresh computation would have. So no position takes a kept answer without
    what it rests on, and a binding round can tell which kept upward paths its new edges
    change (`values.core.suffixes_kept`).

    A walk's own memos, and the index's caches a walk reads, are each one of these.
    `tests/architecture/test_nested_walks_pass_their_reads.py` fails a cache kept any other
    way, unless what it computes reads nothing a binding round changes.

    `deps` is the asking walk's read stack (`Walk._deps`), innermost last: `get` works an
    answer out on a fresh entry and hands the entry to the one below. `compute(*arguments)`
    gives the answer and whether to keep it (an answer resting on a position still being
    worked out is true of one path only). Several answers can be kept under one key, each for
    the askers `alike` accepts (`Objects._objects`). `cycle`, a one-tuple, is what a key asked
    again while it is being worked out answers, unkept.

    **An answer resting on a position still being worked out is kept provisionally** (the
    R39 amendment, 2026-11-20). `compute` hands back `(B, D)` in place of a keep flag for it.
    An answer computed for a key while back edges `B` were open, having entered positions `D`
    (the pending-misses of that compute), MAY be kept and reused for a later ask of the same
    key iff at that later ask `B ⊆ pending` and `pending ∩ D = ∅`. Under that condition a
    fresh compute would retrace the identical walk (the walk is deterministic; every open
    position answers the same CYCLE marker; every entered position is entered again), so
    reuse changes nothing but the cost. The existing unconditional keep is the `B = ∅, D`
    irrelevant case.

    `pending` is the asker's pending set, and `rests(B, D)` hands a reused entry's `B` and
    `D` to the position asking, as `deps` hands its reads: the asker rests on them as it
    would had it computed the answer. `release(position)` drops the entries resting on
    `position` once it completes, so within one walk every live entry's `B` is pending and the
    `B` check matters only to another walk sharing the store (`values.core.suffixes`). The
    release is a cost choice: a released entry would still be exact if `B` were pending again.
    Provisional entries are held apart from `held`, which a binding round reads
    (`suffixes_kept`): every one is released before its walk ends (on a normal return).

    **The limit, measured**: this bounds a region where one key is asked again under the same
    pending ancestors (a ring fixture, from over 2,000,000 computes to 139). In a
    strongly-connected region, sibling asks of one key differ in their pending ancestors, and
    a fresh compute there enters the ancestor the first answered `cycle` at: a different
    answer, so reuse is rare by design (home-assistant `components/template`: 27 reuses in
    1.1 M provisional entries). The answers there are exponentially many per path (M-1), and
    the walk's work budget (Task 3, `WALK_BUDGET`) is what bounds such a region."""

    __slots__ = ("held", "pending", "provisional", "waiting")

    def __init__(self, held: dict[K, list[tuple[V, frozenset[Any]]]] | None = None) -> None:
        self.held: dict[K, list[tuple[V, frozenset[Any]]]] = {} if held is None else held
        self.pending: set[K] = set()
        # key -> (answer, reads, B, D) per provisional entry; back edge -> the keys resting on it.
        self.provisional: dict[
            K, list[tuple[V, frozenset[Any], frozenset[Any], frozenset[Any]]]
        ] = {}
        self.waiting: dict[Any, list[K]] = {}

    def get(
        self,
        key: K,
        deps: list[set[Any]],
        compute: Callable[..., tuple[V, Any]],
        *arguments: Any,
        alike: Callable[[V], bool] | None = None,
        cycle: tuple[V] | None = None,
        pending: AbstractSet[Any] | None = None,
        rests: Callable[[frozenset[Any], frozenset[Any]], None] | None = None,
    ) -> V:
        for value, reads in self.held.get(key, ()):
            if alike is None or alike(value):
                if deps and reads:
                    deps[-1].update(reads)
                return value
        if pending is not None and rests is not None:
            for value, reads, back, entered in self.provisional.get(key, ()):
                if (
                    (alike is None or alike(value))
                    and back <= pending
                    and pending.isdisjoint(entered)
                ):
                    if deps and reads:
                        deps[-1].update(reads)
                    rests(back, entered)
                    return value
        if cycle is not None:
            if key in self.pending:
                return cycle[0]
            self.pending.add(key)
        deps.append(set())
        try:
            value, keep = compute(*arguments)
        finally:
            reads = frozenset(deps.pop())
            if cycle is not None:
                self.pending.discard(key)
        if deps and reads:
            deps[-1].update(reads)
        if isinstance(keep, tuple):
            back, entered = keep
            self.provisional.setdefault(key, []).append((value, reads, back, entered))
            for edge in back:
                self.waiting.setdefault(edge, []).append(key)
        elif keep:
            self.held.setdefault(key, []).append((value, reads))
        return value

    def release(self, position: Any) -> None:
        """Drop every provisional entry resting on `position`, which has just completed."""
        for key in self.waiting.pop(position, ()):
            alive = [entry for entry in self.provisional.get(key, ()) if position not in entry[2]]
            if alive:
                self.provisional[key] = alive
            else:
                self.provisional.pop(key, None)


@dataclass(frozen=True, slots=True, weakref_slot=True, eq=False)
class Code:
    """What no round of the receiver binding changes, so every round's index holds the one
    `Code`: the records read from the facts and the catalogs, and of the derived tables
    what was read when the index was built (`edges`, `writes` and `CallSites.bound_owners`).

    A table built from it (`fold`) reads these records, `dispatch`, the catalogs' statements
    and fact queries, never a derived table: the binding writes those again, so a fold asked
    late would read another binding than the records hold."""

    calls: CallSites
    edges: ValueEdges
    declared: Declarations
    writes: FieldWrites
    returned: MethodReturns
    stated: Stated
    # Which method a call can run (`resolve/base/dispatch.py`), for the two questions the facts of
    # one file leave to the resolver (spec 2026-11-06 §3b): what a call whose owner is bound
    # from its receiver returns (`Returns.bound_returns`), and which type a binding nothing
    # writes names (`ClassReads.named_type_in`). None, neither is asked and the walk reads as before.
    dispatch: Dispatch | None
    # What the module's language lets a call do, one question each (`CallRules`): how
    # arguments are bound (ruling R2: by NAME as well as by position where a call may name
    # them, slot for slot on the JVM, where the slot IS the parameter and no
    # `Declarations.call_parameters` is consulted), and the rest. The JVM's where an index is
    # built by hand with no dispatch.
    rules: CallRules
    # What the records were read from, for a table that needs a fact no record holds.
    workspace: Workspace
    # `argument_slots`' answers, per (caller, ordinal, callee), for as long as this lives.
    _slots: dict[tuple[str, int, str], tuple[int, ...]] = dataclass_field(
        default_factory=dict, init=False, repr=False
    )
    # `fold`'s tables, by what builds them.
    _folds: dict[Callable[["Code"], Any], Any] = dataclass_field(
        default_factory=dict, init=False, repr=False
    )

    def fold[T](self, build: Callable[["Code"], T]) -> T:
        """`build(self)`, built at the first ask and kept as long as this is. It holds the
        records it reads, never this `Code`: a circle keeps both in memory until the garbage
        collector runs."""
        if build not in self._folds:
            self._folds[build] = build(self)
        found: T = self._folds[build]
        return found

    def argument_slots(self, caller: str, ordinal: int, callee: str) -> tuple[int, ...]:
        """For each of `callee`'s parameters, the argument slot of the call at
        `(caller, ordinal)` that fills it, or `UNFILLED` where none can be said to (R2,
        `parameter_slots`), and for every parameter of a callee whose parameters are not
        known. Slot for slot where arguments are not bound by name."""
        key = (caller, ordinal, callee)
        found = self._slots.get(key)
        if found is None:
            site = self.calls.sites.get((caller, ordinal))
            arguments = (site or {}).get("arguments") or []
            declared = self.declared.call_parameters.get(callee)
            if not self.rules.arguments_by_name:
                found = tuple(range(len(arguments)))
            elif declared is None:
                found = ()
            else:
                found = call_slots(
                    arguments,
                    declared,
                    (caller, ordinal) in self.calls.class_receivers
                    and callee in self.declared.instance_methods,
                )
            self._slots[key] = found
        return found

    def argument_slot(self, caller: str, ordinal: int, callee: str, parameter: int) -> int:
        """`argument_slots` for one parameter: `UNFILLED` past the end."""
        slots = self.argument_slots(caller, ordinal, callee)
        if not self.rules.arguments_by_name and parameter >= len(slots):
            return parameter
        return slots[parameter] if 0 <= parameter < len(slots) else UNFILLED

    def parameter_of(self, caller: str, ordinal: int, callee: str, slot: int) -> int | None:
        """The parameter of `callee` the argument at `slot` of that call fills, or None
        where it fills none that can be named (an extra keyword, a `**` mapping)."""
        if not self.rules.arguments_by_name:
            return slot
        slots = self.argument_slots(caller, ordinal, callee)
        return slots.index(slot) if slot in slots else None


class ValueIndex:
    """The records the walk reads, read once (GUIDELINES §8.7: cost is a design
    input, decided before the code exists — and this walk is asked about one position at
    a time, thousands of times, over an edge query that is 59,254 rows on `mall-admin`).

    It is NOT cached on the workspace: `Workspace.once` refuses a value built from
    anything but fact queries, and two of its records (`ValueEdges`, which reads
    `return_flows` and `call_edges`, and `CallEdges` itself) are read from derived tables —
    a derivation run after the read would leave them stale. So the lifetime is the CALLER's,
    stated here as a parameter rather than hidden in a cache with no invalidation.

    Every other table of the walk is a fold, in the module that reads it: of `code` where it
    reads nothing a binding round changes, of this index where it does.
    """

    __slots__ = (
        "__weakref__",
        "_folds",
        "call_edges",
        "calls",
        "code",
        "declared",
        "dispatch",
        "edges",
        "returned",
        "rules",
        "writes",
    )

    def __init__(self, code: Code, call_edges: CallEdges) -> None:
        # What no round of the receiver binding changes, and the one record that a round does.
        self.code = code
        self.call_edges = call_edges
        # What `code` holds, by the same names.
        self.calls = code.calls
        self.edges = code.edges
        self.declared = code.declared
        self.writes = code.writes
        self.returned = code.returned
        self.dispatch = code.dispatch
        self.rules = code.rules
        # `fold`'s tables, by what builds them, each with its `carried` and its `compared`. Set
        # last: once it is set, `__setattr__` refuses every write.
        self._folds: dict[
            Callable[[ValueIndex], Any],
            tuple[Any, Callable[..., Any] | None, Callable[..., frozenset[Any]] | None],
        ] = {}

    def __setattr__(self, name: str, value: Any) -> None:
        # A round makes a new index (`after_round`) and keeps folds by their builder, so an index
        # changed in place would answer from tables of its old records (OI-630).
        if hasattr(self, "_folds"):
            raise AttributeError(f"a ValueIndex is not changed once built: {name}")
        object.__setattr__(self, name, value)

    def fold[T](
        self,
        build: Callable[["ValueIndex"], T],
        carried: Callable[[T, frozenset[Any]], T] | None = None,
        compared: Callable[[T, T], frozenset[Any]] | None = None,
    ) -> T:
        """`Code.fold` for a table that reads the call edges. A binding round drops it, or, with
        `carried`, gives the next index `carried(value, changed)`, or, with `compared`, builds
        it once on the next index and adds `compared(old, new)` to what the round changed
        (`after_round`). The first ask sets `carried` and `compared`, so such a table has one
        function that asks for it (`values.core.suffixes`, `values.writes.BindingWrites`). It
        holds the records it reads, never this index, whose memory is free when the round drops
        it."""
        # `after_round` gives a compared fold the next index's own build, a carried one this
        # index's table carried: a fold that says both would lose `compared`.
        assert carried is None or compared is None, "a fold is carried or compared, not both"
        if build not in self._folds:
            self._folds[build] = (build(self), carried, compared)
        found: T = self._folds[build][0]
        return found

    def after_round(
        self, call_edges: CallEdges, changed: frozenset[Any]
    ) -> tuple["ValueIndex", frozenset[Any]]:
        """The index of the next binding round, and what the round changed, as a walk records
        reading it (`Kept`): `changed`, the round's call edges, with what each compared fold
        built on the next index answers differently. The next index has the same `code`, the
        round's `call_edges`, the compared folds as they were built for it, and the carried folds
        carried with all the round changed. A compared fold no walk asked this round is not
        compared: no walk read it, and the next ask builds it."""
        after = ValueIndex(self.code, call_edges)
        for build, (value, _, compared) in self._folds.items():
            if compared is not None:
                built = build(after)
                after._folds[build] = (built, None, compared)
                changed |= compared(value, built)
        after._folds.update(
            (build, (carried(value, changed), carried, None))
            for build, (value, carried, _) in self._folds.items()
            if carried is not None
        )
        return after, changed


def unscanned(index: ValueIndex) -> frozenset[tuple[str, str]]:
    """The `(owner, method)` of every call whose body was not scanned — a library call. The
    unseen-object rule declares them to the producer reader, so an object a library call
    HANDS BACK (`List.get`, a mapper) ends at that call rather than at `external`: only an
    object that arrives from no code at all is from outside. A fold of the index, built again
    each binding round, which reaches bodies (OI-624)."""
    return index.fold(_unscanned)


def _unscanned(index: ValueIndex) -> frozenset[tuple[str, str]]:
    reached = index.call_edges.reached
    return frozenset(
        (str(row.get("owner")), str(row["name"]))
        for key, row in index.calls.sites.items()
        if key not in reached and row.get("owner") is not None
    )


def constructed(code: Code) -> frozenset[str]:
    """Every type some call site here constructs (`owner` of an `<init>` site), read off
    `CallSites.sites`. A receiver can be a construction of a type only where one is in this
    set, so a read of a field whose type nothing here builds is not walked for its objects at
    all: every end of that walk would be no construction."""
    return code.fold(_constructed)


def _constructed(code: Code) -> frozenset[str]:
    return frozenset(
        str(row.get("owner")) for row in code.calls.sites.values() if row["name"] == INIT
    )


@dataclass(frozen=True)
class Step:
    """One crossing, and the CHOICE it made.

    `context` is what the choice is about — the calling context of a method, the return
    that answers for a value, the element of an array. `label` is what was chosen, and is
    what a `Binding.path` carries. Two paths agree when they make the same choice in every
    context they share; contexts neither shares are independent, and that is the whole
    difference between M-1's fabricated cross product and the code's own.
    """

    context: tuple[Any, ...]
    label: str


Trail = tuple[Step, ...]


Reached = tuple[Trail, Answer]
