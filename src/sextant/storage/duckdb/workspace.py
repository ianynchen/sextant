"""The Workspace port on DuckDB."""

from collections.abc import Callable, Mapping
from pathlib import Path
from typing import TypeVar, cast

import duckdb

from sextant.domain.redaction import Redactor
from sextant.storage.duckdb.bundle_export import BundleExporter
from sextant.storage.duckdb.derived_queries import SQL_DIR
from sextant.storage.duckdb.export_queries import (
    REDACTED_ADDRESSES,
    REDACTED_CANDIDATES,
    REDACTED_CONFIG_VALUES,
    REDACTED_ENTRY_VALUES,
    REDACTED_EVIDENCE,
    REDACTED_JSON,
    REDACTED_PAYLOADS,
    REDACTED_SCHEDULE_VALUES,
)
from sextant.storage.duckdb.fact_queries import FACT_ONLY
from sextant.storage.duckdb.named_sql import bound, run_named, sql_string

T = TypeVar("T")


# The first of two temp tables a DERIVATION stages (P-4): every annotation-driven
# catalog's candidate endpoint rows, written by `derive_endpoints.sql` once per
# resolve and read by `insert_endpoints.sql` once per catalog. Temp for the
# reason the redaction maps are: it is working state of one resolve, never
# part of the schema and never in a bundle — every row it holds that survives
# its catalog's turn is in `endpoints`, and every row that does not was
# refused by the earlier-catalog-wins rule.
_ENDPOINT_CANDIDATES = "endpoint_candidates"
# The second (spec 2026-09-19 §4d/§5a): the combinator's per-route requirements,
# written by `route_requirements_insert` per engine run and read once by the
# requirements pass after every row's protocol is final. Temp for the same
# reason — every row it holds that names a live route is in `endpoint_metadata`
# by the end of the resolve, and every row that does not named a route the
# engine refused.
_ROUTE_REQUIREMENTS = "route_requirements"
# The third (spec 2026-09-21 §3b): the channel edge, written by every engine that learns
# one end of a named channel and joined once per resolve by `resolve/passes/channel_bindings.py`.
# Temp for the same reason — every edge that reaches a wire is in `endpoints` by the end
# of the resolve, and every one that does not is a `channel_destination` question.
_CHANNEL_BINDINGS = "channel_bindings"


