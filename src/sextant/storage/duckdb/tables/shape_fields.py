"""The `shape_fields` table: its columns, the mask of each, its order and how it is written."""

from sextant.storage.duckdb.tables.masks import PLAIN
from sextant.storage.duckdb.tables.table import STORED, Column, Statement, Table

TABLE = Table(
    name="shape_fields",
    columns=(
        Column("shape_id", "TEXT", PLAIN),
        Column("ordinal", "INTEGER", PLAIN),
        Column("wire_name", "TEXT", PLAIN),
        # The schema's own field number (protobuf) — NULL for a format with none
        # (Avro) and for every bytecode-derived (annotation/reflection) shape,
        # which never carries one at all (2G design §3, Task 5).
        Column("field_number", "INTEGER", PLAIN),
        Column("wire_type", "TEXT", PLAIN),
        Column("wire_format", "TEXT", PLAIN),
        Column("required", "BOOLEAN", PLAIN),
        Column("nullable", "BOOLEAN", PLAIN),
        Column("resolution", "TEXT", PLAIN),
        Column("evidence", "TEXT", PLAIN),
        Column("tags", "JSON", PLAIN),
        # The recursive descriptor {wire_type, wire_format, nullable, shape_id?,
        # item?} for a collection's element (array) or value (map) type — NULL
        # for a scalar field. A single wire_type cannot distinguish
        # List<String> from List<CustomerRef>; without item, DR-5 would match a
        # caller sending an array of strings against a callee expecting an
        # array of records (D01 §3 Contracts).
        Column("item", "JSON", PLAIN),
    ),
    # `ordinal` alone would tie across shapes; `shape_id` first is what makes
    # the ordering total rather than merely stable within one shape (NFR-1).
    order=("shape_id", "ordinal"),
    form=STORED,
    derivations={
        "shape_fields": Statement("derive_shape_fields.sql"),
    },
)
