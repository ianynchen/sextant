"""The `documents` view: its columns, the mask of each, its order and its select."""

from sextant.storage.duckdb.tables.masks import PLAIN
from sextant.storage.duckdb.tables.table import Column, FactView, Table

SELECT = """
SELECT document_id,
       payload ->> 'relative_path'   AS relative_path,
       payload ->> 'module_id'       AS module_id,
       payload ->> 'language'        AS language,
       payload ->> 'origin_tier'     AS origin_tier,
       -- The library this document was extracted from, as its coordinate, and
       -- NULL for the module's own output (D00 §2). Projected here — and so
       -- carried into the exported `documents` table — because opting a
       -- library in is an ASSERTION the reader makes, and an assertion that is
       -- visible in the rendered document but invisible in the published
       -- bundle would be laundered into module-observed evidence exactly where
       -- it travels furthest from the person who made it.
       payload ->> 'origin'          AS origin,
       -- WHERE this document's class file was read from — the classes directory
       -- itself, not the library coordinate above (D00 §2). Projected for the
       -- index (F8 §9.3, W35): a SIBLING module's sources are under that
       -- sibling's own root, and `origin_entry` is the only thing that says
       -- which sibling. Without it an index built from one module's source
       -- roots placed 157 of `mall-admin`'s 648 documents — every one of its
       -- own and none of the four reactor siblings it scans.
       payload ->> 'origin_entry'    AS origin_entry,
       (payload ->> 'partial')::BOOLEAN AS partial,
       -- D00 §2 (2026-10-21): true on the ONE synthetic document per module that holds
       -- every `type_header` fact. Not a class file this module built, so `coverage`
       -- leaves it out of `documents`; false on every real document, where the key is
       -- absent and `coalesce` says so.
       coalesce((payload ->> 'header_only')::BOOLEAN, false) AS header_only,
       -- Spec 2026-10-21 §3e: on the header-only document, the dependency types this
       -- module names that were in no archive on its classpath; 0 elsewhere.
       coalesce((payload ->> 'type_headers_unlocated')::INTEGER, 0) AS type_headers_unlocated,
       -- JEP 238 (W3): which copy of an overlaid class this document holds, and
       -- the name the JVM knows that class by. Projected so `selected_documents`
       -- below can group copies without re-reading the payload, and so a reader
       -- of the exported table can see that a selection happened at all.
       coalesce(payload ->> 'class_release', 'base') AS class_release,
       coalesce(payload ->> 'class_name', '')       AS class_name
FROM raw_facts WHERE kind = 'document'
"""

TABLE = Table(
    name="documents",
    columns=(
        Column("document_id", "VARCHAR", PLAIN),
        Column("relative_path", "VARCHAR", PLAIN),
        Column("module_id", "VARCHAR", PLAIN),
        Column("language", "VARCHAR", PLAIN),
        Column("origin_tier", "VARCHAR", PLAIN),
        Column("origin", "VARCHAR", PLAIN),
        Column("origin_entry", "VARCHAR", PLAIN),
        Column("partial", "BOOLEAN", PLAIN),
        Column("header_only", "BOOLEAN", PLAIN),
        Column("type_headers_unlocated", "INTEGER", PLAIN),
        Column("class_release", "VARCHAR", PLAIN),
        Column("class_name", "VARCHAR", PLAIN),
    ),
    order=("document_id",),
    form=FactView(SELECT),
    derivations={},
)
