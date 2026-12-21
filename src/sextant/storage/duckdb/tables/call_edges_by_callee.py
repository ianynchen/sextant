"""The `call_edges_by_callee` view: its columns, the mask of each, its order and its select."""

from sextant.storage.duckdb.tables.masks import PLAIN
from sextant.storage.duckdb.tables.table import Column, Table, View

# F8 §9.4 (W37): the two ALTERNATE ORDERINGS, which are the only index DuckDB
# over Parquet has.
#
# There are no B-trees here. The levers are sort order and the zone maps that
# come with it: a row group carries the min and max of each column, so a query
# filtering on a column the file is SORTED by can skip whole groups. `call_edges`
# ships caller-major, and traversal needs both directions.
#
# **The skipping buys nothing at today's sizes, and that is stated rather than
# implied.** DuckDB writes one row group per 122,880 rows; `mall-admin`'s
# `call_edges` is 24,591, so every parquet the export writes is a SINGLE group
# and there is nothing to skip — measured, the min/max statistics are identical
# between the two files because each group spans all rows, and a point lookup on
# `callee` costs the same against either. What the second file gives today is a
# second ORDER, which a reader scanning it or a tool merging it can use; the
# group skipping begins at roughly five times the largest corpus here.
#
# **Views, not tables**: the rows are `call_edges`' own and `roots`' own, so a
# second TABLE would be a second copy that could fall out of step. What ships
# is a second PARQUET of the same rows in a different order, which is exactly
# the artifact the zone maps live in. The bundle pays one extra file per view
# for it, and the export ratchet requires every schema object to have an
# export query, so a view added here cannot quietly fail to travel.
#
# The index bundle answers "who calls X" too (F8 §9.3's `callers.ndjson`), and
# these are not that: an NDJSON lookup serves an agent grepping a file, and a
# sorted parquet serves a query engine reading the dataset. Two audiences, two
# artifacts, one set of rows.
SELECT = """
SELECT * FROM call_edges ORDER BY callee, caller, ordinal, target
"""

# In a bundle:
# Ordering is the named query's, which is total where `handler` alone is
# not: one method can be both a request target and a clock target, and one
# handler can serve three addresses.
# F8 §9.4 (W37). The alternate orderings. Their masking is their base table's, applied
# again here rather than referenced: `roots.path` is an address, and a second file of
# the same rows that skipped the mask would be the leak the index bundle just had.
TABLE = Table(
    name="call_edges_by_callee",
    columns=(
        Column("caller", "VARCHAR", PLAIN),
        Column("ordinal", "INTEGER", PLAIN),
        Column("invoke_kind", "VARCHAR", PLAIN),
        Column("target", "VARCHAR", PLAIN),
        Column("callee", "VARCHAR", PLAIN),
        Column("result", "INTEGER", PLAIN),
        Column("resolution", "VARCHAR", PLAIN),
        Column("evidence", "VARCHAR", PLAIN),
        Column("terminal_kind", "VARCHAR", PLAIN),
        Column("target_kind", "VARCHAR", PLAIN),
    ),
    order=("callee", "caller", "ordinal", "target"),
    form=View(SELECT),
    derivations={},
)
