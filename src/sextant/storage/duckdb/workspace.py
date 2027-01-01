"""The Workspace port on DuckDB."""

from collections.abc import Callable, Iterable, Mapping
from contextlib import suppress
from functools import partial
from itertools import batched
from pathlib import Path
from typing import TypeVar, cast

import duckdb

from sextant.domain.redaction import Redactor
from sextant.storage.duckdb.bundle_export import BundleExporter
from sextant.storage.duckdb.derived_queries import DERIVED_QUERIES
from sextant.storage.duckdb.fact_queries import FACT_QUERIES
from sextant.storage.duckdb.named_sql import bound, run_named, sql_string
from sextant.storage.duckdb.tables import TABLES
from sextant.storage.duckdb.tables.schema import Schema
from sextant.storage.duckdb.tables.table import FactView, Table

T = TypeVar("T")


# No index on any of them, which was measured rather than assumed: with
# `annotations(target)`, `symbols(symbol)`, `symbols(enclosing)`,
# `call_sites(caller)` and `method_returns(method)` all built, no pass moved on
# either corpus (`derive_endpoint_shapes` 5.4s either way on `mall-admin`, the one
# pass with a point lookup — `annotations_of` — and it reads 369 rows across 629
# calls at 0.1s total once the table exists), and building them added 0.1s to
# every load. That holds as long as no named query or derivation looks a fact up
# by equality against a table too large to scan in the time a lookup takes.


# DuckDB's own limit for one line of a fact file, in bytes.
_LINE_LIMIT = 16 * 1024 * 1024


def _line_limit(fact_root: Path) -> int:
    """How long one fact may be: no longer than the largest file. A project's data file (a
    written list of 110,000 pairs) is one fact of 47 MB (OI-686)."""
    return max([_LINE_LIMIT, *(file.stat().st_size for file in fact_root.rglob("*.jsonl"))])


def _fact_table(view: str) -> str:
    return f"fact_{view}"


# Rows per execute for a chunked derivation (`Rows(chunked=True)`, its table's module). One
# JSON value for a whole list is a single string allocation that grows with the list: memray on a
# cold py-polar analyze put `call_edges_insert` (83k rows), `bound_receivers_insert` (163k) and
# `reachability` (42k) among the allocations over 70MB, the largest 536MB, on a run whose peak was
# 2.7GB.
# These and `return_flows_insert` are plain row-by-row inserts (`UNNEST($rows)` into a table, no guard that
# looks across rows), so the same statement run once per slice writes the same rows — and the
# rows of the next slice need not exist yet.
_CHUNK_ROWS = 10_000


# Re-exported so the layers above can name DuckDB's out-of-memory failure without importing duckdb.
DuckDbOutOfMemory = duckdb.OutOfMemoryException


class StaleParticipantError(RuntimeError):
    """`federate` was handed a participant workspace lacking a table the system views read:
    derived by an older Sextant, before that table existed. Named, with the command to run,
    rather than a bare `Catalog Error` on the first system query."""


# The system views, each a `UNION ALL` over one table of every participant (D01 "System
# scope"): (view, participant table, columns).
_FEDERATED_VIEWS: tuple[tuple[str, str, str], ...] = (
    ("system_endpoints", "endpoints", "*"),
    ("system_config", "resolved_config", "*"),
    # Spec 2026-10-21-conditional-controllers (ruling 2): a condition is data on the
    # inbound endpoint and the link states it, read from the participant's own
    # `endpoint_conditions` — a VIEW since spec 2026-10-22-conditional-beans, which binds
    # inside the participant's own catalog when attached.
    ("system_endpoint_conditions", "endpoint_conditions", "*"),
    # Where each conditional bean exists, per environment: the verdict a link states for
    # either end, read beside the rows above (spec 2026-10-22-conditional-beans §3).
    ("system_bean_presence", "bean_presence", "*"),
    # Each participant's `endpoint_metadata`, for the routes served on one host only (a `host`
    # entry, OI-368): the linker never takes one for a route of the main host.
    ("system_endpoint_metadata", "endpoint_metadata", "*"),
)

