"""The `annotations` view: its columns, the mask of each, its order and its select."""

from sextant.storage.duckdb.tables.masks import GRAMMAR, PLAIN
from sextant.storage.duckdb.tables.table import Column, FactView, Table

# Multi-release selection is APPLIED here, not merely computed (W3c). Tagging
# alone left labelled duplicates; this is where a losing copy stops
# contributing rows, which is the difference between G-62 fixed and G-62
# renamed.
SELECT = """
SELECT document_id,
       payload ->> 'target'              AS target,
       payload -> 'use' ->> 'annotation' AS annotation,
       payload -> 'use' ->  'args'       AS args,
       -- Only a type-use annotation carries this at all: NULL for a
       -- declaration annotation, '' for the outermost type, and a deeper path
       -- for an annotation on a type argument (D00 §5a).
       payload ->> 'type_path'           AS type_path,
       payload ->> 'retention'           AS retention
FROM raw_facts WHERE kind = 'annotation'
  AND document_id IN (SELECT document_id FROM selected_documents)
"""

TABLE = Table(
    name="annotations",
    columns=(
        Column("document_id", "VARCHAR", PLAIN),
        Column("target", "VARCHAR", PLAIN),
        Column("annotation", "VARCHAR", PLAIN),
        Column("args", "JSON", GRAMMAR),
        Column("type_path", "VARCHAR", PLAIN),
        Column("retention", "VARCHAR", PLAIN),
    ),
    order=("target", "annotation", "type_path", "args"),
    form=FactView(SELECT),
    derivations={},
)
