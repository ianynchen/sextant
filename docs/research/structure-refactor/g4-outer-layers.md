# Refactor map G4: outer layers

Files: `egress/render/document.py`, `ingress/catalogs/yaml_source.py`, `storage/duckdb/workspace.py`, `api.py`.
Line numbers are physical lines of the current files. "Code" = loc.py counting (estimates are +-15%).
Cross-job call edges below come from an AST scan of top-level names, not from reading every body.

Summary: 45 new modules. Largest new module: `fact_queries.py` (~430, data). Largest stay-behind: `YamlCatalogSource` file (~410).
No file needs the 800 hard limit. The four files are mostly flat function collections (document, yaml_source, api)
or data (workspace), so the split is mostly "move top-level names", not class surgery.

---------------------------------------------------------------------------------------------------

## 1. `egress/render/document.py` (2,233 code lines, 4,268 physical)

**Size.** Biggest functions: `assemble_module_document` 1643-2071 (239 code), `_candidate_line` 1390-1597 (87),
`_scheduled_work_sections` 2098-2203 (79), `_site_entries` 2644-2717 (65). No class over 300. Everything else is under 60.
So the file is big because it has ~150 small top-level definitions, not because of one giant unit.

**Jobs (one line each).**

| # | Job | Names (line ranges) | Code |
|---|-----|---------------------|------|
| 1 | Hold the shared document value types and the run primitives | `_runs` 275, `_runs_to_markdown` 306, `_text` 318, `_code` 326, `_shape_ref` 332, `MachineHeading`..`MachineDiagram` 343-495, `HEADING_LEVELS`, `DetailEntry` 399, `EnrichmentSection` 497, `StaleNoticeSection` 513, `ClaimRedactionError` 245, `_NONE_RECORDED` 2084 and the other small cell constants 2084-2095, `_cell` 2326 | ~95 |
| 2 | Hold the known-gap text | `_GAPS` 96-196 | ~90 |
| 3 | Spell a wire address, peer and handler as cells | `_PROTOCOL_QUALIFIED`/`_VERBED`/`_VERBLESS`/`_VERB_OPTIONAL` 197-236, `_wire_identity`..`_handler_identity` 538-780 | ~95 |
| 4 | Say a bean or endpoint condition in words | `_BeanConditions`, `_bean_conditions`, `_bean_of`, `_opt`, `_masked_evidence`, `_condition_entries`, `_existence_entries`, `_shared_root_condition`, `_route_*`, `_presence_*`, `_reason_words`, `_json_words`, `_condition_words`, `_competitor_words`, `_where_words` 783-1200 | ~300 |
| 5 | Build one endpoint's detail entries | `_detail_header` 1201, media/format/via/fails_with/throws/library-gap 1215-1356, `_REFUSAL_*` 1359-1387, `_candidate_line` 1390-1597 | ~160 |
| 6 | Build the scheduled-work and error-handler sections | `_scheduled_work_sections`..`_configured_values` 2074-2323, `_error_handler_sections` 2286 | ~155 |
| 7 | Build the trace section: tables and per-trace detail | `_TRACE_*` 2367-2455, `_traces_drawn_sentence`, `_trace_sections`, `_root_addresses`, `_trace_detail`, `_trace_step_table`, `_call_cell`, `_returns_cell`, `_returned_value`, `_reaches_cell` | ~200 |
| 8 | Build the alternative-candidate entries of a trace step | `_candidate_sites` 2599 .. `_spelled` 2762 | ~135 |
| 9 | Build the sequence diagram view of a trace | `_sequence_view` 2907 .. `_trace_elision` 3254 | ~190 |
| 10 | Build the type-header, coverage and derivation items | `_type_header_items` 3257 .. `_unresolved_derivation_items` 3388 | ~115 |
| 11 | Build the contract nodes and shape tables | `_fields_by_shape` 3429 .. `_streaming_entry` 3871 | ~200 |
| 12 | Interleave enrichment claims into the sections | `_Anchors` 3874, `_interleave` 3923, `_redacted_claim` 3987 | ~65 |
| 13 | Serialize the sections as markdown | `markdown_document` 4022 .. `_ticked` 4265 | ~125 |
| 14 | Compose the sections of the module document | `render_module_document` 1600, `assemble_module_document` 1643, `_DEFAULT_REDACTOR` 242 | ~275 |

No rest finding: every top-level name fits a job.

