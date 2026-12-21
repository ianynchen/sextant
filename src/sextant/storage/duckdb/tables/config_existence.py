"""The `config_existence` table: its columns, the mask of each, its order and how it is written."""

from sextant.storage.duckdb.tables.masks import EVIDENCE, GRAMMAR, PLAIN
from sextant.storage.duckdb.tables.table import STORED, Column, Rows, Table

# Where a `resolved_config` row EXISTS when the write its value was read through runs under
# a test of the code (ruled 2026-11-27; the role of `endpoint_existence` for a registered
# row): `if USE_S3: AWS_ACCESS_KEY_ID = ...` gives the key that test. `key` and `environment`
# name the row. `route` numbers the alternatives (AND within, OR across), `position` orders
# the tests of one, outermost first, `via` is the method whose body holds the test,
# `expression` is JSON `{test, holds, reads}` as in `endpoint_existence`. `holds` and
# `resolution` are `unresolved`: the test is not evaluated, and `evidence` says so. A test
# the code fixes is decided by the walk and gives no entry. Replaced whole per resolve.
#
# In a bundle:
# Where a config row exists: `expression` and `evidence` quote the code's test, masked
# as `endpoint_existence`'s are.
TABLE = Table(
    name="config_existence",
    columns=(
        Column("key", "TEXT", PLAIN),
        Column("environment", "TEXT", PLAIN),
        Column("route", "INTEGER", PLAIN),
        Column("position", "INTEGER", PLAIN),
        Column("via", "TEXT", PLAIN),
        Column("kind", "TEXT", PLAIN),
        Column("expression", "TEXT", GRAMMAR),
        Column("holds", "TEXT", PLAIN),
        Column("resolution", "TEXT", PLAIN),
        Column("evidence", "TEXT", EVIDENCE),
    ),
    # Where a config row exists (ruled 2026-11-27), by the row, every column in the order.
    order=("environment", "key", "route", "position", "via", "kind", "expression"),
    form=STORED,
    derivations={
        # resolve/passes/settings_modules.py: where a `resolved_config` row exists
        # (`tables/config_existence.py`)
        # . The rows are finished in Python; this file only inserts them.
        #
        # Parameters:
        #   $rows -- {key, environment, route, position, via, kind, expression, holds, resolution,
        #             evidence} rows.
        "config_existence_insert": Rows(),
    },
)
