"""The `resolve_stamp` table: its columns, the mask of each, its order and how it is written."""

from sextant.storage.duckdb.tables.masks import OMITTED
from sextant.storage.duckdb.tables.table import STORED, Column, Reset, Statement, Table

# At most one row: the key of the last resolve that finished, over everything
# it read (the fact files' bytes, the catalogs, Sextant's code and versions,
# the scanner's capabilities, `--shadow`), and the part of its report no table
# holds, as JSON. Emptied before a resolve runs, written after it finishes.
TABLE = Table(
    name="resolve_stamp",
    columns=(
        Column("key", "TEXT", OMITTED),
        Column("report", "TEXT", OMITTED),
    ),
    order=("key",),
    form=STORED,
    derivations={
        # Empties `resolve_stamp` before a resolve runs (OI-325): a resolve that stops part-way
        # leaves tables no stamp vouches for, so the next run resolves again.
        "resolve_stamp_reset": Reset("resolve_stamp"),
        "resolve_stamp_insert": Statement("insert_resolve_stamp.sql"),
    },
)
