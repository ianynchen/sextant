"""What a pass states about itself (`resolve/base/run.py`): the tables it needs empty and the
passes it follows. `PASSES` lists each pass once, in the order they run, and the runner asks
nothing else."""

import ast
from collections.abc import Sequence
from dataclasses import fields, replace
from pathlib import Path

import pytest

from sextant.application import resolve as resolver
from sextant.application.resolve.base.run import After, Outcome, Pass, Resolve
from sextant.application.resolve.passes import pipeline
from sextant.ingress.catalogs.yaml_source import YamlCatalogSource
from sextant.ingress.extract.jvm.scanner import AsmScanner
from sextant.resources import catalogs_dir, extractor_jar
from sextant.storage.duckdb.workspace import DuckDbWorkspace

# What a resolve does not write: the facts, and what the stages around it keep.
_NOT_DERIVED = {"raw_facts", "scan_reuse", "resolve_stamp", "participants", "links"}


def _derived_tables(workspace: DuckDbWorkspace) -> list[str]:
    return [
        name
        for (name,) in workspace._connection.execute(
            "SELECT table_name FROM information_schema.tables "
            "WHERE table_type = 'BASE TABLE' AND table_schema = 'main' ORDER BY table_name"
        ).fetchall()
        if name not in _NOT_DERIVED and not name.startswith("fact_")
    ]


def _rows(workspace: DuckDbWorkspace) -> dict[str, list[str]]:
    return {
        table: sorted(
            repr(row) for row in workspace._connection.execute(f"SELECT * FROM {table}").fetchall()
        )
        for table in _derived_tables(workspace)
    }


def _plant_an_old_row(workspace: DuckDbWorkspace, table: str) -> None:
    """One row no analysis writes: `old` in every text column, and in a `row_id` the id of an
    endpoint that is there, since a row of no endpoint goes with the endpoint."""
    planted = {
        name: "'old'" if kind == "VARCHAR" else "(SELECT min(row_id) FROM endpoints)"
        for name, kind in workspace._connection.execute(
            "SELECT column_name, data_type FROM information_schema.columns WHERE table_name = ?",
            [table],
        ).fetchall()
        if kind == "VARCHAR" or (name == "row_id" and table != "endpoints")
    }
    columns, values = ", ".join(f'"{name}"' for name in planted), ", ".join(planted.values())
    workspace._connection.execute(f"INSERT INTO {table} ({columns}) VALUES ({values})")


def test_a_second_resolve_of_one_workspace_gives_the_same_tables(
    tmp_path: Path, fixture_facts: Path
):
    """Every derived table is the last resolve's alone. An old row is planted in each one
    before the second resolve, so a table nothing empties is found whatever its insert does
    with a row that is there already (OI-620)."""
    workspace = DuckDbWorkspace(tmp_path / "ws.duckdb")
    catalogs = YamlCatalogSource(catalogs_dir())
    capabilities = set(AsmScanner(extractor_jar()).capabilities())
    try:
        pipeline.resolve(workspace, fixture_facts, catalogs, capabilities)
        first = _rows(workspace)
        for table in first:
            _plant_an_old_row(workspace, table)
        pipeline.resolve(workspace, fixture_facts, catalogs, capabilities)
        second = _rows(workspace)
    finally:
        workspace.close()

    assert first["endpoints"] and first["call_edges"] and first["roots"]
    assert {table: len(rows) for table, rows in second.items() if rows != first[table]} == {}


def test_no_pass_empties_what_an_earlier_pass_wrote(
    tmp_path: Path, fixture_facts: Path, monkeypatch: pytest.MonkeyPatch
):
    """In a new workspace every table is empty already, so to empty none gives the same rows.
    A table stated by its second writer would lose the first one's, on every resolve alike."""
    catalogs = YamlCatalogSource(catalogs_dir())
    capabilities = set(AsmScanner(extractor_jar()).capabilities())

    def resolved(name: str) -> dict[str, list[str]]:
        workspace = DuckDbWorkspace(tmp_path / name)
        # These two are temporary, so a new workspace does not have them yet: the reset makes
        # them.
        for table in ("route_requirements", "channel_bindings"):
            workspace.derive(f"{table}_reset")
        try:
            pipeline.resolve(workspace, fixture_facts, catalogs, capabilities)
            return _rows(workspace)
        finally:
            workspace.close()

    emptied = resolved("emptied.duckdb")
    monkeypatch.setattr(
        pipeline, "PASSES", tuple(replace(one, empties=()) for one in pipeline.PASSES)
    )
    kept = resolved("kept.duckdb")

    assert emptied["open_questions"] and emptied["roots"] and emptied["endpoint_metadata"]
    assert {table: len(rows) for table, rows in emptied.items() if rows != kept[table]} == {}


