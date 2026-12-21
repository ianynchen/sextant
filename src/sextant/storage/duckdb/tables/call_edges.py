"""The `call_edges` table: its columns, the mask of each, its order and how it is written."""

from sextant.storage.duckdb.tables.masks import PLAIN
from sextant.storage.duckdb.tables.table import STORED, Column, Reset, Rows, Table

# 2Q `G4`: the call graph a trace walks (D01 §3's Edges). One row per (call
# site, candidate callee), and one row for a call site whose callee's body this
# workspace never read — because THAT is the terminal, and a trace that
# reported nothing there would be indistinguishable from a call nobody made.
#
# **`return_flows` is the value chain; this is the control one, and the second
# is the larger.** A return flow exists only where a call produced a value, so
# a method that hands nothing back — a write, a publish, a delete — contributes
# no row there at all. A trace has to see those: they are frequently the whole
# point of the work.
#
# **Which method a site can run is answered once**, in
# `resolve/base/dispatch.py`, and both this table and `return_flows` read it. M04 §4
# designs a third answer that is not built; the open register carries that as a
# known future disagreement rather than this table quietly minting a second one.
#
# Replaced WHOLE per resolve through call_edges_reset +
# call_edges_insert, both run from the one pass that writes here — the
# return_flows discipline. Pre-declared empty like every table above it.
#
# In a bundle:
# No masked column, and stated rather than left to inference (the
# `scheduled_work`/`error_handlers` precedent): every column here is
# a symbol, a descriptor, a dispatch form, an integer or a closed-set
# value. There is nowhere in it for an address, a config value or a string
# constant out of bytecode to be.
TABLE = Table(
    name="call_edges",
    columns=(
        # The method containing the call site, module-prefixed exactly as
        # `call_sites.caller` spells it (D00 §5a).
        Column("caller", "TEXT", PLAIN),
        # The call site's own control-flow position within `caller`. `caller` plus
        # `ordinal` is the site's identity, the same pair `call_sites` uses — and
        # it is what gives a walk its NESTING, so the order statements were
        # written survives into anything rendered from this table.
        Column("ordinal", "INTEGER", PLAIN),
        # The dispatch form, carried verbatim from `call_sites.invoke_kind` rather
        # than re-spelled. It is what tells a reader a `dynamic` row apart, and a
        # `dynamic` row means something different from every other: the body named
        # below is CREATED at this site and runs later, elsewhere, if at all. A
        # new vocabulary for that distinction would have been a second spelling of
        # a value the facts already carry.
        Column("invoke_kind", "TEXT", PLAIN),
        # The method this edge NAMES, as a bare descriptor (D00 §5a): what the
        # compiler wrote at the site, or — for a `dynamic` site — the
        # implementation the bootstrap will run, which is the only thing at such a
        # site that names a body at all. It is what a reader sees in the source at
        # that line. NULL on a rethrow whose type was unread, and on a call whose
        # owner the facts left to the resolver and nothing bound (`bound_receivers`).
        Column("target", "TEXT", PLAIN),
        # The body this edge REACHES, module-prefixed so a walk can join it
        # straight to that method's own rows and take the next hop. **NULL is the
        # third-party boundary and the answer, not a gap**: the workspace read no
        # body for `target`, so the call IS the terminal. A site whose dispatch
        # narrowed to several bodies is several rows, one per body, none picked.
        Column("callee", "TEXT", PLAIN),
        # The value id, IN THE CALLER, that this call produced — `call_sites.result`
        # verbatim, NULL where the callee hands nothing back. It is what an
        # argument of a later call in the same method carries as its `source`,
        # which is how a reader follows a value within the caller without this
        # table having to restate one.
        Column("result", "INTEGER", PLAIN),
        # D00 §4's resolution set, describing the SITE (D01 §3's dispatch rule:
        # the tier lives on the site and does not rank candidates against one
        # another). `resolved` where exactly one body can run — and where NONE
        # can, because the compiler named that target exactly and there is no
        # candidate set to be uncertain about; `narrowed` where several can, all
        # listed and none picked. On a call whose owner was bound from its receiver
        # (`bound_receivers`): `partial` where some path of the binding named no type,
        # and `unresolved` on the one row of such a call nothing bound.
        Column("resolution", "TEXT", PLAIN),
        # D00 §4's evidence set. `compiler`: the call site, the descriptors and the
        # hierarchy are what the compiler wrote into the class files — except on an
        # edge drawn from a bound owner (`bound_receivers`), which is `syntax`.
        Column("evidence", "TEXT", PLAIN),
        # D00 §4's `terminal_kind` (F7 §8.2, W30), and **NULL means this edge is not a
        # terminal at all** — the walk expanded it, so there is nothing to classify. A
        # terminal that could not be classified carries `unresolved`, which is a different
        # answer: we looked at what the call reaches and could not say.
        #
        # It classifies the CALLEE, which is why it needed framework knowledge and why D00
        # carried it with no producer for so long: a data-access call is `persistence` only
        # to something that knows the callee is one. That knowledge is catalog data
        # ([D02](D02-catalog-schema.md) §2j), never a name heuristic — `*Mapper` is a naming
        # convention and `@MapperScan`'s own package list is the framework's own answer.
        #
        # Distinct from `TraceStop`, which says why the WALK stopped and is decided entirely
        # from what the walk did. One edge can carry both: `boundary` because no body was
        # read here, and `persistence` because the catalog knows what the callee is.
        Column("terminal_kind", "TEXT", PLAIN),
        # `persistence`'s own sub-field: `database`, `cache`, `file`. NULL for every other
        # kind and for a `persistence` row whose catalog rule named none, so that splitting
        # the kind later is a rendering choice rather than a re-index (D00 §4).
        Column("target_kind", "TEXT", PLAIN),
    ),
    order=("caller", "ordinal", "target", "callee"),
    form=STORED,
    derivations={
        # Clears 2Q `G4`'s call graph for one resolve.
        #
        # Runs from the PASS rather than from the pipeline, the return_flows_reset
        # precedent and for the same reason: `call_edges` has exactly one writer,
        # `resolve/passes/call_edges.py`, so reset and insert belong together there. The two
        # non-wire tables need a pipeline-owned reset only because more than one
        # CATALOG contributes rows to each.
        #
        # The table itself is never dropped: the schema pre-declares it so the
        # "call_edges" query still succeeds on a module whose facts carry no call site
        # at all. Unconditional, so a resolve that derives nothing leaves an empty
        # table rather than the previous run's rows.
        "call_edges_reset": Reset("call_edges"),
        # 2Q `G4`'s rows. Every decision — which methods a call site can dispatch
        # into, how the callee's descriptor is composed from the target triple, which
        # body a `dynamic` site actually creates — is made in the pass itself, in
        # Python, where the symbol grammar and the hierarchy walk live; this file is
        # handed the finished rows and only inserts them. The return_flows_insert
        # precedent for a Python-built derivation.
        #
        # NO insert-if-absent guard. A row is (call site, candidate callee), and the
        # pass emits each of those once by construction — a duplicate could only come
        # from a hierarchy walk that reached one implementation twice, which is a
        # defect in the walk and not something a silent dedup should hide.
        #
        # Parameters:
        #   $rows -- {caller, ordinal, invoke_kind, target, callee, result,
        #             resolution, evidence} rows, one per (call site, candidate
        #             callee) and one for a call site whose callee's body was never
        #             read — that row carries a NULL `callee`, which is the
        #             third-party boundary and the point at which a trace stops.
        #
        # F7 §8.2 (W30): `terminal_kind`/`target_kind` arrive with the row rather than being
        # stamped afterwards. The classification is a property of the CALLEE, decided from
        # catalog data by the same pass that already knows whether a body was read — a later
        # UPDATE would have to rediscover which rows are terminals.
        "call_edges_insert": Rows(chunked=True),
    },
)
