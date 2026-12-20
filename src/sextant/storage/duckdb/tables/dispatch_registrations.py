"""The `dispatch_registrations` table: its columns, the mask of each, its order and how it is written."""

from sextant.storage.duckdb.tables.masks import PLAIN
from sextant.storage.duckdb.tables.table import STORED, Column, Reset, Rows, Table

# Spec 2026-11-05 §3 (from the actor design's `message_handlers`, 2026-11-04 §3b): every
# in-process dispatch registration a module makes — which key (a class, or a constant) reaches
# which handler, in each group in the order it is tried, and under which match rule. The rule
# is `resolve/dispatch_cases.reachable_handlers`, applied by the passes that read
# this table: `first`, the first matching registration in its group, a predicated one never
# shadowing a later one; `all` and `one`, every matching registration. One row per
# registration. A derived TABLE because the reading is Python (the chain walk); replaced
# whole per resolve through dispatch_registrations_reset +
# dispatch_registrations_insert, both run by that one writing pass, the `hops` pairing.
#
# In a bundle:
# Spec 2026-11-05 §3. Symbols, an integer, booleans and a closed-set word: a class, a
# constant, an object's producing call and a handler are each named by its symbol, so
# there is nowhere in it for an address, a config value or a string constant out of
# bytecode to be, the `call_edges` reason.
TABLE = Table(
    name="dispatch_registrations",
    columns=(
        # The group: the chain that made it, `<caller>#<root ordinal>`, or a registration call
        # no chain holds, `<caller>#<ordinal>`; the caller module-prefixed as
        # `call_edges.caller` is.
        Column("group", "TEXT", PLAIN),
        # The registration's 0-based place in its group, in the order the group tries them.
        Column("position", "INTEGER", PLAIN),
        # The class the registration takes, the class literal's symbol. NULL for a value
        # registration, a predicate-only one, or a class the code does not state as a literal.
        Column("key_type", "TEXT", PLAIN),
        # The constant the registration takes a value equal to, by identity: the constant's own
        # symbol (`<owner>#<field>.`). NULL for a class registration.
        Column("key_value", "TEXT", PLAIN),
        # The channel object an object key names, its producing call `<caller>#<ordinal>`. NULL
        # for a type key.
        Column("key_object", "TEXT", PLAIN),
        # Whether the registration also tests a predicate: it may decline, so it never shadows
        # a later one.
        Column("predicated", "BOOLEAN", PLAIN),
        # The handler method, module-prefixed. NULL where the handler argument names none.
        Column("handler", "TEXT", PLAIN),
        # Whether the handler's return is a value handed to its own receiver.
        Column("delivers", "BOOLEAN", PLAIN),
        # The declaring catalog's `dispatch.match`: `first`, `all` or `one`.
        Column("match", "TEXT", PLAIN),
        # The dispatch mechanism the registration belongs to: a send, or an inbound key, reaches
        # only registrations of its own catalog's mechanism (the catalog's declared
        # `dispatch.mechanism`, D02 §2m).
        Column("mechanism", "TEXT", PLAIN),
    ),
    # Spec 2026-11-05 §3: each group's registrations, in the order the group tries them.
    # Every column orders it (NFR-1): two ends of one root share a group id and may each put
    # a different registration at one position, so (group, position) alone is not total.
    order=(
        '"group"',
        "position",
        "key_type",
        "key_value",
        "key_object",
        "predicated",
        "handler",
        "delivers",
        "match",
        "mechanism",
    ),
    form=STORED,
    derivations={
        # Spec 2026-11-05 §3. A reset/insert pair owned by its one writing pass, as above:
        # nothing but `resolve/passes/dispatch_registrations.py` writes here.
        #
        # Clears `dispatch_registrations` for one resolve (spec 2026-11-05 §3). Runs from the PASS
        # rather than from the pipeline, the hops_reset reasoning: the table has exactly one
        # writer, `resolve/passes/dispatch_registrations.py`, so reset and insert belong together
        # there.
        #
        # The table itself is never dropped: schema.sql pre-declares it so the
        # "dispatch_registrations" query still succeeds on a module that registers nothing.
        # Unconditional, so a resolve with no declaring catalog still leaves an empty table rather
        # than the previous run's rows.
        "dispatch_registrations_reset": Reset("dispatch_registrations"),
        # `resolve/passes/dispatch_registrations.py`'s rows (spec 2026-11-05 §3). Every decision —
        # which
        # calls make one group, each registration's place in it, what each argument means, the match
        # rule — is made in the pass; this file is handed the finished rows and only inserts them.
        # The hops_insert precedent for a Python-built derivation.
        #
        # Parameters:
        #   $rows -- {group, position, key_type, key_value, key_object, predicated, handler,
        #             delivers, match, mechanism} rows, one per registration; `group` and `handler`
        #             module-prefixed, `handler` NULL where the handler argument names no method.
        "dispatch_registrations_insert": Rows(),
    },
)
