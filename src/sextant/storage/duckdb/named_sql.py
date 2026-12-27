"""Runs a named query on a DuckDB connection."""

import json
from collections.abc import Mapping

import duckdb

from sextant.domain.json_texts import decoded
from sextant.storage.duckdb.derived_queries import DERIVED_QUERIES
from sextant.storage.duckdb.fact_queries import FACT_QUERIES
from sextant.storage.duckdb.tables import SCHEMA

# The tables' own reads last: a table's name is its read (`Table.ordered_read`).
NAMED_QUERIES = {**FACT_QUERIES, **DERIVED_QUERIES, **SCHEMA.reads}


# JSON columns a named query hands over DECODED — Python objects, not the JSON text
# DuckDB returns for a JSON column — decoded once, when the rows are first read, and
# shared through `_fact_reads` from then on. Only where a measurement puts the parse
# above everything else: `method_declarations`' two columns were parsed by every
# annotation-driven catalog in turn — 2.6 million `json.loads` calls on `mall-admin`,
# the profiler's single largest row, for 22,059 rows whose text never changed — and
# `call_sites.arguments` was the next million, every call-reading engine decoding all
# 24,815 sites for itself. Every other JSON column stays text, exactly as its readers
# expect it; a query joins this map when a profile says its parse is the cost, and its
# readers stop decoding it the same day. The decoded objects are shared like the rows:
# read, never written into.
_DECODED_COLUMNS = {
    "method_declarations": ("signature", "modifiers"),
    "call_sites": ("arguments", "receiver_value", "narrowed_exact"),
}


_JSON = duckdb.sqltype("JSON")


def bound(params: dict[str, object]) -> dict[str, object]:
    """The parameters as they are handed to DuckDB: a list, tuple or dict travels as
    ONE JSON value, everything else as itself.

    A statement's `$rows::STRUCT(...)[]` or `$names::VARCHAR[]` cast reads the same
    either way — DuckDB casts JSON to the declared type as it casts a Python list to
    it, checked value for value against the Python route (quotes, backslashes,
    non-ASCII text, NULLs, empty lists, numbers into VARCHAR) — with one case where the
    two routes answer DIFFERENTLY rather than fail: a dict or list placed in a VARCHAR
    struct field, which the Python route writes in DuckDB's own literal spelling
    (`{'k': [1, v]}`) and this route as JSON (`{"k":[1,"v"]}`). No production builder
    hands a bare dict or list to a VARCHAR field — every such value is JSON text already
    (`rules/effective_uses.py`'s synthetic `args` and `derived_resource`'s `candidates`
    are `json.dumps`'d; `return_flow.py`'s `value` is `method_returns.value` carried
    through as the text it was read as), so the column holds the same text either way. The cost is not the same. Handed a Python list, the DuckDB client converts it one element at a time and,
    for each element, tries to `import pandas` to ask whether the element is a DataFrame;
    with pandas not installed the failed import is retried every time (nothing caches
    it: `PythonImportCacheItem::LoadModule` in duckdb-python sets the item to null and
    the next call loads again), and each retry walks `sys.path`. Measured on
    `mall-admin`: `call_edges_insert` handed 24,591 rows of ten columns and spent 8.9s in
    the statement, 459,034 of those import attempts; the same rows as one JSON value take
    60ms. Across a whole analyze the named derivations went from 18.3s to 1.8s of 53.7s
    (`return_flows_insert` 3.8s to 0.1s, `method_resolution_insert` 2.7s to 0.02s). That
    holds as long as the client behaves this way with pandas absent; with pandas
    installed the per-element route is merely slow (1.5s for those rows) rather than
    pathological, and this is still the faster one.

    The value is typed `JSON` so the statement's own cast is JSON-to-type: bound as plain
    text the cast would be VARCHAR-to-type, which reads DuckDB's own literal syntax and
    mangles a backslash-u escape. The JSON-to-STRUCT cast is strict about keys — a row
    missing a column the struct declares is an error rather than a NULL — and `derive`
    says what it does about that. That strictness, `duckdb.sqltype` and `duckdb.Value`
    were checked on duckdb 1.5.5 (`uv.lock`'s pin); `pyproject.toml` admits `>=1.1`,
    and on a release whose cast is looser the retry in `derive` is what still gives the
    Python route's answer.
    """
    return {
        name: (
            duckdb.Value(json.dumps(value), _JSON)
            if isinstance(value, (list, tuple, dict))
            else value
        )
        for name, value in params.items()
    }


# Rows taken from DuckDB at a time: the tuples of one slice are free before the next is read.
_FETCHED_ROWS = 10_000


def run_named(
    connection: duckdb.DuckDBPyConnection,
    name: str,
    params: dict[str, object],
    queries: Mapping[str, str] = NAMED_QUERIES,
    texts: dict[str, str] | None = None,
) -> list[dict[str, object]]:
    """The rows of `name`, each a `dict` in the query's column order.

    Equal texts are one `str`, across every result read with one `texts`, and equal texts of a
    decoded column are one decoded object (`decoded`): a symbol stands in thousands of rows. Home
    Assistant's eleven largest results take 1.2GB this way and 2.8GB without it (measured
    2026-12-21).
    """

    class Row:
        """The `__dict__`s of one class's instances share one table of keys, so a row holds its
        values alone: 272 bytes for 25 columns, 832 as a `dict` of its own, and no slower to
        build or to read (measured on 3.12 and 3.14)."""

    cursor = connection.execute(queries[name], list(bound(params).values()) or None)
    columns = [column[0] for column in cursor.description]
    in_json = [columns.index(column) for column in _DECODED_COLUMNS.get(name, ())]
    texts = {} if texts is None else texts
    values: dict[str, object] = {}
    rows: list[dict[str, object]] = []
    while fetched := cursor.fetchmany(_FETCHED_ROWS):
        written = (held[index] for held in fetched for index in in_json if held[index] is not None)
        values.update(decoded(text for text in written if text not in values))
        for held in fetched:
            cells = list(held)
            for index in in_json:
                if held[index] is not None:
                    cells[index] = values[held[index]]
            cells = [texts.setdefault(cell, cell) if type(cell) is str else cell for cell in cells]
            row = Row().__dict__
            row.update(zip(columns, cells))
            rows.append(row)
    return rows


def sql_string(text: str) -> str:
    return "'" + text.replace("'", "''") + "'"
