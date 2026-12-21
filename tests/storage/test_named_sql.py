"""The rows a named query answers with: what they hold, and what equal parts share."""

import copy
import json
import sys
from pathlib import Path

import duckdb
import pytest

from fixture_build import FIXTURES, compile_fixture
from sextant import api
from sextant.storage.duckdb import named_sql
from sextant.storage.duckdb.workspace import DuckDbWorkspace


@pytest.fixture
def workspace(analyzed_workspace_copy: Path) -> DuckDbWorkspace:
    (database,) = analyzed_workspace_copy.glob("*.duckdb")
    return DuckDbWorkspace(database)


def test_rows_of_one_query_share_their_keys(workspace: DuckDbWorkspace):
    rows = workspace.query("call_sites")
    assert len(rows) > 2
    own_keys = sys.getsizeof(dict(list(rows[0].items())))
    for row in rows:
        assert type(row) is dict
        assert list(row) == list(rows[0])
        assert sys.getsizeof(row) < own_keys / 2


def test_equal_texts_are_one_object(workspace: DuckDbWorkspace):
    texts: dict[object, set[int]] = {}
    for name in ("call_sites", "method_declarations"):
        for row in workspace.query(name):
            for value in row.values():
                if type(value) is str:
                    texts.setdefault(value, set()).add(id(value))
    assert len(texts) > 100
    assert {text for text, objects in texts.items() if len(objects) > 1} == set()


def test_equal_decoded_columns_are_one_object(workspace: DuckDbWorkspace):
    objects: dict[str, set[int]] = {}
    for row in workspace.query("call_sites"):
        if row["arguments"] is not None:
            objects.setdefault(json.dumps(row["arguments"]), set()).add(id(row["arguments"]))
    assert len(objects) > 1
    assert all(len(same) == 1 for same in objects.values())


def test_decoded_columns_of_one_query_share_their_keys(workspace: DuckDbWorkspace):
    """A decoded argument has eight keys, and each held its own copy of them (178MB on Home
    Assistant)."""
    keys: dict[str, set[int]] = {}
    for row in workspace.query("call_sites"):
        for argument in row["arguments"] or []:  # type: ignore[attr-defined]
            for key in argument:
                keys.setdefault(key, set()).add(id(key))
    assert len(keys) > 3
    assert {key for key, objects in keys.items() if len(objects) > 1} == set()


def test_the_rows_are_what_they_were(workspace: DuckDbWorkspace):
    compared = 0
    for name, sql in named_sql.NAMED_QUERIES.items():
        if "?" in sql or "$" in sql:
            continue
        try:
            cursor = workspace._connection.execute(sql)
        except duckdb.CatalogException:
            continue  # a table of the run alone, or of several modules' workspaces
        columns = [column[0] for column in cursor.description]
        expected = [dict(zip(columns, row)) for row in cursor.fetchall()]
        for column in named_sql._DECODED_COLUMNS.get(name, ()):
            for row in expected:
                row[column] = None if row[column] is None else json.loads(str(row[column]))
        rows = named_sql.run_named(workspace._connection, name, {})
        assert rows == expected, name
        assert [list(row) for row in rows] == [list(row) for row in expected], name
        compared += bool(rows)
    assert compared > 30


@pytest.mark.parametrize("fixture", ["orders-service", "orders-fastapi"])
def test_no_reader_writes_into_a_shared_value(
    fixture: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, orders_fastapi_env: Path
):
    """Two rows with one text hold one decoded object, and every reader of a fact query is
    handed the same rows: a reader that wrote into one would change what the others read."""
    if fixture == "orders-service":
        compile_fixture(FIXTURES / fixture)
    query = DuckDbWorkspace.query
    handed: dict[int, tuple[object, object]] = {}

    def kept(self: DuckDbWorkspace, name: str, **params: object) -> list[dict[str, object]]:
        rows = query(self, name, **params)
        if name in self._fact_only and id(rows) not in handed:
            handed[id(rows)] = (rows, copy.deepcopy(rows))
        return rows

    monkeypatch.setattr(DuckDbWorkspace, "query", kept)
    api.analyze(FIXTURES / fixture, options=api.AnalyzeOptions(workspace_dir=tmp_path / "w"))
    assert len(handed) > 20
    assert all(rows == before for rows, before in handed.values())