_NAMED_DERIVATIONS = {
    # P-4: `endpoints` derives EVERY annotation-driven catalog's candidate rows
    # in one execution, into the temp table `endpoint_candidates`, which
    # `endpoints_insert` then reads one catalog at a time — the statement's
    # cost is its size at bind time, so it runs once per resolve where it ran
    # once per catalog.
    "endpoints": "derive_endpoints.sql",
    "endpoints_insert": "insert_endpoints.sql",
    "endpoint_candidates_address": "address_endpoint_candidates.sql",
    "call_endpoints": "derive_call_endpoints.sql",
    "endpoints_reset": "reset_endpoints.sql",
    "endpoint_contracts": "derive_endpoint_contracts.sql",
    "prefix_endpoint_paths": "prefix_endpoint_paths.sql",
    # Run BEFORE prefix_endpoint_paths with the same rows: the questions are matched by
    # the identity that statement is about to change (the file says why).
    "prefix_question_paths": "prefix_question_paths.sql",
    # Follow-the-object, Ruling 7: the entries bound to a row's `row_id` brought back into
    # line with the row, after each pass that moves or removes rows (the file says which).
    "endpoint_rows_follow": "follow_endpoint_rows.sql",
    "shapes": "derive_shapes.sql",
    "shape_fields": "derive_shape_fields.sql",
    "shapes_reset": "reset_shapes.sql",
    "resolved_config_reset": "reset_resolved_config.sql",
    "resolved_config_insert": "insert_resolved_config.sql",
    "config_existence_insert": "insert_config_existence.sql",
    "stamp_media": "stamp_media.sql",
    "stamp_declared_response": "stamp_declared_response.sql",
    "stamp_declared_request": "stamp_declared_request.sql",
    "stamp_format": "stamp_format.sql",
    "bind_request_shape": "bind_request_shape.sql",
    "reclassify_protocol": "reclassify_protocol.sql",
    "reclassify_open_questions": "reclassify_open_questions.sql",
    "open_questions_reset": "reset_open_questions.sql",
    "open_questions_insert": "insert_open_questions.sql",
    # 2O design §4's two non-wire families. Each is a reset/insert PAIR for the
    # reason `open_questions` is: the reset runs once per resolve from the
    # pipeline, the insert once per catalog from the engine.
    "scheduled_work_reset": "reset_scheduled_work.sql",
    "scheduled_work_insert": "insert_scheduled_work.sql",
    "error_handlers_reset": "reset_error_handlers.sql",
    "error_handlers_insert": "insert_error_handlers.sql",
    # 2Q `G3`. A reset/insert pair like the two above, but reset and insert
    # BOTH run from the one pass that writes here — there is exactly one
    # writer, and the pipeline-owned reset those two need exists only because
    # more than one catalog writes to them.
    "return_flows_reset": "reset_return_flows.sql",
    "return_flows_insert": "insert_return_flows.sql",
    # Spec 2026-10-23-configured-schedules §3b. A reset/insert pair owned by its one
    # writing pass, exactly as `return_flows` above is and for the same reason: nothing
    # but `resolve/passes/resolved_schedules.py` writes here.
    "resolved_schedules_reset": "reset_resolved_schedules.sql",
    "resolved_schedules_insert": "insert_resolved_schedules.sql",
    # Spec 2026-10-25 §3d, 2026-11-04 §3d item 7. Two writers, `resolve/passes/rpc_hops.py` and
    # `resolve/passes/dispatch_hops.py`, each running only the insert; the pipeline runs the reset
    # once, before both.
    "hops_reset": "reset_hops.sql",
    "hops_insert": "insert_hops.sql",
    # OI-325: how the workspace was built, read by the next run's analyze and by nothing
    # else. Each is a reset/insert pair the analyze stage runs around the step it vouches for.
    "scan_reuse_reset": "reset_scan_reuse.sql",
    "scan_reuse_insert": "insert_scan_reuse.sql",
    "resolve_stamp_reset": "reset_resolve_stamp.sql",
    "resolve_stamp_insert": "insert_resolve_stamp.sql",
    # Spec 2026-11-05 §3. A reset/insert pair owned by its one writing pass, as above:
    # nothing but `resolve/passes/dispatch_registrations.py` writes here.
    "dispatch_registrations_reset": "reset_dispatch_registrations.sql",
    "dispatch_registrations_insert": "insert_dispatch_registrations.sql",
    # 2Q `I1`. A reset/insert pair owned by its one writing pass, exactly as
    # `return_flows` above is and for the same reason.
    "roots_reset": "reset_roots.sql",
    "roots_insert": "insert_roots.sql",
    # F8 §9.4 (W37): the trace walk's own reachability, kept. Reset BESIDE the insert —
    # this was the one insert in this map without one, and a second `analyze` over a
    # workspace doubled every row.
    "reachability_reset": "reset_reachability.sql",
    "reachability": "insert_reachability.sql",
    # 2Q `G4`. A reset/insert pair owned by its one writing pass, as above.
    # F4 §5.2 (W24). Runs from inside `derive_endpoints`, immediately before the merge
    # — see the statement's own header for why that ordering is load-bearing.
    "borrowed_endpoints_drop": "drop_borrowed_endpoints.sql",
    "borrowed_error_handlers_drop": "drop_borrowed_error_handlers.sql",
    # Spec 2026-10-25 §3c. Runs from `resolve/passes/self_calls.py`, right after `derive_endpoints`,
    # and from `resolve/dispatch_hops.record_key_handlers` (spec 2026-11-04 §3d item 6).
    "self_call_endpoints_drop": "drop_self_call_endpoints.sql",
    "bound_receivers_reset": "reset_bound_receivers.sql",
    "bound_receivers_insert": "insert_bound_receivers.sql",
    "call_edges_reset": "reset_call_edges.sql",
    "call_edges_insert": "insert_call_edges.sql",
    "type_hierarchy_reset": "reset_type_hierarchy.sql",
    "type_hierarchy_insert": "insert_type_hierarchy.sql",
    "method_resolution_reset": "reset_method_resolution.sql",
    "method_resolution_insert": "insert_method_resolution.sql",
    "endpoint_metadata_reset": "reset_endpoint_metadata.sql",
    "endpoint_metadata_insert": "insert_endpoint_metadata.sql",
    "endpoint_existence_reset": "reset_endpoint_existence.sql",
    "endpoint_existence_insert": "insert_endpoint_existence.sql",
    "bean_conditions_reset": "reset_bean_conditions.sql",
    "bean_conditions_insert": "insert_bean_conditions.sql",
    "interface_beans_insert": "insert_interface_beans.sql",
    # D01's system scope, written by `application/stitch`. A reset/insert pair each,
    # both run once per `system analyze` — unlike the resolve tables above, where the
    # reset is the pipeline's and the insert is per catalog.
    "participants_reset": "reset_participants.sql",
    "participants_insert": "insert_participants.sql",
    "links_reset": "reset_links.sql",
    "links_insert": "insert_links.sql",
    # Spec 2026-09-19 §4d/§5a. A reset/insert pair like `endpoint_metadata`'s and
    # for the same reason: the reset runs once per resolve before `derive_endpoints`
    # (beside `endpoints_reset`, ahead of every engine), the insert once per engine run.
    "route_requirements_reset": "reset_route_requirements.sql",
    "route_requirements_insert": "insert_route_requirements.sql",
    # Spec 2026-09-21 §3b. The same pair, for the same reason: the reset runs once per
    # resolve before `derive_endpoints` beside `route_requirements_reset`, the insert once
    # per engine run that learned an end of a channel.
    "channel_bindings_reset": "reset_channel_bindings.sql",
    "channel_bindings_insert": "insert_channel_bindings.sql",
    # Spec 2026-09-22 §3d/§7a. A reset/insert pair owned by its one writing pass
    # (`resolve/passes/shadow.py`), the `roots`/`reachability` discipline — but with the RESET
    # run on every resolve and the insert only in shadow mode, so an ordinary analysis
    # empties a table it never fills rather than leaving a previous shadow run's review
    # list behind. The file itself says why that is not merely tidy.
    "value_resolutions_reset": "reset_value_resolutions.sql",
    "value_resolutions_insert": "insert_value_resolutions.sql",
}

