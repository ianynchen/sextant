"""The value walk's data (`values/`): what a slot holds on one path (`Answer`, with the
vocabulary of §1b and §1d), the crossings a path makes (`Step`), and the index the walk reads
(`ValueIndex`, with `Kept`, the one way an answer is kept, and the rule that binds a call's
arguments to its callee's parameters). The walk and the builder of the index stay in
`values/`; `written_types.py` reads written types over this index."""

from collections.abc import Callable, Mapping, Sequence
from collections.abc import Set as AbstractSet
from dataclasses import dataclass
from dataclasses import field as dataclass_field
from typing import Any

from sextant.application.resolve.base.beans import Injection, RecipeCalls
from sextant.application.resolve.base.call_rules import JVM, CallRules
from sextant.application.resolve.base.dispatch import Dispatch
from sextant.domain.symbols import bare_descriptor, method_name, owner_of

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
INT = "int"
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
    # part 2): set only by the type reader (`producer_paths(..., declared_types=True)`), on a
    # return path the body answers with no type, or for a method with no body. Its evidence
    # is `declared`, beside the `syntax` of a type the walk reached. A written `type[X]` is the
    # class (`class_object`) and a written `X` an object of it (A11), so a reader of syntax
    # calls takes either as it takes a type the walk reached (`receiver_binding`).
    declared: bool = False
    # **The type arguments a written type gives the class** (A12): `dict[str, Client]`'s `str`
    # and `Client`, each a written type as JSON text, set by the type reader on a `declared`
    # answer and on what a method of such a class is written to give, so a method of the
    # class reads its type variables through them (`_VT` is `Client`,
    # `written_types.mapped`). Part of what the answer is: a `dict` of clients and a `dict` of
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


@dataclass(frozen=True)
class ParameterValues:
    """What a parameter's `def` evaluates for it (D00 §5a, N1): its `default` and its
    `annotation_value`, each an entry of the argument grammar, and `body`, the method whose
    frame resolves them (`defining_body`): None where the naming rule names two."""

    body: str | None
    default: Mapping[str, Any] | None
    annotation: Mapping[str, Any] | None


