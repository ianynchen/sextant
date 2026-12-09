"""The backward value walk (spec 2026-09-22 §1b): the one operation that answers
*what is this value?*

Before this module there was no such operation. There was *follow exactly one hop, in
the direction a catalog named* — measured at §0: six modules follow a `source` id in
twenty places, seven state "one hop" as an explicit cap in eighteen, and the whole
resolve layer contains exactly one multi-hop follow, which runs forwards. Every time a
framework put a value one hop further away than a catalog could reach, the answer was a
new catalog WORD (`channel_via`, `url_via`, `type_carriers`, `call_wrappers`, `getters`,
`indexed`, `compose`), so distance was re-described per catalog and capped per catalog.
This walk replaces the distance half of all seven. It does not replace the other half:
what a value MEANS stays catalog data (§1e, DR-6).

## The rules that carry the design

**The unit of resolution is the PATH, not the position (§1c, ruling M-1).** A helper

    void register(String queue, Class<?> type) { registry.add(queue, type); }
    register("orders",  OrderWorker.class);
    register("billing", BillingWorker.class);

resolved per POSITION gives `queue ∈ {orders, billing}` and `type ∈ {OrderWorker,
BillingWorker}` — four combinations, two of which no code path produces, recorded at
`resolved` and indistinguishable from an observation. Per path it is two bindings. So
**memoisation is keyed on (position, path) and never on position alone**: a per-position
memo is precisely what discards the correlation and mints the fabrication back. The key
is complete because the path records every crossing the walk made, and a crossing is the
only thing that can change a position's answer. One bound (OI-537, OI-558): a path that
enters one helper on two calls holds the first call's crossing alone, and a value read
through that helper on that path is not read (`resolve_positions_on_paths`).

**Multiplicity has exactly one rule, and it is about paths (§1c).** Several paths are
several bindings — several callers, several returns in one callee, several enumerable
array elements — because each is real code that runs. A single path whose value cannot be
enumerated is ONE `unresolved`, with no element list at all. That is D00's array rule
generalised: every index a distinct written constant yields elements; built in a loop,
populated on a branch, left partly unwritten, or handed to another method first yields a
reason instead.

**Termination is the path, not a budget.** A position already on the current path answers
`cycle`; a producer outside what was scanned answers `external`. **There is no cap** (§3a):
`fan_out` and `depth` are deliberately absent from the reason vocabulary, and Task 4's
measurement — on `mall-admin`, 48 MB of facts — is the ruling point for whether one is
ever needed. Adding one here on judgement would settle by default the question that task
exists to answer.

**No false positives.** Every ambiguity is an `unresolved` answer naming one of §1d's six
reasons, never a guess. A reader can act on each: "we cannot see the jar" is not "the code
branches", and today both collapse into a single word.

## What it reads, and why that is more than the edge query

`value_edges` (spec §1a, the query's own file) is where the walk goes NEXT — it normalises
five edge kinds out of three existing tables and stores nothing. It carries no VALUE: the
answers themselves live in D00 §5's argument grammar, on `method_returns` and on the call
sites, so the walk reads those too, and `call_edges` for the one question the edges cannot
answer (was a body read at all, which is what separates `external` from `not_readable`).
Five queries, folded into `ValueIndex` once.

**A slot is read off the PROJECTION, and that is load-bearing rather than tidy** (fix
round, 2026-09-23). `effective_call_sites` is the row every engine sees: a compiler-emitted
default-argument bridge call re-targeted to the function it stands for, a class-compiled
lambda argument read as the lambda it is. Reading RAW `call_sites` here was a wrong answer,
not a miss — MEASURED on the canonical bridge shape, a walk asking for the sibling's
parameter 0 was handed the bridge's leading RECEIVER, a type symbol where a string belongs,
in range so nothing caught it; and a DEFAULTED parameter answered with the mask value the
bridge pushed instead of the marker the projection writes.

**The invariant that makes the index correct, since the edge carries a RAW slot number
beside a PROJECTED callee.** `call_edges.callee` and this row's argument list are now read
from the SAME row, so the callee's parameter *p* is that row's slot *p* — for a bridge, the
projection builds exactly the sibling's slot list; for an untouched row, the callee is the
raw target and the slots are its own. The edge's `to_index` is used only to SELECT which
call sites bind parameter *p*, never to index into anything, and a projected row is always
shorter than the raw one it came from (a receiver, the masks and the marker go), so an edge
exists for every real parameter and none is missed. MEASURED on the same shape: parameter 0
answers `"y"` and parameter 1 answers `false` at mask 0, and parameter 1 answers a reason
at mask 2 rather than the value the caller never passed.

Two of the five edge kinds are therefore read off the grammar rather than off the query:
`read_from_binding` and `names_declaration` carry **no `to_index`** (the query's own header
states that `to_index` is meaningful for `bound_to_parameter` alone), so neither can say
WHICH slot it is about, and a walk resolving a slot cannot use them. The same facts are in
the argument entry at that slot, which the walk must read anyway to answer with a literal.

**A FOURTH table, stated because the edge query says three.** `value_edges.sql`'s header
says it is normalised out of `call_sites`, `return_flows` and `call_edges`; this module
reads `call_edges` DIRECTLY as well, for one question the edges cannot answer — whether a
site's body was read at all. That is the whole difference between `external` (we cannot see
the producer) and `not_readable` (we can, and nothing names its value), and it is the
common case rather than a corner: MEASURED on `mall-admin`, 1,411 of 2,065 value-producing
call sites are the third-party boundary, which `call_edges` records with a NULL callee.
A reader tracing this module's inputs finds four, and this is why.

**The sixth edge, `written_by`, is a binding's writer** (spec 2026-10-18, D00 §5's
`field_write`). `value_edges` carries a write from a PARAMETER; a write from a constant or a
call's result carries its value in the fact itself and is read straight off `field_writes`
(`ValueIndex.constants` and `.produced`), because there is no parameter for an edge to land
on. `_binding` is the one place that follows any of them, and a binding with no reported write
ends at `no_writer` — `NO_WRITER` below says what that does and does not mean.

**It names no framework and no language.** `identified_by` (§2) is catalog data, handed in
by the caller as `identities` and never held here: the walk finds the producing call
(distance) and the table says which of its arguments is the value (meaning), which is §1e's
line drawn exactly where DR-6 puts it. A caller that passes none gets the walk as it was
before Task 7 — a producer whose value nothing names answers with a reason.

**A second reader shares the walk, and answers the CALL instead** (2026-10-26).
`producers_of` runs the same `_Walk` with one more stop — a producing call the caller declares
— and names that call, because a block argument is not a value and the reader that needs one
reads it off the call itself. The value walk declares nothing, so its answers are unchanged.

**One engine consumes this, and the migrations add the rest** (§3c). Task 4's measurement
was the gate before any engine called it and §7a's shadow read is the gate before each
migration; `resolve/engines/interface_implementation.py` is the first through both (Task 7,
one catalog — the smallest pinned surface, so the cheapest place to discover the walk is
wrong). `resolve/shadow.py` is the other caller and is a RECORDER rather than a consumer:
it runs the walk over every position a catalog asks about, writes what it WOULD resolve
into `value_resolutions`, and publishes nothing.

**A caller resolving many sites builds `value_index` ONCE and threads it** — the condition
attached to Task 4's no-cap ruling (`docs/research/2026-09-23-value-walk-measurement.md`
§6.2). `resolve_site` rebuilds the whole five-query fold whenever it is handed none, which
costs 0.16 s on `mall-admin` — more than walking every position in that corpus put
together — so an engine resolving its 52 asked sites without one would pay about 8 s for
work that takes under a millisecond.
"""

