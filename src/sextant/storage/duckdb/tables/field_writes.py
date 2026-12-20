"""The `field_writes` view: its columns, the mask of each, its order and its select."""

from sextant.storage.duckdb.tables.masks import GRAMMAR, PLAIN
from sextant.storage.duckdb.tables.table import Column, FactView, Table

# Multi-release selection is APPLIED here, not merely computed (W3c). Tagging
# alone left labelled duplicates; this is where a losing copy stops
# contributing rows, which is the difference between G-62 fixed and G-62
# renamed.
SELECT = """
-- D00 §5's field_write: an instance method assigning parameter N straight to
-- field F, direct traces only, with `written_by` naming the method that did it.
-- Two consumers: the field resolution ladder (2F) and — since 2026-10-18 — the
-- walk's sixth edge, `written_by` in `value_edges.sql`.
--
-- `written_by` is NULL for a fact written before the extractor carried it, and
-- for a hand-authored or third-party fact file that omits it. The edge skips
-- such a row (a write whose method nobody named cannot be crossed); the 2F
-- ladder never read it and is unaffected.
SELECT document_id,
       payload ->> 'field'                     AS field,
       (payload ->> 'from_parameter')::INTEGER AS from_parameter,
       -- The CONSTANT a field was written from, as an argument-grammar entry (`OI-138`
       -- cause 2), or since 2026-10-26 the CALL whose result it was written from
       -- (`unresolved` with a `source` in the writer's frame). NULL for a write from a
       -- parameter, and exactly one of the two is ever set. Kept as JSON text rather
       -- than split into kind and value: it is the same grammar `call_sites.arguments`
       -- carries, and the walk reads it with the same reader, so a second spelling here
       -- would be a second thing to keep in step.
       payload -> 'value'                      AS value,
       payload ->> 'written_by'                AS written_by,
       -- D00 §5 (fact schema 23, OI-508, OI-509): the undecided tests the write runs under
       -- within its own body, as `call_sites.guards`; NULL where under none and on the JVM.
       payload ->> 'guards'                    AS guards,
       -- D00 §5 (fact schema 25, ruling R10 of 2026-11-25): a star import of the name's module
       -- can replace the name; NULL where none can and on the JVM.
       (payload ->> 'replaceable')::BOOLEAN    AS replaceable
FROM raw_facts WHERE kind = 'field_write'
  AND document_id IN (SELECT document_id FROM selected_documents)
"""

TABLE = Table(
    name="field_writes",
    columns=(
        Column("document_id", "VARCHAR", PLAIN),
        Column("field", "VARCHAR", PLAIN),
        Column("from_parameter", "INTEGER", PLAIN),
        Column("value", "JSON", GRAMMAR),
        Column("written_by", "VARCHAR", PLAIN),
        Column("guards", "VARCHAR", GRAMMAR),
        Column("replaceable", "BOOLEAN", PLAIN),
    ),
    order=(
        "document_id",
        "field",
        "from_parameter NULLS LAST",
        "value::VARCHAR",
        "written_by",
        "guards",
    ),
    form=FactView(SELECT),
    derivations={},
)