class Kept[K, V]:
    """**The one way an answer worked out inside a walk is kept for another asker** (task 8
    re-review R3-1). Each answer is held beside every read working it out made that a binding
    round can change (`Walk.depends`), and every hit hands those reads to the position
    asking, as a fresh computation would have. So no position takes a kept answer without
    what it rests on, and a binding round can tell which kept upward paths its new edges
    change (`suffixes_kept`).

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
    `B` check matters only to another walk sharing the store (`ValueIndex.suffixes`). The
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


@dataclass(frozen=True)
class ValueIndex:
    """The six reads the walk needs, folded once (GUIDELINES §8.7: cost is a design
    input, decided before the code exists — and this walk is asked about one position at
    a time, thousands of times, over an edge query that is 59,254 rows on `mall-admin`).

    It is NOT cached on the workspace: `Workspace.once` refuses a value built from
    anything but fact queries, and two of these five (`value_edges`, which reads
    `return_flows` and `call_edges`, and `call_edges` itself) are derived — a derivation
    run after the fold would leave it stale. So the lifetime is the CALLER's, stated here
    as a parameter rather than hidden in a cache with no invalidation.
    """

    # Every call site AS THE ENGINES SEE IT, by (method, ordinal) — the site's identity
    # everywhere in D01, and `effective_call_sites` keeps both columns.
    sites: dict[tuple[str, int], Mapping[str, Any]]
    # (method, value id) -> the ordinals of calls made ON that value, for `escapes`.
    receivers: dict[tuple[str, int], tuple[int, ...]]
    # `produced_by`: (method, value id) -> the ordinals of the sites that produced it.
    producers: dict[tuple[str, int], tuple[int, ...]]
    # `returned_by`: (method, value id) -> (site ordinal, callee) — read its returns.
    returns: dict[tuple[str, int], tuple[tuple[int, str], ...]]
    # `bound_to_parameter`, indexed the way the walk asks it: BACKWARD, from a method's
    # parameter to the call sites that bind it. This is the edge that crosses a method
    # boundary and the one §1c's ruling is about.
    #
    # It carries one more kind of binding than the fact of that name: a lambda's CAPTURE,
    # which binds a synthetic body's leading parameters to the arguments of the site that
    # captured them (`value_index`, and `OI-150` for what it cost to be missing). The walk
    # treats the two identically because they ARE identical to it — a parameter, and the
    # sites that hand it a value — and a capture is one calling context like any other.
    # Each entry is `(caller, ordinal, argument)`: the site and WHICH of its arguments is
    # the parameter. For a call that is the parameter's own index; for an instance lambda's
    # capture it is one past it, the site's first argument being the body's `this` (`OI-266`).
    callers: dict[tuple[str, int], tuple[tuple[str, int, int], ...]]
    # Every method's declared PARAMETER NAMES, by symbol — what a hole in a template is
    # named after (`joined`). The compiler records them (`local_variable_names`), the
    # signature carries them, and a position with no recorded name is `None` rather than a
    # guess: a jar compiled without them is a real case and an invented `arg0` would read as
    # a name the author wrote.
    parameters: dict[str, tuple[str | None, ...]]
    # `field_writes.value`: a binding -> every CONSTANT written into it, as argument-grammar
    # entries (`OI-138` cause 2), each with the method that wrote it where the fact names
    # one. Separate from `writers` below because there is no crossing to make: the value is
    # in the fact, and `binding` answers with it rather than resolving a parameter in
    # another method's frame. The writer is kept for one question only: whether the write
    # is a constructor's, which every instance gets (`binding`'s unseen-object rule).
    constants: dict[str, tuple[tuple[str | None, Mapping[str, Any]], ...]]
    # `field_writes.value` again, for a write whose value is a CALL'S RESULT (CP-33 rows 6-7,
    # 2026-10-26): a binding -> (the writing method, the entry), because the entry's `source`
    # is a value id in THAT method's frame and means nothing anywhere else. `binding`
    # resolves it there, as it would the same entry at a call site in that method.
    produced: dict[str, tuple[tuple[str, Mapping[str, Any]], ...]]
    # `written_by`: a binding -> the method that wrote it and the PARAMETER it wrote from,
    # one entry per writer. Several entries is several possible values, which §4 of spec
    # 2026-10-18 rules is the exact answer where every writer is in this module rather than
    # an ambiguity to hedge. Keyed on the binding symbol alone, which is what a `field`
    # argument carries and all the walk has to ask with.
    writers: dict[str, tuple[tuple[str, int], ...]]
    # What each method hands back, one entry per return instruction, in the argument
    # grammar. A void return is dropped: it can only answer a site holding no value.
    returned_values: dict[str, tuple[tuple[int, Mapping[str, Any]], ...]]
    # The sites where a body was actually read. `call_edges` writes a row per site with a
    # NULL callee at the third-party boundary, and that boundary is what separates
    # `external` (we cannot see the producer) from `not_readable` (we can, and it names
    # no value) — a distinction §1d exists to make and the edge query cannot.
    reached: frozenset[tuple[str, int]]
    # The fields the facts mark `static`, as bare descriptors: one value for every reader,
    # so `binding`'s unseen-object rule (OI-222) never applies to them.
    static_fields: frozenset[str] = frozenset()
    # The `(owner, method)` of every call whose body was not scanned — a library call. The
    # unseen-object rule declares them to the producer reader, so an object a library call
    # HANDS BACK (`List.get`, a mapper) ends at that call rather than at `external`: only an
    # object that arrives from no code at all is from outside.
    unscanned: frozenset[tuple[str, str]] = frozenset()
    # Every method that writes a field -> the call sites that call it, `(caller, ordinal)`,
    # off `call_edges`. A field read on one object answers a setter's write only where the
    # setter was called on that object (`Objects.object_writes`), so it needs the CALLS of a
    # writer, which `callers` holds only for one that binds a parameter: a setter writing a
    # constant (`useDefault() { cron = "…"; }`) has none there.
    called_at: Mapping[str, tuple[tuple[str, int], ...]] = dataclass_field(default_factory=dict)
    # Which constructions a getter's receiver can be (`Objects._objects`), per (type, site,
    # reads in progress) and the calling context as far as the walk read it, for as long as
    # this index lives. The answer reads nothing but the index, and every site resolved asks
    # it again: on `apollo-portal` one run asked 1,243 times for 463 distinct walks, each a
    # full walk (GUIDELINES §8.7). Each answer is kept with the asker's frames and what the
    # walk read of them (`Kept`'s `alike`).
    objects: Kept[Any, Any] = dataclass_field(default_factory=Kept, compare=False, repr=False)
    # Every type some call site here constructs (`owner` of an `<init>` site), read off
    # `sites`. A receiver can be a construction of a type only where one is in this set, so a
    # read of a field whose type nothing here builds is not walked for its objects at all:
    # every end of that walk would be no construction.
    constructed: frozenset[str] = dataclass_field(init=False, compare=False, repr=False)
    # The names of the methods some `super().m()` here calls (a `special` site that is no
    # constructor): an override that calls its parent's method runs that method on its own
    # objects too (`class_reads.own_object`).
    super_called: frozenset[str] = dataclass_field(init=False, compare=False, repr=False)
    # A class -> the class its constructor's `super().__init__(...)` names, where that call is
    # made under no test of the constructor's body (`class_reads._class_values`).
    init_supers: dict[str, str] = dataclass_field(init=False, compare=False, repr=False)
    # Each type's direct superclass, as bare symbols (the `superclasses` query).
    superclasses: Mapping[str, str] = dataclass_field(default_factory=dict)
    # Every type -> the types in `constructed` that extend it, at any depth: a receiver of
    # the type can be a construction of one of them (`Objects._objects`).
    constructed_below: Mapping[str, frozenset[str]] = dataclass_field(
        init=False, compare=False, repr=False
    )
    # **Where a value is HANDED to another method** (spec 2026-11-02 rules 1-3, `Windows.window`),
    # read off the projected rows, so a slot here is the callee's parameter (the module
    # docstring's invariant): (method, value id) -> `(ordinal, slot)` of every argument whose
    # `source` is the value, and (method, parameter index) -> the same for an argument of kind
    # `parameter`. A slot the site's own descriptor types as one a callee cannot change
    # (`UNCHANGEABLE`) is left out: it is not a hand-off.
    handed: Mapping[tuple[str, int], tuple[tuple[int, int], ...]] = dataclass_field(
        default_factory=dict
    )
    handed_parameters: Mapping[tuple[str, int], tuple[tuple[int, int], ...]] = dataclass_field(
        default_factory=dict
    )
    # (method, parameter index) -> the ordinals of calls made ON that parameter
    # (`receiver_parameter`): the calls a body the value was handed to makes on it.
    # (binding, writing method, parameter) -> the tests that parameter write runs under
    # (`field_writes.guards`), for a write every one of whose rows carries the same: a write
    # under none, or under tests that differ between its rows, is absent and read as one
    # under none.
    writers_under: Mapping[tuple[str, str, int], str] = dataclass_field(default_factory=dict)
    parameter_receivers: Mapping[tuple[str, int], tuple[int, ...]] = dataclass_field(
        default_factory=dict
    )
    # (caller, ordinal) -> every body `call_edges` resolves the site to, in its own order. A
    # site with none is absent: code this module does not have.
    callees: Mapping[tuple[str, int], tuple[str, ...]] = dataclass_field(default_factory=dict)
    # The bodies this workspace read that have NO normal return (review 3, m2): a method with
    # call sites of its own — a throw is one — and no `method_return` fact, by bare symbol.
    # Its callers' own facts read a call to it as one that returns; it never does.
    never_return: frozenset[str] = frozenset()
    # `(writer, value id)` and `(writer, parameter index)` for every field write of that value
    # (`field_writes.value.source`, `field_writes.from_parameter`): once in a field, anything
    # can change it.
    stored: frozenset[tuple[str, int]] = frozenset()
    stored_parameters: frozenset[tuple[str, int]] = frozenset()
    # (field, the class whose constructor writes it) for each write a constructor makes under
    # no test of its own body: an object that constructor runs on holds its own value, which
    # a class attribute of the same name never answers (`class_reads._class_values`).
    init_writes: frozenset[tuple[str, str | None]] = frozenset()
    # (method, value id) and (method, parameter index) -> the ordinals of calls the value
    # reaches BELOW the top level of an argument — an array element, a merge candidate (fix
    # round 1, M3). Such a call cannot be followed per element, so it ends the path.
    nested: Mapping[tuple[str, int], tuple[int, ...]] = dataclass_field(default_factory=dict)
    nested_parameters: Mapping[tuple[str, int], tuple[int, ...]] = dataclass_field(
        default_factory=dict
    )
    # A value id's own type as the facts state it, in the JVM's spelling: what the call that
    # produced it is declared to return, or the type a construction built (M1).
    value_types: Mapping[tuple[str, int], str] = dataclass_field(default_factory=dict)
    # Every method's declared parameter types, as erased symbols (`Parameter.erased_symbol`),
    # positionally — the type a parameter value has (M1, M4).
    parameter_types: Mapping[str, tuple[str | None, ...]] = dataclass_field(default_factory=dict)
    # (method, owner type) -> the ordinals of instance calls whose receiver the facts cannot
    # name (no `receiver`, `receiver_parameter` or `receiver_field`): a value merged on a branch
    # — a parameter reassigned with a default — loses its id as a receiver (M4), so such a call
    # on the held value's own type may be a call on it.
    unread_receivers: Mapping[tuple[str, str], tuple[int, ...]] = dataclass_field(
        default_factory=dict
    )
    # (capturing method, capture site ordinal, argument slot) -> (lambda body, its parameter):
    # the capture fold's own mapping (OI-150/OI-266), read forwards (M6).
    # Each body's parameters that it CALLS with the first value it received itself
    # (`f(request, ...)`, or what a call on it gives: `log(f)(request)`), and whether the body
    # returns what the call gives: calling the body runs what that parameter holds
    # (`Elements.runs_captured`).
    hands_on: Mapping[str, tuple[tuple[int, int, bool, tuple[int, int] | None], ...]] = (
        dataclass_field(default_factory=dict)
    )
    # The fields a call that may change a list is made ON (`x.remove(v)`, `x.sort()`): a
    # written method, or a `__setitem__` / `__delitem__` call. A read the language makes
    # (`for v in x`, `x[0]`, `v in x`) is none.
    changed_lists: frozenset[str] = frozenset()
    # The names a star import of their module can replace (D00 §5 `field_write.replaceable`,
    # ruling R10 of 2026-11-25): the value a write of one states is not the one value the
    # name holds. Read by the step that decides a test alone (`Answer.replaceable`).
    replaceable: frozenset[str] = frozenset()
    captured_as: Mapping[tuple[str, int, int], tuple[str, int]] = dataclass_field(
        default_factory=dict
    )
    # The types a lambda or method reference in this module implements (the return type of a
    # `dynamic` site naming a body): `dispatch` lists no such body as a candidate, so a call
    # through one of these types reaches bodies `call_edges` does not name (M5).
    lambda_types: frozenset[str] = frozenset()
    # The owner classes whose calls take a value WITHOUT handing it off (`Catalog
    # .not_hand_offs`, the user's ruling of 2026-11-02): a compiler's own null checks, which
    # the compiler rather than the author writes and which only test for null and throw. A
    # call to one is no hand-off and no `nested` one; every other call, to any owner, is.
    not_hand_offs: frozenset[str] = frozenset()
    # The hand-offs a catalog states the effect of (`Catalog.hand_off_effects`, spec
    # 2026-11-02 rule 7), as `(owner, name, descriptor, slot)` in the site's own spelling. A
    # value handed to one is not `escapes`: the statement says which part of it the call
    # binds, and that it changes nothing else, so the path goes on with the call recorded.
    stated: frozenset[tuple[str, str, str, int]] = frozenset()
    # Where a stated call hands the value on to an interface method a module may implement
    # (`hand_off_effects`' `hands_to`, spec 2026-11-02 rule 7 as ruled for a listener): per
    # stated hand-off, the module's bodies of that method with the parameter the value lands
    # on, or None where they cannot be listed (a subtype whose method resolves to no body
    # read here). Read as a lambda's capture is (`Windows._captured`).
    stated_hands: Mapping[tuple[str, str, str, int], tuple[tuple[str, int], ...] | None] = (
        dataclass_field(default_factory=dict)
    )
    # The recipe the container gives each parameter it fills, `(method, index)` -> the
    # `Injection` (`bean_injection.injected_parameters`, spec 2026-11-05 di-recipe-hop §2), read
    # from every bean model. `parameter` reads it before `callers`.
    injected: Mapping[tuple[str, int], Injection] = dataclass_field(default_factory=dict)
    # Which method a call can run (`resolve/base/dispatch.py`), for the two questions the facts of
    # one file leave to the resolver (spec 2026-11-06 §3b): what a call whose owner is bound
    # from its receiver returns (`Returns.bound_returns`), and which type a binding nothing
    # writes names (`class_reads.named_type_in`). None, neither is asked and the walk reads as before.
    dispatch: Dispatch | None = dataclass_field(default=None, compare=False, repr=False)
    # What the module's language lets a call do, one question each (`CallRules`): how
    # arguments are bound (ruling R2: by NAME as well as by position where a call may name
    # them, slot for slot on the JVM, where the slot IS the parameter and nothing below is
    # consulted), and the rest. The JVM's where an index is built by hand with no dispatch.
    rules: CallRules = JVM
    # Every method's and constructor's parameters as a call fills them, `(name, kind)` in
    # order (D00 §5a `Parameter.kind`), by symbol: what `argument_slots` binds by. A
    # constructor is here as a method is — `Svc(Session())` fills `Svc.__init__`'s `s`.
    call_parameters: Mapping[str, tuple[tuple[str | None, str | None], ...]] = dataclass_field(
        default_factory=dict
    )
    # The methods and constructors that take a `self` the receiver fills (`modifiers.static`
    # false), and the calls made through a class rather than an instance (`class_receivers_of`):
    # such a call to such a method hands `self` as its first argument (`call_slots`).
    instance_methods: frozenset[str] = frozenset()
    class_receivers: frozenset[tuple[str, int]] = frozenset()
    # The functions written `async def` (`modifiers.async`, U9): a call of one already gives
    # its written return as the awaited value.
    coroutines: frozenset[str] = frozenset()
    # What a stated library call does with one of its arguments (`Catalog.returns_arguments`,
    # design 2026-11-06-reading-decorators §3d/§3e), `(owner, name)` -> `(form, position)`:
    # `returns`, `result_returns` or `result_calls` of its argument at that position. Read by
    # `StatedValues.stated_value`; empty, nothing is stated and the walk reads as before.
    # The method names `stated_returns` has an entry for.
    stated_names: frozenset[str] = frozenset()
    # `returns: { arg, element }`: the element of a written tuple argument the call returns.
    stated_elements: Mapping[tuple[str, str], int] = dataclass_field(default_factory=dict)
    stated_returns: Mapping[tuple[str, str], tuple[str, int]] = dataclass_field(
        default_factory=dict
    )
    # The two-use entries (`returns_argument` stating `result_calls` and `result_returns` of
    # one argument, ruling R5/A1 of 2026-11-25): the form of a call that does not write the
    # argument `stated_returns` names (`stated_of`).
    stated_unwritten: Mapping[tuple[str, str], str] = dataclass_field(default_factory=dict)
    # `returns_new`: the type of the new object the call returns (ruled 2026-11-30).
    stated_new: Mapping[tuple[str, str], str] = dataclass_field(default_factory=dict)
    # The calls that read a deployment-set key (`environment_reads` in `value-models/`),
    # `(owner, name)` -> `(key reference, default reference or None)`. Read by
    # `StatedValues.environment_read`; a literal default renders into the expression.
    environment_reads: Mapping[tuple[str, str], tuple[Any, Any]] = dataclass_field(
        default_factory=dict
    )
    # The objects whose attribute read is the configuration key of that name (`key_reads` in
    # `value-models/`), by the descriptor the facts give the object. Read by `Producers.value`
    # before any write of the field: the deployment selects what gives the value.
    key_reads: frozenset[str] = frozenset()
    # The delimiters of the module's config model (`config.with_config_model`), None where it
    # has none: an environment read's literal default renders after its `default_separator`
    # (plan 3 ruling R25), so `resolved_peers` reads it back with the same rule.
    placeholders: Mapping[str, str] | None = None
    # Each settings field's answer by bare field symbol (`settings_fields.settings_keys`): its
    # key expression, or `not_readable` where a name rule is no literal. Read by `Producers.value`
    # before any write of the field (plan 3 Task 5, R24).
    settings_fields: Mapping[str, "Answer"] = dataclass_field(default_factory=dict)
    # The return type each method of a `c3` module declares (`signature.returns`), by bare
    # descriptor, as the fact writes it; a method two facts declare differently has none.
    # Read only by the type reader (`Returns.declared_answers`). Empty for a JVM module, whose
    # calls the facts own.
    declared_returns: Mapping[str, Mapping[str, Any]] = dataclass_field(default_factory=dict)
    # The type each field of a `c3` module declares (a class-level annotation, `client:
    # HttpClient`, or a module-level one), by bare field symbol, as the fact writes it
    # (`signature.returns`). Read only by the type reader (`Bindings._declared_field`).
    declared_fields: Mapping[str, Mapping[str, Any]] = dataclass_field(default_factory=dict)
    # For a `c3` module (task 9c re-review N1, Python's attribute lookup): each class that
    # declares `__get__`, a module class's or a header-read library class's, to what its
    # `__get__` is written to return and whether its constructor takes a callable; the module
    # types, whose attributes no descriptor reads; and each function's written return by
    # `(owner, name)`, a library class's off its type header too. Read by
    # `bindings._through_descriptors`.
    descriptors: Mapping[str, tuple[Mapping[str, Any] | None, bool]] = dataclass_field(
        default_factory=dict
    )
    module_types: frozenset[str] = frozenset()
    function_returns: Mapping[tuple[str, str], Mapping[str, Any]] = dataclass_field(
        default_factory=dict
    )
    # Each library method's overloads its type header lists, `(owner, name)`, as written:
    # each `(parameters, returns)`, the receiver taken, each parameter as the `method` symbol
    # fact writes it (`written_types.overload`, A12).
    header_overloads: Mapping[
        tuple[str, str], tuple[tuple[tuple[Any, ...], Mapping[str, Any] | None], ...]
    ] = dataclass_field(default_factory=dict)
    # Each method a library class's type header lists, `(owner, name)`, its body read or not:
    # a method the class defines, which a stated entry on an ancestor does not reach past
    # (`StatedValues._stated_on_ancestor`, OI-521).
    header_methods: frozenset[tuple[str, str]] = frozenset()
    # The library classes whose type header read their body (`methods` written, even empty):
    # what they declare is known, `__get__` among it (`written_types.plain_attribute`).
    header_bodies: frozenset[str] = frozenset()
    # Each class's type parameters by name, in order (D00 §5a `type_parameters`), and its
    # written parents with their type arguments (`supertype`, `generic_interfaces`), by bare
    # class symbol, for a `c3` module: what a generic class's parameters are on a subclass
    # (`class ProductRepository(RepositoryBase[Product])`), across files
    # (`written_types._mapping`).
    class_parameters: Mapping[str, tuple[str, ...]] = dataclass_field(default_factory=dict)
    # Each parameter's written type, `(method, index)` (D00 §5 numbering), for a `c3` module:
    # the type reader answers with it on a path the parameter's callers leave open
    # (`Bindings.open_filled`).
    declared_parameters: Mapping[tuple[str, int], Mapping[str, Any]] = dataclass_field(
        default_factory=dict
    )
    generic_bases: Mapping[str, tuple[Mapping[str, Any], ...]] = dataclass_field(
        default_factory=dict
    )
    # Each parameter that writes a `default` or an `annotation_value`, `(method, index)` (D00
    # §5a, N1): what an unfilled argument passes (`Parameters._default`) and what
    # `parameter_markers` reads. Empty for a JVM module, whose parameters write neither.
    parameter_values: Mapping[tuple[str, int], ParameterValues] = dataclass_field(
        default_factory=dict
    )
    # `parameter_markers`' answer for this index, once built (ruling R14): its one entry, or
    # none yet. Emptied with the index each binding round.
    markers: list[Any] = dataclass_field(default_factory=list, compare=False, repr=False)
    # Each parameter's markers by `(method, index)`, kept with what they were read through
    # that a binding round can change: a walk takes them from here (`Parameters.recipe_paths`).
    # Built with `markers` and emptied with it.
    markers_kept: Kept[tuple[str, int], tuple[Any, ...]] = dataclass_field(
        default_factory=Kept, compare=False, repr=False
    )
    # The call match's rule for "this call is that method" (spec 2026-12-02 §4a), read by
    # `CallIdentity._identity_matches`: the owner the receiver binding gives each call whose facts name
    # none (`settled_owners`), by `(caller, ordinal)`, and the types a call through which runs
    # an owner's method (`Dispatch.heirs`), by `(owner, name)`.
    bound_owners: Mapping[tuple[str, int], str] = dataclass_field(default_factory=dict)
    heirs: Callable[[str, str], Sequence[str]] = dataclass_field(
        default=lambda owner, name: (), compare=False, repr=False
    )
    # What each generator yields (`method_return.yielded`, plan 2026-11-08 N10), by method, in
    # `returned_values`' form: read only where a framework hands a parameter what a recipe
    # yields (`Parameters._recipe_runs`). Empty for a JVM module.
    yielded_values: Mapping[str, tuple[tuple[int, Mapping[str, Any]], ...]] = dataclass_field(
        default_factory=dict
    )
    # Each function and method of a `c3` module by the name it binds, `(owner, name)` -> bare
    # descriptors: what the call reader answers a read of that name with where nothing else
    # writes it (`Bindings.binding`). Empty for a JVM module, whose names a `def` binds none.
    named_functions: Mapping[tuple[str, str], tuple[str, ...]] = dataclass_field(
        default_factory=dict
    )
    # The calls that name the recipe a parameter is filled with (`beans.recipe_calls`, N5,
    # ruling R14), read at walk time beside the parameter's callers (`Parameters.parameter`).
    recipes: RecipeCalls = dataclass_field(default_factory=RecipeCalls)
    # `recipe_values`' answer per recipe call, for as long as this lives. Emptied with the
    # index each binding round.
    recipes_read: Kept[Any, tuple["Reached", ...]] = dataclass_field(
        default_factory=Kept, compare=False, repr=False
    )
    # `written_types._mapping`'s answers, per class, for as long as this lives.
    mappings: dict[str, dict[str, dict[str, Mapping[str, Any]]] | None] = dataclass_field(
        default_factory=dict, compare=False, repr=False
    )
    # `argument_slots`' answers, per (caller, ordinal, callee), for as long as this lives.
    slots_memo: dict[Any, Any] = dataclass_field(default_factory=dict, compare=False, repr=False)
    # **Each parameter's and each binding's paths upward, once** (ruling R39, OI-324 part 2
    # round 2): `(reader, position, frames)` -> the paths from that position to where they end,
    # each with its answer, computed on the empty path and joined onto every path that reaches
    # the position (`Walk.resolve`). Shared by every site a reader walks over this index. A
    # binding round keeps the ones its new edges cannot change (`suffixes_kept`): each is kept
    # with what it read that a round can change (`Kept`), the callers of a method, the callees
    # of a site, whether a site reached a body, the calls of a writer.
    suffixes: Kept[Any, tuple["Reached", ...]] = dataclass_field(
        default_factory=Kept, compare=False, repr=False
    )
    # `declared_classes_of`'s answers, by the written reference's identity (the reference kept
    # beside its answer, so an identity is never read for another), for as long as this lives.
    declared_memo: dict[int, tuple[Any, tuple[tuple[str, bool, tuple[str, ...]], ...]]] = (
        dataclass_field(default_factory=dict, compare=False, repr=False)
    )
    # `class_reads.namespace_of`'s answers, per field symbol, for as long as this lives.
    namespaces: dict[str, tuple[tuple[str, ...], bool]] = dataclass_field(
        default_factory=dict, compare=False, repr=False
    )
    # `class_reads.bound_functions`'s answers, per field symbol, for as long as this lives.
    bound_functions: dict[str, tuple[str, ...]] = dataclass_field(
        default_factory=dict, compare=False, repr=False
    )
    # `class_reads.own_object`'s answers, per reading method, for as long as this lives.
    own_objects: dict[str, frozenset[str] | None] = dataclass_field(
        default_factory=dict, compare=False, repr=False
    )
    # `class_reads._class_values`'s answers, per attribute name and classes, for as long as this lives.
    class_values: dict[tuple[str, frozenset[str]], frozenset[str]] = dataclass_field(
        default_factory=dict, compare=False, repr=False
    )
    # `class_reads._type_and_below`'s answers, per type, for as long as this lives.
    types_below: dict[str, frozenset[str]] = dataclass_field(
        default_factory=dict, compare=False, repr=False
    )

    def stated_of(self, row: Mapping[str, Any]) -> tuple[str, int] | None:
        """What a value model states the call `row` does with one of its arguments
        (`stated_returns`), `(form, position)`. An entry of two uses is read by the call: the
        form of a call that does not write that argument where this one does not."""
        key = (str(row.get("owner")), str(row["name"]))
        own = self.stated_returns.get(key)
        unwritten = self.stated_unwritten.get(key)
        if own is None or unwritten is None:
            return own
        written = argument_slot(row["arguments"] or [], own[1])
        return (unwritten, own[1]) if written is None else own

    def argument_slots(self, caller: str, ordinal: int, callee: str) -> tuple[int, ...]:
        """For each of `callee`'s parameters, the argument slot of the call at
        `(caller, ordinal)` that fills it, or `UNFILLED` where none can be said to (R2,
        `parameter_slots`), and for every parameter of a callee whose parameters are not
        known. Slot for slot where arguments are not bound by name."""
        key = (caller, ordinal, callee)
        found = self.slots_memo.get(key)
        if found is None:
            site = self.sites.get((caller, ordinal))
            arguments = (site or {}).get("arguments") or []
            declared = self.call_parameters.get(callee)
            if not self.rules.arguments_by_name:
                found = tuple(range(len(arguments)))
            elif declared is None:
                found = ()
            else:
                found = call_slots(
                    arguments,
                    declared,
                    (caller, ordinal) in self.class_receivers and callee in self.instance_methods,
                )
            self.slots_memo[key] = found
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

    def __post_init__(self) -> None:
        constructed = frozenset(
            str(row.get("owner")) for row in self.sites.values() if row["name"] == "<init>"
        )
        object.__setattr__(self, "constructed", constructed)
        object.__setattr__(
            self,
            "super_called",
            frozenset(
                str(row["name"])
                for row in self.sites.values()
                if row.get("invoke_kind") == "special" and row["name"] != INIT
            ),
        )
        object.__setattr__(
            self,
            "init_supers",
            {
                str(owner_of(bare_descriptor(str(row["caller"])))): str(row["owner"])
                for row in self.sites.values()
                if row["name"] == INIT
                and row.get("invoke_kind") == "special"
                and row.get("owner") is not None
                and object_of(row) is None
                and row.get(GUARDS) is None
                and method_name(bare_descriptor(str(row["caller"]))) == INIT
            },
        )
        below: dict[str, set[str]] = {}
        for built in constructed:
            seen = {built}
            ancestor = self.superclasses.get(built)
            while ancestor is not None and ancestor not in seen:
                seen.add(ancestor)
                below.setdefault(ancestor, set()).add(built)
                ancestor = self.superclasses.get(ancestor)
        object.__setattr__(
            self, "constructed_below", {key: frozenset(value) for key, value in below.items()}
        )


def suffixes_kept(index: ValueIndex, changed: frozenset[Any]) -> Kept[Any, tuple["Reached", ...]]:
    """The shared upward paths (`ValueIndex.suffixes`) a binding round keeps, with their reads:
    every entry that read none of `changed`, the round's new edges as reads (`(callers,
    method)`, `(callees, site)`, `(reached, site)`, `(called_at, writer)`). An entry built on
    another records that one's reads too, so a changed caller anywhere beneath drops it."""
    return Kept(
        {
            key: held
            for key, held in index.suffixes.held.items()
            if all(reads.isdisjoint(changed) for _, reads in held)
        }
    )


# A parameter no argument of a call can be said to fill (`ValueIndex.argument_slots`).
UNFILLED = -1
# The `keyword` D00 §5 writes on an argument unpacked from a mapping (`f(**options)`) and
# from a sequence (`f(*items)`).
UNPACKED_MAPPING = "**"
UNPACKED_SEQUENCE = "*"


def parameter_slots(
    arguments: Sequence[Mapping[str, Any]],
    parameters: Sequence[tuple[str | None, str | None]],
) -> tuple[int, ...]:
    """Which argument slot fills each parameter, `(name, kind)` in order (ruling R2 and the
    user's ruling A of 2026-11-06), by Python's calling rule (D00 §5a `Parameter.kind`):

    - the positional arguments fill the `positional_only` and `positional` parameters in
      order, and the extra ones go to the `var_positional` parameter;
    - a keyword fills the `positional` or `keyword_only` parameter of its name, and one naming
      none goes to the `var_keyword` parameter;
    - after a `*` argument (an unpacked sequence) no later positional argument's place is
      known, and a `**` argument (an unpacked mapping) may fill any parameter not yet filled.

    `UNFILLED` for every parameter none of this decides: one left to its default, one only
    an unpacked argument may fill, and a `var_positional` or `var_keyword` parameter (it holds
    what is left over, not one argument). A parameter with no kind fills by place, as a JVM
    one does."""
    filled = [UNFILLED] * len(parameters)
    by_place = [
        position
        for position, (_, kind) in enumerate(parameters)
        if kind in (None, "positional_only", "positional")
    ]
    by_name = {
        name: position
        for position, (name, kind) in enumerate(parameters)
        if name is not None and kind in (None, "positional", "keyword_only")
    }
    placed = 0
    unpacked_sequence = False
    for slot, entry in enumerate(arguments):
        keyword = entry.get("keyword")
        if keyword == UNPACKED_SEQUENCE:
            unpacked_sequence = True
        elif keyword is None:
            if not unpacked_sequence and placed < len(by_place):
                filled[by_place[placed]] = slot
            placed += 1
        elif keyword != UNPACKED_MAPPING:
            position = by_name.get(str(keyword))
            if position is not None and filled[position] == UNFILLED:
                filled[position] = slot
    return tuple(filled)


# The slot an argument reference names where an unpacked `*`/`**` value may be the argument
# (`argument_slot`): no argument the code writes can be said to be it. Not `UNFILLED`'s
# value, so a slot read from one is never taken for the other (`parameter_of`).
UNPACKED_SLOT = -2
# What a read at `UNPACKED_SLOT` says, for the reader that reports it (design
# 2026-11-06-reading-decorators §3a).
UNPACKED_DETAIL = "the argument may come from an unpacked `*`/`**` value"


def argument_slot(arguments: Sequence[Mapping[str, Any]], reference: Any) -> int | None:
    """Which written argument a catalog's argument reference names (design
    2026-11-06-reading-decorators §3a, approved): its index in `arguments`, None where the
    call writes no such argument, or `UNPACKED_SLOT` where an unpacked value may be it.

    A reference is a position `N` (an integer, or the capture spelling `argN`), `{keyword:
    name}`, or `{arg: N, keyword: name}` — Python's rule for a parameter that is positional or
    named: position N where the call writes more than N positional arguments, else the keyword.

    - A position counts the POSITIONAL arguments only. The facts write a call's positional
      arguments first, then its keyword ones (ruling R27), so counting every argument read
      `True` for `arg1` of `option("--dry-run", is_flag=True)`. A JVM argument has no
      `keyword`, so there a position is the index, as before.
    - A `*` argument at or before the position may hold it, and a missing keyword may be in a
      `**` argument: `UNPACKED_SLOT` for both."""
    position, keyword = _reference_parts(reference)
    if position is not None:
        placed = 0
        for slot, entry in enumerate(arguments):
            written = entry.get("keyword")
            if written == UNPACKED_SEQUENCE:
                return UNPACKED_SLOT
            if written is None:
                if placed == position:
                    return slot
                placed += 1
        if keyword is None:
            return None
    if keyword is None:
        return None
    mapping = False
    for slot, entry in enumerate(arguments):
        written = entry.get("keyword")
        if written == keyword:
            return slot
        mapping = mapping or written == UNPACKED_MAPPING
    return UNPACKED_SLOT if mapping else None


def _reference_parts(reference: Any) -> tuple[int | None, str | None]:
    """`(position, keyword)` of a reference already checked at load (`argument_reference`)."""
    if isinstance(reference, Mapping):
        position = reference.get("arg")
        return (None if position is None else int(position)), str(reference["keyword"])
    if isinstance(reference, str):
        return int(reference.removeprefix("arg")), None
    return int(reference), None


def call_slots(
    arguments: Sequence[Mapping[str, Any]],
    parameters: Sequence[tuple[str | None, str | None]],
    through_class: bool,
) -> tuple[int, ...]:
    """`parameter_slots` for one call. A method called THROUGH ITS CLASS — `Base.__init__(self,
    x)`, `H.use(h, x)` — is handed its `self` as the first positional argument, which the
    declaration does not list (the receiver takes it on an instance call): so the call fills
    a leading `self` first, and the rest of the rule is unchanged."""
    if through_class:
        return parameter_slots(arguments, ((None, "positional_only"), *parameters))[1:]
    return parameter_slots(arguments, parameters)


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
