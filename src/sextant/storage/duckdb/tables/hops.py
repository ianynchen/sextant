"""The `hops` table: its columns, the mask of each, its order and how it is written."""

from sextant.storage.duckdb.tables.masks import ADDRESS, PLAIN
from sextant.storage.duckdb.tables.table import STORED, Column, Reset, Rows, Table

# Spec 2026-10-25 §3d (ruling 2): where a gRPC client stub's call to an RPC this module
# serves lands. `call_edges` stops at the client-call API, a library boundary; this table
# names the module's own handler on the far side, so the trace walk can follow a
# self-call instead of stopping. `call_edges` itself is untouched: the hop is a catalog
# rule over compiled facts, not something the compiler wrote at the site.
#
# One row per (stub method, handler), written only for a service the module serves
# (§3c). A stub method naming no single wire method, or never reaching the client-call
# API, has none.
#
# Spec 2026-11-05 §3: its SECOND writer, `resolve/passes/dispatch_hops.py`, writes an in-process
# dispatch send's hops here (named `rpc_hops` until then, spec 2026-11-04 §3c): the send's
# call site, the value's class (or a constant's own symbol) as `path`, one row per handler it
# reaches; a class nobody handles has `handler` NULL, a key not read `path` NULL too;
# `evidence` stays `compiler`.
#
# A derived TABLE because both rules are Python; replaced whole per resolve through ONE
# hops_reset, run by the pipeline before both writers, each of which only runs
# hops_insert (spec 2026-11-04 §3d item 7).
#
# In a bundle:
# Spec 2026-10-25 §3e. Symbols, an integer and closed-set words (`evidence` is
# `compiler` on every row, a dispatch send's included, spec 2026-11-04 §3c), plus
# `path`: the wire path of the inbound row the hop lands on, so it masks by that
# column's address map, as `roots.path` does for the same reason (D06 §3). A dispatch
# send's `path` is a class or constant symbol, which no address matches. Ordered on the
# table's own columns, the `endpoints` reasoning, so masking cannot reorder rows.
TABLE = Table(
    name="hops",
    columns=(
        # The stub method making the call, module-prefixed as `call_edges.caller` is.
        Column("caller", "TEXT", PLAIN),
        # The call site in `caller` whose target belongs to the client-call API: where the
        # call leaves for the wire. `caller` plus `ordinal` joins the `call_edges` row.
        Column("ordinal", "INTEGER", PLAIN),
        # The catalog's protocol (`grpc`, `actor`).
        Column("protocol", "TEXT", PLAIN),
        # The wire path `<service identity>/<wire method>`, spelled as the inbound
        # `endpoints.path` it names; for a dispatch send, the value's class symbol or the
        # constant's own, NULL where the class was not read.
        Column("path", "TEXT", ADDRESS),
        # That inbound row's handler, module-prefixed. NULL where the module serves the
        # service but has no handler for this RPC: the trace still carries the wire path.
        # For a dispatch send, the handler its class reaches; NULL where none does.
        Column("handler", "TEXT", PLAIN),
        # D00 §4's evidence set, `compiler`, the convention endpoint rows follow: a catalog's
        # rule over compiled facts. A dispatch send's rows too, its class read or not: the send
        # site is a compiler fact, and a class not read is said by `path` and `handler` NULL.
        Column("evidence", "TEXT", PLAIN),
    ),
    # Spec 2026-10-25 §3d: a stub call to a served RPC, and the handler it lands on. Total
    # (NFR-1): one (caller, ordinal) names one wire path, and a path with several handlers
    # is one row per handler.
    # Named `rpc_hops` until spec 2026-11-05, which made it every hop's table.
    order=("caller", "ordinal", "handler"),
    form=STORED,
    derivations={
        # Spec 2026-10-25 §3d, 2026-11-04 §3d item 7. Two writers, `resolve/passes/rpc_hops.py` and
        # `resolve/passes/dispatch_hops.py`, each running only the insert; the pipeline runs the
        # reset
        # once, before both.
        #
        # Clears `hops` for one resolve (spec 2026-10-25 §3d; named `rpc_hops` until spec
        # 2026-11-05). Runs from the PIPELINE, once,
        # before both of the table's writers (spec 2026-11-04 §3d item 7):
        # `resolve/passes/rpc_hops.py` and
        # `resolve/passes/dispatch_hops.py` each only insert, so a reset in either would erase the
        # other's.
        #
        # The table itself is never dropped: schema.sql pre-declares it so the "hops" query
        # still succeeds on a module that calls no service it serves. Unconditional, so a resolve
        # with no stub catalog, no stub class, no served service and no dispatch send still leaves
        # an empty table rather than the previous run's rows.
        "hops_reset": Reset("hops"),
        # `resolve/passes/rpc_hops.py`'s rows (spec 2026-10-25 §3d), and
        # `resolve/passes/dispatch_hops.py`'s (spec
        # 2026-11-05 §1; the table was `rpc_hops` until then). Every decision — which classes are
        # client stubs, which wire method a stub method names, where its call leaves for the
        # wire, which services the module serves — is made in the pass; this file is handed the
        # finished rows and only inserts them. The resolved_schedules_insert precedent for a
        # Python-built derivation.
        #
        # Parameters:
        #   $rows -- {caller, ordinal, protocol, path, handler, evidence} rows, one per (stub
        #             method, handler); `caller` and `handler` module-prefixed, `handler` NULL
        #             where the module serves the service but not this RPC.
        "hops_insert": Rows(),
    },
)
