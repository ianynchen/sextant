"""The `bound_receivers` table: its columns, the mask of each, its order and how it is written."""

from sextant.storage.duckdb.tables.masks import PLAIN
from sextant.storage.duckdb.tables.table import STORED, Column, Reset, Rows, Table

# Spec 2026-11-06 §3b (plan 1 task 8): the owner of a call the facts leave to the resolver
# (D00 §5: a `virtual` call with a `receiver` and no `target.owner`), bound from what
# produced its receiver, one row per PATH the value walk reached the receiver by
# (`resolve/values/`, ruling M-1: per path, never combined). A derived table, never a
# fact: `call_sites` keeps what the scanner wrote, and `call_edges` reads a site's owner as
# the fact's where it names one and as these rows' where it does not, one edge per owner.
# Replaced whole each round by bound_receivers_reset + bound_receivers_insert, both
# run by its one writing pass (`resolve/passes/receiver_binding.py`), the `return_flows` pairing;
# the pipeline also runs the reset once before the first `call_edges` of a resolve, so a
# reused workspace never reads the previous resolve's owners. A JVM module has no such call,
# so its table is empty.
#
# In a bundle:
# Spec 2026-11-06 §3b. Symbols, an integer, closed-set words, a path of symbols and
# ordinals, and a detail naming them: no column holds a value the code was handed, so the
# named query exports verbatim, the `call_edges` reasoning.
TABLE = Table(
    name="bound_receivers",
    columns=(
        # The call site, `call_sites.caller` and `.ordinal` verbatim.
        Column("caller", "TEXT", PLAIN),
        Column("ordinal", "INTEGER", PLAIN),
        # The path the walk reached the receiver by: its crossings, outermost first, as
        # `caller@ordinal` and `callee returns N` labels joined by ` > ` (empty where it crossed
        # nothing). Two rows of one site on two paths are two calling contexts, never a choice.
        Column("path_id", "TEXT", PLAIN),
        # The type the receiver is on that path, bare. NULL where the path ends without one, and
        # `reason` then says why.
        Column("owner", "TEXT", PLAIN),
        # D00 §4's evidence set: `syntax`, a type worked out by a rule (spec §3a's words).
        Column("evidence", "TEXT", PLAIN),
        # D00 §4's resolution set, describing the SITE: `resolved` where every path names one
        # type, `narrowed` where they name several from a closed list, `partial` where some path
        # names none, `unresolved` on a row naming none.
        Column("resolution", "TEXT", PLAIN),
        # NULL on a bound row. Otherwise one word of the general list (`values._REASONS`):
        # `external` where the receiver comes from outside the scanned code (a parameter no
        # call in it binds), `escapes` where it is a parameter of a function the module hands
        # on as a value, `not_readable` where the walk stopped in code it has.
        Column("reason", "TEXT", PLAIN),
        # A sentence for a person naming the call and where the walk stopped. No code reads it.
        Column("detail", "TEXT", PLAIN),
    ),
    # Spec 2026-11-06 §3b: the owner bound to each call the facts left to the resolver, one
    # row per path. Every column is in the order: two paths can differ in `detail` alone, and
    # a tie leaves the order to the engine (NFR-1, OI-633); `call_edges` reads it to draw one edge per owner.
    order=(
        "caller",
        "ordinal",
        "path_id",
        "owner NULLS LAST",
        "reason",
        "evidence",
        "resolution",
        "detail",
    ),
    form=STORED,
    derivations={
        # Clears `bound_receivers` (spec 2026-11-06 §3b) before a round of receiver binding writes
        # it whole. Runs from the PASS (`resolve/passes/receiver_binding.py`, its one writer), the
        # return_flows_reset precedent; the pipeline runs it once more before the first
        # `call_edges` of a resolve, which reads the table, so that read never meets the previous
        # resolve's owners.
        #
        # The table itself is never dropped: the schema pre-declares it so the "bound_receivers"
        # query still succeeds on a module with no call left to bind, which is every JVM module.
        "bound_receivers_reset": Reset("bound_receivers"),
        # `resolve/passes/receiver_binding.py`'s rows (spec 2026-11-06 §3b): every decision — what
        # the walk reached each receiver as, on which path, and the reason where it reached no type
        # — is made in the pass; this file is handed the finished rows and only inserts them, the
        # resolved_schedules_insert precedent for a Python-built derivation.
        #
        # Parameters:
        #   $rows -- {caller, ordinal, path_id, owner, evidence, resolution, reason, detail} rows,
        #   one
        #             per (call site, path); `owner` is NULL exactly when `reason` is set, one word
        #             of
        #             the general reason list (`values._REASONS`), and `detail` says where.
        "bound_receivers_insert": Rows(chunked=True),
    },
)