from collections.abc import Callable, Mapping
from collections.abc import Set as AbstractSet
from dataclasses import replace
from typing import Any

from sextant.application.ports.workspace import Workspace
from sextant.application.resolve.value_index import (
    LITERAL,
    STRING,
    SYMBOL,
    UNFILLED,
    UNPACKED_SLOT,
    UNRESOLVED,
    Answer,
    ValueIndex,
    _Trail,
    argument_slot,
    suffixes_kept,
)
from sextant.application.resolve.value_walk.core import _Walk
from sextant.application.resolve.value_walk.guards import (
    _truth,
)
from sextant.application.resolve.value_walk.index_build import (
    cached_value_index,
    reset_value_index,
    value_index,
)
from sextant.application.resolve.value_walk.index_tables import (
    bind_by_name,
)
from sextant.application.resolve.value_walk.paths import (
    Path,
    _combine,
    _entered,
    _path,
    _unresolved,
    entered_position,
    read_through_hand_off,
    write_path,
)
from sextant.application.resolve.value_walk.recipes import (
    recipe_bodies,
)
from sextant.application.resolve.value_walk.rows import (
    _slots_of,
    argument_reference,
    called_function,
    held_at_end,
)
from sextant.application.resolve.value_walk.splits import (
    Flow,
    counts_split,
    inexact,
    split_sites,
)
from sextant.application.resolve.value_walk.terms import (
    _CALL,
    _CALLER_OF,
    _ELEMENT_OF,
    _HOLE,
    _PARAMETER,
    _PRODUCED,
    _REASONS,
    _RESULT_RETURNS,
    _SLOT,
    _TEST_OF,
    _UNCHANGEABLE,
    _VALUE,
    _WHEN,
    _WRITTEN_UNDER,
    CLASS_BODY,
    CYCLE,
    ESCAPES,
    EXTERNAL,
    KEY_READ,
    NO_WRITER,
    NON_ENUMERABLE,
    NOT_READABLE,
    PATH_CAP,
    READ_CALLED_AT,
    READ_CALLEES,
    READ_CALLERS,
    READ_REACHED,
    RECEIVER,
    Ancestors,
    Binding,
    Counting,
    Identities,
    Producer,
    _Window,
)
from sextant.domain.symbols import (
    bare_descriptor,
)

