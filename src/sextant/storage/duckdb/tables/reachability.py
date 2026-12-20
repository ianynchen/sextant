"""The `reachability` table: its columns, the mask of each, its order and how it is written."""

from sextant.storage.duckdb.tables.masks import PLAIN
from sextant.storage.duckdb.tables.table import STORED, Column, Reset, Rows, Table

# F8 §9.4 (W37): what each root REACHES, materialised.
#
# **The trace walk already computes this and throws it away.** `query/trace.py`
# walks every root on every render and hands the renderer a tree; nothing keeps
# the reachability, so "what does changing this method affect" is a walk over
# the whole graph per question. This is that walk's own answer, written down —
# and written by the same function, so the table and a rendered trace cannot
# disagree about what is reachable.
#
# One row per (root, symbol): the walk expands a method ONCE per trace, so the
# depth here is the depth it was expanded at, and a method reached again by
# another route is the `revisited` step that carries no subtree. Recording
# every route instead would be the exponential tree D01 gives as its reason for
# not storing traces at all.
#
# In a bundle:
# F8 §9.4 (W37). No masked column: every value is a symbol, an integer or a boolean.
# The ROOT here is a handler, not an address — `roots` carries the address, and this
# table joins to it on the handler rather than repeating a column the redactor would
# then have to reach in two places.
TABLE = Table(
    name="reachability",
    columns=(
        # The root the walk started from — `roots.handler`, verbatim, so a reader
        # joins straight back to the address that reaches it.
        Column("root", "TEXT", PLAIN),
        # A symbol the walk reached. The CALLEE where a body was read, and the
        # call TARGET where none was: a terminal is a thing the root reaches, and
        # omitting it would make a root that only calls a library look like a root
        # that calls nothing.
        Column("symbol", "TEXT", PLAIN),
        # Edges from the root, so a root's own body is depth 0 and what it calls
        # is depth 1.
        Column("depth", "INTEGER", PLAIN),
        # Whether the walk STOPPED here: no body was read, so this is where the
        # work leaves the module. `terminal_kind` on the edge says what KIND of
        # thing it stopped at; this says only that it did.
        Column("terminal", "BOOLEAN", PLAIN),
    ),
    # F8 §9.4's reachability (W37). The pass that WRITES this table has no need to read it
    # back, so it shipped with an export query and no named one — which meant nothing
    # in-process could see it and every check on its content had to open the parquet.
    # Ordered `root, depth, symbol` rather than the pass's own `root, symbol`: depth is
    # what a reader slices on ("what does this handler call directly"), and it is total
    # with `symbol` behind it because one (root, symbol) is one row by construction.
    order=("root", "depth", "symbol"),
    form=STORED,
    derivations={
        # F8 §9.4 (W37): the trace walk's own reachability, kept. Reset BESIDE the insert —
        # this was the one insert in this map without one, and a second `analyze` over a
        # workspace doubled every row.
        #
        # Clears F8 §9.4's reachability for one resolve.
        #
        # Runs from the PASS rather than from the pipeline, the roots_reset
        # precedent and for the same reason: `reachability` has exactly one writer,
        # `resolve/passes/reachability.py`, so reset and insert belong together there.
        #
        # **W37 shipped without one, and it was the only insert in the whole
        # derivation map that had no reset beside it.** `load_facts` clears
        # `raw_facts` and every other derived table clears itself, so a second
        # `analyze` over one workspace left `reachability` alone doubled: 190 rows
        # became 380 with 190 duplicated (root, symbol) pairs, and they shipped in the
        # exported parquet. Re-running `analyze` on a workspace is the ordinary act —
        # it is what `refuse_if_unanalyzed` tells a reader to do when the build stamps
        # go stale — and every consumer asking what a handler reaches would have
        # silently got twice the answer, then three times.
        #
        # The table is never dropped: schema.sql pre-declares it so the export query
        # still succeeds on a module with no roots at all. Unconditional, so a resolve
        # that walks nothing leaves an empty table rather than the previous run's rows.
        "reachability_reset": Reset("reachability"),
        # F8 §9.4 (W37): what each root reaches, materialised.
        #
        # The rows are built in `resolve/passes/reachability.py` from `query/trace.py`'s own
        # walk — the same function that produces a rendered trace, so the table and
        # the document cannot disagree about what is reachable. This file is handed
        # the finished rows and only inserts them, the `roots_insert` precedent:
        # deciding what counts as reached, and at what depth, is the walk's rule and
        # restating any of it as SQL would be a second answer.
        #
        # NO insert-if-absent guard. The pass emits one row per (root, symbol) by
        # construction — the walk expands a method once per trace, and the pass keeps
        # a `seen` set per root besides — so a duplicate arriving here is a defect in
        # the pass, and a silent dedup would hide it.
        #
        # Parameters:
        #   $rows -- {root, symbol, depth, terminal} rows, one per symbol a root
        #            reaches, including the root itself at depth 0.
        "reachability": Rows(chunked=True),
    },
)
