"""Every catalog of a run is read before a table is emptied (`passes/declared_catalogs.py`): a
broken file leaves the last resolve's rows as they were, whether or not its engine would run."""

import copy
import re
from collections.abc import Iterator, Mapping
from dataclasses import replace
from pathlib import Path
from typing import Any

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


# The words one list of keys held until each got its owner (`_WIDENED_KEYS` in
# `test_endpoints.py`), with each style that has one and that a shipped catalog writes. A `[]` is
# each entry of a list. Not every word that names a type: `router_type`, `undeclared_steps.owner`,
# `beans[].owner` and `mapping.peer_annotation` never were on that list.
TYPE_NAMES = [
    ("annotation_driven", "type_annotation"),
    ("annotation_driven", "mapping.prefix_annotation"),
    ("annotation_driven", "reply.annotation"),
    ("config_join", "address_from_config.binding.suffix.[].when.implements"),
    ("config_join", "address_from_config.binding.channels.[].annotation"),
    ("derived_resource", "no_repository_bean"),
    ("derived_resource", "resource_annotation"),
    ("derived_resource", "member_annotation"),
    ("error_advice", "handler_annotation"),
    ("error_advice", "status_annotation"),
    ("fluent", "roots.[].owner"),
    ("fluent", "steps.[].owner"),
    ("fluent", "supertype"),
    ("injected_client", "field_annotation"),
    ("interface_implementation", "interface"),
    ("interface_implementation", "registration.owner"),
    ("scheduled_chain", "roots.[].owner"),
    ("scheduled_chain", "steps.[].owner"),
    ("scheduled_work", "annotation"),
    ("scheduled_work", "container"),
    ("single_call", "owner"),
    ("single_call", "methods.[].path_from_argument_type.annotation"),
    ("supertype_dispatch", "supertype"),
]


def _places(holder: Any, path: list[str], label: str = "matches") -> Iterator[tuple[str, Any, str]]:
    """Each place below `holder` that writes the word at `path`: its label, and the table and the
    key that hold it."""
    key, rest = path[0], path[1:]
    if key == "[]":
        for index, entry in enumerate(holder):
            yield from _places(entry, rest, f"{label}.[{index}]")
    elif isinstance(holder, Mapping) and key in holder:
        if rest:
            yield from _places(holder[key], rest, f"{label}.{key}")
        else:
            yield f"{label}.{key}", holder, key


def _read(catalog: Catalog) -> None:
    """The run has no workspace: to read a catalog asks nothing of the facts."""
    declared_catalogs(Resolve(None, [catalog]))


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


@pytest.mark.parametrize(
    ("catalog_id", "needed"),
    [
        ("spring-mvc", "needs `mapping`, or `corroborates` where its one effect is a question"),
        ("spring-kafka", "needs `mapping`, or `corroborates` where its one effect is a question"),
        # What states registrations files no question: they are read from its mapping.
        ("spring-events", "that declares `dispatch` needs `mapping`"),
    ],
)
@pytest.mark.parametrize("unmet", [(), ("not_there",)])
def test_an_annotation_catalog_with_no_mapping_leaves_every_table_of_the_last_run(
    resolved: DuckDbWorkspace,
    fixture_facts: Path,
    shipped: list[Catalog],
    capabilities: set[str],
    catalog_id: str,
    needed: str,
    unmet: tuple[str, ...],
):
    """The word is misspelt, so nothing says what the catalog's annotations mean."""
    original = next(catalog for catalog in shipped if catalog.id == catalog_id)
    matches = {
        ("maping" if word == "mapping" else word): said for word, said in original.matches.items()
    }
    broken = replace(original, id="broken", matches=matches, requires=(*original.requires, *unmet))
    before = _tables(resolved)

    with pytest.raises(CatalogError, match=re.escape(needed)) as refused:
        pipeline.resolve(resolved, fixture_facts, _Catalogs(*shipped, broken), capabilities)

    assert str(original.source) in str(refused.value)
    after = _tables(resolved)
    assert before["endpoints"] and before["open_questions"] and before["roots"]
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


@pytest.mark.parametrize("style, word", TYPE_NAMES)
def test_a_word_that_names_no_type_is_refused_by_its_place(
    shipped: list[Catalog], style: str, word: str
):
    """In every shipped catalog an engine runs, at every place that writes the word."""
    refused = 0
    for original in shipped:
        if original.style != style or (original.dispatch and "key" in original.dispatch):
            continue
        for at in range(len(list(_places(original.matches, word.split("."))))):
            broken = replace(original, matches=copy.deepcopy(original.matches))
            label, holder, key = list(_places(broken.matches, word.split(".")))[at]
            if holder[key] is None:
                continue
            holder[key] = 7
            text = f"{broken.source}: {label} must name a type or a list of them, not int (7)"
            with pytest.raises(CatalogError, match=re.escape(text)):
                _read(broken)
            refused += 1
    assert refused


@pytest.mark.parametrize(
    "catalog_id, word",
    [
        # A chain reads the supertype for a step that states it, and no step here does.
        ("apache-httpclient", "supertype"),
        # No engine of these styles reads them: a pass after the engines does, of any catalog.
        ("aiohttp-server", "type_annotation"),
        ("aiohttp", "type_annotation"),
    ],
)
def test_a_word_the_engine_leaves_unread_is_checked(
    shipped: list[Catalog], catalog_id: str, word: str
):
    original = next(catalog for catalog in shipped if catalog.id == catalog_id)
    assert word not in original.matches
    broken = replace(original, matches={**original.matches, word: 7})

    with pytest.raises(CatalogError, match=f"matches.{word} must name a type or a list of them"):
        _read(broken)


def test_a_word_with_no_value_names_no_type_and_is_no_mistake(shipped: list[Catalog]):
    """`prefix_annotation:` bare says that the catalog has no such annotation."""
    original = next(catalog for catalog in shipped if catalog.id == "jakarta-jws-client")
    assert original.matches["mapping"]["prefix_annotation"] is None

    _read(original)