# Interim re-exports (structure refactor): names other modules still take from here, defined
# in `value_walk/` now. They go when those imports are re-pointed.
__all__ = [
    "CLASS_BODY",
    "CYCLE",
    "ESCAPES",
    "EXTERNAL",
    "KEY_READ",
    "NON_ENUMERABLE",
    "NOT_READABLE",
    "NO_WRITER",
    "PATH_CAP",
    "READ_CALLED_AT",
    "READ_CALLEES",
    "READ_CALLERS",
    "READ_REACHED",
    "RECEIVER",
    "STRING",
    "UNFILLED",
    "_HOLE",
    "_PARAMETER",
    "_REASONS",
    "_SLOT",
    "Binding",
    "Counting",
    "Flow",
    "Path",
    "Producer",
    "argument_reference",
    "bind_by_name",
    "cached_value_index",
    "called_function",
    "counts_split",
    "entered_position",
    "held_at_end",
    "inexact",
    "read_through_hand_off",
    "recipe_bodies",
    "reset_value_index",
    "split_sites",
    "suffixes_kept",
    "value_index",
    "write_path",
]


def resolve_site(
    workspace: Workspace,
    site: Mapping[str, Any],
    index: ValueIndex | None = None,
    identities: "Identities" = (),
    branches: bool = True,
) -> list[Binding]:
    """Every slot of one call site, resolved per path (§1b).

    `site` NAMES the site — its `caller` and `ordinal` — and the walk resolves the
    PROJECTED row for that pair, whichever row was handed in. That is unconditional on
    purpose (fix round 2, 2026-09-23): this function is the front door, and requiring
    callers to project first would put the Critical back one level out, where a caller
    that hands a raw `call_sites` row for a compiler-emitted bridge call is answered with
    the bridge's receiver, its mask and its marker as though they were the callee's
    arguments. A rule every future caller has to remember is a cause left in place; this
    removes it. A row for a site the workspace does not hold — a caller's own synthesis —
    is resolved as handed in, since there is nothing to project it against.

    `index` is the fold above, which a caller resolving many sites builds once.

    `identities` is §2's `identified_by` table — the MEANING half the walk cannot hold
    (`Identities` below says what it is and what the walk does with it). Empty is the
    walk as it was before Task 7: a producer nothing names answers with a reason.

    `branches` False answers a branch between literals `non_enumerable` rather than
    `narrowed` (`_Walk.__init__` says which reader needs that).

    Returns one `Binding` per coherent path, in a deterministic order (NFR-1): the first
    slot's paths drive the outer order, and each slot's answers arrive in the edge query's
    own ordering. An empty list means no path answers every slot at once, which is the
    M-1 ruling taken to its end — the combination a per-position walk would have invented
    is not a row here.
    """
    fold = index if index is not None else value_index(workspace)
    site = fold.sites.get((str(site["caller"]), int(str(site["ordinal"]))), site)

    def read(walk: _Walk) -> list[tuple[_Trail, dict[int | str, Answer]]]:
        combined: list[tuple[_Trail, dict[int | str, Answer]]] = [((), {})]
        for slot in _slots_of(site):
            reached = walk.at(site, slot)
            combined = [
                (merged, {**slots, slot: answer})
                for trail, slots in combined
                for path, answer in reached
                if (merged := _combine(trail, path)) is not None
            ]
        return combined

    combined = _read_together(fold, read, identities, branches)
    return [Binding(path=_path(trail), slots=slots) for trail, slots in combined]


def _read_together[T](
    fold: ValueIndex, read: "Callable[[_Walk], T]", identities: "Identities", branches: bool
) -> T:
    """`read` on a walk, and again on a walk that reads per class of the object the fields
    one execution of a method read two or more of on its own object, where the first walk
    found such (`_Walk._own_read`)."""
    walk = _Walk(fold, identities, branches=branches, deps=[])
    found = read(walk)
    together = walk.objects.read_together()
    if not together:
        return found
    return read(_Walk(fold, identities, branches=branches, together=together, deps=[]))


