"""Opens a workspace or a bundle for reading only."""

import json
from collections.abc import Callable
from pathlib import Path
from typing import cast

import duckdb

from sextant.application.boundary.source import STAMPS, NotABoundarySource
from sextant.storage.duckdb.named_sql import run_named, sql_string

# The tables the boundary queries read (spec 2026-10-22 §2): the ten a bundle ships as
# `graph/<name>.parquet` and a workspace holds as tables or views of the same name. The set
# the `boundary_*` queries (`derived_queries.py`) name and nothing else, so a read-only open
# creates only what the diff can ask for.
READ_ONLY_TABLES = (
    "documents",
    "endpoint_conditions",
    "endpoint_metadata",
    "endpoints",
    "error_handlers",
    "resolved_config",
    "scheduled_work",
    "shape_fields",
    "shapes",
    "symbols",
)


_WORKSPACE_FILE = "workspace.duckdb"
_LOOKED_FOR = (
    "a workspace (a directory holding workspace.duckdb and metadata.json, usually "
    "<module>/.sextant) or a bundle (a directory holding manifest.json and graph/)"
)


def _json_document(directory: Path, name: str) -> dict[str, object]:
    file = directory / name
    if not file.is_file():
        raise NotABoundarySource(directory, f"{name} is missing")
    return cast(dict[str, object], json.loads(file.read_text(encoding="utf-8")))


def _block(document: dict[str, object], *path: str) -> dict[str, object]:
    for step in path:
        document = cast(dict[str, object], document.get(step) or {})
    return document


def _required(where: Path, document: dict[str, object], *path: str) -> str:
    value = _block(document, *path[:-1]).get(path[-1])
    if value is None:
        raise NotABoundarySource(where, f"its {path[0]} document names no {'.'.join(path)}")
    return str(value)


def _names(document: dict[str, object], key: str) -> list[str]:
    return [str(name) for name in cast(list[object], document.get(key, []))]


class ReadOnlyGraph:
    """A workspace or an exported bundle opened to be read and never changed, behind the
    `GraphReader` port. The named queries run on either unchanged because both are presented
    as views called what the queries call them."""

    def __init__(
        self,
        connection: duckdb.DuckDBPyConnection,
        *,
        module: dict[str, object],
        commit: str,
        producer: dict[str, object],
        environments: list[str],
        is_bundle: bool,
        module_root: Path | None,
    ) -> None:
        self._connection = connection
        self._module = module
        self._commit = commit
        self._producer = producer
        self._environments = environments
        self._is_bundle = is_bundle
        self._module_root = module_root

    @property
    def module(self) -> dict[str, object]:
        return self._module

    @property
    def commit(self) -> str:
        return self._commit

    @property
    def producer(self) -> dict[str, object]:
        return self._producer

    @property
    def environments(self) -> list[str]:
        return self._environments

    @property
    def is_bundle(self) -> bool:
        return self._is_bundle

    @property
    def module_root(self) -> Path | None:
        return self._module_root

    def query(self, name: str, **params: object) -> list[dict[str, object]]:
        return run_named(self._connection, name, params)

    def close(self) -> None:
        self._connection.close()


def _views(connection: duckdb.DuckDBPyConnection, definition: Callable[[str], str]) -> None:
    for table in READ_ONLY_TABLES:
        connection.execute(f"CREATE VIEW {table} AS {definition(table)}")


def open_read_only(path: Path) -> ReadOnlyGraph:
    """`path` is `<module>/.sextant`, `<module>` (whose `.sextant` is used) or a bundle
    directory. Nothing is created, migrated or written: a workspace is attached READ_ONLY
    (which `DuckDbWorkspace.__init__` is not — it runs the schema on every open) and a
    bundle's Parquet is only read. Raises `NotABoundarySource` for anything else."""
    if (path / "manifest.json").is_file():
        return _open_bundle(path)
    for workspace in (path, path / ".sextant"):
        if (workspace / _WORKSPACE_FILE).is_file():
            return _open_workspace(workspace)
    raise NotABoundarySource(path, f"neither is there {_LOOKED_FOR}")


def _open_workspace(workspace: Path) -> ReadOnlyGraph:
    metadata = _json_document(workspace, "metadata.json")
    provenance = _block(metadata, "provenance")
    found: dict[str, object] = {
        "sextant_version": provenance.get("sextant_version"),
        "fact_schema_version": provenance.get("fact_schema_version"),
        "graph_schema_version": metadata.get("schema_version"),
        "boundary_vocabulary_version": metadata.get("boundary_vocabulary_version"),
        "catalog_hash": metadata.get("catalog_hash"),
    }
    _required(workspace, metadata, "module", "id")
    commit = _required(workspace, metadata, "provenance", "commit")
    connection = duckdb.connect()
    try:
        # READ_ONLY is the guarantee: the engine refuses any write.
        connection.execute(
            f"ATTACH {sql_string(str(workspace / _WORKSPACE_FILE))} AS w (READ_ONLY)"
        )
        _views(connection, lambda table: f"SELECT * FROM w.{table}")
    except duckdb.Error as error:
        connection.close()
        raise NotABoundarySource(workspace, f"it could not be opened read-only: {error}") from error
    return ReadOnlyGraph(
        connection,
        module=_block(metadata, "module"),
        commit=commit,
        producer={name: value for name, value in found.items() if value is not None},
        environments=_names(metadata, "environments"),
        is_bundle=False,
        module_root=workspace.parent,
    )


def _open_bundle(bundle: Path) -> ReadOnlyGraph:
    manifest = _json_document(bundle, "manifest.json")
    _required(bundle, manifest, "module", "id")
    commit = _required(bundle, manifest, "source", "commit")
    missing = [t for t in READ_ONLY_TABLES if not (bundle / "graph" / f"{t}.parquet").is_file()]
    if missing:
        raise NotABoundarySource(
            bundle, f"its graph/ lacks {', '.join(missing)} (exported by an older Sextant)"
        )
    producer = _block(manifest, "producer")
    connection = duckdb.connect()
    try:
        _views(
            connection,
            lambda table: (
                f"SELECT * FROM read_parquet({sql_string(str(bundle / 'graph' / f'{table}.parquet'))})"
            ),
        )
    except duckdb.Error as error:
        connection.close()
        raise NotABoundarySource(bundle, f"it could not be opened read-only: {error}") from error
    return ReadOnlyGraph(
        connection,
        module=_block(manifest, "module"),
        commit=commit,
        producer={name: producer[name] for name in STAMPS if producer.get(name) is not None},
        environments=_names(manifest, "environments"),
        is_bundle=True,
        module_root=None,
    )
