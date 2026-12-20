"""The `raw_facts` table: its columns, the mask of each, its order and how it is written."""

from sextant.storage.duckdb.tables.masks import PAYLOAD, PLAIN
from sextant.storage.duckdb.tables.table import LOADED, Column, Table

# In a bundle:
# The fact stream ALSO travels as `facts/<document_id>.parquet`, one file
# per document, which is the shape a reader wanting ONE document's facts
# needs. This is the other shape: the whole table, queryable in a single
# scan beside the derived tables it explains. Same rows, same mask, same
# `PAYLOAD` map — `export_facts` and this cannot disagree,
# because there is one map and one redactor behind both.
#
# `rowid` is the order the facts were loaded in, which is the order the
# fact files declare them in (D00 §7) — the same ordering `export_facts`
# already ships on, reused rather than invented.
TABLE = Table(
    name="raw_facts",
    columns=(
        Column("kind", "TEXT", PLAIN),
        Column("document_id", "TEXT", PLAIN),
        Column("payload", "JSON", PAYLOAD),
    ),
    order=("rowid",),
    form=LOADED,
    derivations={},
)