def resolve_positions(
    workspace: Workspace,
    positions: Mapping[str, tuple[Mapping[str, Any], int | str]],
    index: ValueIndex | None = None,
    identities: "Identities" = (),
    within: "Path | None" = None,
    branches: bool = True,
) -> list[dict[str, Answer]]:
    """Slots of SEVERAL sites, resolved together on one coherent path.

    `resolve_site` is this function's one-site case: it combines the slots of a single call
    site and refuses any combination no single path reaches. The two values a caller needs
    are not always slots of one site, and when they are not, pairing them by anything other
    than the path is M-1's fabricated cross product under another name.

    **The case this exists for** (spec 2026-10-18 §4, measured on
    `yudao-spring-boot-starter-web`). A prefix declaration is a key and a predicate:

        pathPrefixes.put(api.getPrefix(),                       // the key, here
                clazz -> matcher.match(api.getController(),     // the pattern, THERE
                        clazz.getPackage().getName()));

    One `put` site is called twice with two different `api` objects, so the key resolves to
    `/admin-api` AND `/app-api`, and the pattern — a slot of a site inside the lambda body,
    a different method — to `**.controller.admin.**` AND `**.controller.app.**`. Four
    pairings exist and two of them are wrong. Both walks cross the same context on the way
    out (the two `new Api(…)` sites in `WebProperties#<init>`, reached through the sixth
    edge), so the coherence rule separates them exactly: the crossed pairs are refused and
    the two true ones survive. Measured, and the reason the per-site pairing the spec first
    wrote down is not enough — ruoyi has ONE `put` site, not one per prefix.

    `positions` is `{label: (site, slot)}` and the answers come back under those labels, one
    dict per coherent path, in a deterministic order (NFR-1): the first label's paths drive
    the outer order. A label whose position no path reaches at all yields no dict rather than
    an `unresolved` entry — the empty list is the M-1 ruling's own answer, as it is in
    `resolve_site`.

    `within` is a path another read took (`producer_paths`), and every answer here must
    agree with it: the positions are read as further steps of THAT path. A cron read where
    a trigger was built, within the path the trigger took to the call that scheduled it,
    is the cron of that one scheduling.

    `branches` is `resolve_site`'s.
    """
    return [
        answers
        for _, answers in resolve_positions_on_paths(
            workspace, positions, index, identities, within, branches
        )
    ]


def resolve_positions_on_paths(
    workspace: Workspace,
    positions: Mapping[str, tuple[Mapping[str, Any], int | str]],
    index: ValueIndex | None = None,
    identities: "Identities" = (),
    within: "Path | None" = None,
    branches: bool = True,
) -> list[tuple["Path", dict[str, Answer]]]:
    """`resolve_positions`, each dict with the path it was read on, for a reader that reads
    another value later on that same path (`resolve_positions(..., within=)`): a router's
    held prefix and a route's verb list one factory call gives (plan 2026-11-08 Task 6).

    **A value read through a helper `within` entered on two calls is not read** (ruled
    2026-11-25, R6): the path holds the first call of that helper alone
    (`Path.entered_twice`), so a read that crosses out of it would be answered with the first
    call's value for both entries. It answers `not_readable`, for every reader (OI-558 is the
    exact answer, each entry with its own call)."""
    fold = index if index is not None else value_index(workspace)
    twice = within.entered_twice() if within is not None else frozenset()

    def read(walk: _Walk) -> list[tuple[_Trail, dict[str, Answer]]]:
        combined: list[tuple[_Trail, dict[str, Answer]]] = [
            (within.trail if within is not None else (), {})
        ]
        for label, (named, slot) in positions.items():
            # Projected for the reason `resolve_site` states: a caller that hands in a raw
            # `call_sites` row for a bridge call is otherwise answered with the bridge's own
            # arguments.
            site = fold.sites.get((str(named["caller"]), int(str(named["ordinal"]))), named)
            reached = walk.at(site, slot)
            if twice:
                reached = tuple(
                    (path, _unresolved(NOT_READABLE) if _crosses_out_of(path, twice) else answer)
                    for path, answer in reached
                )
            combined = [
                (merged, {**answers, label: answer})
                for trail, answers in combined
                for path, answer in reached
                if (merged := _combine(trail, path)) is not None
            ]
        return combined

    combined = _read_together(fold, read, identities, branches)
    entered = within.entered if within is not None else frozenset()
    return [(Path(trail, entered), answers) for trail, answers in combined]


def _crosses_out_of(trail: "_Trail", callees: AbstractSet[str]) -> bool:
    """Whether a read's own path crossed out of one of `callees` to a caller of it."""
    return any(step.context[0] == _CALLER_OF and step.context[1] in callees for step in trail)