# The fact "tables" `schema.sql` defines as VIEWS over `raw_facts`, in dependency
# order: `documents` first, `selected_documents` reads it, and every view after
# those filters on `selected_documents`. Measured on `mall-admin` (648 documents,
# 75,614 facts), a view is re-evaluated on EVERY query — the JSON extraction and
# the selection subquery both — and `derive_endpoint_shapes` ran `annotations_of`
# 629 times at 32ms each to fetch 369 rows. Each of these is materialized into a
# `fact_<view>` table once per load (`_materialize_facts`), and the view is
# re-pointed at that table, so the named queries and the derivations stay exactly
# as written. `call_edges_by_callee` and `roots_by_address` are not here: they
# are orderings of derived tables, and read no JSON.
_FACT_VIEWS = (
    "documents",
    "selected_documents",
    "symbols",
    "annotations",
    "config_entries",
    "call_sites",
    "method_returns",
    "constants",
    "field_writes",
)
# No index on any of them, which was measured rather than assumed: with
# `annotations(target)`, `symbols(symbol)`, `symbols(enclosing)`,
# `call_sites(caller)` and `method_returns(method)` all built, no pass moved on
# either corpus (`derive_endpoint_shapes` 5.4s either way on `mall-admin`, the one
# pass with a point lookup — `annotations_of` — and it reads 369 rows across 629
# calls at 0.1s total once the table exists), and building them added 0.1s to
# every load. That holds as long as no named query or derivation looks a fact up
# by equality against a table too large to scan in the time a lookup takes.


def _fact_table(view: str) -> str:
    return f"fact_{view}"


