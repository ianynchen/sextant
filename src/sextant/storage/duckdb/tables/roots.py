"""The `roots` table: its columns, the mask of each, its order and how it is written."""

from sextant.storage.duckdb.tables.masks import ADDRESS, PLAIN
from sextant.storage.duckdb.tables.table import STORED, Column, Reset, Rows, Table

# 2Q `I1`: the set a trace starts FROM (D01 §3). One row per (method, kind,
# wire address).
#
# D00 §4 has documented a `root_kind` set since the fact schema was written
# and nothing produced it, which is why the two non-wire tables above carry
# the note that they "feed no root set" — an inbound row and a scheduled row
# were equally the start of some work and only one of them was ever traced
# from. This table is that set, made real, and it is what lets a traversal
# take a ROOT rather than an endpoint handler: the same walk runs from work
# the framework starts on a clock as from work a request starts, because
# nothing in it branches on the kind.
#
# **It carries no trust columns, deliberately.** A row says one thing — this
# method is where a trace of this kind begins — and every claim underneath it
# (which address is served, which schedule declares it, how well either
# resolved) already lives on the row that named the handler. Copying a
# `resolution` or an `evidence` here would put one claim in two places with
# nothing keeping the two equal, which is the rule D01 §6 states as "no fact
# that was merely copied".
#
# **One ROOT per (handler, kind); one ROW per address that reaches it**
# (2Q close, defect 1). A method serving three paths is still one root — the
# walk that runs from it is the same walk whichever address invoked it, and
# `roots_of` collapses these rows back to one `Root` carrying all of them, so
# the traversal sees one root and produces one trace. The rows are per address
# because the address is the only name a READER has for a trace: a document
# naming a trace by its handler descriptor alone can be searched for
# `GET /order/list` and answer nothing, which is what shipped and what this
# column set closes. A root nothing addresses — a scheduled job — is one row
# with all three NULL, which is an honest absence rather than an invented
# label.
#
# **The wire columns are carried, not the trust columns.** `protocol`,
# `method` and `path` say WHICH address reaches this root; `resolution` and
# `evidence` would say how well the row that named it resolved, and every such
# claim already lives on the `endpoints` row, with nothing keeping two copies
# equal (D01 §6's "no fact that was merely copied"). The distinction is that
# an address is this row's own identity while a trust column is a judgement
# about a different row — and both halves are written by ONE pass from ONE
# read of `endpoints`, replaced whole, so the addresses cannot drift from the
# rows they came from within a workspace.
#
# Replaced WHOLE per resolve through roots_reset + roots_insert, and
# BOTH run from the one pass that writes here — the return_flows discipline
# rather than the scheduled_work one, because there is exactly one writer.
# Pre-declared empty like every table above it, so the "roots" query answers
# with an empty result rather than an error on a module that exposes nothing.
#
# In a bundle:
# Carries a whole address in `path` — copied column-for-column from the
# `endpoints` row that named the handler — so it masks through the SAME
# address map those columns and `open_questions.path` use. A root masked
# differently from the endpoint it was carried from would name two
# different things.
TABLE = Table(
    name="roots",
    columns=(
        # The method a trace starts at, module-prefixed exactly as the row that
        # named it spells it (D00 §5a) — `endpoints.handler` or
        # `scheduled_work.handler`, verbatim, so a reader joins straight back.
        Column("handler", "TEXT", PLAIN),
        # D00 §4's root_kind. `inbound_endpoint` where a row the module EXPOSES
        # named this handler; `scheduled` where a declaration hands it to a clock.
        # `entry_point` where a catalog declaring `root_kind: entry_point` read a
        # command (D02 §2's `fluent`, design 2026-11-06-reading-decorators §5):
        # that engine writes the row, with no wire address, `path` the command.
        Column("root_kind", "TEXT", PLAIN),
        # The wire address that reaches this root, carried from the `endpoints`
        # row that named the handler, column for column and unformatted: the
        # renderer composes `GET /order/list` from these three with the SAME
        # function it composes the `## Inbound endpoints` table with, so the two
        # sections cannot spell one address two ways, and a `path` still passes
        # the render exit's redactor rather than arriving pre-composed past it.
        #
        # **All three NULL is the answer for a root nothing addresses** — a
        # scheduled job is started by a clock, and inventing `(unresolved)` or a
        # label for it would report a gap where there is none.
        Column("protocol", "TEXT", PLAIN),
        Column("method", "TEXT", PLAIN),
        Column("path", "TEXT", ADDRESS),
        # The `endpoints` row's own markers for that address (`path_kind`, `method_kind`,
        # Vert.x spec §3a), carried with it for the reason the address is: they are part of
        # what the three columns above MEAN — a NULL `method` beside `any` serves every verb,
        # beside NULL nobody read it — so the renderer spells the root's address the way the
        # endpoint table does. NULL for a scheduled root, as its address is. Last, as on
        # `endpoints`.
        Column("method_kind", "TEXT", PLAIN),
        Column("path_kind", "TEXT", PLAIN),
    ),
    # 2Q `I1`'s root set — the methods a trace starts at, with the kind of
    # thing that starts it and the wire address that reaches it. Ordered on the
    # whole row because that is all there is: `handler` alone is not total (one
    # method can be both the target of a request and the target of a clock,
    # which is two rows and two different answers, and one handler can serve
    # three addresses, which is three rows `roots_of` collapses back into one
    # root), and an ordering with ties is one that can change between runs
    # (NFR-1) — the `scheduled_work` reasoning, one table on.
    order=("handler", "root_kind", "protocol", "method", "path", "method_kind", "path_kind"),
    form=STORED,
    derivations={
        # 2Q `I1`. A reset/insert pair owned by its one writing pass, exactly as
        # `return_flows` above is and for the same reason.
        #
        # Clears 2Q `I1`'s root set for one resolve.
        #
        # Runs from the PIPELINE once per resolve, before any engine, and from
        # `resolve/passes/roots.py`, which replaces the two kinds it derives: since design
        # 2026-11-06-reading-decorators §5 a catalog declaring `root_kind:
        # entry_point` has its engine write `entry_point` rows here too, and
        # `record_roots` keeps them, so the pipeline's reset is what keeps an earlier
        # resolve's entry points out.
        #
        # The table itself is never dropped: the schema pre-declares it so the "roots"
        # query still succeeds on a module that exposes nothing and schedules nothing.
        # Unconditional, so a resolve that finds no root at all leaves an empty table
        # rather than the previous run's rows.
        "roots_reset": Reset("roots"),
        # 2Q `I1`'s rows. Which handler is a root, and of which kind, is decided in
        # the pass itself, in Python, where D00 §4's closed set lives — this file is
        # handed the finished rows and only inserts them. The return_flows_insert
        # / scheduled_work_insert precedent for a Python-built derivation, and it
        # is what keeps the kind vocabulary in `domain/closed_sets.py` alone: a CASE
        # expression here spelling `inbound_endpoint` would be a second definition of
        # a closed set, which NFR-5 forbids.
        #
        # NO insert-if-absent guard. A row is (handler, kind, address) and the pass
        # emits each such tuple once by construction — it deduplicates the several
        # endpoint rows one handler serves at ONE address before they reach here,
        # because that collapse is the answer rather than housekeeping. A duplicate
        # surviving to this table would be a defect in the pass, and a silent dedup
        # here would hide it.
        #
        # Parameters:
        #   $rows -- {handler, root_kind, protocol, method, path, method_kind,
        #            path_kind} rows, one per address a trace can start at, and one
        #            all-NULL address for a root nothing addresses.
        "roots_insert": Rows(),
    },
)
