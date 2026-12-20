"""The `route_requirements` table: its columns, the mask of each, its order and how it is written."""

from sextant.storage.duckdb.tables.masks import OMITTED
from sextant.storage.duckdb.tables.table import TEMPORARY, Column, Reset, Statement, Table

# A temp table a derivation stages (spec 2026-09-19 §4d/§5a): the combinator's per-route requirements,
# written by `route_requirements_insert` per engine run and read once by the
# requirements pass after every row's protocol is final. Temp because it
# is working state of one resolve: every row it holds that names a live route is in `endpoint_metadata`
# by the end of the resolve, and every row that does not named a route the
# engine refused.
TABLE = Table(
    name="route_requirements",
    columns=(
        Column("row_id", "BIGINT", OMITTED),
        Column("caller", "TEXT", OMITTED),
        Column("handler", "TEXT", OMITTED),
        Column("method", "TEXT", OMITTED),
        Column("path", "TEXT", OMITTED),
        Column("catalog_id", "TEXT", OMITTED),
        Column("kind", "TEXT", OMITTED),
        Column("name", "TEXT", OMITTED),
        Column("value", "TEXT", OMITTED),
        Column("requirement", "TEXT", OMITTED),
        Column("resolution", "TEXT", OMITTED),
        Column("evidence", "TEXT", OMITTED),
    ),
    # Spec 2026-09-19 §4d/§5a. The combinator's stash of per-route requirements, read once
    # per resolve by the requirements pass. Ordered on the whole row for the reason the
    # query above is: two selectors under one route are two rows that tie on every
    # route column.
    order=(
        "caller",
        "handler",
        "method",
        "path",
        "catalog_id",
        "kind",
        "name",
        "value",
        "requirement",
        "resolution",
        "evidence",
        "row_id",
    ),
    form=TEMPORARY,
    derivations={
        # Spec 2026-09-19 §4d/§5a. A reset/insert pair like `endpoint_metadata`'s and
        # for the same reason: the reset runs once per resolve before `derive_endpoints`
        # (beside `endpoints_reset`, ahead of every engine), the insert once per engine run.
        #
        # Spec 2026-09-19 §4d/§5a: the combinator's per-route requirements, stashed at engine time
        # and joined to `endpoints` by the requirements pass once every row's protocol is final.
        #
        # A TEMP table rather than a table `schema.sql` declares, for `endpoint_candidates`'
        # reason: it lives for the one resolve that reads it, is replaced by the next, and never
        # reaches the workspace file or an export bundle (`DuckDbWorkspace.schema_objects` leaves
        # it out by name). Replaced WHOLE, once per resolve, before `derive_endpoints`, beside
        # `endpoints_reset` — several catalogs write it, so a reset owned by the engine would
        # erase whichever ran first.
        #
        # `row_id` is the `endpoints` row the requirement belongs to (follow-the-object, Ruling 7),
        # bound by `insert_route_requirements.sql` when the requirement is stashed and the only
        # column the requirements pass joins on: by the time it reads this table the path prefix
        # may have moved the row, and the minted columns beside it no longer name it.
        "route_requirements_reset": Reset("route_requirements"),
        "route_requirements_insert": Statement("insert_route_requirements.sql"),
    },
)
