"""A table of the workspace owns all of itself: `Table`, `Column`, the masks and `Schema`
(SEXTANT-603, part 7). Each test builds its own small tables, so none depends on the
workspace's."""

import duckdb
import pytest

from sextant.domain.redaction import Redactor
from sextant.storage.duckdb.fact_queries import FACT_QUERIES
from sextant.storage.duckdb.named_sql import bound
from sextant.storage.duckdb.tables import TABLES
from sextant.storage.duckdb.tables.masks import (
    ADDRESS,
    CANDIDATES,
    CONFIG_VALUE,
    OMITTED,
    PLAIN,
    carried,
    keyed,
)
from sextant.storage.duckdb.tables.schema import Schema
from sextant.storage.duckdb.tables.table import (
    STORED,
    TEMPORARY,
    Column,
    Reset,
    Rows,
    Table,
    View,
)
from sextant.storage.duckdb.workspace import DuckDbWorkspace

_SECRET = "https://u:hunter2@h/x"


def _hops() -> Table:
    return Table(
        "hops",
        (
            Column("caller", "TEXT", PLAIN),
            Column("ordinal", "INTEGER", PLAIN),
            Column("path", "TEXT", ADDRESS),
            Column("row_id", "BIGINT", OMITTED),
        ),
        ("caller", "ordinal"),
        STORED,
        {"hops_insert": Rows(), "hops_reset": Reset("hops", "notes")},
    )


def _notes() -> Table:
    return Table(
        "notes",
        (Column("key", "TEXT", PLAIN), Column("value", "TEXT", keyed(CONFIG_VALUE, "key"))),
        ("key", "value"),
        STORED,
        {"notes_insert": Rows()},
    )


def _connection(schema: Schema) -> duckdb.DuckDBPyConnection:
    connection = duckdb.connect()
    connection.execute(schema.create_sql)
    return connection


def _derive(connection, schema: Schema, name: str, **params: object) -> None:
    sql, _ = schema.derivation(name)
    connection.execute(sql, bound(params) or None)


def _exported(connection, schema: Schema, name: str) -> list[tuple]:
    schema.stage(connection, Redactor.from_rules())
    return connection.execute(schema.export(name)).fetchall()


def test_a_table_is_created_filled_and_read_in_its_order():
    schema = Schema((_hops(), _notes()))
    connection = _connection(schema)
    rows = [
        {"caller": "b", "ordinal": 0, "path": "/b", "row_id": 1},
        {"caller": "a", "ordinal": 1, "path": "/a1", "row_id": 2},
        {"caller": "a", "ordinal": 0, "path": "/a0", "row_id": 3},
    ]

    _derive(connection, schema, "hops_insert", rows=rows)

    read = connection.execute(schema.reads["hops"]).fetchall()
    assert read == [("a", 0, "/a0", 3), ("a", 1, "/a1", 2), ("b", 0, "/b", 1)]


def test_a_json_column_travels_as_text_and_is_cast():
    table = Table(
        "flows",
        (Column("caller", "TEXT", PLAIN), Column("value", "JSON", PLAIN)),
        ("caller",),
        STORED,
        {"flows_insert": Rows()},
    )
    schema = Schema((table,))
    connection = _connection(schema)

    _derive(connection, schema, "flows_insert", rows=[{"caller": "a", "value": '{"k": [1]}'}])

    assert connection.execute("SELECT typeof(value), value FROM flows").fetchall() == [
        ("JSON", '{"k": [1]}')
    ]


def test_a_reset_of_two_tables_empties_both():
    schema = Schema((_hops(), _notes()))
    connection = _connection(schema)
    _derive(
        connection,
        schema,
        "hops_insert",
        rows=[{"caller": "a", "ordinal": 0, "path": "/", "row_id": 1}],
    )
    _derive(connection, schema, "notes_insert", rows=[{"key": "k", "value": "v"}])

    _derive(connection, schema, "hops_reset")

    assert connection.execute("SELECT count(*) FROM hops").fetchone() == (0,)
    assert connection.execute("SELECT count(*) FROM notes").fetchone() == (0,)


def test_a_temporary_table_is_made_again_by_its_reset():
    stash = Table(
        "stash",
        (Column("channel", "TEXT", OMITTED),),
        ("channel",),
        TEMPORARY,
        {"stash_reset": Reset("stash"), "stash_insert": Rows()},
    )
    schema = Schema((stash,))
    connection = _connection(schema)
    _derive(connection, schema, "stash_reset")
    _derive(connection, schema, "stash_insert", rows=[{"channel": "c"}])

    _derive(connection, schema, "stash_reset")

    assert connection.execute("SELECT count(*) FROM stash").fetchone() == (0,)
    assert schema.exported == ()


def test_the_export_masks_only_its_masked_columns():
    schema = Schema((_hops(), _notes()))
    connection = _connection(schema)
    _derive(
        connection,
        schema,
        "hops_insert",
        rows=[{"caller": _SECRET, "ordinal": 0, "path": _SECRET, "row_id": 7}],
    )

    exported = _exported(connection, schema, "hops")

    assert exported == [(_SECRET, 0, "https://h/x")]
    assert [table.name for table in schema.exported] == ["hops", "notes"]


def test_a_keyed_mask_joins_on_its_key():
    schema = Schema((_hops(), _notes()))
    connection = _connection(schema)
    _derive(
        connection,
        schema,
        "notes_insert",
        rows=[{"key": "password", "value": "hunter2"}, {"key": "url", "value": "hunter2"}],
    )

    exported = dict(_exported(connection, schema, "notes"))

    assert exported["url"] == "hunter2"
    assert exported["password"] != "hunter2"