def producers_of(
    index: ValueIndex,
    site: Mapping[str, Any],
    slot: int | str,
    declared: AbstractSet[tuple[str, str]],
    along_receivers: bool = False,
    past_accessors: Ancestors | None = None,
    configuring: AbstractSet[tuple[str, str, str]] = frozenset(),
    stop_at_parameters_of: AbstractSet[str] = frozenset(),
    counting: Counting = None,
    read_sites: AbstractSet[tuple[str, int]] = frozenset(),
) -> tuple[Producer, ...]:
    """The calls that produced one slot of one site: one `Producer` per distinct end.

    `resolve_site` answers what a value IS. Some readers need the call that BUILT it
    instead, because what they read is that call's own arguments — a block argument, which
    is not a value (ruled 2026-09-22): this reader names the call, and the caller reads its
    block. So this is the same walk, with the same crossings and the same single distance
    rule (§0a) — locals, parameters, returns and bindings — and one more stop: a producing
    call whose `(owner, method)` is in `declared`. Owners are spelled as the site's own
    `owner` column, as the identity table's are (`io/acme/Factory#`).

    **The stop comes before the call's body is read.** A declared call whose body is in this
    module is still where the path ends, since the caller asked for the call and not for
    what its body hands back. A construction is a call like any other: a declared `<init>`
    stops the path where the value walk would answer the constructed type.

    No identity table is applied: an `identified_by` entry says what a value MEANS, and a
    rendering of a client is not the client.

    **`along_receivers` reads the whole CHAIN of declared calls instead** (Quartz spec
    2026-10-28 §3b). A builder is a chain — `cronSchedule(x).withMisfireHandling…()` — and
    its first call can be in another method than its last: a helper takes the builder as a
    parameter and calls one more step on it. So at a declared call the walk does not stop;
    it goes on through that call's RECEIVER, on the SAME path, and prepends the call to
    whatever the receiver reaches (`Producer.chain`). The path is what keeps the calling
    context: inside a helper the walk descended into, the helper's parameter is the argument
    at the call it came through, never every caller the helper has. And a branch whose every
    candidate is a declared call on one shared receiver passes through to that receiver
    (`_Walk._passed_through`), marked `inexact`.

    **`past_accessors` lets an ACCESSOR on the value past the `escapes` window** (Quartz fix
    rounds 2-3, 2026-10-29), for a reader whose whole question is WHICH CALL built the
    value: `jobDetail.getJobDataMap().put(k, v)` between `build()` and `scheduleJob` writes
    into the detail through the map it handed back, and that does not change which `build()`
    made it. `_Walk._accessor` has the rule; the value is the type hierarchy it needs
    (`Dispatch.ancestors`). None, the default, keeps every call in the window — the right
    answer for a reader that reads the producer's ARGUMENTS as what the value holds, which a
    write through a returned view can change.

    **`configuring` names the calls that return the object they were called on** (ruling 4,
    spec 2026-10-30), as `(owner, name, descriptor)` in the site's own spelling — the exact
    overload, since another overload of one name need not return its receiver. `tb = newTrigger();
    tb.withIdentity("x"); tb.build()` configures `tb` over three statements, and each such
    call is the same object handed back, so one made on the value between its producer and
    its use is not an `escapes`. The chain reader gathers each into `Producer.chain`, in
    ordinal order, after the chain of the call that produced the value, with what is called
    on its result in turn (`_Walk._configured_on`). A call after the use never joins: the
    window `_Walk._through` reads is the same one.

    **A path that ends at a parameter names it** (Vert.x spec 2026-10-30 §3b):
    `Producer.parameter` is the `(method, index)` an `external` end reached where nothing in
    the module binds it. **`stop_at_parameters_of` ends the walk at a parameter of a named
    method** instead of crossing to its callers, for a reader asking whether a value came
    from that parameter — a handler's context — rather than from where its callers got it.
    The stop is one set lookup per parameter crossing; empty, the default, stops nothing.

    **`read_sites` names the calls the reader reads itself**, by `(method, ordinal)`: a call
    made on the value, or handed it, that the reader folds by its own words (the forward
    chain walk's declared steps) opens no `escapes` window. Empty, the default, keeps every
    call in the window.

    `site` is projected first, for the reason `resolve_site` states. Identical ends are one
    record — two paths that reach the same call name the same call — and the record carries
    no path. The order is the walk's own (NFR-1).
    """
    walk = _Walk(
        index,
        declared=declared,
        along_receivers=along_receivers,
        past_accessors=past_accessors,
        configuring=configuring,
        stop_at_parameters_of=stop_at_parameters_of,
        parameters_apart=True,
        counting=counting,
        read_sites=read_sites,
        deps=[],
    )
    site = index.sites.get((str(site["caller"]), int(str(site["ordinal"]))), site)
    found: list[Producer] = []
    for _, answer in walk.at(site, slot):
        if answer.kind == _PRODUCED:
            found.append(replace(answer.value, inexact=True) if answer.inexact else answer.value)
        elif answer.kind == UNRESOLVED:
            found.append(Producer(reason=answer.reason, parameter=answer.parameter))
        else:
            found.append(Producer(ended_at=answer))
    return tuple(dict.fromkeys(found))