# Names the schema once declared as a TABLE and now declares as a VIEW (spec
# 2026-10-22-conditional-beans: `endpoint_conditions`). `CREATE OR REPLACE VIEW` refuses to
# replace a table, so a workspace file an earlier build wrote is dropped of the table first
# — `_add_columns_the_schema_has_gained`'s reasoning: it is derived, and the next resolve
# rebuilds what it held.
_TABLES_NOW_VIEWS = ("endpoint_conditions",)


def load_into(path: Path, fact_root: Path, memory_limit_mb: int) -> int:
    """`load_facts` on the workspace file `path`, opened for it alone and closed after it."""
    workspace = DuckDbWorkspace(path, memory_limit_mb)
    try:
        return workspace.load_facts(fact_root)
    finally:
        workspace.close()


class DuckDbWorkspace:
    """The Workspace port over DuckDB. Owns SQL and D01; knows nothing about
    frameworks, languages or protocols (ARCHITECTURE §10)."""

    def __init__(
        self,
        path: Path,
        memory_limit_mb: int | None = None,
        tables: tuple[Table, ...] = TABLES,
        load: Callable[[Path, Path], int] | None = None,
        cached_rows: int | None = None,
    ) -> None:
        """`load` does `load_facts`' work on the file this workspace closed for it: given the
        file and the fact root, as `load_into` is, it returns the rows loaded. `cached_rows` is
        how many rows of query results are kept for a second reader; None keeps them all."""
        path.parent.mkdir(parents=True, exist_ok=True)
        self._path = path
        self._memory_limit_mb = memory_limit_mb
        self._load = load
        self._cached_rows = cached_rows
        self._schema = Schema(tables)
        # Every read by name, the tables' own last, and which of them read facts alone.
        self._queries = {**FACT_QUERIES, **DERIVED_QUERIES, **self._schema.reads}
        self._fact_only = frozenset(FACT_QUERIES) | self._schema.fact_reads
        # `_fact_only` rows already read since the last `load_facts`, keyed by the query
        # name and its bound values in order — the order `?` placeholders bind in; the one
        # used longest ago first, and their rows together, at most `cached_rows`. What a fold
        # read is dropped as the rest is: a fold that keeps rows holds them itself, and most
        # keep none (75% of such rows on py-redash and mall-admin, measured 2026-12-21).
        self._fact_reads: dict[tuple[object, ...], list[dict[str, object]]] = {}
        self._held_rows = 0
        # Each text those rows hold, once (`run_named`).
        self._fact_texts: dict[str, str] = {}
        # What `once` built since the last `load_facts`, keyed by the builder (the
        # port states the contract). The builder running right now, if any, so that
        # `query` can refuse it a derived table — an answer folded from one would
        # survive the derivation that changed it, silently, until the next load.
        self._folds: dict[Callable[[DuckDbWorkspace], object], object] = {}
        self._folding: Callable[[DuckDbWorkspace], object] | None = None
        # Every derivation that fell back to per-value binding (`derive`), in order —
        # the slow route, counted so a whole pipeline can assert it took none
        # (`tests/application/test_pipeline.py`).
        self._per_value_retries: list[str] = []
        self._open()

    def _open(self) -> None:
        """Connects to the file, with the schema this build has and the facts it holds."""
        memory_limit_mb = self._memory_limit_mb
        # None keeps DuckDB's own defaults, so an unset limit changes nothing. Each thread of a
        # bulk statement holds buffers of its own: Home Assistant's facts load in 1024 MiB with
        # two (measured 2026-12-21).
        self._connection = duckdb.connect(
            str(self._path),
            config={}
            if memory_limit_mb is None
            else {"memory_limit": f"{memory_limit_mb}MiB", "threads": 2},
        )
        # What a statement that runs out of `memory_limit_mb` is given next (`_within_memory`),
        # the last DuckDB's own default. As values: `RESET memory_limit` changes what the setting
        # says and not what the buffer manager allows (measured on 1.5.5).
        self._larger_limits: list[str] = []
        if memory_limit_mb is not None:
            with duckdb.connect(":memory:") as plain:
                default = plain.execute("SELECT current_setting('memory_limit')").fetchone()
            assert default is not None
            self._larger_limits = [f"{n * memory_limit_mb}MiB" for n in (2, 4)] + [str(default[0])]
        schema = self._schema.create_sql
        self._drop_tables_the_schema_made_views()
        # BEFORE the schema runs, not after: the schema's views select the tables'
        # columns, and `CREATE OR REPLACE VIEW` binds at creation — a view naming a
        # column an older workspace's table lacks (`endpoint_conditions` reading
        # `endpoints.served_by`) refused to be created at all.
        self._add_columns_the_schema_has_gained(schema)
        self._connection.execute(schema)
        self._reuse_or_drop_materialized_facts()
        self._exporter = BundleExporter(self._connection, self._schema)

    def _drop_tables_the_schema_made_views(self) -> None:
        """Drops an existing TABLE the schema now declares as a view (`_TABLES_NOW_VIEWS`),
        so the schema's `CREATE OR REPLACE VIEW` can run on a workspace file an earlier build
        wrote — `module analyze` reopens that file rather than starting a new one, and is the
        command every stale-workspace refusal tells the reader to run."""
        placeholders = ", ".join("?" for _ in _TABLES_NOW_VIEWS)
        held = self._connection.execute(
            "SELECT table_name FROM duckdb_tables() WHERE database_name = current_database() "
            f"AND schema_name = 'main' AND table_name IN ({placeholders})",
            list(_TABLES_NOW_VIEWS),
        ).fetchall()
        for (table,) in held:
            self._connection.execute(f"DROP TABLE {table}")

    def _add_columns_the_schema_has_gained(self, schema: str) -> None:
        """Adds any column the schema declares that an EXISTING workspace file does
        not have.

        the schema is all `CREATE TABLE IF NOT EXISTS`, which does exactly nothing to
        a table that already exists — so every column added to it since a workspace file
        was written is missing from that file, and the first statement to select it dies
        with `Binder Error: Table "shapes" does not have a column with name
        "origin_tier"`. That is not a hypothetical: re-running `analyze` over the
        fixture's own `.sextant` directory did it, and the message names a column rather
        than the thing a reader can act on.

        **Adding is the whole migration, and it is enough because these tables are
        derived.** Everything but `raw_facts` is rebuilt from the facts on each
        `analyze`, and `raw_facts` itself is emptied and reloaded — so a column that
        arrives empty here is filled by the run that added it. Nothing is dropped or
        retyped: a column the schema no longer declares is left alone rather than
        deleted, because deleting data to satisfy a shape is the destructive direction
        and no shipped change has needed it.

        The expected shape comes from DuckDB's own parse of the same text, in a throwaway
        in-memory database, rather than from a regex over the DDL or a list maintained
        beside it — the two ways this could disagree with the schema while looking
        right.
        """
        reference = duckdb.connect(":memory:")
        try:
            reference.execute(schema)
            expected = reference.execute(
                "SELECT c.table_name, c.column_name, c.data_type "
                "FROM information_schema.columns c JOIN information_schema.tables t "
                "ON t.table_schema = c.table_schema AND t.table_name = c.table_name "
                "WHERE c.table_schema = 'main' AND t.table_type = 'BASE TABLE' "
                "ORDER BY c.table_name, c.ordinal_position"
            ).fetchall()
        finally:
            reference.close()
        # Only the tables this file already holds: it runs before the schema does, and
        # a table the file lacks is created whole by the schema's own statement.
        tables = {
            str(table)
            for (table,) in self._connection.execute(
                "SELECT table_name FROM information_schema.tables "
                "WHERE table_schema = 'main' AND table_type = 'BASE TABLE'"
            ).fetchall()
        }
        held = {
            (str(table), str(column))
            for table, column in self._connection.execute(
                "SELECT table_name, column_name FROM information_schema.columns "
                "WHERE table_schema = 'main'"
            ).fetchall()
        }
        for table, column, data_type in expected:
            if str(table) not in tables or (str(table), str(column)) in held:
                continue
            self._connection.execute(f"ALTER TABLE {table} ADD COLUMN {column} {data_type}")

    def _within_memory(self, work: Callable[[], T]) -> T:
        """What `work` returns, run again with a larger limit where DuckDB runs out of memory: a
        share too small for one statement makes the run larger, and never costs its result.
        Then the share is the limit again, because DuckDB fills what it is allowed."""
        larger = iter(self._larger_limits)
        grown = False
        try:
            while True:
                try:
                    return work()
                except duckdb.OutOfMemoryException:
                    limit = next(larger, None)
                    if limit is None:
                        raise
                    self._limit_to(limit)
                    grown = True
        finally:
            if grown:
                # Refused where what must stay in memory is more than the share.
                with suppress(duckdb.OutOfMemoryException):
                    self._limit_to(f"{self._memory_limit_mb}MiB")

    def _limit_to(self, limit: str) -> None:
        self._connection.execute(f"SET memory_limit = '{limit}'")

    def load_facts(self, fact_root: Path) -> int:
        """One bulk statement over the whole tree. Per-row insertion is a
        defect under NFR-11 — the difference is orders of magnitude."""
        # Before the table is touched, not after the load succeeds: a load that fails
        # half-way must not leave the previous facts' rows answering for it.
        self._fact_reads.clear()
        self._held_rows = 0
        self._fact_texts.clear()
        self._folds.clear()
        self._per_value_retries.clear()
        self._exporter.forget_staged_payloads()
        if self._load is not None:
            self._connection.close()
            try:
                return self._load(self._path, fact_root)
            finally:
                self._open()
        pattern = str(fact_root / "**" / "*.jsonl")
        self._connection.execute("DELETE FROM raw_facts")
        self._within_memory(
            lambda: self._connection.execute(
                """
                INSERT INTO raw_facts
                SELECT json ->> 'kind', json ->> 'document_id', json
                FROM read_ndjson_objects(?, maximum_object_size = ?)
                """,
                [pattern, _line_limit(fact_root)],
            )
        )
        row = self._connection.execute("SELECT count(*) FROM raw_facts").fetchone()
        assert row is not None
        self._materialize_facts()
        return int(row[0])

    def _materialize_facts(self) -> None:
        """Each fact view becomes a `fact_<view>` table holding the view's rows, and
        the view is re-pointed at it, so no query re-extracts JSON from `raw_facts`.

        Called at the end of `load_facts` and nowhere else, which is what makes the
        tables stale-proof: `raw_facts` has exactly one writer, and this runs after
        it. In `TABLES` order, so a definition that reads `selected_documents`
        reads the table just built for it rather than the JSON form. Measured on
        `mall-admin`: 0.4s to build; `derive_endpoint_shapes` went from 39.8s to 5.4s
        and `derive_endpoints` from 44.1s to 27.7s. On `fixtures/orders-service` it
        costs 20ms and the same two passes go from 5.1s to 2.8s.
        """
        for view in self._schema.fact_views:
            if not isinstance(view.form, FactView):
                raise TypeError(view.name)
            table = _fact_table(view.name)
            build = f"CREATE OR REPLACE TABLE {table} AS {view.form.select}"
            self._within_memory(partial(self._connection.execute, build))
            self._connection.execute(f"CREATE OR REPLACE VIEW {view.name} AS SELECT * FROM {table}")

    def _reuse_or_drop_materialized_facts(self) -> None:
        """A REOPENED workspace keeps its `fact_*` tables only while they still match
        the schema; otherwise they are dropped and the next `load_facts` rebuilds them.

        `__init__` has just run the schema, which re-issues every fact view in its
        JSON form — so without this, every command that opens an analyzed workspace
        (render, export, every test that reopens the file) would run the slow views
        while the tables sat unused. The rule: the views are re-pointed at the tables
        only if EVERY table exists and its column list — names and types, in order —
        equals the view's as the schema defines it now. A schema that gained a column
        since the tables were written must not be masked by a stale table, and a
        table that lost one must not answer for a view that still declares it.
        """
        views = [view.name for view in self._schema.fact_views]
        held = {
            str(name)
            for (name,) in self._connection.execute(
                "SELECT table_name FROM duckdb_tables() WHERE table_name IN "
                f"({', '.join('?' for _ in views)})",
                [_fact_table(view) for view in views],
            ).fetchall()
        }
        if all(_fact_table(view) in held for view in views) and all(
            self._columns_of(view) == self._columns_of(_fact_table(view)) for view in views
        ):
            for view in views:
                self._connection.execute(
                    f"CREATE OR REPLACE VIEW {view} AS SELECT * FROM {_fact_table(view)}"
                )
            return
        for table in held:
            self._connection.execute(f"DROP TABLE {table}")

    def _columns_of(self, name: str) -> list[tuple[str, str]]:
        return [
            (str(column), str(data_type))
            for column, data_type in self._connection.execute(
                "SELECT column_name, data_type FROM information_schema.columns "
                "WHERE table_schema = 'main' AND table_name = ? ORDER BY ordinal_position",
                [name],
            ).fetchall()
        ]

    def derive(self, name: str, **params: object) -> None:
        sql, chunked = self._schema.derivation(name)
        rows = params.get("rows")
        if not chunked or not isinstance(rows, Iterable):
            self._within_memory(partial(self._derive_once, name, sql, **params))
            return
        # Each slice commits by itself. A run that stops between two leaves a part of the table,
        # as it leaves the tables after it unwritten: `resolve_stamp` says it did not finish.
        for part in batched(rows, _CHUNK_ROWS):
            self._within_memory(partial(self._derive_once, name, sql, rows=part))

    def _derive_once(self, name: str, sql: str, **params: object) -> None:
        try:
            self._connection.execute(sql, bound(params) or None)
        except duckdb.ConversionException:
            # Where the JSON route refuses and the Python route did not (`bound`):
            # a struct key the statement declares and a bound row does not carry
            # (NULL by the Python route), a key the row carries and the struct does
            # not declare (`has unknown key`, dropped by the Python route), and a key
            # whose case differs from the declaration's (matched case-blind by the
            # Python route). The first is a contract the hand-built rows in
            # `tests/storage/test_workspace.py` and
            # `tests/application/test_effective_annotations.py` pin — a row states
            # what differs, the statement's own type supplies the rest — so all three
            # are kept by handing the statement the values the way it always took
            # them. A value DuckDB genuinely cannot convert fails this second run
            # too, with the statement's own error; nothing is masked, and any other
            # error (a binder error, say) propagates from the first run untouched.
            # Every production row builder fills exactly the declared keys, which is
            # what keeps this the slow route nobody takes — and because one
            # undeclared key would put its rows back on the 8.9s path, each
            # retry is recorded by name and the pipeline test asserts there were
            # none.
            self._per_value_retries.append(name)
            self._connection.execute(sql, params or None)

    def query(self, name: str, **params: object) -> list[dict[str, object]]:
        if name not in self._fact_only:
            if self._folding is not None:
                raise ValueError(
                    f"{self._folding!r} reads `{name}`, which is not a query over facts "
                    f"alone: a value `once` keeps until the next load may read only the "
                    f"fact tables, or a derivation run after it would leave it stale"
                )
            return self._read(name, params)
        key = (name, *params.values())
        rows = self._fact_reads.pop(key, None)
        if rows is None:
            rows = self._read(name, params, self._fact_texts)
            self._held_rows += len(rows) or 1
        self._fact_reads[key] = rows
        while self._cached_rows is not None and self._held_rows > self._cached_rows:
            oldest = next(iter(self._fact_reads))
            self._held_rows -= len(self._fact_reads.pop(oldest)) or 1
        return rows

    def _read(
        self, name: str, params: dict[str, object], texts: dict[str, str] | None = None
    ) -> list[dict[str, object]]:
        return self._within_memory(
            lambda: run_named(self._connection, name, params, self._queries, texts)
        )

    def once(self, build: Callable[["DuckDbWorkspace"], T]) -> T:
        if build in self._folds:
            return cast(T, self._folds[build])
        # Saved and restored rather than set and cleared, so a builder that reads
        # another fold leaves the outer builder under the guard when the inner returns.
        outer, self._folding = self._folding, build
        try:
            value = self._folds[build] = build(self)
        finally:
            self._folding = outer
        return value

    def export_tables(self, destination: Path, redactor: Redactor) -> list[str]:
        return self._exporter.export_tables(destination, redactor)

    def export_facts(self, destination: Path, redactor: Redactor) -> int:
        return self._exporter.export_facts(destination, redactor)

    def federate(self, participants: Mapping[str, Path]) -> None:
        """The port's contract, as DuckDB does it: `ATTACH` each participant read-only and
        define the two views as a `UNION ALL` across them.

        **`ATTACH` reads a header, not a database**, which is what makes D01's "federating
        them costs no import stage" true rather than aspirational. MEASURED 2026-10-19 on
        `ruoyi-vue-pro`: 18 workspaces totalling 432 MB attach in 45 ms, the views define
        in 0.5 ms, and one scan of all 484 endpoint rows takes 2 ms. Nothing here needs
        caching or a narrowed view.

        The alias is positional (`p0`, `p1`, …) and never the participant's own name: a
        name is an artifactId and may carry a hyphen, which is not an identifier, and
        quoting it would put the caller's string into SQL. The name travels as a VALUE in
        the view's own `participant` column instead, which is also what the matcher reads.
        """
        aliases = []
        for index, (name, location) in enumerate(sorted(participants.items())):
            alias = f"p{index}"
            self._connection.execute(f"DETACH DATABASE IF EXISTS {alias}")
            # READ_ONLY because this workspace is the only one being written: a system run
            # must not be able to touch a participant's graph, and the flag is the
            # enforcement rather than a convention.
            self._connection.execute(f"ATTACH {sql_string(str(location))} AS {alias} (READ_ONLY)")
            aliases.append((alias, name))
            # A view binds at creation, so a participant lacking one of the federated tables
            # — a workspace an OLDER Sextant derived, before that table existed — would make
            # the first system query raise a bare `Catalog Error`. Refused here, naming the
            # participant and what to do, which is the same answer `render` gives a stale
            # workspace (D01 §7's stamp): there is no analysis here this build can read.
            # Present means present as the KIND this build's own schema makes it — a table
            # or a view, read off this workspace's own catalog — because a participant
            # analysed before `endpoint_conditions` became a view still holds a TABLE of
            # that name, with a column fewer, and the `UNION ALL` below would fail on it.
            present = self._object_kinds(alias)
            expected = self._object_kinds(None)
            missing = sorted(
                table
                for _, table, _ in _FEDERATED_VIEWS
                if present.get(table) != expected.get(table)
            )
            if missing:
                raise StaleParticipantError(
                    f"participant `{name}` ({location}) carries no `{'`, `'.join(missing)}` "
                    "as this build derives it: its workspace was derived by an older Sextant. "
                    "Run `sextant module analyze` on it again, then `system analyze`."
                )
        for view, table, columns in _FEDERATED_VIEWS:
            if not aliases:
                # No participant whose graph could be read. The view still EXISTS and is
                # empty, because the alternative — no view — makes a system query raise
                # `Catalog Error` and say nothing about why. `participants` carries the
                # reason per participant; this keeps the query answerable.
                self._connection.execute(
                    f"CREATE OR REPLACE VIEW {view} AS "
                    f"SELECT NULL AS participant, {table}.* FROM {table} WHERE false"
                )
                continue
            union = " UNION ALL ".join(
                f"SELECT {sql_string(name)} AS participant, {columns} FROM {alias}.{table}"
                for alias, name in aliases
            )
            self._connection.execute(f"CREATE OR REPLACE VIEW {view} AS {union}")

    def _object_kinds(self, database: str | None) -> dict[str, str]:
        """Every table and view `database` holds (this workspace's own where None), mapped
        to `table` or `view` — what `federate` compares a participant's against."""
        where = "database_name = coalesce(?, current_database()) AND NOT internal"
        kinds = {
            str(name): "table"
            for (name,) in self._connection.execute(
                f"SELECT table_name FROM duckdb_tables() WHERE {where}", [database]
            ).fetchall()
        }
        kinds.update(
            (str(name), "view")
            for (name,) in self._connection.execute(
                f"SELECT view_name FROM duckdb_views() WHERE {where}", [database]
            ).fetchall()
        )
        return kinds

    def close(self) -> None:
        # The staged rows hold the values the export exists to keep out of a
        # bundle; nothing after `close` has a use for them.
        self._exporter.forget_staged_payloads()
        self._connection.close()
