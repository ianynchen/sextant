"""The value walk: what a value read in the code can be, worked out path by path.

The backward value walk (spec 2026-09-22 §1b): the one operation that answers
*what is this value?*

Before this package there was no such operation. There was *follow exactly one hop, in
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
One reader per fact query (`index_reads`), each giving one record: the `ValueIndex` holds the
`Code` no binding round changes and the round's `CallEdges` (`index_build.value_index`), and
every other table is a fold of one of the two, in the module that reads it (`Code.fold`,
`ValueIndex.fold`).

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
says it is normalised out of `call_sites`, `return_flows` and `call_edges`; the index
reads `call_edges` DIRECTLY as well (`index_reads.read_call_edges`), for one question the edges cannot answer — whether a
site's body was read at all. That is the whole difference between `external` (we cannot see
the producer) and `not_readable` (we can, and nothing names its value), and it is the
common case rather than a corner: MEASURED on `mall-admin`, 1,411 of 2,065 value-producing
call sites are the third-party boundary, which `call_edges` records with a NULL callee.
A reader tracing the index's inputs finds four, and this is why.

**The sixth edge, `written_by`, is a binding's writer** (spec 2026-10-18, D00 §5's
`field_write`). `value_edges` carries a write from a PARAMETER; a write from a constant or a
call's result carries its value in the fact itself and is read straight off `field_writes`
(`FieldWrites.constants` and `.produced`), because there is no parameter for an edge to land
on. `Bindings.binding` is the one place that follows any of them, and a binding with no reported
write ends at `no_writer` — `terms.NO_WRITER` says what that does and does not mean.

**It names no framework and no language.** `identified_by` (§2) is catalog data, handed in
by the caller as `identities` and never held here: the walk finds the producing call
(distance) and the table says which of its arguments is the value (meaning), which is §1e's
line drawn exactly where DR-6 puts it. A caller that passes none gets the walk as it was
before Task 7 — a producer whose value nothing names answers with a reason.

**A second reader shares the walk, and answers the CALL instead** (2026-10-26).
`producers_of` runs the same `Walk` with one more stop — a producing call the caller declares
— and names that call, because a block argument is not a value and the reader that needs one
reads it off the call itself. The value walk declares nothing, so its answers are unchanged.

**A reader is a `Reader`, a part is a class that takes `Walking`** (spec 2026-12-16 Part 5,
`walking.py`). The options of one kind of reader are one frozen `Reader` (`VALUE_READER`,
`PRODUCER`, `TYPE`, `CHAIN`, ...); what belongs to one walk (`index`, `deps`, `shared`,
`asking`, `together`) stays on `Walk`. Each part holds `Walking` and the parts it names, built
bottom-up in `Walk.__init__`, so no part imports `core` or `readers`. A walk inside a walk is
`Walking.inside`, which hands on the asker's read stack; the entries with no asker are in
`root_walks.py`.

**One engine consumes this, and the migrations add the rest** (§3c). Task 4's measurement
was the gate before any engine called it and §7a's shadow read is the gate before each
migration; `resolve/engines/interface_implementation/engine.py` is the first through both (Task 7,
one catalog — the smallest pinned surface, so the cheapest place to discover the walk is
wrong). `resolve/passes/shadow.py` is the other caller and is a RECORDER rather than a consumer:
it runs the walk over every position a catalog asks about, writes what it WOULD resolve
into `value_resolutions`, and publishes nothing.

**A run has one index, and every reader of a value asks for it** (`shared_index`): the fold
costs 0.16 s on `mall-admin`, more than walking every position in that corpus put together
(`docs/research/2026-09-23-value-walk-measurement.md` §6.2). The binding builds its own, whose
`CallEdges` alone a round changes (`ValueIndex.after_round`), and the shadow run its own without
the words `SHADOW_LEAVES_OUT` names (`index_build.value_index`).
"""

from sextant.application.resolve.values.control_flow import never_return
from sextant.application.resolve.values.core import Walk
from sextant.application.resolve.values.index_build import (
    SHADOW_LEAVES_OUT,
    shared_index,
    value_index,
)
from sextant.application.resolve.values.index_reads import call_edges_with
from sextant.application.resolve.values.paths import (
    Path,
    entered_position,
    read_through_hand_off,
    write_path,
)
from sextant.application.resolve.values.readers import (
    HandOffReader,
    Tests,
    decorators_passed,
    producer_paths,
    producers_of,
    resolve_positions,
    resolve_positions_on_paths,
    resolve_site,
    undecorated_maker,
)
from sextant.application.resolve.values.root_walks import recipe_bodies
from sextant.application.resolve.values.rows import argument_reference, called_function, held_at_end
from sextant.application.resolve.values.splits import Flow, counts_split, inexact, split_sites
from sextant.application.resolve.values.terms import (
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
    READ_WRITTEN,
    REASONS,
    RECEIVER,
    Binding,
    Counting,
    Producer,
)
from sextant.application.resolve.values.walking import (
    CHAIN,
    PRODUCER,
    PRODUCER_CALL,
    PRODUCER_CALLED_OBJECT,
    PRODUCER_OBJECT,
    TYPE,
    TYPE_OF_BODIES,
    Reader,
)

# The names modules outside this package import (structure refactor, Global Constraints).
__all__ = [
    "CHAIN",
    "CLASS_BODY",
    "CYCLE",
    "ESCAPES",
    "EXTERNAL",
    "KEY_READ",
    "NON_ENUMERABLE",
    "NOT_READABLE",
    "NO_WRITER",
    "PATH_CAP",
    "PRODUCER",
    "PRODUCER_CALL",
    "PRODUCER_CALLED_OBJECT",
    "PRODUCER_OBJECT",
    "READ_CALLED_AT",
    "READ_CALLEES",
    "READ_CALLERS",
    "READ_REACHED",
    "READ_WRITTEN",
    "REASONS",
    "RECEIVER",
    "SHADOW_LEAVES_OUT",
    "TYPE",
    "TYPE_OF_BODIES",
    "Binding",
    "Counting",
    "Flow",
    "HandOffReader",
    "Path",
    "Producer",
    "Reader",
    "Tests",
    "Walk",
    "argument_reference",
    "call_edges_with",
    "called_function",
    "counts_split",
    "decorators_passed",
    "entered_position",
    "held_at_end",
    "inexact",
    "never_return",
    "producer_paths",
    "producers_of",
    "read_through_hand_off",
    "recipe_bodies",
    "resolve_positions",
    "resolve_positions_on_paths",
    "resolve_site",
    "shared_index",
    "split_sites",
    "undecorated_maker",
    "value_index",
    "write_path",
]