def producer_paths(
    index: ValueIndex,
    site: Mapping[str, Any],
    slot: int | str,
    declared: AbstractSet[tuple[str, str]],
    along_receivers: bool = False,
    past_accessors: Ancestors | None = None,
    configuring: AbstractSet[tuple[str, str, str]] = frozenset(),
    stop_at_parameters_of: AbstractSet[str] = frozenset(),
    which_object: bool = False,
    counting: Counting = None,
    read_sites: AbstractSet[tuple[str, int]] = frozenset(),
    functions: bool = False,
    declared_sites: AbstractSet[tuple[str, int]] = frozenset(),
    declared_types: bool = False,
    shared: Any = None,
    reads: set[Any] | None = None,
    deps: list[set[Any]] | None = None,
) -> tuple[tuple[Producer, Path], ...]:
    """`producers_of`, with the PATH each producer was reached by, one pair per distinct
    path — for a reader that goes on to read other positions on that same path.

    **A descent into a callee is written as the call that entered it.** The walk reaches
    a value a helper hands back by descending into the helper's return in the frame of the
    call it came through (`_Walk._value`); a read that starts INSIDE that helper crosses out
    of it through its callers (`_Walk._parameter`). The two name one choice — which call
    ran the helper — so the path carries both spellings, and a later read within it
    (`resolve_positions(..., within=)`) reaching the helper's parameter agrees only with the
    call the descent came through. A path that descends into ONE helper on two different
    calls holds the first call's crossing alone (`_entered`, OI-537), so a read within it
    that crosses out of that helper is not read (`Path.entered_twice` names such helpers,
    `resolve_positions_on_paths` answers `not_readable`);
    the path records which steps were written for an entry (`Path.entered`), so a reader can
    tell two paths that differ only by the call of one helper from two paths through
    different callers (`Path.two_calls_of_one_helper`).

    **`which_object` is for a reader asking "which object is this"** (Vert.x spec 2026-10-30
    §3c), the object reader's own switch (`_Walk._objects`): a call made ON the value does not
    make it another object, so the `escapes` window does not apply — a router given its
    routes and then mounted is the router its producer made, routes and all. It ignores no
    call that hands back a DIFFERENT object: that object is the call's result, and a walk
    from it ends at that call, so the identity ends there. Off, the default, every reader
    keeps the window it had.

    `functions` is for the reader asking what a CALL of the value runs (ruling R29, task 9a
    fix round 2): a function value (`lambda`) ends its path as a `symbol` literal naming the
    function's body, the way a JVM functional interface's method on a lambda reaches the
    lambda's body. Off, the default, a function value is a body and not a value (ruled
    2026-09-22), as every other reader has it.

    `declared_sites` are stops by site, `(method, ordinal)`, beside `declared`'s by call: a
    call that makes an object its `(owner, name)` cannot name, as a `__call__` applying a
    group decorator makes a router (design 2026-11-06-reading-decorators §4).

    `declared_types` is for the reader asking a receiver's TYPE (OI-324 part 2): a call's
    result is what its callee's body returns, path by path, and on a return path the body
    answers with no type, or for a callee with no body, the type the method declares it
    returns (`Answer.declared`). Off, the default, a declaration is never read as a value.

    `reads`, where handed a set, receives every part of the index the walk read that a binding
    round can change (`_Walk._depends`), for a reader that keeps what it built on the answer.
    `deps` is the stack of a walk this one is started inside (`_Walk._deps`): what this walk
    reads, that walk's position read."""
    walk = _Walk(
        index,
        declared=declared,
        along_receivers=along_receivers,
        past_accessors=past_accessors,
        which_object=which_object,
        configuring=configuring,
        stop_at_parameters_of=stop_at_parameters_of,
        parameters_apart=True,
        counting=counting,
        read_sites=read_sites,
        functions=functions,
        declared_sites=declared_sites,
        declared_types=declared_types,
        shared=shared,
        deps=deps if deps is not None else ([] if reads is None else [reads]),
    )
    site = index.sites.get((str(site["caller"]), int(str(site["ordinal"]))), site)
    found: list[tuple[Producer, Path]] = []
    for trail, answer in walk.at(site, slot):
        if answer.kind == _PRODUCED:
            producer = replace(answer.value, inexact=True) if answer.inexact else answer.value
        elif answer.kind == UNRESOLVED:
            producer = Producer(
                reason=answer.reason, parameter=answer.parameter, made_by=answer.made_by
            )
        else:
            producer = Producer(ended_at=answer)
        entered = _entered(trail, index)
        found.append((producer, Path(entered, frozenset(entered) - frozenset(trail))))
    # Keyed with `made_by`, which is outside `Producer`'s equality: two paths ending at two
    # library calls are two ends to this reader (`_Walk._distinct`).
    return tuple({(pair, pair[0].made_by): pair for pair in found}.values())


