"""The `raw_facts` table: its columns, the mask of each, its order and how it is written."""

from sextant.storage.duckdb.tables.masks import PAYLOAD, PLAIN
from sextant.storage.duckdb.tables.table import LOADED, Column, Table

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
