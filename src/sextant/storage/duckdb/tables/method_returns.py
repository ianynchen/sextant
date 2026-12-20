"""The `method_returns` view: its columns, the mask of each, its order and its select."""

from sextant.storage.duckdb.tables.masks import GRAMMAR, PLAIN
from sextant.storage.duckdb.tables.table import Column, FactView, Table

# Multi-release selection is APPLIED here, not merely computed (W3c). Tagging
# alone left labelled duplicates; this is where a losing copy stops
# contributing rows, which is the difference between G-62 fixed and G-62
# renamed.
SELECT = """
-- D00 §5's method_return (capability 9.18): what a method hands back, one row
-- per return instruction. `value` stays JSON rather than being flattened to a
-- value id, because it is an entry of the argument grammar and the whole point
-- of that shape is that a void return's SQL NULL (`->` on an explicit JSON
-- null, which DuckDB gives as the JSON scalar 'null', is distinguished by the
-- reader) says something a `{"kind":"unresolved"}` does not.
-- A generator's `yield` (`yielded`, plan 2026-11-08 N10) is no return: a call of the
-- method hands back the generator object, the method's own return beside it. Its value is
-- read by the one reader that asks what a generator yields (`method_yields`).
SELECT document_id,
       payload ->> 'method'                    AS method,
       (payload ->> 'ordinal')::INTEGER        AS ordinal,
       payload ->  'value'                     AS value,
       -- D00 §5 (fact schema 24, OI-532): the tests the return runs under within
       -- its own body, as `call_sites.guards`; NULL where under none and on the JVM.
       payload ->> 'guards'                    AS guards
FROM raw_facts WHERE kind = 'method_return'
  AND NOT coalesce((payload ->> 'yielded')::BOOLEAN, false)
  AND document_id IN (SELECT document_id FROM selected_documents)
"""

# D00 §5's `method_return` (capability 9.18): what each method hands back,
# one row per return instruction. 2Q's `G3` — cross-method return
# propagation — is its consumer, and the first one: OI-15 recorded the
# gap between the fact shipping and a reader existing, and this query is
# half of closing it.
#
# `value` stays JSON and is parsed by the caller, exactly as
# `call_sites.arguments` is: it is an entry of D00 §5's argument grammar,
# and a void return's explicit JSON `null` says something a
# `{"kind":"unresolved"}` does not. Ordered by `method, ordinal` so a
# method with two `return` statements reads its two answers in
# instruction order, twice (NFR-1) — the same total ordering
# `call_sites` takes for the same reason.
READ = "SELECT method, ordinal, value, guards FROM method_returns ORDER BY method, ordinal"

TABLE = Table(
    name="method_returns",
    columns=(
        Column("document_id", "VARCHAR", PLAIN),
        Column("method", "VARCHAR", PLAIN),
        Column("ordinal", "INTEGER", PLAIN),
        Column("value", "JSON", GRAMMAR),
        Column("guards", "VARCHAR", GRAMMAR),
    ),
    order=("document_id", "method", "ordinal"),
    read=READ,
    form=FactView(SELECT),
    derivations={},
)