def decorators_passed(
    index: ValueIndex, site: Mapping[str, Any], slot: int
) -> tuple[tuple[str, int], ...]:
    """The stated decorators a value at `site`'s argument `slot` passed through, nearest
    first, as `(method, ordinal)` of the call that made each (design
    2026-11-06-reading-decorators §3d): the calls `_Walk._stated_value` goes through by
    `result_returns`, read by the same rule — an argument made by a `__call__` in this method
    whose receiver a `result_returns` call made, then that `__call__`'s own argument. Ends at
    the first value made any other way (the function itself, module code, a library call no
    value model states), which the value walk reads on its own."""
    return _stated_decorators(index, site, slot)[0]


def undecorated_maker(
    index: ValueIndex, site: Mapping[str, Any], slot: int
) -> tuple[Mapping[str, Any], Mapping[str, Any]] | None:
    """The call that made the value the stated decorators at `site`'s argument `slot` were
    applied to (`decorators_passed`), where a call in this method made it, and the call that
    names it: the call itself, or, for a decorator applied with `__call__`, the call that made
    that decorator (`click/decorators#pass_context`). None where the value is the function
    itself or was not made by a call — for a reader naming in a detail what the walk ended at."""
    method = str(site["caller"])
    held = _stated_decorators(index, site, slot)[1]
    if held is None or held.get("source") is None or held.get("kind") == "lambda":
        return None
    made = index.producers.get((method, int(str(held["source"]))))
    row = index.sites.get((method, min(made))) if made else None
    if row is None:
        return None
    if row["name"] != _CALL or row.get("owner") is not None:
        return row, row
    receiver = row.get("receiver")
    makers = index.producers.get((method, int(str(receiver)))) if receiver is not None else None
    maker = index.sites.get((method, min(makers))) if makers else None
    return None if maker is None else (row, maker)


def _stated_decorators(
    index: ValueIndex, site: Mapping[str, Any], slot: int
) -> tuple[tuple[tuple[str, int], ...], Mapping[str, Any] | None]:
    """`decorators_passed`'s walk: the stated decorators, nearest first, and the argument it
    stopped at (None where there is none)."""
    method = str(site["caller"])
    found: list[tuple[str, int]] = []
    arguments = site["arguments"] or []
    held = arguments[slot] if 0 <= slot < len(arguments) else None
    while held is not None and held.get("source") is not None and held.get("kind") != "lambda":
        made = index.producers.get((method, int(str(held["source"]))))
        row = index.sites.get((method, min(made))) if made else None
        if row is None or row["name"] != _CALL or row.get("owner") is not None:
            break
        receiver = row.get("receiver")
        makers = index.producers.get((method, int(str(receiver)))) if receiver is not None else None
        maker = index.sites.get((method, min(makers))) if makers else None
        applied = None if maker is None else index.stated_of(maker)
        if maker is None or applied is None or applied[0] != _RESULT_RETURNS:
            break
        found.append((method, int(str(maker["ordinal"]))))
        at = argument_slot(row["arguments"] or [], applied[1])
        held = None if at is None or at == UNPACKED_SLOT else (row["arguments"] or [])[at]
    return tuple(found), held


