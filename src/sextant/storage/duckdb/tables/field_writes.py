"""The `field_writes` view: its columns, the mask of each, its order and its select."""

from sextant.storage.duckdb.tables.masks import FIELD_VALUE, GRAMMAR, PLAIN, keyed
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

# D00 §5's field_write: constructors only, direct traces only — the field
# resolution ladder's (2F) second rung, joining a `field`-kind argument's
# symbol back to the parameter it was assigned from. Ordered by `field`
# so a field written by more than one constructor overload reads its
# candidates together, `from_parameter` breaking the tie (NFR-1).
# `value` beside them since 2026-10-18 (`OI-138` cause 2): a write from a CONSTANT
# carries the constant and no parameter, so `from_parameter` is NULL on those rows and
# the ladder's own reader skips them. NULLS LAST keeps the parameter writes — the rung
# that reads this — ahead of the constant ones in the tie-break order (NFR-1).
READ = (
    "SELECT field, from_parameter, value, written_by, guards, replaceable FROM field_writes "
    # `value` is in the key as well: one method can write one field from several
    # constants, and the other three columns are equal on those rows, so without it the
    # order between them is whatever the engine happens to produce (NFR-1).
    "ORDER BY field, from_parameter NULLS LAST, value::VARCHAR, written_by, guards"
)

# In a bundle:
# `value` is an entry of the ARGUMENT grammar — the constant a field was written from —
# so it takes the same `redact_json` pass (`redact_field_value`, which also has the name) `constants.value` and `call_sites.arguments`
# take, by the same join. Exporting it clear while `raw_facts` ships the same literal
# masked would put both spellings in one bundle, which is what review caught here:
# `private String endpoint = "https://alice:s3cr3t@internal.example.com/orders"` reached
# `field_writes.parquet` in the clear while `raw_facts.parquet` carried it masked.
TABLE = Table(
    name="field_writes",
    columns=(
        Column("document_id", "VARCHAR", PLAIN),
        Column("field", "VARCHAR", PLAIN),
        Column("from_parameter", "INTEGER", PLAIN),
        Column("value", "JSON", keyed(FIELD_VALUE, "field")),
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
    read=READ,
    form=FactView(SELECT),
    derivations={},
)
