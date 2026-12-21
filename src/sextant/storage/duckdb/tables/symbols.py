"""The `symbols` view: its columns, the mask of each, its order and its select."""

from sextant.storage.duckdb.tables.masks import PLAIN
from sextant.storage.duckdb.tables.table import Column, FactView, Table

# Multi-release selection is APPLIED here, not merely computed (W3c). Tagging
# alone left labelled duplicates; this is where a losing copy stops
# contributing rows, which is the difference between G-62 fixed and G-62
# renamed.
SELECT = """
-- `seq` is the load order of the fact within its file, and a fact file is
-- written in declaration order (D00 §7). It is the only ordering that survives
-- into the workspace, and shape_fields.ordinal is declaration order (D01 §5),
-- so it is projected here rather than re-derived from anything the payload
-- happens to carry. A view over a table keeps the base table's rowid.
--
-- That rowid follows the order the loader read the lines in is **tested
-- behaviour, not a documented contract** — measured on this engine at 300k
-- rows across 8 files with 10 threads, where the bulk read preserved each
-- file's line order. An engine upgrade is the moment to re-verify it: if it
-- ever stops holding, `ordinal` stops being declaration order and every
-- content hash moves with it (NFR-1).
SELECT rowid                        AS seq,
       document_id,
       payload ->> 'symbol'         AS symbol,
       payload ->> 'construct_kind' AS construct_kind,
       payload ->> 'enclosing'      AS enclosing,
       -- W4b: JVMS 4.7.28's `NestHost` — the TOP-LEVEL type whose nest this one
       -- belongs to. The extractor has emitted it since W7 and the fact model has
       -- carried it since; it was never projected, so nothing downstream could
       -- read it and three engines went on deriving the same answer by splitting
       -- a binary name on `$`. A class file that states its nest host is telling
       -- us; a split is guessing, and guesses right until a name contains a `$`
       -- that is not nesting.
       payload ->> 'nest_host'      AS nest_host,
       payload ->  'signature'      AS signature,
       -- D00 §5, `Visibility`'s four members (`G-73`): `public`, `protected`,
       -- `package` or `private`, as the declaring language sees it. Carried on
       -- every symbol fact and, until 2I's class-gate member rule, read by
       -- nothing — a rule that derives a class's EXPOSED members is the first
       -- thing that has to tell one from a member nobody can call.
       payload ->> 'visibility'     AS visibility,
       -- Declaration modifiers (D00 §5): what only the declaring language can
       -- say about whether a field reaches a payload at all. Absent on every
       -- other construct, and on a fact from a scanner that does not report
       -- them, so each reader supplies its own default rather than this view
       -- inventing one for constructs the modifier means nothing for.
       payload ->  'modifiers'      AS modifiers,
       -- JVMS 4.7.12 `LineNumberTable`, read by F1 and until W35 reachable only
       -- by parsing a payload. The extent of the CODE, not of the declaration:
       -- the first line is the body's first statement, so annotations and the
       -- signature sit above it.
       --
       -- **0 means the class file states none, which for a TYPE or a FIELD is
       -- always.** Neither carries a `LineNumberTable` — only a method body
       -- does — so `line_start = 0` on a class is not a gap in the scan, and
       -- subtracting to guess a declaration line would be a claim about
       -- formatting. Measured on `mall-admin`: 20,961 of 22,059 methods and
       -- 818 of 818 constructors carry one; every one of 509 classes, 132
       -- interfaces and 2,000 fields reads 0.
       coalesce((payload ->> 'line_start')::INTEGER, 0) AS line_start,
       coalesce((payload ->> 'line_end')::INTEGER, 0)   AS line_end
FROM raw_facts WHERE kind = 'symbol'
  AND document_id IN (SELECT document_id FROM selected_documents)
"""

TABLE = Table(
    name="symbols",
    columns=(
        Column("seq", "BIGINT", PLAIN),
        Column("document_id", "VARCHAR", PLAIN),
        Column("symbol", "VARCHAR", PLAIN),
        Column("construct_kind", "VARCHAR", PLAIN),
        Column("enclosing", "VARCHAR", PLAIN),
        Column("nest_host", "VARCHAR", PLAIN),
        Column("signature", "JSON", PLAIN),
        Column("visibility", "VARCHAR", PLAIN),
        Column("modifiers", "JSON", PLAIN),
        Column("line_start", "INTEGER", PLAIN),
        Column("line_end", "INTEGER", PLAIN),
    ),
    # Stub overloads share one symbol, so `seq`, their order in the file, closes the tie (OI-633).
    order=("symbol", "seq"),
    form=FactView(SELECT),
    derivations={},
)