class Tests:
    """Decides the tests a call or a write runs under, for a reader outside the walk
    (`registration_conditions`): one walk, kept for every test of one resolve pass."""

    def __init__(self, index: ValueIndex, identities: "Identities" = ()) -> None:
        self._walk = _Walk(index, identities, functions=True, deps=[])
        # Each written name by its bare symbol (`_symbol`), built when first asked.
        self._written: dict[str, str] | None = None

    def setting(self, name: str, when: str, method: str) -> bool | None:
        """Whether a test of `method` on the module name `name` (a bare field symbol: a
        setting, in the settings module of one environment) is true there, by the rule of
        every decided test (`_Walk._decided`, rulings R2, R3 and R10 of 2026-11-25): where
        the walk gives the name exactly one written literal and nothing a deployment sets is
        in its chain (an environment read, a write a star import can replace). None where it
        is not decided, and for a name nothing writes."""
        symbol, judged = self._symbol(name), _WHEN.get(when)
        if symbol is None or judged is None:
            return None
        self._walk._computes = 0
        found = self._walk.decided._decided(
            {"kind": "field", "symbol": symbol}, judged, method, (), ()
        )
        return found[0][1] if len(found) == 1 else None

    def setting_is(self, name: str, value: str, method: str) -> bool | None:
        """Whether the module name `name` is the written text `value` there (the root
        condition, ruled 2026-11-26), by the rule of `setting`: decided on exactly one written
        literal with nothing a deployment sets in its chain. None where it is not decided."""
        symbol = self._symbol(name)
        if symbol is None:
            return None
        self._walk._computes = 0
        reached = self._walk._entry(
            {"kind": "field", "symbol": symbol}, method, (_TEST_OF, method), (), ()
        )
        if len(reached) != 1:
            return None
        path, answer = reached[0]
        if (
            any(step.context[0] in (_ELEMENT_OF, _WRITTEN_UNDER) for step in path)
            or _truth(answer) is None
            or answer.kind != LITERAL
            or answer.literal_kind == SYMBOL
        ):
            return None
        return str(answer.value) == value

    def _symbol(self, name: str) -> str | None:
        """The written name whose bare symbol is `name`, built when first asked."""
        if self._written is None:
            index = self._walk._index
            self._written = {
                bare_descriptor(symbol): symbol for symbol in (*index.constants, *index.produced)
            }
        return self._written.get(name)

    def ran(
        self, method: str, guards: str, within: "Path | None"
    ) -> tuple[tuple["Path | None", tuple[int, ...]], ...]:
        """The paths on which what runs under `guards` (the tests of `method`'s body, as the
        facts write them) runs, read as further steps of `within`: each with the positions
        of the guards no rule decides on it. A path a guard is decided against is left out;
        `within` itself, with every position, where nothing is decided."""
        trail = within.trail if within is not None else ()
        entered = within.entered if within is not None else frozenset()
        self._walk._computes = 0
        return tuple(
            (within if path == trail else Path(path, entered), kept)
            for path, kept in self._walk.decided._tested(guards, method, trail, ())
        )


class HandOffs:
    """What is done to a value OTHER than calls made on it (spec 2026-11-02 rules 1-3), as the
    value walk reads it (`_Walk._handed_events`), for a reader that walks the calls made on it
    itself: the forward chain walk (`shapes.chains`, review 3 re-review 2, C-2). One rule, not a
    second copy: a hand-off into a body this workspace read is that body's window over its
    parameter, by rule 9 there; one into code we do not have, or a call that reaches the value
    below an argument's top level or through a receiver the facts cannot name, is `escapes`.

    `configuring` gives the calls that configure the value, as the value walk takes them: inside
    an entered body, one of them is gathered and any other call on the parameter is `escapes`.
    It is asked, and the walk built, the first time a value has anything done to it, since
    most chains hand their value nowhere (GUIDELINES §8.7). One per chain run; it keeps each
    entered body's window it has read."""

    def __init__(
        self,
        index: ValueIndex,
        configuring: Callable[[], AbstractSet[tuple[str, str, str]]],
        counting: Counting = None,
    ) -> None:
        self._index = index
        self._configuring = configuring
        self._counting = counting
        self._walk: _Walk | None = None

    def of(self, method: str, value: int, after: int) -> "list[tuple[int, tuple[_Window, ...]]]":
        """Each thing done to `value` in `method` after the ordinal `after`, other than a call on
        it, in ordinal order: `(ordinal, outcomes)`, each outcome one path's choices and the
        configuring calls it gathered, `(method, ordinal)` in run order, or the reason it
        ended. Nothing for a value no hand-off can change (rule 3)."""
        key = (method, value)
        held_type = self._index.value_types.get(key)
        if (
            not self._index.handed.get(key)
            and not self._index.nested.get(key)
            and (held_type is None or not self._index.unread_receivers.get((method, held_type)))
        ) or held_type in _UNCHANGEABLE:
            return []
        if self._walk is None:
            self._walk = _Walk(
                self._index, configuring=self._configuring(), counting=self._counting, deps=[]
            )
        events = self._walk.windows._handed_events(
            method, (_VALUE, value), lambda ordinal: ordinal > after
        )
        return [(ordinal, outcomes) for ordinal, outcomes, _ in sorted(events, key=lambda e: e[0])]