# Rows per execute for the derivations below. One JSON value for a whole list is a single
# string allocation that grows with the list: memray on a cold py-polar analyze put
# `call_edges_insert` (83k rows), `bound_receivers_insert` (163k) and `reachability` (42k)
# among the allocations over 70MB, the largest 536MB, on a run whose peak was 2.7GB.
# These three are plain row-by-row inserts (`UNNEST($rows)` into a table, no guard that
# looks across rows), so the same statement run once per slice writes the same rows.
_CHUNK_ROWS = 10_000
_CHUNKED_DERIVATIONS = frozenset({"call_edges_insert", "bound_receivers_insert", "reachability"})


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

# Names `schema.sql` once declared as a TABLE and now declares as a VIEW (spec
# 2026-10-22-conditional-beans: `endpoint_conditions`). `CREATE OR REPLACE VIEW` refuses to
# replace a table, so a workspace file an earlier build wrote is dropped of the table first
# — `_add_columns_the_schema_has_gained`'s reasoning: it is derived, and the next resolve
# rebuilds what it held.
_TABLES_NOW_VIEWS = ("endpoint_conditions",)


class DuckDbWorkspace:
    """The Workspace port over DuckDB. Owns SQL and D01; knows nothing about
    frameworks, languages or protocols (ARCHITECTURE §10)."""

    def __init__(self, path: Path, memory_limit_mb: int | None = None) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        # None keeps DuckDB's own default, so an unset limit changes nothing.
        if memory_limit_mb is None:
            self._connection = duckdb.connect(str(path))
        else:
            self._connection = duckdb.connect(
                str(path), config={"memory_limit": f"{memory_limit_mb}MiB"}
            )
        schema = (SQL_DIR / "schema.sql").read_text(encoding="utf-8")
        self._drop_tables_the_schema_made_views()
        # BEFORE the schema runs, not after: the schema's views select the tables'
        # columns, and `CREATE OR REPLACE VIEW` binds at creation — a view naming a
        # column an older workspace's table lacks (`endpoint_conditions` reading
        # `endpoints.served_by`) refused to be created at all.
        self._add_columns_the_schema_has_gained(schema)
        self._connection.execute(schema)
        # Read HERE, while every fact view is still the form `schema.sql` just gave
        # it: once `_materialize_facts` has re-pointed a view at its table, the
        # catalog holds `SELECT * FROM fact_<view>` and the defining SELECT is gone
        # from it until the next open. `schema.sql` stays the single source — this
        # is DuckDB's own parse of it, never a copy kept beside it.
        self._fact_view_definitions = self._fact_view_definitions_from_catalog()
        self._reuse_or_drop_materialized_facts()
        # `FACT_ONLY` rows already read since the last `load_facts`, keyed by the query
        # name and its bound values in order — the order `?` placeholders bind in.
        self._fact_reads: dict[tuple[object, ...], list[dict[str, object]]] = {}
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
        self._exporter = BundleExporter(self._connection)

    def _drop_tables_the_schema_made_views(self) -> None:
        """Drops an existing TABLE `schema.sql` now declares as a view (`_TABLES_NOW_VIEWS`),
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
        """Adds any column `schema.sql` declares that an EXISTING workspace file does
        not have.

        `schema.sql` is all `CREATE TABLE IF NOT EXISTS`, which does exactly nothing to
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
        beside it — the two ways this could disagree with `schema.sql` while looking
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

    def load_facts(self, fact_root: Path) -> int:
        """One bulk statement over the whole tree. Per-row insertion is a
        defect under NFR-11 — the difference is orders of magnitude."""
        pattern = str(fact_root / "**" / "*.jsonl")
        # Before the table is touched, not after the load succeeds: a load that fails
        # half-way must not leave the previous facts' rows answering for it.
        self._fact_reads.clear()
        self._folds.clear()
        self._per_value_retries.clear()
        self._exporter.forget_staged_payloads()
        self._connection.execute("DELETE FROM raw_facts")
        self._connection.execute(
            """
            INSERT INTO raw_facts
            SELECT json ->> 'kind', json ->> 'document_id', json
            FROM read_ndjson_objects(?)
            """,
            [pattern],
        )
        row = self._connection.execute("SELECT count(*) FROM raw_facts").fetchone()
        assert row is not None
        self._materialize_facts()
        return int(row[0])

    def _fact_view_definitions_from_catalog(self) -> dict[str, str]:
        """Each fact view's defining SELECT, as DuckDB stores it: `CREATE VIEW <name>
        AS <select>;`, normalized and stripped of comments, so the text after the
        first ` AS ` is the SELECT itself."""
        rows = self._connection.execute(
            "SELECT view_name, sql FROM duckdb_views() WHERE view_name IN "
            f"({', '.join('?' for _ in _FACT_VIEWS)})",
            list(_FACT_VIEWS),
        ).fetchall()
        return {str(name): str(sql).split(" AS ", 1)[1] for name, sql in rows}

    def _materialize_facts(self) -> None:
        """Each fact view becomes a `fact_<view>` table holding the view's rows, and
        the view is re-pointed at it, so no query re-extracts JSON from `raw_facts`.

        Called at the end of `load_facts` and nowhere else, which is what makes the
        tables stale-proof: `raw_facts` has exactly one writer, and this runs after
        it. In `_FACT_VIEWS` order, so a definition that reads `selected_documents`
        reads the table just built for it rather than the JSON form. Measured on
        `mall-admin`: 0.4s to build; `derive_endpoint_shapes` went from 39.8s to 5.4s
        and `derive_endpoints` from 44.1s to 27.7s. On `fixtures/orders-service` it
        costs 20ms and the same two passes go from 5.1s to 2.8s.
        """
        for view in _FACT_VIEWS:
            table = _fact_table(view)
            self._connection.execute(
                f"CREATE OR REPLACE TABLE {table} AS {self._fact_view_definitions[view]}"
            )
            self._connection.execute(f"CREATE OR REPLACE VIEW {view} AS SELECT * FROM {table}")

    def _reuse_or_drop_materialized_facts(self) -> None:
        """A REOPENED workspace keeps its `fact_*` tables only while they still match
        the schema; otherwise they are dropped and the next `load_facts` rebuilds them.

        `__init__` has just run `schema.sql`, which re-issues every fact view in its
        JSON form — so without this, every command that opens an analyzed workspace
        (render, export, every test that reopens the file) would run the slow views
        while the tables sat unused. The rule: the views are re-pointed at the tables
        only if EVERY table exists and its column list — names and types, in order —
        equals the view's as the schema defines it now. A schema that gained a column
        since the tables were written must not be masked by a stale table, and a
        table that lost one must not answer for a view that still declares it.
        """
        held = {
            str(name)
            for (name,) in self._connection.execute(
                "SELECT table_name FROM duckdb_tables() WHERE table_name IN "
                f"({', '.join('?' for _ in _FACT_VIEWS)})",
                [_fact_table(view) for view in _FACT_VIEWS],
            ).fetchall()
        }
        if all(_fact_table(view) in held for view in _FACT_VIEWS) and all(
            self._columns_of(view) == self._columns_of(_fact_table(view)) for view in _FACT_VIEWS
        ):
            for view in _FACT_VIEWS:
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
        rows = params.get("rows")
        if name in _CHUNKED_DERIVATIONS and isinstance(rows, list) and len(rows) > _CHUNK_ROWS:
            # One transaction, so a failed slice leaves the table as it was.
            self._connection.execute("BEGIN")
            try:
                for start in range(0, len(rows), _CHUNK_ROWS):
                    self._derive_once(name, False, rows=rows[start : start + _CHUNK_ROWS])
            except duckdb.ConversionException:
                # The per-value route (`_derive_once`) cannot run inside the aborted
                # transaction, so the slices are undone and the whole list is redone
                # unchunked, the way it was always written.
                self._connection.execute("ROLLBACK")
            except BaseException:
                self._connection.execute("ROLLBACK")
                raise
            else:
                self._connection.execute("COMMIT")
                return
        self._derive_once(name, True, **params)

    def _derive_once(self, name: str, retry: bool, **params: object) -> None:
        sql = (SQL_DIR / _NAMED_DERIVATIONS[name]).read_text(encoding="utf-8")
        try:
            self._connection.execute(sql, bound(params) or None)
        except duckdb.ConversionException:
            if not retry:
                raise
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
            # undeclared key would put a whole list back on the 8.9s path, each
            # retry is recorded by name and the pipeline test asserts there were
            # none.
            self._per_value_retries.append(name)
            self._connection.execute(sql, params or None)

    def query(self, name: str, **params: object) -> list[dict[str, object]]:
        if name not in FACT_ONLY:
            if self._folding is not None:
                raise ValueError(
                    f"{self._folding!r} reads `{name}`, which is not a query over facts "
                    f"alone: a value `once` keeps until the next load may read only the "
                    f"fact tables, or a derivation run after it would leave it stale"
                )
            return self._read(name, params)
        key = (name, *params.values())
        rows = self._fact_reads.get(key)
        if rows is None:
            rows = self._fact_reads[key] = self._read(name, params)
        return rows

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

    def _read(self, name: str, params: dict[str, object]) -> list[dict[str, object]]:
        return run_named(self._connection, name, params)

    def export_tables(self, destination: Path, redactor: Redactor) -> list[str]:
        return self._exporter.export_tables(destination, redactor)

    def schema_objects(self) -> list[str]:
        """Every table and view `schema.sql` created, from DuckDB's own
        catalog rather than from a list beside it — a list would be the very
        thing the export ratchet exists to stop being hand-maintained.

        Read by `tests/storage/test_workspace.py`, whose assertion runs the
        direction that catches the defect: an object HERE with no export query
        fails the build. Eleven names were hand-listed for four phases and the
        seven they omitted left every bundle quietly incomplete.

        Staged redaction tables are excluded by name — they are temp tables
        `BundleExporter` creates and drops inside one export, never part of the
        schema. So are the endpoint-candidates table the endpoints derivation
        stages, the route-requirements stash the combinator writes and the channel
        edge the engines write, for the same reason (`_ENDPOINT_CANDIDATES`,
        `_ROUTE_REQUIREMENTS`, `_CHANNEL_BINDINGS`).
        """
        rows = self._connection.execute(
            "SELECT table_name FROM information_schema.tables "
            "WHERE table_schema = 'main' AND table_name NOT IN "
            "(?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?) "
            "ORDER BY table_name",
            [
                REDACTED_CONFIG_VALUES,
                REDACTED_ADDRESSES,
                REDACTED_CANDIDATES,
                REDACTED_JSON,
                REDACTED_ENTRY_VALUES,
                REDACTED_PAYLOADS,
                REDACTED_EVIDENCE,
                REDACTED_SCHEDULE_VALUES,
                _ENDPOINT_CANDIDATES,
                _ROUTE_REQUIREMENTS,
                _CHANNEL_BINDINGS,
                # D01's two SYSTEM-scope tables. They are in `schema.sql` because one
                # class opens both kinds of workspace, and they are not in a module
                # bundle because a bundle is a MODULE artifact (D06 describes no bundle
                # for the system workspace). A module bundle carrying an empty `links`
                # would state that this module has no links, which is not a fact about
                # the module — linking is a tier above it. This is the only exclusion
                # here that is about SCOPE rather than about a table `schema.sql` did
                # not create, which is why it is spelled out rather than listed.
                "participants",
                "links",
                # How the workspace was built (OI-325), never what the module is: a bundle
                # carrying them would ship one machine's file records and a stamp nothing
                # off it can use.
                "scan_reuse",
                "resolve_stamp",
            ],
        ).fetchall()
        # The `fact_*` tables are excluded for the same reason the staged tables are:
        # not objects `schema.sql` created. Each holds the rows of one fact view, and
        # that view exports under its own name, so nothing is dropped — a second
        # export of the same rows would be the copy that could fall out of step.
        materialized = {_fact_table(view) for view in _FACT_VIEWS}
        return [str(name) for (name,) in rows if str(name) not in materialized]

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