@pytest.mark.pins("dispatch-hops.ONE-reset-before-both-writers")
def test_a_resolve_leaves_no_row_it_did_not_write(tmp_path: Path):
    """The same rule with nothing to write: over no fact at all, every table ends empty. It
    needs no compiled fixture, so `scripts/guard_check.py` can run it."""
    facts = tmp_path / "facts"
    facts.mkdir()
    (facts / "none.jsonl").write_text("", encoding="utf-8")
    workspace = DuckDbWorkspace(tmp_path / "ws.duckdb")
    try:
        for table in _derived_tables(workspace):
            _plant_an_old_row(workspace, table)
        planted = _rows(workspace)
        pipeline.resolve(workspace, facts, YamlCatalogSource(catalogs_dir()), {"call_site"})
        left = _rows(workspace)
    finally:
        workspace.close()

    assert len(planted) > 20 and all(planted.values())
    assert [table for table, rows in left.items() if rows] == []


def _passes_bound_in(path: Path) -> list[str]:
    """The names of the passes a module states, read from its source."""
    return [
        str(ast.literal_eval(node.value.args[0]))
        for node in ast.parse(path.read_text(encoding="utf-8")).body
        if isinstance(node, ast.Assign)
        and isinstance(node.value, ast.Call)
        and ast.unparse(node.value.func) == "Pass"
    ]


def test_every_pass_is_listed_once():
    """A pass that a module states and `PASSES` leaves out would never run, and nothing else
    would say so."""
    root = Path(resolver.__file__).parent
    stated = [name for path in root.rglob("*.py") for name in _passes_bound_in(path)]

    assert len(stated) > 20
    assert sorted(stated) == sorted(one.name for one in pipeline.PASSES)


def _out_of_order(listed: Sequence[Pass]) -> list[tuple[str, str]]:
    """(a pass, a pass it must follow) wherever the second does not stand before the first."""
    before: set[str] = set()
    found = []
    for one in listed:
        found += [(one.name, after.name) for after in one.after if after.name not in before]
        before.add(one.name)
    return found


def test_every_pass_follows_what_it_states():
    edges = Pass("edges", lambda run: None)
    binding = Pass("binding", lambda run: None, after=(After("edges", "it reads them"),))

    assert _out_of_order([binding, edges]) == [("binding", "edges")]
    assert _out_of_order([binding]) == [("binding", "edges")]
    assert _out_of_order([edges, binding]) == []
    assert _out_of_order(pipeline.PASSES) == []


def test_a_pass_defined_in_this_test_runs(
    tmp_path: Path, fixture_facts: Path, monkeypatch: pytest.MonkeyPatch
):
    """A pass is added by stating it and listing it: the runner empties its tables, runs it
    once at its place, and reports what it found. This one stands before the engines and
    empties a table it finds full."""
    seen: list[tuple[int, int]] = []

    def planted(run: Resolve) -> Outcome:
        rows = len(run.workspace.query("open_questions"))
        seen.append((rows, len(run.workspace.query("endpoints"))))
        return Outcome(unexpanded_types=("acme/Planted",))

    one = Pass("planted", planted, empties=("open_questions",))
    place = [stated.name for stated in pipeline.PASSES].index("derive_endpoints")
    monkeypatch.setattr(
        pipeline, "PASSES", (*pipeline.PASSES[:place], one, *pipeline.PASSES[place:])
    )
    workspace = DuckDbWorkspace(tmp_path / "ws.duckdb")
    _plant_an_old_row(workspace, "open_questions")
    catalogs = YamlCatalogSource(catalogs_dir())
    try:
        report = pipeline.resolve(
            workspace, fixture_facts, catalogs, set(AsmScanner(extractor_jar()).capabilities())
        )
    finally:
        workspace.close()

    assert seen == [(0, 0)]
    assert report.endpoint_count > 0
    assert "acme/Planted" in report.unexpanded_types


def test_the_report_counts_the_endpoints_and_holds_no_row(tmp_path: Path, fixture_facts: Path):
    """Rows are the workspace's. A section of the document, `metadata.json` and the index each
    state the tables they read, so a new table changes no field of the report (SEXTANT-603)."""
    workspace = DuckDbWorkspace(tmp_path / "ws.duckdb")
    try:
        report = pipeline.resolve(
            workspace,
            fixture_facts,
            YamlCatalogSource(catalogs_dir()),
            set(AsmScanner(extractor_jar()).capabilities()),
        )
        endpoints = len(workspace.query("endpoints"))
    finally:
        workspace.close()

    assert report.endpoint_count == endpoints > 0
    held = {one.name: getattr(report, one.name) for one in fields(report)}
    assert [
        name
        for name, value in held.items()
        if isinstance(value, list) and any(isinstance(item, dict) for item in value)
    ] == []
