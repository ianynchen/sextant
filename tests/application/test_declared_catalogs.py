"""Every catalog of a run is read before a table is emptied (`passes/declared_catalogs.py`): a
broken file leaves the last resolve's rows as they were, whether or not its engine would run."""

from collections.abc import Iterator
from pathlib import Path

import pytest

from sextant.application.ports.catalogs import Catalog, CatalogError, CatalogSource
from sextant.application.resolve.base.run import Resolve
from sextant.application.resolve.passes import pipeline
from sextant.application.resolve.passes.declared_catalogs import declared_catalogs
from sextant.ingress.catalogs.yaml_source import YamlCatalogSource
from sextant.ingress.extract.jvm.scanner import AsmScanner
from sextant.resources import catalogs_dir, extractor_jar
from sextant.storage.duckdb.workspace import DuckDbWorkspace


class _Catalogs(CatalogSource):
    def __init__(self, *catalogs: Catalog) -> None:
        self._catalogs = list(catalogs)

    def load(self) -> list[Catalog]:
        return self._catalogs


def _broken(shipped: list[Catalog], **stated: object) -> Catalog:
    """`spring-kafka.yml` under another id, with a `class_level` outside its closed set."""
    kafka = next(catalog for catalog in shipped if catalog.id == "spring-kafka")
    mapping = {**kafka.matches["mapping"], "class_level": "sideways"}
    return Catalog(
        **{
            **vars(kafka),
            "id": "broken",
            "matches": {**kafka.matches, "mapping": mapping},
            **stated,
        }
    )


def _tables(workspace: DuckDbWorkspace) -> dict[str, list[str]]:
    """Every derived table with its rows, the temporary ones too, which hold what the engines
    write for a later pass. Not the facts: a resolve loads them again before it reads a
    catalog."""
    names = workspace._connection.execute(
        "SELECT table_name FROM duckdb_tables() "
        "WHERE table_name != 'raw_facts' AND NOT starts_with(table_name, 'fact_') "
        "ORDER BY table_name"
    ).fetchall()
    return {
        name: sorted(
            repr(row) for row in workspace._connection.execute(f"SELECT * FROM {name}").fetchall()
        )
        for (name,) in names
    }


@pytest.fixture(scope="module")
def shipped() -> list[Catalog]:
    return YamlCatalogSource(catalogs_dir()).load()


@pytest.fixture(scope="module")
def capabilities() -> set[str]:
    return set(AsmScanner(extractor_jar()).capabilities())


@pytest.fixture(scope="module")
def resolved(
    tmp_path_factory: pytest.TempPathFactory,
    fixture_facts: Path,
    shipped: list[Catalog],
    capabilities: set[str],
) -> Iterator[DuckDbWorkspace]:
    """`orders-service`, resolved once with the shipped catalogs."""
    workspace = DuckDbWorkspace(tmp_path_factory.mktemp("declared") / "ws.duckdb")
    pipeline.resolve(workspace, fixture_facts, _Catalogs(*shipped), capabilities)
    yield workspace
    workspace.close()


def test_a_broken_word_leaves_every_table_of_the_last_run(
    resolved: DuckDbWorkspace, fixture_facts: Path, shipped: list[Catalog], capabilities: set[str]
):
    before = _tables(resolved)

    with pytest.raises(CatalogError, match="`mapping.class_level: 'sideways'` is not one of"):
        pipeline.resolve(
            resolved, fixture_facts, _Catalogs(*shipped, _broken(shipped)), capabilities
        )

    after = _tables(resolved)
    assert before["endpoints"] and before["open_questions"] and before["roots"]
    assert {"route_requirements", "channel_bindings"} <= set(before)
    assert [table for table, rows in before.items() if after.get(table) != rows] == []


def test_a_broken_word_of_a_skipped_catalog_is_refused(
    resolved: DuckDbWorkspace, fixture_facts: Path, shipped: list[Catalog], capabilities: set[str]
):
    """Its capability is missing, so no engine would run it, and the mistake would show only on
    the day the capability arrives."""
    skipped = _broken(shipped, requires=("not_there",))

    with pytest.raises(CatalogError, match="`mapping.class_level: 'sideways'` is not one of"):
        pipeline.resolve(resolved, fixture_facts, _Catalogs(*shipped, skipped), capabilities)


def test_every_shipped_catalog_is_read(shipped: list[Catalog]):
    """The run has no workspace: to read a catalog asks nothing of the facts. `runs` is False
    for the catalogs that state registrations, which the dispatch passes read."""
    declared = declared_catalogs(Resolve(None, shipped))

    assert len(shipped) == 150
    assert len(declared) == 149
    assert [one.catalog for one in declared] == [catalog for catalog in shipped if catalog.style]
    assert all(one.engine.style == one.catalog.style for one in declared)
    assert {one.catalog.id for one in declared if not one.runs} == {
        "akka-actor-handlers",
        "pekko-actor-handlers",
        "cdi-async-events",
        "cdi-events",
        "spring-events",
        "guava-queues",
        "jdk-blocking-queue",
        "kotlinx-channels",
        "kotlinx-flows",
    }
