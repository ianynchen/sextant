# Coupling, Part 7: A Table Owns All of Itself — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A table of the workspace is one module. Its columns, the mask of each column in the bundle, its order, how it is created, emptied, filled, read and exported are in that module and nowhere else. Today one table is in up to six places: `schema.sql`, a reset file, an insert file, `_NAMED_DERIVATIONS`, a named read in `derived_queries.py` or `fact_queries.py`, an export query and one or more mask lists in `export_queries.py` and `bundle_export.py`.

**Architecture:** A new package, `storage/duckdb/tables/`. `table.py` holds the records `Column` and `Table` and writes the SQL of one table. `masks.py` holds the masks of the bundle. `schema.py` holds `Schema`, built once from a tuple of tables: the `CREATE` script, the derivations by name, the reads by name, the export and the staging of the masks. One module per table and per view holds one `TABLE`. `TABLES` in `tables/__init__.py` is the order of creation. `DuckDbWorkspace` and `BundleExporter` use `Schema` and keep their public methods.

**Tech Stack:** Python 3.12 floor (CI) and 3.14 (local), dataclasses, DuckDB 1.5.5 (`uv.lock`), pytest, mypy, import-linter, git.

**Spec:** `docs/superpowers/specs/2026-12-16-coupling-design.md` (approved by the user 2026-12-16), Part 7, "Performance", "How each part is checked" (item 2), "New structure tests" (row "An addition is one place"), "The parts as pull requests" (row 7: "the masks"). Issue SEXTANT-603. Branch `refactor/coupling-7-tables` from `main` f4c9b067 (Part 6 #169 merged).

## Global Constraints

- **Behaviour:** no fact, row, table shape, bundle or document changes. `DESCRIBE` of every table and view is the same. Each bundle file has the same columns and the same rows in the same order.
- **Every column states its mask, and there is no default.** `Column(name, type, mask)` takes three positional arguments. A table with no exported column is not in the bundle; that is stated by the mask `OMITTED` on each column, with the reason in a comment.
- **The names the rest of the code asks for stay.** `Workspace.derive(name)`, `Workspace.query(name)`, `export_tables`, `export_facts` and every derivation and read name keep their spelling. The `Workspace` port (`application/ports/workspace.py`) does not change.
- **A statement with real logic stays a `.sql` file**, in `storage/duckdb/` where it is today, and the module of the table it writes names it. A statement that writes several tables belongs to the first table it writes.
- **No new pass, query or call per row.** `Schema` is built once per workspace. The SQL of a table is written once, not per call. The staging of the masks runs the same `SELECT DISTINCT` unions as today, one per mask.
- **Vocabulary:** no fact, catalog word, reason or row is added. `tests/architecture/vocabulary.yml` does not change.
- **Sizes:** a file at most 500 code lines, a function at most 100 unless listed, at most 8 parameters unless listed (`self` not counted). No new entry on a list. No mutable state at module level (`test_module_state.py`): a mapping held by a module constant is a `MappingProxyType` or a tuple of pairs.
- **Comments move, they are not lost.** Each comment of `schema.sql`, of a deleted `.sql` file, of `_NAMED_DERIVATIONS`, of `EXPORT_QUERIES` and of the mask lists goes to the table, column, derivation or mask it explains, as a `#` comment, in the same words. A comment inside a view's `SELECT` stays in the SQL text.
- **Tests:** a test changes only where it imports a removed name, reads a removed file, or tests a removed list (`schema_objects`, `EXPORT_QUERIES`, `_NAMED_DERIVATIONS`, `_FACT_VIEWS`). Such a test is rewritten to the new contract and the task's ledger line names it. No other assertion changes.
- **History stays:** nothing under `docs/superpowers/` or `docs/research/`, and no past entry of `CHANGELOG.md`, is rewritten.
- **Gates per commit:** `tests/storage`, `tests/application/test_pipeline.py`, all of `tests/architecture`, `scripts/check.sh --lint`, and `scripts/facts_diff.py OLD_SRC NEW_SRC --bundles` on the fixtures (0 differ). OLD_SRC is `git archive f4c9b067 src` in the scratchpad, with the JVM jar copied in.
- **Gates per task:** also `facts_diff.py --bundles` on `py-healthchecks`, `py-redash`, `py-mealie`, `py-zulip` and `mall-admin`.
- **Gates at the end of the part:** Task 7. Home Assistant: peak footprint at most 9.91 GB, instructions at most 5% above Part 6 (24,825,850,162,716; peak 9,394,921,248 B).
- **Environment:** `JAVA_HOME=/opt/homebrew/opt/openjdk@21` with its `bin` first in PATH, `PATH=<main checkout>/.venv/bin:$PATH`, and `PYTHONPATH=<worktree>/src` (the commit hook needs it). Nobody installs into the shared `.venv`. `/usr/bin/time -l` measures the analysis directly, never through `timeout`.
- **Disk:** the worktree, the ledger and every temporary file are in the session's scratchpad. No superpowers `sdd-workspace`, `task-brief`, `task-start`, `task-done` or `review-package` script runs. Each agent has its own `--basetemp`. A task deletes its temporary files when it is complete.
- **Git:** never a bare `git stash`. Never commit `.serena/` or `.superpowers/`. Commits end with `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`.

## Principles check

- **Instance of:** GUIDELINES §8: single responsibility, "extension points are explicit interfaces", "architecture rules are enforceable". The same pattern as Parts 2 to 6: one record per feature, a hand-written order, the owner holds its own rules.
- **Existing mechanisms reused:** the staged substitution tables and the one `Redactor` (`bundle_export.py`); `bound` and `run_named` (`named_sql.py`); the chunked insert (`_CHUNK_ROWS`); `_add_columns_the_schema_has_gained` and `_TABLES_NOW_VIEWS`; the materialized fact views; `facts_diff.py`, `field_check.py`, `guard_check.py`.
- **Removing the cause beats detecting it:** today `test_every_table_and_view_in_the_schema_is_exported` finds a table with no export query, and the comment above the grammar union records a credential that shipped because a column was not added to a list. After this part a column cannot be written without its mask, and the export and the staging are written from the masks.
- **Looked up:** internal structure, no code shape read differently → `docs/value-reading-scenarios.md` "Find it by role": searched "A value comes through a helper, a return, a field, a branch" and the other rows: no row changes, and the file names no module of this part.
- **New concepts (GUIDELINES §8.9):** none that a reader of the output sees. `Table`, `Column`, `Schema`, `Rows`, `Reset`, `Statement` and the mask names are names in code. The bundle is the same.
- **Measured first (f4c9b067):**
  - `schema.sql`: 1,810 lines, most of them comments. 28 tables (`raw_facts` included) and 15 views. Two more tables are made by a reset file (`route_requirements`, `channel_bindings`, both `TEMP`), and `endpoint_candidates` by `derive_endpoints.sql` and `address_endpoint_candidates.sql` (`CREATE OR REPLACE TEMP TABLE … AS SELECT`).
  - 26 reset files: each is `DELETE FROM` one or two tables, or (the two temp tables) `CREATE OR REPLACE TEMP TABLE`. Three empty two tables: `shapes_reset` (`shape_fields`, `shapes`), `resolved_config_reset` (`resolved_config`, `config_existence`), `bean_conditions_reset` (`bean_conditions`, `interface_beans`).
  - 27 insert files. 21 are plain: `INSERT INTO t (every column) SELECT r.<each> FROM (SELECT UNNEST($rows::STRUCT(<each column> <type>)[]) AS r)`, the struct keys equal to the table's columns in order, a `JSON` column passed as `VARCHAR` and cast `r.<c>::JSON` (`error_handlers.scope`, `open_questions.candidates`, `return_flows.value`), `"group"` quoted. Two of the 21 add `DISTINCT` (`bean_conditions`, `interface_beans`). Six have logic and stay: `insert_endpoints.sql`, `insert_endpoint_existence.sql`, `insert_endpoint_metadata.sql`, `insert_route_requirements.sql`, `insert_resolved_config.sql` (computes `resolution`), `insert_resolve_stamp.sql` (one row of named values).
  - 19 other statements stay; each writes the table named in Task 3. `value_edges.sql` is a read and stays where it is.
  - The named reads with the name of a table (41): 36 are every column of the table, in the order its export uses (a table not exported: an order of its own). Five differ: `annotations` (no `retention`), `field_writes` and `method_returns` (no `document_id`; `field_writes` orders without it), `endpoint_existence` (orders by `row_id` first), `endpoint_metadata` (`DISTINCT`, no `row_id`).
  - The masks: eight staged maps, each one `SELECT DISTINCT … UNION …` over its columns. A view's column is masked three ways today: staged from the view itself (`endpoint_conditions.path`, `bean_presence.evidence`, the fact views), or through the column it copies with no staging of its own (`endpoint_conditions.expression` and `.evidence` from `bean_conditions`, `candidate_presence.evidence` from `bean_presence`, `roots_by_address.path` from `roots`).
  - Outside `storage/`: `tests/storage/test_workspace.py` imports `EXPORTED_TABLES`, `_FACT_VIEWS`, `_NAMED_DERIVATIONS`, `NAMED_QUERIES`, `SQL_DIR` and calls `schema_objects` (5 tests). Three tests read `schema.sql` (`test_source_rules.py:87`, `test_fastapi_conditions.py:336`, `test_project_register.py:40`). `scripts/guard_check.py` anchors 2 guards in `schema.sql`, 4 in `export_queries.py` and 1 in `bundle_export.py`. 11 comments in `src/` name `schema.sql`.

## Review Focus

1. **The order of rows in a bundle file where the order columns tie.** Today the export of four views wraps the ordered read (`ORDER BY` inside and outside); the new export orders once. Rows equal on every order column can change places. Expected: the bundle rows are the same in the same order. Test: `facts_diff.py --bundles` (Task 1) on the fixtures and pins, every task.
2. **A value the mask does not change keeps its text byte for byte.** `open_questions.candidates` is JSON; a mask that writes it again with `json.dumps` changes its spaces. Expected: a mask returns its input unchanged when nothing is masked, and staging keeps only the values it changes. Test: Task 2, `test_a_mask_that_changes_nothing_stages_nothing`.
3. **The struct of a generated insert.** The JSON-to-STRUCT cast refuses a missing or extra key, and the per-value retry then runs (`test_pipeline.py` asserts none ran). Expected: each generated insert declares the keys and types the deleted file declared. Test: Task 3, step 1 (the comparison before deleting) and `test_pipeline.py`.
4. **A workspace written by an older build.** The schema is now generated text. Expected: a reopened workspace gains a new column, a table that became a view is replaced, and the materialized fact tables are kept or dropped, as today. Test: `test_a_fact_table_that_no_longer_matches_the_schema_is_dropped_on_reopen`, `test_reopening_a_workspace_holding_the_pre_view_table_replaces_it_with_the_view`, `test_a_workspace_whose_endpoints_predate_a_column_a_view_reads_still_opens`, unchanged and green in Tasks 3 and 4.
5. **A carried column that masks nothing.** A view column marked `carried` is not staged. If it holds a value its base column does not, that value leaves unmasked. Expected: every value of a carried column that its mask would change is a value of the column it names. Test: Task 6, `test_a_carried_column_holds_only_values_of_the_column_it_names`, on a workspace where each carried column has rows.

---

### Task 1: `facts_diff.py` compares the shape of every view and every bundle

**Files:**
- Modify: `scripts/facts_diff.py`
- Test: `tests/scripts/test_facts_diff.py` (create it if it does not exist; read how other script tests import their script)

**Interfaces:**
- `--bundles`: after each analysis, `sextant module export <repo> --workspace <ws> --out <bundle>` with the same tree. Then for each `graph/*.parquet` and `facts/*.parquet`: the same file names on both sides; the same columns and types (`DESCRIBE SELECT * FROM read_parquet(?)`); the same rows in the same order (`SELECT row_number() OVER () AS n, * FROM read_parquet(?)`, `EXCEPT ALL` both ways, first row only side printed). `manifest.json` is compared without its time and digest fields (read which fields it has and name them in the script).
- The column comparison of the workspace covers views too: `_columns` reads `information_schema.columns` for base tables and views; the row comparison stays on base tables.

- [ ] **Step 1: Write the failing tests:** `test_bundles_with_one_row_in_another_order_differ` (two bundle folders written by DuckDB in the test, one file's rows swapped → a difference naming the file) and `test_a_view_with_another_column_type_differs` (two databases whose view `v` selects `1` and `'1'` → a difference naming `v`).
- [ ] **Step 2:** Run them. Expected: FAIL.
- [ ] **Step 3:** Add `--bundles` and the view columns.
- [ ] **Step 4:** Run the tests, then `facts_diff.py OLD_SRC <worktree>/src --bundles` on the fixtures. Expected: PASS, 0 differ.
- [ ] **Step 5:** Commit `test(facts_diff): compare the shape of every view and every bundle`.

### Task 2: `Table`, `Column`, the masks and `Schema`

**Files:**
- Create: `src/sextant/storage/duckdb/tables/__init__.py` (empty `TABLES = ()` for now), `tables/table.py`, `tables/masks.py`, `tables/schema.py`
- Test: `tests/storage/test_tables.py`

**Interfaces:**
- `masks.py`:
  - `Mask` (frozen): `staged_as: str`, `redact: Callable[[Redactor, str], str] | None`. `KeyedMask` (frozen): `staged_as: str`, `redact: Callable[[Redactor, str, str], str]` (key, value). The contract of `redact`: it returns its input when it masks nothing.
  - `ADDRESS` (`redact_text`), `GRAMMAR` (`redact_json`), `EVIDENCE` (`redact_condition_evidence`), `CANDIDATES` (`json.loads`, `redact_candidates`, and `json.dumps` only where the object changed), `PAYLOAD` (`redact=None`: the exporter stages it, as `_stage_fact_redactions` does today, for `export_tables` and `export_facts` both).
  - `CONFIG_VALUE` (`redact_value(key, value)`): one map for `resolved_config.value` by `key` and `config_entries.value` by `key_path`; it replaces `redacted_config_values` and `redacted_entry_values`, which apply the same call. `SCHEDULE_VALUE` (`redact_schedule_value(redactor, json.loads(keys), value)`).
  - `PLAIN`, `OMITTED`: sentinels. `Keyed(mask: KeyedMask, key: str)`, made by `keyed(mask, key)`. `Carried(table: str, column: str)`, made by `carried(table, column)`; only of a column whose mask is a `Mask`.
  - `MASKS`: the staging order, `(ADDRESS, GRAMMAR, EVIDENCE, CANDIDATES, CONFIG_VALUE, SCHEDULE_VALUE)`.
  - Each staging table has the columns `original, masked` (a `Mask`) or `key, value, masked` (a `KeyedMask`).
- `table.py`:
  - `Column(name: str, type: str, mask: Plain | Omitted | Mask | Keyed | Carried)`, frozen, three positional fields, no default.
  - Forms: `STORED`, `TEMPORARY`, `View(select: str)`, `FactView(select: str)` (a view over `raw_facts` that `load_facts` materializes).
  - Derivations: `Rows(distinct: bool = False, chunked: bool = False)`, `Reset(*tables: str)` (in the order given), `Statement(file: str)` (a file in `storage/duckdb/`).
  - `Table(name, columns, order, form, derivations, read=None, distinct=False)`, frozen. `order`: SQL terms, each starting with a column name (`"from_parameter NULLS LAST"`, `"value::VARCHAR"`, `'"group"'`, or `rowid`). `read`: the SQL of the named read where it is not the ordered read. `distinct`: the read and the export give each row of the exported columns once.
  - Methods: `create() -> str` (`CREATE TABLE IF NOT EXISTS` with every column; `CREATE OR REPLACE VIEW … AS <select>` for a view; `""` for `TEMPORARY`), `emptied() -> str` (`DELETE FROM t;`, or `CREATE OR REPLACE TEMP TABLE t (…);` for `TEMPORARY`), `inserted(rows: Rows) -> str` (the plain insert of the measure above: a `JSON` column passed as `VARCHAR` and cast, every name quoted), `ordered_read() -> str` (`read` if set; else `SELECT DISTINCT <columns not OMITTED>` if `distinct`, else `SELECT *`; `FROM t ORDER BY <order>`).
- `schema.py`, `Schema(tables: tuple[Table, ...])`, built once. The constructor refuses, with the name: two tables of one name, two derivations or reads of one name, an `order` term that names no column, a `Carried` that names no `Mask` column, a `Keyed` whose key is not a column, a `Reset` of an unknown table.
  - `create_sql: str` (each `create()` in order).
  - `derivation(name: str) -> tuple[str, bool]`: the SQL and whether it is chunked. `Reset` joins the `emptied()` of its tables; `Statement` reads its file once, when `Schema` is built.
  - `reads: Mapping[str, str]` (each table's `ordered_read()` under its name), `fact_reads: frozenset[str]` (the reads of `FactView` tables and of `raw_facts`), `fact_views: tuple[Table, ...]` (in order).
  - `exported: tuple[Table, ...]`: the tables with a column not `OMITTED`, sorted by name.
  - `export(name: str) -> str`: `SELECT <each column not OMITTED: t."c", or coalesce(m<i>.masked[::JSON for a JSON column], t."c") AS "c"> FROM <t, or (SELECT DISTINCT <exported columns> FROM t) when distinct> t LEFT JOIN <staged_as> m<i> ON m<i>.original = t."c"::VARCHAR` (a `Keyed`: `ON m<i>.key = t."<key>" AND m<i>.value = t."c"`; a `Carried`: the map of the column it names) `ORDER BY <order, each term prefixed with t.>`.
  - `staging(mask) -> str | None`: `SELECT DISTINCT "c"::VARCHAR AS original FROM t WHERE "c" IS NOT NULL UNION …` over every column of that mask that is not carried, in table order (a keyed mask: `SELECT DISTINCT "<key>" AS key, "c" AS value …`); None where no column has the mask.
- `tables/` imports `domain`, `application.resolve.passes.resolved_schedules` and `application.resolve.rules.condition_evidence` (as `bundle_export.py` does today) and nothing else of `application`.

- [ ] **Step 1: Write the failing tests** in `test_tables.py`, on an in-memory DuckDB and two small tables written in the test:
  - `test_a_table_is_created_filled_and_read_in_its_order`: `create()`, the insert of three rows through `named_sql.bound`, `ordered_read()` gives them in `order`.
  - `test_a_json_column_travels_as_text_and_is_cast`: a `JSON` column; the inserted value reads back as the same JSON text.
  - `test_a_reset_of_two_tables_empties_both` and `test_a_temporary_table_is_made_again_by_its_reset`.
  - `test_the_export_masks_only_its_masked_columns`: one `ADDRESS` column holding `https://u:p@h/x`; the staging, then the export, gives `https://h/x` and leaves the `PLAIN` column as it is; an `OMITTED` column is not in the result.
  - `test_a_keyed_mask_joins_on_its_key`: `CONFIG_VALUE` by `key`; `password` / `hunter2` is masked, `url` / `hunter2` is not.
  - `test_a_mask_that_changes_nothing_stages_nothing`: `CANDIDATES` on `[{"peer": "billing"}]` written with spaces DuckDB keeps; nothing staged; the export gives the same text.
  - `test_the_schema_refuses_a_name_twice`, `test_the_schema_refuses_an_order_term_of_no_column`, `test_a_carried_column_must_name_a_masked_column`.
  - `test_a_column_states_its_mask`: `Column("c", "TEXT")` raises `TypeError`.
- [ ] **Step 2:** Run them. Expected: FAIL (no module `tables`).
- [ ] **Step 3:** Write `table.py`, `masks.py`, `schema.py`.
- [ ] **Step 4:** Run the tests and the gates per commit. Expected: PASS, 0 differ (nothing uses the package yet).
- [ ] **Step 5:** Commit `refactor(storage): Table, Column, the masks and Schema`.

### Task 3: The tables own their schema and their derivations

**Files:**
- Create: one module in `tables/` per table, named as the table: the 28 of `schema.sql` and `route_requirements`, `channel_bindings` (`TEMPORARY`).
- Modify: `tables/__init__.py` (`TABLES`, `SCHEMA = Schema(TABLES)`), `workspace.py`, `schema.sql` (only the views stay), `tests/storage/test_workspace.py`
- Delete: the 26 `reset_*.sql`, the 21 plain `insert_*.sql`

**Interfaces:**
- `DuckDbWorkspace(path, memory_limit_mb=None, tables=TABLES)`: builds `Schema(tables)` once. It runs `schema.create_sql` and then the views left in `schema.sql`; `_add_columns_the_schema_has_gained` gets the two texts joined. `derive` takes the SQL and the chunk flag from `schema.derivation(name)`; `_NAMED_DERIVATIONS`, `_CHUNKED_DERIVATIONS`, `_ENDPOINT_CANDIDATES`, `_ROUTE_REQUIREMENTS`, `_CHANNEL_BINDINGS` and their comments go to the modules.
- The masks of each column, from `export_queries.py` and `bundle_export.py` as they are today: `ADDRESS` (`endpoints.path`, `.peer`, `open_questions.path`, `roots.path`, `endpoint_metadata.path`, `endpoint_existence.path`, `value_resolutions.value`, `hops.path`, `scheduled_work.expression`, `.name`, `resolved_schedules.expression`, `.name`), `GRAMMAR` (`return_flows.value`, `bean_conditions.expression`, `endpoint_existence.expression`, `config_existence.expression`), `EVIDENCE` (`bean_conditions.evidence`, `endpoint_existence.evidence`, `config_existence.evidence`), `CANDIDATES` (`open_questions.candidates`), `keyed(CONFIG_VALUE, "key")` (`resolved_config.value`), `keyed(SCHEDULE_VALUE, "keys")` (`resolved_schedules.value`), `PAYLOAD` (`raw_facts.payload`), `OMITTED` (`row_id` of `endpoints`, `endpoint_existence`, `endpoint_metadata`; every column of `participants`, `links`, `scan_reuse`, `resolve_stamp`, `route_requirements`, `channel_bindings`), `PLAIN` everywhere else. `endpoint_metadata` has `distinct=True`.
- The derivations, by owner (every other derivation is `"<table>_reset": Reset("<table>")` and `"<table>_insert": Rows()`):
  - `endpoints`: `endpoints` (`derive_endpoints.sql`, which stages `endpoint_candidates`), `endpoints_insert`, `endpoint_candidates_address`, `call_endpoints`, `endpoint_contracts`, `prefix_endpoint_paths`, `stamp_media`, `stamp_declared_response`, `stamp_declared_request`, `stamp_format`, `bind_request_shape`, `reclassify_protocol`, `borrowed_endpoints_drop`, `self_call_endpoints_drop` (each its `Statement`), `endpoints_reset`. `endpoint_candidates` stays the working table of those statements, with no module (its rows are a `CREATE … AS SELECT`), and the `endpoints` module says so.
  - `open_questions`: `prefix_question_paths`, `reclassify_open_questions` (statements). `endpoint_existence`: `endpoint_existence_insert` (statement), `endpoint_rows_follow` (`follow_endpoint_rows.sql`, which writes `endpoint_existence` first). `endpoint_metadata`: `endpoint_metadata_insert` (statement). `route_requirements`: `route_requirements_insert` (statement). `resolved_config`: `resolved_config_insert` (statement), `resolved_config_reset` = `Reset("resolved_config", "config_existence")`. `resolve_stamp`: `resolve_stamp_insert` (statement). `error_handlers`: `borrowed_error_handlers_drop` (statement).
  - `shapes`: `shapes` (`derive_shapes.sql`), `shapes_reset` = `Reset("shape_fields", "shapes")`. `shape_fields`: `shape_fields` (`derive_shape_fields.sql`), no reset of its own.
  - `bean_conditions`: `bean_conditions_insert` = `Rows(distinct=True)`, `bean_conditions_reset` = `Reset("bean_conditions", "interface_beans")`. `interface_beans`: `interface_beans_insert` = `Rows(distinct=True)`, no reset of its own.
  - `call_edges_insert`, `bound_receivers_insert` = `Rows(chunked=True)`; `reachability` (the insert keeps this name) = `Rows(chunked=True)`, and `reachability_reset`.
  - `raw_facts`: no derivation (`load_facts` writes it).
- `TABLES` is in the order of `schema.sql`, the two temporary tables last.

- [ ] **Step 1: The comparison first.** A script in the scratchpad (not committed) builds `Schema(TABLES)` beside the old files and, for each of the 21 plain inserts and 26 resets, compares the generated SQL with the file, normalized (comments and spaces removed). The struct keys and types must be equal; other differences are written in the ledger and must be spelling only (a quoted name, `TEXT` for `VARCHAR`). And it runs `create_sql` and the old `schema.sql` in two in-memory databases and compares `information_schema.columns` of every table. Expected: no difference of keys, types or columns.
- [ ] **Step 2: Write the failing tests** in `test_workspace.py`: `test_each_derivation_is_owned_by_one_table` (`Schema(TABLES)` answers each of the 72 derivation names of f4c9b067, listed in the test) and `test_every_table_in_the_database_is_declared` (after one resolve of `fixtures/orders-service`, every name in `duckdb_tables()` of the main database, `fact_*` aside, is a `Table` of `TABLES`). Rewrite the tests that read `_NAMED_DERIVATIONS` (the cache rule at line 3035, the broken statement at 3127) to read `Schema`. Run them. Expected: FAIL.
- [ ] **Step 3:** Write the 30 modules, `TABLES`, and change `workspace.py`. Delete the 47 files and the tables from `schema.sql`.
- [ ] **Step 4:** Run the gates per task. Expected: PASS, 0 differ, `test_pipeline.py` records no per-value retry.
- [ ] **Step 5:** Commit `refactor(storage): each table owns its schema and its derivations`.

### Task 4: The views own themselves, and `schema.sql` goes

**Files:**
- Create: one module in `tables/` per view: `documents`, `selected_documents`, `symbols`, `annotations`, `config_entries`, `call_sites`, `method_returns`, `constants`, `field_writes` (`FactView`), `call_edges_by_callee`, `roots_by_address`, `symbol_beans`, `endpoint_conditions`, `bean_presence`, `candidate_presence` (`View`)
- Modify: `tables/__init__.py`, `workspace.py`, `tests/storage/test_workspace.py`, `tests/architecture/test_source_rules.py`, `tests/application/test_fastapi_conditions.py`, `tests/architecture/test_project_register.py`, `scripts/guard_check.py`
- Delete: `schema.sql`

**Interfaces:**
- The `SELECT` of each view moves verbatim into its module, as a string constant; `guard_check.py`'s two edits of `schema.sql` (`beans.registration-ROUTES-combine-by-OR`, the `served_by` join) point at `bean_presence.py` and `endpoint_conditions.py` and find the same text.
- The masks: `call_sites.arguments`, `.guards`, `annotations.args`, `method_returns.value`, `.guards`, `constants.value`, `field_writes.value`, `.guards` = `GRAMMAR`; `config_entries.value` = `keyed(CONFIG_VALUE, "key_path")`; `bean_presence.evidence` = `EVIDENCE`; `endpoint_conditions.path` = `carried("endpoints", "path")` (staged from the view today: the same values, without a second evaluation of the view), `.expression` = `carried("bean_conditions", "expression")`, `.evidence` = `carried("bean_conditions", "evidence")`; `candidate_presence.evidence` = `carried("bean_presence", "evidence")`; `roots_by_address.path` = `carried("roots", "path")`; `PLAIN` everywhere else.
- `DuckDbWorkspace`: runs `schema.create_sql` alone. `_FACT_VIEWS` goes; `_materialize_facts` and `_reuse_or_drop_materialized_facts` read `schema.fact_views` and each one's `select`. `_fact_view_definitions_from_catalog` goes: the module holds the `SELECT`.
- `test_source_rules.py` checks the table names of `TABLES` for `message_`. `test_fastapi_conditions.py` looks for `NOT_EVALUATED` in `bean_presence.TABLE.form.select`. `test_project_register.py`: D01's evidence is `storage/duckdb/tables/__init__.py`.

- [ ] **Step 1: The comparison first.** The script of Task 3, step 1, compares `DESCRIBE` of every view between `create_sql` and the old `schema.sql`, on an empty database and on the workspace of `fixtures/orders-service`. Expected: no difference.
- [ ] **Step 2: Write the failing test:** `test_no_sql_file_creates_a_table_of_the_schema` (no `.sql` file under `storage/duckdb/` holds `CREATE TABLE` or `CREATE VIEW`; `CREATE OR REPLACE TEMP TABLE endpoint_candidates` is the one allowed). Rewrite the tests that import `_FACT_VIEWS` (lines 2744 to 2810, and 3015) to read `SCHEMA.fact_views`. Run it. Expected: FAIL.
- [ ] **Step 3:** Write the 15 modules; delete `schema.sql`; change the workspace and the three tests and the guards. Run `guard_check.py` for the two moved guards. Expected: each is caught.
- [ ] **Step 4:** Run the gates per task. Expected: PASS, 0 differ.
- [ ] **Step 5:** Commit `refactor(storage): each view owns its select, and schema.sql goes`.

### Task 5: A table owns its read

**Files:**
- Modify: the table modules, `derived_queries.py`, `fact_queries.py`, `named_sql.py`, `read_only.py`, `workspace.py`, `tests/storage/test_workspace.py`

**Interfaces:**
- Each of the 41 reads that has the name of a table goes to that table. Where the read is `SELECT *` (or every column in order) `FROM t ORDER BY` the export's order, the module sets `order` and no `read`. Else the module sets `read` to the old SQL verbatim, with its comment: `annotations`, `field_writes`, `method_returns`, `endpoint_existence`. `endpoint_metadata` sets `distinct=True` and no `read`.
- `named_sql.NAMED_QUERIES = {**FACT_QUERIES, **DERIVED_QUERIES, **SCHEMA.reads}`, and `run_named(connection, name, params, queries=NAMED_QUERIES)`. `fact_queries.FACT_ONLY = frozenset(FACT_QUERIES) | SCHEMA.fact_reads`. `DuckDbWorkspace` uses its own `Schema`'s reads and fact reads, so a table given to it is read too.
- Four tables get a read they did not have: `raw_facts`, `symbols`, `call_edges_by_callee`, `roots_by_address`. No code asks for them.

- [ ] **Step 1: The comparison first.** A script in the scratchpad runs each moved read, old SQL and new SQL, on the resolved workspaces of `fixtures/orders-service` and `py-healthchecks`, and compares the rows in order. Expected: equal for all 41.
- [ ] **Step 2: Write the failing test:** `test_a_read_with_the_name_of_a_table_is_that_tables` (no key of `FACT_QUERIES` or `DERIVED_QUERIES` is a table name). Run it. Expected: FAIL.
- [ ] **Step 3:** Move the reads.
- [ ] **Step 4:** Run the gates per task. Expected: PASS, 0 differ.
- [ ] **Step 5:** Commit `refactor(storage): a table owns its read`.

### Task 6: The export is written from the masks

**Files:**
- Modify: `bundle_export.py`, `workspace.py`, `scripts/guard_check.py`, `tests/storage/test_workspace.py`
- Delete: `export_queries.py`
- Test: `tests/storage/test_tables.py`, `tests/storage/test_workspace.py`

**Interfaces:**
- `BundleExporter(connection, schema: Schema)`. `export_tables`: stages each mask of `MASKS` from `schema.staging(mask)` through its `redact`, stages `PAYLOAD` as today, writes `schema.export(name)` for each of `schema.exported`, drops every staged table, and returns the names. `export_facts` does not change.
- `DuckDbWorkspace.schema_objects` goes (only tests call it). `EXPORT_QUERIES`, `EXPORTED_TABLES`, the eight `REDACTED_*` names and the mask unions go. The reasons of the masks (the comment block of `export_queries.py`, the comments of the unions) go to `masks.py` and to the columns.
- `read_only.py`: `READ_ONLY_TABLES` stays; its test (line 4031) reads `SCHEMA.exported`.
- The guards that edit `export_queries.py` (`redaction.endpoint-METADATA-masks-the-endpoints-path`, `workspace.the-address-ordering-carries-every-roots-column`, `schedules.a-configured-VALUE-is-masked-on-export`, `schedules.a-NAME-is-masked-at-every-exit`) and `bundle_export.py` (`schedules.an-EXPRESSION-is-masked-on-export`) edit the column that now holds the rule (its mask becomes `PLAIN`, or the `path_kind` column of `roots_by_address` is dropped).

- [ ] **Step 1: Write the failing tests:**
  - In `test_tables.py`, `test_an_addition_is_one_place`: a table written in the test with a `PLAIN`, an `ADDRESS` and an `OMITTED` column and a `Rows()` insert; `DuckDbWorkspace(path, tables=(*TABLES, extra))`; `derive("<name>_insert", rows=…)`, `query("<name>")`, `export_tables`; the parquet has the address masked and no `OMITTED` column. Nothing in `src` is edited for it.
  - In `test_workspace.py`, `test_a_secret_in_each_masked_column_leaves_masked`: a workspace where each table of `TABLES` that `derive` can fill gets one row through its derivations (or a plain `INSERT` for the tables only a statement fills) with a credential (`https://u:hunter2@h/x`) in every column of a `Mask`, a key `password` beside every `Keyed` column, and facts written as `test_no_exported_table_ships_a_credential_another_one_masks` writes them; the rows join so that every view has at least one row (the test asserts it). No file of the bundle holds `hunter2`.
  - `test_a_carried_column_holds_only_values_of_the_column_it_names`, on the same workspace: for each `Carried` column, each value its mask would change is a value of the named column, and the column has at least one row.
  - Rewrite `test_every_table_and_view_in_the_schema_is_exported` to the new contract: the bundle holds one file for each of `SCHEMA.exported` and no other; `participants`, `links`, `scan_reuse`, `resolve_stamp` are not exported because each of their columns is `OMITTED`. Rewrite the tests at lines 927, 960, 3462 to the same contract.
  - Run them. Expected: FAIL.
- [ ] **Step 2:** Write the export from `Schema`; delete `export_queries.py`; move the guards. Run `guard_check.py` for the five moved guards. Expected: each is caught.
- [ ] **Step 3:** Run the gates per task. Expected: PASS, 0 differ (`--bundles`: same files, columns and rows in order).
- [ ] **Step 4:** Commit `refactor(storage): the export is written from the masks of the columns`.

### Task 7: The end of the part

- [ ] **Step 1:** Documents: `docs/components/D01-graph-schema.md` (where a table is declared, the masks on the columns), `docs/RUNBOOK.md`, `docs/PROJECT.md`, `docs/components/D02-catalog-schema.md` where they name `schema.sql` or the export lists; the 11 comments in `src/` and the test docstrings that name `schema.sql` name the table's module. `CHANGELOG.md`, under Changed: "**A table owns all of itself** (SEXTANT-603, part 7 of 8)…".
- [ ] **Step 2:** One review of the whole branch by a fresh reviewer on the most capable model, started before the long gates, with this plan's Review Focus. Fixes.
- [ ] **Step 3:** The full suite, one time. Expected: no failure, about 27 minutes, hard limit 75. Then `tests/storage` and `tests/architecture` on Python 3.12 (a scratch uv venv, with `uv pip install --no-deps .` for the package data).
- [ ] **Step 4:** `facts_diff.py --bundles` between `main` and the branch on the fixtures and the 12 Python pins, then on Home Assistant with `--jobs 1`, and `field_check.py` on the 19 pins. Expected: 0 differ, 19 `ok`.
- [ ] **Step 5:** Home Assistant, cold, on a `cp -cR` clone in the scratchpad with `.sextant` deleted, under `/usr/bin/time -l` with no `timeout`. Memory at most 9.91 GB, instructions at most 5% above Part 6.
- [ ] **Step 6:** Count again, and put before and after in the pull request: the places a new exported table touches in `storage/` (today `schema.sql`, a reset file, an insert file, `_NAMED_DERIVATIONS`, a read, `EXPORT_QUERIES`, a mask list → its module and one line of `TABLES`); the files of `storage/duckdb/` (−48 `.sql`, −1 `.py`, +45 modules and 3 of the package).
- [ ] **Step 7:** The pull request `refactor: a table owns all of itself (SEXTANT-603, part 7 of 8)` against `main`. Merging is the user's decision. Delete every temporary file; the worktree goes when the pull request merges.

## Calls I made (correct any)

1. **`OMITTED` is a mask, and a table with only `OMITTED` columns is not in the bundle.** It replaces the exclusion list of `schema_objects` (system scope, how the workspace was built, temporary tables) with a statement on each column, so the spec's "no default" holds for these tables too.
2. **`CONFIG_VALUE` is one map for `resolved_config` and `config_entries`.** Both call `redact_value(key, value)`, so one map of (key, value) gives the same mask for each row. Today they are two maps only because the keys have two spellings, and a join on the pair does not need one spelling.
3. **`endpoint_conditions.path` becomes `carried("endpoints", "path")`.** Today the view is evaluated a second time to stage it. The view copies `endpoints.path`, so the masks are the same and the view is not evaluated again.
4. **`endpoint_candidates` gets no module.** A statement makes it with `CREATE … AS SELECT` and only statements read it. Its columns would be a copy of that `SELECT`. The `endpoints` module names it and says why.
5. **The statements stay in `storage/duckdb/`.** Moving them into `tables/` would move 25 files and 5 guard paths and change nothing else.
6. **A statement that writes several tables belongs to the first one it writes** (`follow_endpoint_rows.sql` → `endpoint_existence`).
7. **The carried test checks only the values that the mask would change.** `candidate_presence.evidence` also holds `compiler` where `bean_presence` has no row, and `compiler` is never masked.
8. **`DuckDbWorkspace` takes `tables`.** The test of an addition must add a table without editing `src`; the default is `TABLES`, so no caller changes.
9. **Each task starts with a comparison script against the old files, in the scratchpad.** The old SQL is deleted in the same task, and `facts_diff` shows a difference only on a fixture that reaches it.

## What this plan does not do

- Part 8 (report and sections).
- The cross-table reads of `derived_queries.py` and `fact_queries.py` (`boundary_*`, `question_*`, the distributions, `value_edges`) stay where they are.
- `egress/export/index.py` (the index bundle) does not change.
- The 25 statements that stay are not rewritten or split.
