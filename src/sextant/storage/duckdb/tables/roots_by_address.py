"""The `roots_by_address` view: its columns, the mask of each, its order and its select."""

from sextant.storage.duckdb.tables.masks import PLAIN, carried
from sextant.storage.duckdb.tables.table import Column, Table, View

# `roots` addressable by the WIRE ADDRESS rather than by the handler, which is
# the order the table itself ships in. A person names a route and a query
# engine filtering on `path` against a handler-sorted file reads every row.
SELECT = """
SELECT * FROM roots ORDER BY protocol, method, path, handler, root_kind
"""

# In a bundle:
# Ordering is the named query's, which is total where `handler` alone is
# not: one method can be both a request target and a clock target, and one
# handler can serve three addresses.
# F8 §9.4 (W37). The alternate orderings. Their masking is their base table's, applied
# again here rather than referenced: `roots.path` is an address, and a second file of
# the same rows that skipped the mask would be the leak the index bundle just had.
TABLE = Table(
    name="roots_by_address",
    columns=(
        Column("handler", "VARCHAR", PLAIN),
        Column("root_kind", "VARCHAR", PLAIN),
        Column("protocol", "VARCHAR", PLAIN),
        Column("method", "VARCHAR", PLAIN),
        Column("path", "VARCHAR", carried("roots", "path")),
        Column("method_kind", "VARCHAR", PLAIN),
        Column("path_kind", "VARCHAR", PLAIN),
    ),
    order=("protocol", "method", "path", "handler", "root_kind", "method_kind", "path_kind"),
    form=View(SELECT),
    derivations={},
)
