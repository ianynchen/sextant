"""What an engine states about itself (`resolve/engines/engine.py`): its style, its turn and
whether its catalogs mint endpoint rows. `ENGINES` lists each engine once and is the one
place the rest of the resolver asks."""

import ast
from collections import Counter
from pathlib import Path

import pytest
from resolving import derive_endpoints, stating

from sextant.application.ports.catalogs import Catalog, CatalogError
from sextant.application.resolve import engines
from sextant.application.resolve.base.run import Resolve
from sextant.application.resolve.engines.engine import CHANNEL_NAMES, LATE, OBSERVED, STAMPS, Engine
from sextant.ingress.catalogs.yaml_source import YamlCatalogSource
from sextant.resources import catalogs_dir
from sextant.storage.duckdb.workspace import DuckDbWorkspace

_ENGINES_DIR = Path(engines.__file__).parent


def _binds_engine(path: Path) -> bool:
    return any(
        isinstance(node, ast.Assign) and ast.unparse(node.targets[0]) == "ENGINE"
        for node in ast.parse(path.read_text(encoding="utf-8")).body
    )


def test_every_engine_module_is_listed_once():
    """A module under `engines/` that states an engine and is missing from `ENGINES` would
    derive nothing, and its catalogs would be refused as broken."""
    stated = [path for path in _ENGINES_DIR.rglob("*.py") if _binds_engine(path)]

    assert len(stated) == len(engines.ENGINES)
    assert sorted(
        path.parent.name if path.name == "engine.py" else path.stem for path in stated
    ) == sorted(one.style for one in engines.ENGINES)
    assert max(Counter(one.style for one in engines.ENGINES).values()) == 1


def test_each_catalog_takes_its_turn():
    """The turns of the shipped catalogs: the channel names before every engine that reads
    them, then what the code states, then what a framework rule or a schema adds, then the
    catalogs that only stamp rows."""
    turns = {}
    for catalog in YamlCatalogSource(catalogs_dir()).load():
        if catalog.style:
            engine = engines.engine_of(catalog.style)
            assert engine is not None
            turns[catalog.source.name] = (catalog.style, engine.turn(catalog))

    late = {"derived_resource", "schema_operations"}
    assert turns["spring-integration.yml"][1] == CHANNEL_NAMES
    assert turns["spring-kafka-media.yml"][1] == STAMPS
    assert turns["spring-cloud-stream.yml"][1] == LATE
    assert {turn for style, turn in turns.values() if style in late} == {LATE}
    assert {turn for style, turn in turns.values() if style not in {*late, "config_join"}} == {
        OBSERVED
    }


def _insert_planted(resolve: Resolve, catalog: Catalog) -> None:
    resolve.workspace.derive(
        "call_endpoints",
        rows=[
            {
                "protocol": catalog.protocol,
                "direction": catalog.direction,
                "method": "GET",
                "path": "/planted",
                "resolution": "resolved",
                "provenance": catalog.id,
            }
        ],
    )


_PLANTED = Engine(style="planted", derive=_insert_planted)


def test_an_engine_defined_in_this_test_runs(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """One module with one constant, and one line in `ENGINES`: nothing else names a style."""
    catalog = Catalog(
        **{
            **vars(stating()),
            "id": "planted",
            "style": "planted",
            "protocol": "http",
            "direction": "inbound",
        }
    )
    workspace = DuckDbWorkspace(tmp_path / "w.duckdb")
    with pytest.raises(CatalogError, match="has no engine"):
        derive_endpoints(workspace, [catalog], set())

    monkeypatch.setattr(engines, "ENGINES", (*engines.ENGINES, _PLANTED))

    assert derive_endpoints(workspace, [catalog], set()) == []
    assert [row["path"] for row in workspace.query("endpoints")] == ["/planted"]
