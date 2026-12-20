"""The `endpoint_existence` table: its columns, the mask of each, its order and how it is written."""

from sextant.storage.duckdb.tables.masks import ADDRESS, EVIDENCE, GRAMMAR, OMITTED, PLAIN
from sextant.storage.duckdb.tables.table import STORED, Column, Reset, Statement, Table

# Where an endpoint row EXISTS when the calls that register it run only under tests this
# analysis does not decide (OI-368, plan 2026-11-08-python-fastapi-inbound Task 10b, approved
# by the user 2026-11-09; the ruling of 2026-10-23, "deployment decides what it can set"): one
# row per (endpoint row, alternative, test, environment the module resolves). Keyed by the ROW,
# not by a bean as `bean_conditions` is: a route, include or mount is made by a call, and one
# handler served through a conditional include and an unconditional one exists differently at
# each address. `row_id` is bound when the entry is written and followed as
# `endpoint_metadata`'s is (`follow_endpoint_rows.sql`); the identity columns beside it are
# what a reader outside the run joins on. `route` numbers the alternatives: the row exists
# where every test of one alternative goes its way (AND within, OR across). `position` orders
# the tests of one alternative, outermost first (a caller's before its callee's, an include's
# before the routes under it). `via` is the method whose body holds the test. `kind` is
# `test`; `expression` is JSON `{test, holds, reads}` — the test as the code writes it, the arm the
# registration is in, the names it
# reads (`call_site.guards`, D00 §5). `holds` is `unresolved` and `resolution` `unresolved`:
# the test is not evaluated, and `evidence` says so, quoting the test. A `property` condition
# on one key is `true` or `false` and `resolved` in an environment whose settings module
# fixes the key (ruling R3 of 2026-11-25, D01). A row registered under no test has no entry
# here. Replaced whole per resolve.
# OI-368: where each registered row exists, by the row; the identity columns and every
# condition column complete the order (NFR-1). `row_id` is kept here (the documents key on
# it, as on `endpoints`) and left out of the export.
READ = """
        SELECT * FROM endpoint_existence
        ORDER BY row_id, route, position, via, kind, expression, environment
    """

# In a bundle:
# OI-368: where each registered row exists. `path` is the row's own, so it masks by the
# address map; `expression` and `evidence` quote the code's test, masked as a condition's
# are (`redact_json`, `redact_condition_evidence`). `row_id` names nothing outside the run.
TABLE = Table(
    name="endpoint_existence",
    columns=(
        Column("row_id", "BIGINT", OMITTED),
        Column("protocol", "TEXT", PLAIN),
        Column("direction", "TEXT", PLAIN),
        Column("method", "TEXT", PLAIN),
        Column("path", "TEXT", ADDRESS),
        Column("handler", "TEXT", PLAIN),
        Column("caller", "TEXT", PLAIN),
        Column("route", "INTEGER", PLAIN),
        Column("position", "INTEGER", PLAIN),
        Column("via", "TEXT", PLAIN),
        Column("kind", "TEXT", PLAIN),
        Column("expression", "TEXT", GRAMMAR),
        Column("environment", "TEXT", PLAIN),
        Column("holds", "TEXT", PLAIN),
        Column("resolution", "TEXT", PLAIN),
        Column("evidence", "TEXT", EVIDENCE),
    ),
    order=(
        "protocol",
        "direction",
        "method",
        "path",
        "handler",
        "caller",
        "route",
        "position",
        "via",
        "expression",
        "environment",
    ),
    read=READ,
    form=STORED,
    derivations={
        # Follow-the-object, Ruling 7: the entries bound to a row's `row_id` brought back into
        # line with the row, after each pass that moves or removes rows (the file says which).
        "endpoint_rows_follow": Statement("follow_endpoint_rows.sql"),
        # Replaced WHOLE per resolve (OI-368), the `endpoint_metadata` discipline: an entry states
        # where a row of this resolve exists, and one surviving from a previous resolve would state
        # it
        # about a row that is no longer there.
        "endpoint_existence_reset": Reset("endpoint_existence"),
        "endpoint_existence_insert": Statement("insert_endpoint_existence.sql"),
    },
)