**Who calls whom.** Strict DAG, read bottom-up:
`1 <- 3 <- 4 <- (5, 6, 7)`; `1,3,4 <- 8`; `7 <- 9`; `{1} <- {2? no} 10, 11, 12, 13`; `14` calls 1-12 and 13.
Two false cycles in the current layout, both only constants/helpers placed in the wrong spot:
- 6 -> `_cell` (defined with 7's constants) and 7 -> `_NONE_RECORDED` (defined in 6). Fix: both go to module 1 (leaf).
- 5 -> `_REFUSAL_*` is internal to 5 (they sit next to `_candidate_line`).
Cross edges that must stay one-way: 7 -> 4 (`_masked_evidence`, `_reason_words`), 6 -> 4 (`_BeanConditions`, `_condition_entries`), 7 and 4 -> 3 (`_short_handler`, `_wire_address`), 12 -> 1.
No shared state: module-level constants only. `_DEFAULT_REDACTOR` is one immutable instance used as a default argument; it stays in module 14 (one object).

**Proposed modules** (all in `egress/render/`; each job is the one sentence in the table):
- `document_model.py` (job 1) ~95
- `document_gaps.py` (job 2) ~90
- `wire_cells.py` (job 3) ~95
- `condition_words.py` (job 4) ~300
- `detail_items.py` (job 5) ~160
- `work_sections.py` (job 6) ~155
- `trace_tables.py` (job 7) ~200
- `trace_candidates.py` (job 8) ~135
- `trace_sequence.py` (job 9) ~190
- `coverage_items.py` (job 10) ~115
- `contract_shapes.py` (job 11) ~200
- `claim_interleave.py` (job 12) ~65
- `markdown_lines.py` (job 13) ~125
- `document.py` stays (job 14) ~275, and re-exports the public names `ClaimRedactionError`, `Machine*`, `DetailEntry`, `EnrichmentSection`, `StaleNoticeSection`, `HEADING_LEVELS`, `AssembledDocument`, `markdown_document`, `render_module_document`, `assemble_module_document` (api.py and html.py import these from `document`).
Optional, not needed for size: cut `assemble_module_document` (239 code) into one builder per section. That is a refactor of a function, not a move; do it in its own later commit, if at all.

**Import cycles.** None, once `_cell` and `_NONE_RECORDED` go to module 1. Order: 1 <- 2,3 <- 4 <- 5,6,7,8 <- 9 <- 14; 10,11,12,13 only import 1.

**Risks.**
- Private names crossing modules (rename to public in the new module): `_runs/_text/_code/_shape_ref` (-> `runs/text/code/shape_ref`), `_short_handler`, `_wire_address`, `_BeanConditions`, `_condition_entries`, `_masked_evidence`, `_reason_words`, `_cell`, `_NONE_RECORDED`, `_inline_descriptor`, `_redacted_claim`, `_Anchors`.
- Tests importing private names from `document` (retarget the import; the tests do not change otherwise): `_GAPS` (tests/egress), `_VERBED_PROTOCOLS`, `_VERBLESS_PROTOCOLS` (3 lazy imports in tests), `_Anchors`, `_code`, `_contract_nodes`, `_interleave`, `_returned_value`, `_runs`, `_runs_to_markdown`, `_sequence_view`, `_shape_anchor_id`, `_shape_display_name`, `_text`, `_trace_sections`, `_row`; `tests/egress/test_render_html.py` also imports `_STYLE` from `html` (not moved). Docstrings in tests cite `document._disambiguated_shape_names`, `document._verdict_lines`.
- `scripts/guard_check.py`: ~29 `Edit` anchors with `path="sextant/egress/render/document.py"` or `_DOCUMENT`. Each `find` text moves with its function, so every one must be re-pointed to the new file. A guard that points to the old file fails the "anchor text was edited away" check. Suggest one pass with a script that locates each `find` text.
- Docs: `docs/components/M07-renderer.md` names `render/document.py` (re-read and update names).
- `sextant.resources.code_identity` hashes every package file by path and bytes: the first run after the split re-analyses everything once (expected, not a bug).
- `application/resolve/shapes/arguments._UNREADABLE_HOST` is imported privately by document (existing, not changed).

**Not a pure move.** None.

**Order.** Each step: move, retarget tests/guards, run suite.
1. `document_model.py` + `document_gaps.py` (leaf, also moves `_cell`/`_NONE_RECORDED`).
2. `wire_cells.py`, `condition_words.py`.
3. `detail_items.py`, `work_sections.py`.
4. `trace_tables.py`, `trace_candidates.py`, `trace_sequence.py` (one commit; they reference each other).
5. `coverage_items.py`, `contract_shapes.py`.
6. `claim_interleave.py`, `markdown_lines.py`.
7. Update `guard_check.py` anchors + docs (can ride with each step; at the latest here).

---------------------------------------------------------------------------------------------------

## 2. `ingress/catalogs/yaml_source.py` (1,959 code, 2,936 physical)

**Size.** `YamlCatalogSource` 45-730 (404 code, 686 physical). Methods: `server_model` 90-239 (111 code), `load` 546-730 (97), `not_hand_offs` 37, `key_reads` 30, `value_model` 30, rest under 25. Module functions: `_check_shape_model` 1299-1490 (183 code), `_check_bean_model` 1499-1624 (110), `_dispatch` 2790-2878 (71), `_hand_off_effect` 2122-2188 (65), `_dispatch_registrations` (~60).
The class is only a method set over `self._directory` (no memo, no cache). Every method is a pure function of the directory. No class surgery is needed: the class (404 code) fits under 500 as it is.

**Jobs.**

| # | Job | Names | Code |
|---|-----|-------|------|
| 1 | Read the catalog directory through the CatalogSource port | `_SAFE_LOADER`, `_parsed`, `_load`, `YamlCatalogSource` (all 11 methods) 30-730 | ~410 |
| 2 | Hold the field readers shared by every check | `_required` 1755, `_closed` 2059, `_closed_or_absent` 2037, `_arg_index` 2932, `_is_argument_reference` 1662, `_REFERENCE_KEYS` 2351, `_CONDITION_KINDS` 1266, `_check_probe` 1493 | ~70 |
| 3 | Give each catalog entry its identities | `_HOP_KEYS`..`_constructor_identities` 747-1060: `_declared_method`, `_identities`, `_matching_keys`, `_identity`, `_hoisted`, `_check_class_arg`, `_check_made_by` | ~160 |
| 4 | Attach shape, step and client models to a catalog | `_shape_model_of`, `_MODEL_DIRECTORIES`, `_with_step_model`, `_with_client_model`, `_step_identity`, `_named_model`, `_bean_model_of` 1062-1264 | ~125 |
| 5 | Validate a shape model | `_SHAPE_MODEL_KEYS`..`_check_shape_model` 1271-1490 | ~210 |
| 6 | Validate a bean model | `_check_bean_model`, `_INJECTIONS`/`_NAMES_RECIPE`, `_check_names_recipe`, `_LADDER_KEYS`, `_check_injection` 1499-1742 | ~200 |
| 7 | Read the detect section of a catalog | `_declaration_only`, `_detect_required`, `_detect_satisfied_by`, `_SLICE_KINDS`, `_slice_outside`, `_DISTRIBUTION_NAME`, `_coordinates`, `_detect_superseded_by` 1744-1971 | ~100 |
| 8 | Read the server-model words and terminals | `_server_key`, `_server_words`, `_server_word`, `_dispatcher` 1973-2035, `_TERMINAL_ROUTES`, `_terminals` 2081-2117 | ~90 |
| 9 | Read the hand-off, returns and environment-read entries | `_REFUSALS`, `_hand_off_effect`, `_RETURNS_*`, `_returns_argument`, `ENVIRONMENT_READ`, `KEY_READ`, `_environment_read` 2119-2318 | ~140 |
| 10 | Check argument references in a request body | `_KEYWORD_ARGUMENT_STYLES`..`_check_argument_references` 2320-2443 | ~100 |
| 11 | Read and check the dispatch blocks | `_CATALOG_ROOT_KINDS`, `_root_kind`, `_declared_calls`, `_dispatch_registrations/_sends/_receives/_views/_implementations`, `_check_object`, `_check_lambda_arg`, `_DISPATCH_*`, `_dispatch`, `_names_a_key_class`, `_registers`, `_check_mechanisms` 2445-2930 | ~370 |

No rest finding.

**Who calls whom (AST edges).**
- Class (job 1) calls 2, 3, 4, 5, 6, 7, 8, 9, 10, 11. It is the only caller of 3, 4, 7, 8, 11.
- 4 calls nothing of its own file except the class passing it data; 5 -> 2 (`_check_probe`, `_is_argument_reference`, `_CONDITION_KINDS`).
- 6 -> 2 (`_REFERENCE_KEYS`, `_CONDITION_KINDS`).
- 8 -> 2 (`_required`). 9 -> 2 (`_closed`, `_arg_index`, `_is_argument_reference`). 10 -> 2.
- Today there are four back edges (10 -> 6 `_is_argument_reference`, 6 -> 10 `_REFERENCE_KEYS`, 6 -> 5 `_CONDITION_KINDS`, 5 -> 6 `_check_probe`), which are cycles between the checks. Module 2 is the fix: those four helpers are all shared leaves, so they go to the bottom.
State: `YamlCatalogSource` holds only `self._directory`; `_models` is the one helper that reads it, no memo.

**Proposed modules** (all in `ingress/catalogs/`):
- `yaml_source.py` (job 1; keeps `YamlCatalogSource`) ~410
- `catalog_fields.py` (2) ~70
- `entry_identities.py` (3) ~160
- `model_attachment.py` (4) ~125
- `shape_model_check.py` (5) ~210
- `bean_model_check.py` (6) ~200
- `detect_fields.py` (7) ~100
- `server_entries.py` (8) ~90
- `effect_entries.py` (9) ~140
- `argument_checks.py` (10) ~100
- `dispatch_blocks.py` (11) ~370
Optional later (not a move): split `YamlCatalogSource.server_model` (111 code) and `_check_shape_model` (183 code) into steps.

**Import cycles.** None after module 2 exists: 2 <- 5,6,8,9,10; 3,4,7,11 import only 2 or nothing; class imports all. `catalog_fields` imports nothing from the package.

**Risks.**
- Private names crossing modules (rename public): `_required`, `_closed`, `_closed_or_absent`, `_arg_index`, `_is_argument_reference`, `_check_probe`, `_REFERENCE_KEYS`, `_CONDITION_KINDS`, `_identities`, `_hoisted`, `_matching_keys`, `_check_made_by`, `_declared_method`, plus the ~25 `_check_*`/reader functions the class calls (all become module-public in their new files).
- Tests importing private names: `tests/application/test_fluent_registrations.py` and `tests/application/test_call_engines.py` import `_hoisted`; `tests/ingress/test_catalog_source.py:42` asserts `yaml_source._SAFE_LOADER is yaml.CSafeLoader` (stays, since `_SAFE_LOADER` stays in job 1). Docstrings/comments citing `yaml_source._identities`, `_matching_keys`, `_constructor_identities`, `_HOP_KEYS` (tests/architecture, test_shadow_mode, test_values) and in src: `application/resolve/beans.py:130`, `bean_conditions.py:423`, `shapes/made_by.py:72,79`, `shadow.py:469`, `engines/fluent.py:3519`, `shapes/client_base.py:28`. Comments only; update the module names.
- `scripts/guard_check.py`: 12 anchors with `path="sextant/ingress/catalogs/yaml_source.py"` (e.g. lines 7950-7967). Re-point per function.
- Docs: `docs/components/D02-catalog-schema.md`, `D04-config-and-exclusion.md` name `yaml_source`.
- `api._catalog_hash` comment names `_models` (stays).
- Catalog-loading error text includes function names? Not checked: grep error strings for `_check_` before moving.

**Not a pure move.** None.

**Order.**
1. `catalog_fields.py` (leaf; resolves the four back edges).
2. `dispatch_blocks.py` (largest, independent).
3. `shape_model_check.py`, `bean_model_check.py`.
4. `entry_identities.py`, `model_attachment.py`, `detect_fields.py`.
5. `server_entries.py`, `effect_entries.py`, `argument_checks.py`.
Each step: update the class's imports, retarget `_hoisted` tests and `guard_check.py` anchors, run suite.

---------------------------------------------------------------------------------------------------

## 3. `storage/duckdb/workspace.py` (1,715 code, 3,286 physical)

**Size.** `DuckDbWorkspace` 2502-3286 (444 code). Methods: `_stage_redactions` 2902-3075 (111 code), `federate` 32, `_add_columns_the_schema_has_gained` 31, `_stage_fact_redactions` 34, `schema_objects` 26, others under 25. Data: `_NAMED_QUERIES` 18-1447 (700 code), `_EXPORT_QUERIES` 1551-1926 (217), `_NAMED_DERIVATIONS` 2043-2166 (74), `_FACT_ONLY` 1952-2025 (60).
So 60% of the file is SQL text in dict literals. The class is 444 code lines.

**Jobs.**

| # | Job | Names | Code |
|---|-----|-------|------|
| 1 | Hold the SQL of the queries that read loaded facts | the 56 `_FACT_ONLY` names inside `_NAMED_QUERIES` (351 code), `_FACT_ONLY` 1952, `_DECODED_COLUMNS` 2038, `_FACT_VIEWS` 2178, `_fact_table` 2199 | ~430 |
| 2 | Hold the SQL of the queries that read derived tables | the 24 derived-table names + `system_*` + `participants`, `links` + `question_*` + `boundary_*` (187+23+86+50) | ~345 |
| 3 | Bind parameters and run a named statement | `_NAMED_QUERIES` merge, `_NAMED_DERIVATIONS` 2043-2166, `_JSON`, `_bound` 2206, `_CHUNK_ROWS`, `_CHUNKED_DERIVATIONS`, `_run_named` 2262 | ~130 |
| 4 | Hold the SQL of the export projection | `_EXPORT_QUERIES` 1551-1926, `_EXPORTED_TABLES` 1931 | ~220 |
| 5 | Name the temp tables a run stages | `_REDACTED_*` x8 1486-1511, `_ENDPOINT_CANDIDATES`, `_ROUTE_REQUIREMENTS`, `_CHANNEL_BINDINGS` 1517-1529 | ~12 |
| 6 | Export tables and facts with redaction | `export_tables` 2800, `export_facts` 3077, `_stage_redactions` 2902, `_stage_fact_redactions` 3115, `_stage_map` 2892, `_drop_staged` 2885, `_staged_payloads` | ~210 |
| 7 | Open a workspace or bundle read-only | `READ_ONLY_TABLES`, `_sql_string`, `_WORKSPACE_FILE`, `_LOOKED_FOR`, `_json_document`, `_block`, `_required`, `_names`, `ReadOnlyGraph` 2328, `_views`, `open_read_only`, `_open_workspace`, `_open_bundle` 2279-2463 | ~130 |
| 8 | Federate participant workspaces into views | `_FEDERATED_VIEWS` 2478, `StaleParticipantError` 2470, `federate` 3201, `_object_kinds` 3264 | ~65 |
| 9 | Upgrade the schema and load the fact tables | `_TABLES_NOW_VIEWS` 2499, `_drop_tables_the_schema_made_views` 2553, `_add_columns_the_schema_has_gained` 2567, `load_facts` 2625, `_fact_view_definitions_from_catalog`, `_materialize_facts`, `_reuse_or_drop_materialized_facts`, `_columns_of` | ~125 |
| 10 | Be the Workspace port over one DuckDB connection | `__init__`, `derive`, `_derive_once`, `query`, `once`, `_read`, `schema_objects`, `close`, `DuckDbOutOfMemory` | ~170 |

No rest finding.

**Who calls whom; the core's state.** Core (job 10) keeps `_connection` (98 uses in tests), `_fact_reads` (rows read since the last load), `_folds`/`_folding` (`once`), `_per_value_retries` (5 test uses). These are the memos; scope = this instance, cleared by `load_facts`. They stay in the core and do not move. Collaborators:
- `FactStore(connection)` (job 9) owns `_fact_view_definitions`. Interface: `upgrade_schema(schema_text)`, `load(fact_root) -> int`, `reuse_or_drop()`. The core calls it from `__init__` and `load_facts`; after `load` the core clears `_fact_reads`, `_folds` and asks the exporter to drop its cache.
- `BundleExporter(connection)` (job 6) owns `_staged_payloads` (the per-export cache). Interface: `export_tables(dest, redactor)`, `export_facts(dest, redactor)`, `invalidate()`. It reads jobs 4 and 5.
- `federate` (job 8): a function `federate(connection, participants)`; no state.
- Core calls 3 (`run_named`), 1/2 (through `NAMED_QUERIES`), `FACT_ONLY`, `DECODED_COLUMNS`.
- 7 (read-only) reads only `READ_ONLY_TABLES`, `_sql_string`, `_views`; it does not touch the core. `_sql_string` is shared by 7 and 8 -> put it in `named_sql.py` (job 3) as public `sql_string`.
- `schema_objects` (core, 26 code) reads job 5 names. It stays in the core.
The workspace port interface (`load_facts`, `derive`, `query`, `once`, `export_tables`, `export_facts`, `schema_objects`, `federate`, `close`) stays on `DuckDbWorkspace` unchanged; each of those methods becomes a one-line delegation where it moves.
SQL files stay in the same directory, so `_SQL_DIR = Path(__file__).parent` is still right for the new modules (`fact_store.py` reads `schema.sql`).

**Proposed modules** (all in `storage/duckdb/`):
- `fact_queries.py` ~430 (job 1: dict `FACT_QUERIES`, `FACT_ONLY`, `DECODED_COLUMNS`, `FACT_VIEWS`, `fact_table`)
- `derived_queries.py` ~345 (job 2: dict `DERIVED_QUERIES`)
- `named_sql.py` ~130 (job 3: `NAMED_QUERIES = {**FACT_QUERIES, **DERIVED_QUERIES}`, `NAMED_DERIVATIONS`, `bound`, `run_named`, `sql_string`, chunk constants)
- `export_queries.py` ~220 (job 4)
- `temp_tables.py` ~12 (job 5; the one place the staged names live)
- `bundle_export.py` ~210 (job 6, class `BundleExporter`)
- `read_only.py` ~130 (job 7)
- `federation.py` ~65 (job 8)
- `fact_store.py` ~125 (job 9, class `FactStore`)
- `workspace.py` stays ~170 (job 10) and re-exports `READ_ONLY_TABLES`, `open_read_only`, `ReadOnlyGraph`, `StaleParticipantError`, `DuckDbOutOfMemory`, so that `api.py` and the ~120 test/script imports of `DuckDbWorkspace`/`open_read_only` do not change.
Check at move time that `_NAMED_QUERIES` has no key in both halves (they are unique dict keys today, so a clean partition is a pure move). `_EXPORT_QUERIES["documents"]` reads `_NAMED_QUERIES["documents"]`; import it from `fact_queries`.

**Import cycles.** None: 1,2,4,5 are leaves (data); 3 imports 1,2; 6 imports 4,5 (+ domain/application redaction helpers as now); 9 imports 1 (`FACT_VIEWS`) only; 8 imports 3 (`sql_string`); core imports 3,5,6,8,9. The contract "outer groups never import one another" is unaffected; all stays in `storage`.

**Risks.**
- Private names crossing modules (rename public): `_NAMED_QUERIES`, `_FACT_ONLY`, `_DECODED_COLUMNS`, `_FACT_VIEWS`, `_fact_table`, `_bound`, `_run_named`, `_sql_string`, `_EXPORT_QUERIES`, `_EXPORTED_TABLES`, the 11 `_REDACTED_*`/temp names.
- Tests importing private names: `tests/storage/test_workspace.py:33` imports `_EXPORTED_TABLES`, `_FACT_VIEWS` (and `workspace_module`; check which attributes it reads); one test calls `workspace._stage_fact_redactions` (it moves to `BundleExporter`; keep a delegating method or retarget); `workspace._connection` (98), `_per_value_retries` (5), `_folds` (1) stay on the core. All `tests/**/conftest` and 100+ files that import only `DuckDbWorkspace` are unaffected.
- `scripts/guard_check.py`: ~9 anchors `path=_WORKSPACE` (constant at line 164; used at 1614, 3750, 3895, 3924, 3975, 4004, 4018, 6676, 6690, 6724). The `find` texts are SQL inside `_NAMED_QUERIES`/`_EXPORT_QUERIES`/`_stage_redactions`; each is re-pointed to `fact_queries.py`, `derived_queries.py`, `export_queries.py` or `bundle_export.py`. `_WORKSPACE` stops being one path; it needs a small per-anchor path.
- Docs: `docs/components/D01-graph-schema.md` lines ~1510-1522 name `workspace.py::_NAMED_QUERIES`; `docs/open-issues.md:993,1016` cite `_EXPORT_QUERIES` and a verify-grep on `workspace.py`. Update.
- `tests/storage/test_workspace.py` pins the per-instance cache and the "every schema object has an export query" ratchet; both keep their behaviour but read the names from new modules.
- `code_identity` changes once (cache invalidation only).

**Not a pure move.** None. (The `_staged_payloads` cache moving into `BundleExporter` keeps its scope: per workspace instance, cleared at `load_facts`.)

**Order.**
1. `temp_tables.py` + `export_queries.py` + `named_sql.py` pieces that are data only (`fact_queries.py`, `derived_queries.py`): pure data moves; one commit each.
2. `read_only.py`, `federation.py` (independent functions).
3. `fact_store.py` (class, state `_fact_view_definitions`).
4. `bundle_export.py` (class, state `_staged_payloads`; retarget the one test).
5. Guard anchors + docs (ride with steps 1-4).

---------------------------------------------------------------------------------------------------

## 4. `api.py` (1,294 code, 2,317 physical)

**Size.** `_enrich` 1525-1814 (194 code), `system_analyze` 1980-2151 (128), `_analyze_reactor` 1031-1120 (62), `_analyze` 1123-1207 (~70), `_run_analyze` 921-985. No class over 100 lines (result dataclasses are small). The file is a flat list of ~75 top-level names.

**Constraint.** `sextant.api` public names must keep importing. Converting `api.py` to a package `sextant/api/` with `__init__.py` re-exporting is the only way to split it. The layer name `api` and the import contract stay valid (a package is still `sextant.api`).
Public names to re-export: `SextantError`, `DetectionError`, `NotAnalyzedError`, `ConfigurationError`, `EnrichmentError`, `DiffRefusedError`, `AnalyzeOptions`, `ModuleOutcome`, `AnalyzeResult`, `RenderResult`, `SystemResult`, `EnrichResult`, `ExportResult`, `DiffOptions`, `DiffResult`, `analyze`, `render`, `enrich`, `enrich_async`, `export`, `system_analyze`, `query`, `diff`, `observability`, `QUESTIONS`, `DEFAULT_ENVIRONMENT`.

**Jobs.**

| # | Job | Names | Code |
|---|-----|-------|------|
| 1 | Define the error types | `SextantError`..`DiffRefusedError` 221-266 | ~6 |
| 2 | Define the option and result types | `AnalyzeOptions`..`DiffResult`, `_EnrichOutcome` 270-430 | ~50 |
| 3 | Choose detectors and scanners for a module | `FirstAccepting`, `_DETECTORS`, `_KnownModuleDetector`, `_JvmDescriptorInterpreter`, `_scanners`, `_memory_shares`, `_skip_reason`, `_module_json_row`, `_modules_json_path`, `_root_relative` 432-587 | ~95 |
| 4 | Read a module's git and catalog identity | `_git`, `_commit_of`, `_remote_of`, `_module_commit_of`, `_catalog_hash`, `_workspace_dir_of` 588-661 | ~35 |
| 5 | Manage the results layout on disk | `_MODULE_RESULT_*`, `_remove_other_layout`, `_remove_module_results`, `_results_of`, `_modules_sharing`, `_refuse_if_shared*`, `_stale_stamps`, `_refuse_if_unanalyzed` 662-841 | ~100 |
| 6 | Read a module's settings | `_redactor_for`, `_results_name_of`, `_overlay_for`, `_enrich_defaults_for` 842-905 | ~25 |
| 7 | Run the analyze pipeline | `_ANALYZE_GC_THRESHOLDS`, `_fewer_collections`, `_run_analyze`, `_analyzed`, `_analyze_reactor`, `_analyze`, `analyze` 906-1240 | ~235 |
| 8 | Rebuild the report and write the rendered outputs | `_with_conditions`, `_reconstructed_report`, `_assembled_sections`, `_write_rendered_outputs`, `_stale_of`, `_render`, `render` 1243-1490 | ~175 |
| 9 | Build the enrichment tools and run enrichment | `_jailed_roots_of`, `_tool_executor_for`, `_tool_definition_json`, `_enrich`, `enrich`, `enrich_async` 1492-1893 | ~250 |
| 10 | Export a bundle | `_export`, `export` 1895-1970, `_SYSTEM_*` constants stay with 11 | ~55 |
| 11 | Link the modules of a reactor | `_SYSTEM_WORKSPACE`, `_SYSTEM_DOCUMENT`, `DEFAULT_ENVIRONMENT`, `system_analyze` 1971-2151 | ~130 |
| 12 | Answer a query over a workspace | `QUESTIONS`, `query` 2156-2186 | ~16 |
| 13 | Diff two boundary sources | `_DEFAULT_DIFF_OPTIONS`, `_side_redactor`, `diff` 2196-2284 | ~65 |
| 14 | Return the observability map | `observability` 2286 | ~10 |

No rest finding. `__init__.py` = imports + re-exports (no code).

**Who calls whom (AST edges).** Leaves: 1, 4. Then 2 (types), 5 (-> 1, 4, 3 for `_modules_json_path`), 6 (-> 1, 4), 3 (-> 2). Callers: 7 (-> 1, 2, 3, 4, 5); 8 (-> 5, 6, 4, 1, 2); 9 (-> 5, 6, 8's `_assembled_sections/_stale_of/_write_rendered_outputs`, 1, 2, 4); 10 (-> 4, 5, 6, 1, 2); 11 (-> 3, 5, 6, 8 `_with_conditions`, 10 `_SYSTEM_*`? only constants, 1, 2); 12 (-> 10? `query` calls `_export`... check at move; 4, 5, 1); 13 (-> 4, 5, 6, 1, 2). No cycles. `diff` shows in the AST scan as a name hit inside the results group only because of a parameter name (false edge).
State: no memo, no module state other than constants and `_DETECTORS` (a list used as a registry; keep it in `detection.py`, same list object).

**Proposed modules** (new package `sextant/api/`):
- `errors.py` ~6, `results.py` ~50 (jobs 1-2)
- `detection.py` ~95 (3), `module_identity.py` ~35 (4), `layout.py` ~100 (5), `module_settings.py` ~25 (6)
- `analysis.py` ~235 (7), `report.py` ~175 (8), `enrichment.py` ~250 (9)
- `export.py` ~55 (10), `system.py` ~130 (11), `query.py` ~16 (12), `diff.py` ~65 (13), `observability.py` ~10 (14)
- `__init__.py`: re-exports only.
Every module is under 250. Many are small; if the user prefers fewer files: merge 12-14 into `queries.py` (~90) and 4+6 into `module_inputs.py` (~60).
`_enrich` (194 code) and `system_analyze` (128) are large functions; the file limit does not need them split. Optional later.

**Import cycles.** None if built in the order of the DAG above. `api` modules may import each other (same package, same layer). They must not import `sextant.cli`.

**Risks (the main risk of this group).**
- **Tests that patch names on `api` stop working** once the code that reads them moves out of `__init__`: a `monkeypatch.setattr(api, "X", ...)` replaces the attribute in the package namespace only, and the moved function reads its own module's global. Affected today: `_DETECTORS` (tests/cli/test_app.py:1469, 1758, 1814; tests/application/test_detect_repository.py reads it), `DuckDbWorkspace` (test_app.py:1870, tests/api/test_composition.py:258), `_analyze_stage` (test_composition.py:280), `_analyzed` (tests/api/test_facade.py:232), `_run_analyze` (test_detect_repository.py:254), `catalogs_dir` (tests/api/test_analyze_reuse.py:445), `api.subprocess.run` (test_facade.py:214; `subprocess` is the shared module, so this still works if `api` keeps an attribute `subprocess`, else retarget to `sextant.api.module_identity.subprocess`). Each must be retargeted to the module that now owns the name. A test that is not retargeted would still pass vacuously or fail with AttributeError; so run the suite after every step and grep each name before moving it.
- Tests that call private `api._x` (retarget the import or access; do not re-export privates): `_skip_reason` (10), `_analyze_reactor` (6), `_analyze` (5), `_redactor_for` (3), `_memory_shares` (3), `_tool_executor_for` (4, including `tests/cli/test_app.py` and `tests/api/test_composition.py` docstrings), `_workspace_dir_of`, `_results_of`, `_reconstructed_report`, `_fewer_collections`, `_catalog_hash`, `_remote_of`, `_module_commit_of`, `_commit_of`, `_enrich`, `_ANALYZE_GC_THRESHOLDS`, `from sextant.api import _with_conditions` (tests/api/test_link_conditions.py).
- `src/sextant/cli/app.py` uses `api._analyze`, `api._render`, `api._export`, `api._enrich` (private, cross-layer). Give them public names in the new modules (`analysis.analyze_modules` etc.) and re-export from `__init__` under those names, or have `cli` import the submodules. Either way `cli/app.py` changes by renames only.
- `scripts/guard_check.py`: ~13 anchors `path="sextant/api.py"` (lines 1320, 1435, 1448, 1505, 1519, 1533, 1547, 3234, 3251, 3659, 3878 and the `_API` constant at 192). Re-point per function.
- Docs: `docs/components/D04-config-and-exclusion.md` names `api.py`; comments in `resources.py`, `agents/tradewind.py`, `cli/app.py`, `yaml_source._models` (`api._catalog_hash`) name `sextant.api`.
- `sextant.api.__file__` becomes `.../api/__init__.py`; one test reads `api.__file__` (check it: it may compute a package root).
- `code_identity` changes once.

**Not a pure move.** None in behaviour. The test patches above are mechanical retargets, but each is a place where a stale patch would silently stop applying; list them as the acceptance check for each step.

**Order.**
1. Convert `api.py` to `api/__init__.py` unchanged (git mv; one commit; suite passes).
2. Leaves: `errors.py`, `results.py`, `module_identity.py`, `module_settings.py`.
3. `detection.py`, `layout.py` (retarget `_DETECTORS`, `_skip_reason`, `_memory_shares` tests).
4. `report.py`, `enrichment.py`, `export.py`.
5. `analysis.py` (retarget `_analyzed`, `_run_analyze`, `_analyze_stage`, `DuckDbWorkspace`, `catalogs_dir` patches).
6. `system.py`, `query.py`, `diff.py`, `observability.py`; reduce `__init__` to re-exports.
7. Guard anchors + docs + `cli/app.py` renames (ride with each step).

---------------------------------------------------------------------------------------------------

## Cross-file notes

- Order across the four files: `workspace.py` data first (lowest risk, pure data), then `yaml_source.py`, then `document.py`, and `api.py` last (the patch retargets make it the riskiest).
- `scripts/guard_check.py` needs one helper change before any of the four: let a guard's `path` be resolved by searching the package for the `find` text (or list the new path per anchor). Otherwise ~63 anchors are hand edited across the four files (document ~29, api ~13, yaml_source 12, workspace ~9).
- `code_identity` (resources.py) hashes path+bytes of every package file: each commit invalidates local analysis caches once; no code change needed.
- No new global or static mutable state in any proposal. Existing module constants move as constants. The only mutable module-level object is `api._DETECTORS` (a list registry) which stays one object in `detection.py`.