def test_a_mask_that_changes_nothing_stages_nothing():
    """A JSON value is staged only where the mask changes it: written again by `json.dumps`
    it would change its spaces, and the bundle would say another text."""
    table = Table(
        "questions",
        (Column("question", "TEXT", PLAIN), Column("candidates", "JSON", CANDIDATES)),
        ("question",),
        STORED,
        {"questions_insert": Rows()},
    )
    schema = Schema((table,))
    connection = _connection(schema)
    text = '[ {"peer" :  "billing"} ]'
    _derive(connection, schema, "questions_insert", rows=[{"question": "q", "candidates": text}])

    exported = _exported(connection, schema, "questions")

    assert connection.execute("SELECT count(*) FROM redacted_candidates").fetchone() == (0,)
    assert exported == [("q", text)]


def test_a_carried_column_takes_the_mask_of_the_column_it_names():
    view = Table(
        "hops_by_path",
        (
            Column("caller", "TEXT", PLAIN),
            Column("ordinal", "INTEGER", PLAIN),
            Column("path", "TEXT", carried("hops", "path")),
        ),
        ("path", "caller"),
        View("SELECT caller, ordinal, path FROM hops"),
        {},
    )
    schema = Schema((_hops(), _notes(), view))
    connection = _connection(schema)
    _derive(
        connection,
        schema,
        "hops_insert",
        rows=[{"caller": "a", "ordinal": 0, "path": _SECRET, "row_id": 1}],
    )

    assert _exported(connection, schema, "hops_by_path") == [("a", 0, "https://h/x")]
    assert schema.staging(ADDRESS) is not None
    assert "hops_by_path" not in str(schema.staging(ADDRESS))


def test_the_schema_refuses_a_name_twice():
    with pytest.raises(ValueError, match="hops"):
        Schema((_hops(), _hops()))
    twice = Table("other", (Column("c", "TEXT", PLAIN),), ("c",), STORED, {"hops_insert": Rows()})
    with pytest.raises(ValueError, match="hops_insert"):
        Schema((_hops(), _notes(), twice))


def test_the_schema_refuses_an_order_term_of_no_column():
    table = Table("t", (Column("c", "TEXT", PLAIN),), ("d NULLS LAST",), STORED, {})
    with pytest.raises(ValueError, match="d NULLS LAST"):
        Schema((table,))


def test_a_carried_column_must_name_a_masked_column():
    view = Table(
        "v",
        (Column("caller", "TEXT", carried("hops", "caller")),),
        ("caller",),
        View("SELECT caller FROM hops"),
        {},
    )
    with pytest.raises(ValueError, match="hops.caller"):
        Schema((_hops(), _notes(), view))


def test_a_column_states_its_mask():
    with pytest.raises(TypeError):
        Column("c", "TEXT")  # type: ignore[call-arg]


def test_an_addition_is_one_place(tmp_path):
    """A table added to the workspace is its module and nothing else: the workspace creates
    it, `derive` fills it, `query` reads it and the bundle carries it with its masks — and no
    file of `src` names it."""
    extra = Table(
        "visits",
        (
            Column("handler", "TEXT", PLAIN),
            Column("path", "TEXT", ADDRESS),
            Column("row_id", "BIGINT", OMITTED),
        ),
        ("handler", "path"),
        STORED,
        {"visits_insert": Rows(), "visits_reset": Reset("visits")},
    )
    workspace = DuckDbWorkspace(tmp_path / "ws.duckdb", tables=(*TABLES, extra))
    workspace.derive("visits_insert", rows=[{"handler": "h", "path": _SECRET, "row_id": 1}])
    assert workspace.query("visits") == [{"handler": "h", "path": _SECRET, "row_id": 1}]
    written = workspace.export_tables(tmp_path / "bundle", Redactor.from_rules())
    assert "visits" in written
    shipped = duckdb.sql(
        f"SELECT * FROM read_parquet('{tmp_path / 'bundle' / 'graph' / 'visits.parquet'}')"
    )
    assert shipped.columns == ["handler", "path"]
    assert shipped.fetchall() == [("h", "https://h/x")]
    workspace.close()


@pytest.mark.parametrize(
    ("name", "last"),
    [("symbols", "seq"), ("bound_receivers", "detail"), ("endpoints", "row_id")],
)
def test_rows_alike_in_all_but_the_last_column_are_exported_in_one_order(name: str, last: str):
    """OI-633: stub overloads share a symbol, two paths of one receiver a reason, two peers of
    one call an address. A tie leaves the bundle's order to the engine's threads."""
    schema = Schema(TABLES)
    table = schema.table(name)
    columns = ", ".join(
        f"{'n' if column.name == last else 'NULL'}::{column.type} AS {column.quoted}"
        for column in table.columns
    )
    read = []
    for written in ("2, 1", "1, 2"):
        connection = duckdb.connect()
        connection.execute(
            f"CREATE TABLE {name} AS SELECT {columns} FROM (SELECT UNNEST([{written}]) AS n)"
        )
        read.append(connection.execute(schema.reads[name]).fetchall())

    assert read[0] == read[1]


def test_the_index_reads_the_overloads_of_a_symbol_in_the_order_of_their_file():
    """OI-633: the index keeps one line per symbol, so a tie here changed the line it says."""
    read = []
    for written in ("2, 1", "1, 2"):
        connection = duckdb.connect()
        connection.execute(
            "CREATE TABLE symbols AS SELECT 'int#__pow__' AS symbol, n AS seq, 'd' AS document_id,"
            " 'method' AS construct_kind, 'int#' AS enclosing, n AS line_start, n AS line_end"
            f" FROM (SELECT UNNEST([{written}]) AS n)"
        )
        read.append(connection.execute(FACT_QUERIES["located_symbols"]).fetchall())

    assert read[0] == read[1]
