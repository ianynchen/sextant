# Refactor map g4: outer layers (render document, YAML catalogs, DuckDB workspace, api)

Read from `HEAD` `a958e097` (corrected in part 9A; the draft was read before the g5-g3b rulings
and from top-level names only). "Code" = code lines (`scripts/code_lines.py`: blanks, comments
and docstrings are not counted; a string expression that is not a docstring is code). Line
numbers are physical lines of `a958e097`, decorators included.

**How this map was made (9A).** An AST pass over every top-level unit and every method of the
four files reads every name a unit loads: module names, `self.<attr>` reads and writes, and the
names in string annotations, with the unit's own locals and parameters taken away. It groups
the reads by the proposed module of each unit; "Calls between modules" below is that pass's
output. Cycles: Tarjan over the proposed import edges, `TYPE_CHECKING` included. None of the
four files has `from __future__ import annotations`, a `TYPE_CHECKING` block or a local import:
an annotation is evaluated when its `def` or class runs (Python 3.12 floor), so an
annotation-only read is a run-time import edge. Readers of a crossing name were checked in
every `src`, `tests` and `scripts` file. Estimates = moved code lines + new glue + an import
block (treat the import part as +-5).

**Rules this map follows.** One job per module and per class, in one sentence with no "and";
each module at most 500 code lines. A name goes where its readers are (ruling 7-readers); a
name read by two or more modules sits in the lowest module they all import and is that
module's entry point. No import cycle, at run time or under `TYPE_CHECKING`. Moves first, then
one rename commit per original file (ruling 4C-names). Every memo, cache and registry keeps its
scope. A collaborator holds its own inputs, never the core (ruling 6A-core). The `Workspace`
port does not change. The public `sextant.api` names stay importable.

## Summary

| File now | Code | Proposed files (est. code) |
|---|---|---|
| egress/render/document.py | 2230 | document_model 75, document_gaps 90, wire_cells 95, condition_words 315, detail_items 168, schedule_sections 137, error_sections 33, trace_tables 222, trace_candidates 120, trace_sequence 182, coverage_items 118, contract_shapes 208, claim_interleave 75, markdown_lines 136, document 355 |
| ingress/catalogs/yaml_source.py | 1959 | catalog_fields 52, argument_checks 115, shape_model_check 216, bean_model_check 192, effect_entries 183, entry_identities 166, model_attachment 132, detect_fields 130, server_entries 44, dispatch_blocks 358, yaml_source 470 |
| storage/duckdb/workspace.py | 1715 | fact_queries 352, derived_queries 342, named_sql 33, export_queries 228, read_only 152, bundle_export 207, workspace 375 |
| api.py | 1294 | package `sextant/api/`: errors 6, results 52, module_identity 30, layout 120, module_settings 15, analysis 340, rendering 140, enrichment 280, bundles 62, system 200, questions 18, boundary_diff 63, observability_map 24, `__init__` 75 |

40 new modules and one new package; three files keep their names, `api.py` becomes
`api/__init__.py`. Largest: `yaml_source.py` about 470 (411 moved code plus about 60 import
lines: it imports the entry points of ten modules), `workspace.py` about 375, `dispatch_blocks.py`
about 358, `document.py` about 355 (276 plus about 80 import lines), `fact_queries.py` about
352. `yaml_source.py` is the one module near 500: Y7 measures it and stops if it is over.

Functions over 100 code lines (all listed in `test_function_size.py`; all move whole, none is
taken apart, none keeps its file over 500): `assemble_module_document` 239 (stays),
`api._enrich` 194 (to `api/enrichment.py`), `_check_shape_model` 183 (to
`shape_model_check.py`), `system_analyze` 128 (to `api/system.py`),
`YamlCatalogSource.server_model` 111 (stays), `DuckDbWorkspace._stage_redactions` 111 (to
`bundle_export.py` as `BundleExporter._stage_redactions`), `_check_bean_model` 110 (to
`bean_model_check.py`).

Classes: one class is split, `DuckDbWorkspace` (444 code lines, two jobs: it runs the analysis
database through the port, and it writes a masked bundle with its own memo); see section 3.
`YamlCatalogSource` (404 code, 11 methods, holds only `self._directory`) stays whole: one job,
the `CatalogSource` port. No other class is over 60 code lines.

Import graph: see "Calls between modules" in each section (arrows are "imports"; every edge
counted). No new module imports the file it came from, and no cycle exists at run time or under
`TYPE_CHECKING`. The `api` package stays the `sextant.api` layer of the import-linter `layers`
contract (`cli -> api -> ingress | storage | egress | agents -> application -> domain |
resources`); imports inside the package are free. Submodules import from submodules, never
`from sextant.api import` (the package would be half initialised). `pyproject.toml`
`[project.scripts]` names `sextant.cli.app:cli` only: no entry point changes.

---------------------------------------------------------------------------------------------------
## 1. `egress/render/document.py` (2230 code, 4265 physical)

**Size.** `assemble_module_document` 1640-2068 (239, listed), `_candidate_line` 1390-1594 (87),
`_scheduled_work_sections` 2095-2200 (79). About 150 small top-level definitions; no class over
40 code lines. Imports about 25.

**Jobs and proposed modules** (all siblings in `egress/render/`; no package, no re-exports;
importers are updated).

| Module | Job (one sentence) | Contents (physical lines) | Moved code |
|---|---|---|---|
| `document_model.py` | Defines the typed values an assembled document is made of. | `Run` with the string expression after it (255-269, 14 code), `_runs`, `_text`, `_code`, `MachineHeading`, `_HEADING_MARKERS`, `HEADING_LEVELS`, `MachineParagraph`, `MachineList`, `MachineTable`, `DetailEntry`, `MachineDetail`, `MachineSection`, `MachineDiagram`, `EnrichmentSection`, `StaleNoticeSection`, `Section`, `AssembledDocument`, `_NONE_RECORDED` | 70 |
| `document_gaps.py` | Holds the text of each known gap the document names. | `_GAPS` 93-182 | 90 |
| `wire_cells.py` | Spells a wire address, a peer or a handler as a table cell. | `_PROTOCOL_QUALIFIED`, `_VERBED_PROTOCOLS`, `_VERBLESS_PROTOCOLS`, `_VERB_OPTIONAL_PROTOCOLS` 194-233; `_wire_identity` 535 to `_handler_identity` 776 | 89 |
| `condition_words.py` | Says a bean or endpoint condition in words. | `_BeanConditions` 779 to `_where_words` 1195 | 303 |
| `detail_items.py` | Builds the detail entries of one endpoint. | `_detail_header` 1198 to `_candidate_line` 1594, `_MEDIA_*` and `_REFUSAL_*` included | 161 |
| `schedule_sections.py` | Builds the scheduled-work sections of the document. | `_SCHEDULED_HEADERS`, `_REFUSED_RESOLUTION`, `_NOT_IN_THE_CODE`, `_NOT_TIED_DOWN`, `_DOES_NOT_APPLY`; `_scheduled_work_sections` 2095 to `_configured_values` 2280 | 129 |
| `error_sections.py` | Builds the error-handler sections of the document. | `_ERROR_HEADERS`, `_error_handler_sections` 2283, `_cell` 2323 | 27 |
| `trace_tables.py` | Builds the trace sections of the document. | `_TRACE_HEADERS` 2364 to `_trace_detail` 2593; `_reaches_cell` 2762 to `_returned_value` 2901 | 212 |
| `trace_candidates.py` | Builds the alternative-candidate entries of a trace step. | `_candidate_sites` 2596 to `_spelled` 2759, the three `_shared_lines` overloads included | 113 |
| `trace_sequence.py` | Draws a trace as a sequence-diagram view. | `_sequence_view` 2904 to `_trace_elision` 3251 | 175 |
| `coverage_items.py` | Builds the items of the Coverage section. | 3254-3423 | 114 |
| `contract_shapes.py` | Describes the payload shapes of the module's contracts. | `_shape_ref`; `_fields_by_shape` 3426 to `_streaming_entry` 3867 | 202 |
| `claim_interleave.py` | Places enrichment claims among the machine sections. | `ClaimRedactionError`, `_Anchors` 3870, `_interleave`, `_redacted_claim` | 69 |
| `markdown_lines.py` | Writes an assembled document as markdown. | `_runs_to_markdown`; `markdown_document` 4019 to `_ticked` 4265 | 129 |
| `document.py` (stays) | Assembles the module document from the report. | `_DEFAULT_REDACTOR` 239, `render_module_document` 1597, `assemble_module_document` 1640-2068 | 276 |

**Calls between modules** (body reads; arrows are "imports"). `document_model` <- every other
module. `wire_cells` <- `condition_words`, `trace_tables`, `trace_candidates` (`_short_handler`,
`_wire_address`), `document` (the six cell functions, `_handler_fallback` among them). `condition_words` <-
`schedule_sections`, `error_sections` (`_BeanConditions`, `_condition_entries`),
`trace_candidates` (`_masked_evidence`, `_reason_words`), `document`. `trace_sequence` <-
`trace_tables` (`_sequence_view`, `_trace_elision`), `trace_candidates` (`_sequence_labels`).
`trace_candidates` <- `trace_tables` (`_candidate_entries`). `document` imports
`document_gaps`, `detail_items`, `coverage_items`, `contract_shapes`, `claim_interleave`,
`markdown_lines` (`markdown_document`), `schedule_sections`, `error_sections`, `trace_tables`,
`trace_candidates` (`_candidate_sites`). The others read only the model. No cycle.

**State.** None: module constants only (`_DEFAULT_REDACTOR` is built once at import and stays in
`document.py`, its one reader).

**Readers (7-readers).** Every moved name has a reader in its module, or it is that module's
entry point. Entry points read only by `document.py`: `_GAPS`, the six cell functions of
`wire_cells`, `_bean_conditions`, `_existence_entries`, `_shared_root_condition`,
`_detail_header`, `_MEDIA_LEGEND`, `_media`, `_format`, `_via_entry`, `_fails_with_entry`,
`_library_gap_item`, `_throws_by_root`, `_candidate_line`. `HEADING_LEVELS` is read by `html.py`
only; it is an entry point of the model, beside `_HEADING_MARKERS`. `render_module_document`
is read by tests only and stays the file's public entry point.

**Other importers.** `html.py`: `HEADING_LEVELS`, `AssembledDocument`, `EnrichmentSection`,
`Machine*`, `Run`, `Section`, `StaleNoticeSection` from `document_model`; `_shape_anchor_id`
from `contract_shapes` (a private name today; public after D-R). `api`: `AssembledDocument`
(`document_model`), `ClaimRedactionError` (`claim_interleave`), `assemble_module_document`
(`document`), `markdown_document` (`markdown_lines`). `scripts/field_check.py` `_contracts`: a
function-local import of `_contract_nodes`.

---------------------------------------------------------------------------------------------------
## 2. `ingress/catalogs/yaml_source.py` (1959 code, 2937 physical)

**Size.** `YamlCatalogSource` 45-730 (404 code, 11 methods; `server_model` 111, listed).
`_check_shape_model` 1300-1493 (183, listed), `_check_bean_model` 1500-1627 (110, listed). The
rest are small functions and key tables. Imports about 20.

**Jobs and proposed modules** (all in `ingress/catalogs/`).

| Module | Job (one sentence) | Contents (physical lines) | Moved code |
|---|---|---|---|
| `yaml_source.py` (stays) | Reads the catalog directory through the `CatalogSource` port. | `_SAFE_LOADER` 30, `_parsed` 34, `_load` 38, `YamlCatalogSource` 45-730, `KEY_READ` 2277 | 411 |
| `catalog_fields.py` | Checks the fields that many catalog blocks share. | `_declaration_only` 1745, `_required` 1756, `_closed_or_absent` 2038, `_closed` 2060, `_CATALOG_ROOT_KINDS`, `_ROOT_KIND_STYLES`, `_root_kind` 2446-2475 | 47 |
| `argument_checks.py` | Checks the argument references of a catalog call entry. | `_is_argument_reference` 1663; `_KEYWORD_ARGUMENT_STYLES` 2321 to `_check_argument_references` 2380-2445 | 111 |
| `shape_model_check.py` | Checks a shape model file. | `_SHAPE_MODEL_KEYS` 1272 to `_check_shape_model` 1300-1493, `_check_probe` 1494 | 212 |
| `bean_model_check.py` | Checks a bean model file. | `_CONDITION_KINDS` 1266, `_check_bean_model` 1500, `_INJECTIONS`, `_NAMES_RECIPE`, `_EMPTY_RECIPES`, `_check_names_recipe` 1633, `_LADDER_KEYS`, `_check_injection` 1684 | 188 |
| `effect_entries.py` | Reads the catalog entries that state what a library call does. | `_TERMINAL_ROUTES` 2082, `_terminals`; `_REFUSALS` 2120 to `_returns_argument` 2209; `ENVIRONMENT_READ` 2275, `_environment_read` 2280, `_arg_index` 2933 | 176 |
| `entry_identities.py` | Reads the producer identities a catalog declares. | `_HOP_KEYS` 747 to `_constructor_identities` 997-1061 (`_declared_method`, `_identities`, `_matching_keys`, `_identity`, `_hoisted`, `_check_class_arg`, `_check_made_by` included) | 161 |
| `model_attachment.py` | Attaches the model files to the catalogs that name them. | `_SHAPE_MODEL_BLOCKS` 1062 to `_bean_model_of` 1241-1265 | 127 |
| `detect_fields.py` | Reads the detect block of a library catalog. | `_detect_required` 1764 to `_detect_superseded_by` 1940-1973 (`_slice_outside`, `_coordinates` included) | 125 |
| `server_entries.py` | Reads the server entries of a catalog. | `_server_key` 1974, `_server_words`, `_server_word`, `_dispatcher` 2018-2037 | 40 |
| `dispatch_blocks.py` | Reads the dispatch blocks of a catalog. | `_HANDLER_POSITIONS` 2476 to `_check_mechanisms` 2913-2932 | 350 |

**Calls between modules.** `argument_checks` <- `shape_model_check`, `bean_model_check`,
`effect_entries` (`_is_argument_reference`). `catalog_fields` <- `effect_entries` (`_closed`).
`yaml_source` imports every other module (the class is the only reader of their entry points).
No cycle.

**State.** `_parsed` is a process-wide `functools.cache` memo over the parsed YAML text. It stays
in `yaml_source.py` beside `_load`, its one caller, so the memo stays one object with the same
scope (the draft said "no memo, no cache"; wrong). The class holds only `self._directory`.

**Readers (7-readers).** `KEY_READ` stays: its reader is the class. `_CONDITION_KINDS` is read
by the bean check only, `_check_probe` by the shape check only, `_arg_index` by the effect
entries only. `_is_argument_reference` (read by three modules) and `_REFERENCE_KEYS` sit in
`argument_checks`, the lowest module the three import. `_root_kind` is read by the class only:
it is an entry point of `catalog_fields` (the draft put it in the dispatch blocks).

---------------------------------------------------------------------------------------------------
## 3. `storage/duckdb/workspace.py` (1715 code, 3286 physical)

**Size.** `_NAMED_QUERIES` 18-1485 (119 entries, 688 code). The 8 `_REDACTED_*` names
1486-1509, the 3 derivation temp names 1517-1529, `_EXPORT_QUERIES` 1551-1930,
`_EXPORTED_TABLES` 1931, `_FACT_ONLY` 1952 (56 names, 60 code), `_DECODED_COLUMNS` 2038,
`_NAMED_DERIVATIONS` 2043 (74), `_FACT_VIEWS` 2178, `_fact_table` 2199, `_JSON` 2203, `_bound`
2206, `_CHUNK_ROWS`, `_CHUNKED_DERIVATIONS` 2258, `_run_named` 2262, `READ_ONLY_TABLES` 2279 to
`_open_bundle` 2434-2469 (`ReadOnlyGraph` 2328), `StaleParticipantError` 2470,
`_FEDERATED_VIEWS` 2478, `_TABLES_NOW_VIEWS` 2499, `DuckDbWorkspace` 2502-3286 (444 code;
`_stage_redactions` 2902-3076, 111, listed).

**Jobs and proposed modules** (all in `storage/duckdb/`).

| Module | Job (one sentence) | Contents | Moved code |
|---|---|---|---|
| `fact_queries.py` | Holds the named queries that read only facts. | `FACT_QUERIES` (new name): the 56 entries of `_NAMED_QUERIES` whose names `_FACT_ONLY` holds, in their order, with their comments; `_FACT_ONLY = frozenset(FACT_QUERIES)` (new line, under the cache-rule comment that sits above `_FACT_ONLY` today); the 9 per-name comments of the `_FACT_ONLY` literal move onto their `FACT_QUERIES` entries | 350 |
| `derived_queries.py` | Holds the named queries that read derived tables. | `DERIVED_QUERIES` (new name): the other 63 entries, in their order; `_SQL_DIR` (the `value_edges` entry reads it) | 340 |
| `named_sql.py` | Runs a named query on a DuckDB connection. | `_NAMED_QUERIES = {**FACT_QUERIES, **DERIVED_QUERIES}` (new line), `_DECODED_COLUMNS`, `_JSON`, `_bound`, `_run_named`, `_sql_string` | 28 |
| `export_queries.py` | Holds the queries that write the tables of an export bundle. | the 8 `_REDACTED_*`, `_EXPORT_QUERIES`, `_EXPORTED_TABLES` | 226 |
| `read_only.py` | Opens a workspace or a bundle for reading only. | `READ_ONLY_TABLES` to `_open_bundle` (`ReadOnlyGraph`, `open_read_only` included) | 144 |
| `bundle_export.py` | Writes the workspace's tables to a bundle with the redactions applied. | new class `BundleExporter(connection)`: `export_tables`, `export_facts`, `_stage_redactions`, `_stage_fact_redactions`, `_stage_map`, `_drop_staged`, and a new `forget_staged_payloads()`; it holds `_connection` and `_staged_payloads` | about 202 |
| `workspace.py` (stays) | Runs the analysis database through the `Workspace` port. | `T`, `_ENDPOINT_CANDIDATES`, `_ROUTE_REQUIREMENTS`, `_CHANNEL_BINDINGS`, `_NAMED_DERIVATIONS`, `_FACT_VIEWS`, `_fact_table`, `_CHUNK_ROWS`, `_CHUNKED_DERIVATIONS`, `DuckDbOutOfMemory`, `StaleParticipantError`, `_FEDERATED_VIEWS`, `_TABLES_NOW_VIEWS`, `DuckDbWorkspace` core | about 350 |

The 119 keys of `_NAMED_QUERIES` are unique, and every one of the 56 `_FACT_ONLY` names is a
key. After W1, membership of `FACT_QUERIES` is the one statement of "this query reads only
facts": `_FACT_ONLY` is derived from it, so the split creates no second list to keep in step. Fact and derived entries alternate in 20 runs; each comment moves with the entry under
it. The merged dict changes key order only; every reader looks it up by key (`_run_named`, the
16 lookups in `_EXPORT_QUERIES`) or loops over it with a per-entry assertion (test_workspace
`test_the_cache_rule_holds_for_every_named_query_and_every_derivation`).

**The class split (port preserved).** The `Workspace` port (`application/ports/workspace.py`)
has the methods `load_facts`, `derive`, `query`, `once`, `federate`, `export_tables`,
`export_facts`, `close`. All eight stay on `DuckDbWorkspace` with the same signatures;
`export_tables` and `export_facts` become one-line delegations to `self._exporter`.
`schema_objects` (not a port method) stays on the core. `__init__` builds
`self._exporter = BundleExporter(self._connection)` in place of
`self._staged_payloads = None`. The six export methods read only `self._connection`, each
other and `_staged_payloads` (measured); `self._connection` is assigned only in `__init__`, so
the exporter's reference is never stale (the one test that swaps it, test_workspace
`_counting`, never exports). `load_facts` and `close` call
`self._exporter.forget_staged_payloads()` (new, one line: `self._staged_payloads = None`), so
every write of the memo stays in its owner. Why split: the class
is 444 code lines, `workspace.py` would be 547 plus imports with it whole, and the masked
export is its own job with its own memo and its own data. The two test `Spy` subclasses
(test_app, test_composition) call `super().__init__`, so they build the exporter too.

**State.** `_staged_payloads` (the masked-payload memo, keyed by `redactor.rule_set_hash`)
moves to `BundleExporter`: one per workspace instance, as now; it is cleared by `load_facts`
and `close` through `forget_staged_payloads()`, as now. test_workspace `test_reloading_facts_forgets_the_staged_payloads` pins
that scope. `_fact_reads`, `_folds`, `_folding`, `_per_value_retries`,
`_fact_view_definitions` and `_connection` stay on the core.

**Calls between modules.** `named_sql` imports `fact_queries`, `derived_queries`.
`export_queries` imports `named_sql` (16 entries read `_NAMED_QUERIES[...]`). `read_only`
imports `named_sql` (`_run_named`, `_sql_string`). `bundle_export` imports `export_queries`.
`workspace` imports `fact_queries` (`_FACT_ONLY`), `derived_queries` (`_SQL_DIR`: `__init__`
reads `schema.sql`, `_derive_once` the derivation files), `named_sql` (`_bound`, `_run_named`,
`_sql_string`), `export_queries` (the 8 `_REDACTED_*`, read by `schema_objects`),
`bundle_export`. No cycle. `_SQL_DIR` is `Path(__file__).parent`; in `derived_queries.py`, the
same directory, it is the same value.

**Readers (7-readers).** `_CHUNK_ROWS`, `_CHUNKED_DERIVATIONS`, `_NAMED_DERIVATIONS`,
`_FACT_VIEWS`, `_fact_table` are read only by the core: they stay (the draft moved them to
`named_sql`; tests patch `workspace_module._CHUNK_ROWS` and setitem `_NAMED_DERIVATIONS`, which
stay valid). The 3 derivation temp names are read by the core's `schema_objects`: they stay
(the draft's `temp_tables.py` is dropped). `_REDACTED_*` are read by `export_queries` (SQL
text), `bundle_export` and the core: they sit in `export_queries`.

---------------------------------------------------------------------------------------------------
## 4. `api.py` (1294 code, 2317 physical) -> package `sextant/api/`

**Size.** `_enrich` 1525-1814 (194, listed), `system_analyze` 1980-2151 (128, listed);
`_analyze` 1123-1207, `_analyze_reactor` 1031-1120, `_run_analyze` 921-985 are each under 70.
A 114-line module docstring, about 45 import statements, about 75 top-level names.

**Jobs and proposed modules.** A module name is never a public name of `__init__` (the draft's
`export.py`, `query.py`, `diff.py`, `observability.py` would collide with the functions of the
same name).

| Module | Job (one sentence) | Contents (physical lines) | Moved code |
|---|---|---|---|
| `errors.py` | Defines the errors the API raises. | the six error classes 221-266 | 6 |
| `results.py` | Defines the typed values each API call exchanges with its caller. | `AnalyzeOptions` 270 to `DiffResult` 393 (9 classes) | 48 |
| `module_identity.py` | Reads the identities a module's results are stamped with. | `_git` 588, `_commit_of`, `_remote_of`, `_module_commit_of`, `_catalog_hash` 616 | 27 |
| `layout.py` | Holds the rules for a module's analysis results on disk. | `_modules_json_path` 462, `_workspace_dir_of` 644, `_MODULE_RESULT_FILES`, `_MODULE_RESULT_FOLDERS`, `_MODULE_RENDERED`, `_remove_other_layout`, `_remove_module_results`, `_results_of`, `_modules_sharing`, `_refuse_if_shared`, `_refuse_if_shared_folder`, `_stale_stamps`, `_refuse_if_unanalyzed` 797, `_results_name_of` 857 | 113 |
| `module_settings.py` | Reads the settings a module's `.sextant.yml` declares. | `_redactor_for` 842, `_enrich_defaults_for` 882 | 10 |
| `analysis.py` | Analyzes a repository's modules into their workspaces. | `FirstAccepting` 432, `_DETECTORS` 456, `_root_relative`, `_skip_reason`, `_memory_shares`, `_scanners`, `_module_json_row`, `_KnownModuleDetector`, `_JvmDescriptorInterpreter`, `_ANALYZE_GC_THRESHOLDS` 906, `_fewer_collections`, `_run_analyze`, `_analyzed`, `_analyze_reactor`, `_analyze`, `analyze` 1210 | 292 |
| `rendering.py` | Renders a module's document from its workspace. | `_overlay_for` 868, `_reconstructed_report` 1307, `_assembled_sections`, `_write_rendered_outputs`, `_stale_of`, `_render`, `render` 1476 | 119 |
| `enrichment.py` | Enriches a module's document with model claims. | `_EnrichOutcome` 402, `_jailed_roots_of` 1492, `_tool_executor_for`, `_tool_definition_json`, `_enrich`, `enrich`, `enrich_async` 1863 | 260 |
| `bundles.py` | Exports a module's workspace as a bundle. | `_export` 1895, `export` 2188 | 54 |
| `system.py` | Links the analyzed modules of a repository into one system view. | `_with_conditions` 1243, `_SYSTEM_WORKSPACE`, `_SYSTEM_DOCUMENT`, `DEFAULT_ENVIRONMENT`, `system_analyze` 1980 | 180 |
| `questions.py` | Answers a named question from a module's workspace. | `QUESTIONS` 2156, `query` 2159 | 13 |
| `boundary_diff.py` | Compares the boundaries of two analyzed sides. | `_DEFAULT_DIFF_OPTIONS`, `_side_redactor`, `diff` 2196-2285 | 55 |
| `observability_map.py` | Reads the observability map a module's analysis wrote. | `observability` 2286 | 20 |
| `__init__.py` | Names the public Python API of Sextant. | the module docstring, imports, `__all__` | about 75 |

**Calls between modules.** `errors` <- `layout`, `module_settings`, `analysis`, `rendering`,
`enrichment`, `system`, `questions`, `boundary_diff`, `observability_map`. `results` <-
`analysis`, `rendering`, `enrichment`, `bundles`, `system`, `boundary_diff`. `module_identity`
<- `analysis` (`_catalog_hash`, `_commit_of`), `rendering` (`_commit_of`), `bundles`
(`_catalog_hash`, `_module_commit_of`, `_remote_of`), `system` (`_module_commit_of`).
`layout` <- every job module (`_workspace_dir_of`, `_refuse_if_unanalyzed`,
`_results_name_of`, `_modules_json_path`, `_remove_*`, `_results_of`, `_stale_stamps`,
`_refuse_if_shared_folder`). `module_settings` <- `rendering`, `enrichment`, `bundles`,
`system`, `boundary_diff`. `rendering` <- `enrichment` (`_assembled_sections`, `_stale_of`,
`_write_rendered_outputs`). No cycle (the `DiffResult -> diff` edge of the first pass was a
field name).

**State.** `_DETECTORS` is a module-level list (a registry); it moves to `analysis.py` as the
same object, beside its readers. No memo or cache in the file.

**`__init__.py` after A7** (house form of `values/__init__.py`: imports plus `__all__`;
R-ratchet2/3). It keeps the module docstring and re-exports 31 names: the 6 errors; the 9
result classes; `FirstAccepting`, `analyze`, `analyze_with_progress`; `render`,
`render_from_workspace`; `enrich`, `enrich_async`, `enrich_outcome_of`; `export`,
`export_from_workspace`; `system_analyze`, `DEFAULT_ENVIRONMENT`; `QUESTIONS`, `query`; `diff`;
`observability`. `SystemResult` is in the list though no module imports it (it is public
today). The foreign names that tests read through `api` today (`ObservabilityMap`,
`DuckDbWorkspace`, `DuckDbOutOfMemory`) are not re-exported: those reads go to the defining
modules.

**The four names `cli/app.py` uses.** `cli/app.py` calls `api._analyze`, `api._render`,
`api._export`, `api._enrich` (lines 100, 182, 239, 278). Each bare name is a public function
of `__init__` (`analyze`, `render`, `export`, `enrich`), so ruling 4C asks for a name that
says what each differs by from its public twin (read from the signatures at `a958e097`; none
of the four names occurs in `src`, `tests` or `scripts`):
- `_analyze` -> `analyze_with_progress`. The public `analyze` already takes every option
  (`AnalyzeOptions`: `allow_resolve`, `shadow`, `workspace_dir`, `memory_limit_mb`); `_analyze`
  differs by the progress hooks (`progress_factory`, `on_module`) and by returning
  `(result, multi_module)`, the flag the CLI prints by.
- `_render` -> `render_from_workspace`. It differs only by `workspace_dir`: `render(path)`
  always reads `<path>/.sextant`, `_render` reads the folder the caller names (`--workspace`).
- `_export` -> `export_from_workspace`. It differs by `workspace_dir` (as `_render`) and by
  `out_dir`, an optional folder for the bundle; the workspace is the main difference, shared
  with render.
- `_enrich` -> `enrich_outcome_of`. It returns `_EnrichOutcome`, the superset the CLI prints
  (both dry-run paths, the other two documents), not `EnrichResult`; it also takes the raw
  CLI flags (`model_flag` among them, which the public `enrich` does not have), `on_report`
  and `workspace_dir`. A `<noun>_of` name for the value it returns.
Between commits, `__init__` imports the private name from its new module so that `api._x`
resolves for `cli/app.py` (T2-reexports; no test patch sits on one). A-R renames them and
changes the four `cli/app.py` calls.

**How `__init__` keeps its interim imports (A2-A6, ruff F401, mypy no implicit re-export).**
From A2 on, `__init__` has `__all__`, listing every public name the file holds at that commit
(the 31 of A7 minus the four renamed in A-R); a name a moved module defines and only `__init__`
re-exports (`DiffOptions`, `RenderResult`, `query`, ...) is then used. The four private names
`cli/app.py` reads are imported in the redundant-alias form (`from sextant.api.rendering import
_render as _render`), which ruff and mypy read as an explicit re-export; A-R drops that form.

**Monkeypatch retargets** (F1: the patched name is defined in, or loaded by the own code of,
the module that reads it on the path the test runs).
- test_app 1469, 1758, 1814 `_DETECTORS` -> `analysis` (A7).
- test_app 1870, test_composition 258 `DuckDbWorkspace` -> `analysis` (`_run_analyze` builds
  it on the analyze path) (A7).
- test_composition 280 `_analyze_stage` -> `analysis` (`_analyzed` reads it) (A7).
- test_facade 232 `_analyzed` -> `analysis` (A7).
- test_detect_repository 254-255 `_run_analyze`, `_skip_reason` -> `analysis` (A7).
- test_analyze_reuse 445 `catalogs_dir` -> `analysis` (A7); 469, the loop `for module in (api,
  scanner)` that patches `code_identity` -> `(analysis, scanner)` (A7).
- test_facade 214 `api.subprocess` `run` -> `module_identity.subprocess` (A3; the same module
  object, so the patch is the same, but the test names the reader).

**Private reaches retargeted** (reads, not patches; per step in Order): test_app
`_analyze_reactor` x4 and the helpers `_analyze_in_place`, `shared_folder_repo`, `_results_of`
x2, `_skip_reason` x2; test_composition `_skip_reason` x8, `_catalog_hash` x2,
`_memory_shares` x3, `_tool_executor_for`, `api.DuckDbWorkspace` (Spy base),
`api.DuckDbOutOfMemory` x2 (to `storage/duckdb/workspace`); test_collection_thresholds
`_ANALYZE_GC_THRESHOLDS`, `_fewer_collections` x2; test_facade `_commit_of`,
`_module_commit_of`, `_remote_of`, `_reconstructed_report` x2, `_redactor_for` x2,
`api.ObservabilityMap` 754 (to `application/boundary/observability`); test_shadow_mode
`_analyze` x5, `_analyze_reactor`; test_detect_repository `_DETECTORS`, `_analyze_reactor`,
`_workspace_dir_of` x2 (`from sextant.api import FirstAccepting` stays: re-exported);
boundary/test_diff `_redactor_for`; test_link_conditions 6 `from sextant.api import
_with_conditions` -> `system`. `scripts/field_check.py` 588 uses `api.SextantError` and
`api.diff` (public; no change).

**Other effects of the package.** `tests/architecture/test_source_rules.py`
`test_jvm_names_stay_in_the_jvm_extractor` allows `"api.py"`; it becomes `"api/__init__.py"`
in A1 and `"api/analysis.py"` in A7 (only `_scanners`, `_JvmDescriptorInterpreter`, `_analyzed`
and their imports carry JVM words). `scripts/guard_check.py` `_API` constant: its one reader is the
`path=_API` of the `found != running` anchor in `_stale_stamps`; `repoint_guards.py` rewrites
a moved anchor's `path=` as a string literal, so in A1 that anchor gets the literal
`sextant/api/__init__.py` and `_API` has no reader left: A1 deletes it. The 11 anchors with a
literal `sextant/api.py` path are re-pointed by the same run in A1. README, M09, D06,
REQUIREMENTS and COVERAGE name public api names only. No code reads `api.__file__`.

---------------------------------------------------------------------------------------------------
## Order (one commit per step; the per-commit gates and `test_guard_pins.py` green after each)

Each step moves names, updates their importers (src, tests, scripts), the ratchet entries, the
guard anchors (`scripts/repoint_guards.py`, then `test_guard_pins.py`) and the comments and docs
that name a moved name with its old module, in the same commit. Lowest layer first: storage,
then ingress, then egress, then api; renames after all moves. Per commit: `compare_moves.py
<parent> <step>` (0 missing; differing exactly the "compare:" list), lint,
`tests/architecture`, the suite of the package, `facts_diff.py` on the fixtures (FD3), and
`data_moves.py` on the step's old files (below).
**[facts]** marks a step where facts_diff is the check that proves it (the moved code runs in
`module analyze`). **[render]** marks a step where the render byte check (below) proves it.
Ratchet: each step writes the measured count of the file it shrinks into `test_file_size.py`
and removes the entry in the step that brings the file to 500 or under; a listed function that
moves has its key re-pointed in that step.

**What `compare_moves.py` reports here.** It compares function and method ASTs only (data
assignments are not compared; classes by name). The old method behind a one-line delegation
matches the collaborator's method by last name, so a delegation is not reported. A test or
script function whose body changes (an `api._x` read retargeted, a lazy import changed)
differs; a module-level import change does not. A1 deletes `src/sextant/api.py`, so its root is
`src/sextant` and that run is slow.

**Render byte check.** `field_check.py` does not compare documents: it checks endpoint counts,
terminal kinds, narrowed sites, candidate presence, contracts (through `_contract_nodes`),
`diff_against`, the route sets of the Inbound and Outbound tables, the `<pre>` rule of
`architecture.html` and the first diagram. `facts_diff.py` runs `analyze` only. And
`field_check.py` cannot be run twice, OLD then NEW, from one checkout: `_contracts` imports
`_contract_nodes` in-process from the checkout's own `src`, which D5 moves and D-R renames, and
`git archive <rev> src` holds no `scripts/`. So the byte check is its own procedure, the same
for fixtures and pins. It is a script outside `scripts/` (no plan item needs it there):
`.superpowers/sdd/2026-12-09-structure-refactor/render_diff.py` (beside the ledger; tried: a
planted one-character change in the markdown is reported for a single module and a
multi-module fixture, and the same tree on both sides reports `same` for every fixture but the
expected failures below). For each module it runs
`module analyze` then `module render` with `PYTHONPATH=OLD`, then with `NEW`, and compares every
`render/architecture.md` and `architecture.html` byte for byte. A single module is analysed with
`--workspace <scratch>` (nothing is written into it); a multi-module root is analysed in one
copy reused by both sides (so a printed path is the same), each analysed row of its
`modules.json` rendered. Each side analyzes before it renders (the workspace is stamped with
`code_identity`; render refuses a stale one). The render output holds no time and no code
digest (checked: no `datetime`, `now()` or `code_identity` in `egress/render/`).

Failures count. The two failure texts are compared too (elapsed times and the frozen tree's
own path aside): a failure on one side only, or two different failure texts, is `DIFFERS`. A
module that fails on both sides alike prints `BOTH FAILED` and still exits 1, unless its folder
is on the script's expected-failure list (`_EXPECTED_FAILURES`), which holds exactly these,
each failing with every tree for a reason outside Sextant's code:
- `gradle-android`: the Gradle build needs an Android SDK (`ANDROID_HOME`), which this
  machine does not have ("SDK location not found").
- `orders-pubsub`: the fixture tracks no source file (only `pyproject.toml`, `uv.lock`, a
  README; its tests write the sources), so analyze refuses: "no scanner accepts a module with
  no language".
A new entry needs the same proof: the same failure with the parent tree on both sides.

Pin setup. `--pins <checkout>/scripts/field_check.py` (the main checkout, where `examples/`
is) loads that `field_check.py` and runs, for every one of its 19 expectation files, the same
setup steps as its `_check_one` and in the same order: `_ensure_repo_present`, `_checkout` (it
puts the clone at the pinned commit and refuses a tree with tracked changes),
`_ensure_environment` for a `uv` pin or `_ensure_compiled` for a Maven or Gradle pin (none for
`build: none`). A pin that cannot be set up raises, and the run stops before any comparison:
the byte check never compares an unpinned or unbuilt tree. The group gate also runs
`field_check.py` itself on all 19 pins.

Time. Fixtures: measured 236 s with the same tree on both sides (48 folders, one
after the other); hard kill at 720 s (three times) (`timeout`). Pins: expected about 80 minutes:
home-assistant about 55 (one analysis is 1,280-1,810 s in the g1-g3 gates, twice, plus two
renders), the other 18 about 25 (their facts_diff runs take 2-3 min a pin for both sides, the
JVM pins under 1 min once built), plus the setup (no build where the pin is already built).
Hard kill at 3 hours (`timeout 10800`); if it is killed, report the pins it finished.

Commands (run from the worktree; `F=.superpowers/sdd/2026-12-09-structure-refactor`):

    for rev in <parent> <step>; do
      mkdir -p $F/frozen/$rev && git archive $rev src | tar -x -C $F/frozen/$rev
      mkdir -p $F/frozen/$rev/src/sextant/extractor-jvm
      cp src/sextant/extractor-jvm/sextant-extractor.jar $F/frozen/$rev/src/sextant/extractor-jvm/
    done
    # fixtures, per [render] step:
    timeout 720 .venv/bin/python $F/render_diff.py $F/frozen/<parent>/src $F/frozen/<step>/src
    # pins, at the group gate (OLD = a958e097, the group base; NEW = the branch head):
    timeout 10800 .venv/bin/python $F/render_diff.py $F/frozen/a958e097/src $F/frozen/<head>/src \
      --no-fixtures --pins /Users/yining/programming/ai/sextant/scripts/field_check.py

That is the 19 pin modules (13 Python, 6 JVM), each set up at its pinned commit first.

**Data check.** `compare_moves.py` compares functions only, and `facts_diff.py` does not run
`export`. So every step also runs `.superpowers/sdd/2026-12-09-structure-refactor/data_moves.py
<parent> <step> <old file>`: each module-level assignment of the old file (key tables, SQL
text, `_EXPORT_QUERIES`, `_GAPS`, ...), its annotation included, and each PEP 695 `type`
alias (`Run`, `Section`, `AssembledDocument`, which move in D1) must be found by name in the
file's folder (or package) at the step with an equal `ast.dump` (leading `_` ignored in targets
and inside values, so the rename commits pass too). Tried: equal on `a958e097` against itself
for the four files (34, 45, 29, 10 statements), and planted changes to `_LADDER_KEYS`, to the
`Section` alias and to the annotation of `_FEDERATED_VIEWS` are each reported. W1 passes `--except _NAMED_QUERIES --except
_FACT_ONLY` (its own data check covers them). Class bodies move whole and are read in the diff
(`git diff --color-moved`).

### Storage

- **W1** [facts] `fact_queries.py`, `derived_queries.py`, `named_sql.py`. compare:
  test_workspace `test_a_query_over_a_derived_table_is_never_served_from_the_cache`,
  `test_the_cache_rule_holds_for_every_named_query_and_every_derivation`
  (`workspace_module._NAMED_QUERIES` -> `named_sql`, `_FACT_ONLY` -> `fact_queries`, `_SQL_DIR`
  -> `derived_queries`); boundary/test_source
  `test_the_queries_filter_on_the_text_the_vocabulary_states` (`named_sql`). W1's own data
  check: with the parent's frozen copy on one side, the merged `_NAMED_QUERIES` equals the old
  dict key for key, and `set(FACT_QUERIES)` equals the parent's `_FACT_ONLY` literal (that is
  what proves `_FACT_ONLY = frozenset(FACT_QUERIES)` keeps the cache rule). Guards: the 3
  `_NAMED_QUERIES` anchors -> `fact_queries.py` `FACT_QUERIES`. Comment:
  `config_join/channels.py` 279 (`workspace._DECODED_COLUMNS` -> `named_sql`). Moved about
  720.
- **W2** `export_queries.py`. compare: test_workspace
  `test_the_edge_query_adds_no_database_object_and_moves_no_row`. Importer: test_workspace 33
  (`_EXPORTED_TABLES`). Guards: `_EXPORT_QUERIES` x4. Moved 226.
- **W3** `read_only.py`. compare: none. Importers: `api.py` (`open_read_only`), test_workspace,
  test_one_reason_list 30, test_facade 40, boundary/test_diff 28, boundary/test_source 45.
  Moved 144.
- **W4** [facts] `bundle_export.py` (`BundleExporter`). compare: `DuckDbWorkspace.__init__`
  (builds the exporter), `DuckDbWorkspace.load_facts`, `DuckDbWorkspace.close` (the memo
  write becomes `self._exporter.forget_staged_payloads()`); e2e/test_vertical_slice
  `test_the_export_prefilter_admits_every_fact_payload_the_walk_would_change`
  (`workspace._stage_fact_redactions` -> `workspace._exporter._stage_fact_redactions`). New:
  `BundleExporter.__init__`, `BundleExporter.forget_staged_payloads`. Guard: `_stage_redactions` -> `bundle_export.py`. Function key ->
  `bundle_export.py::BundleExporter._stage_redactions`. File entry for workspace.py removed.
  Doc: performance.md 310 (`DuckDbWorkspace._stage_fact_redactions` ->
  `BundleExporter._stage_fact_redactions`). Moved about 200.

### Ingress (every step [facts]: the catalogs are read by `module analyze`)

- **Y1** `catalog_fields.py`. compare: none. Moved 47.
- **Y2** `argument_checks.py`. compare: none. Moved 111.
- **Y3** `shape_model_check.py`, `bean_model_check.py`. compare: none. Guards
  `_check_bean_model`, `_check_injection` x2. Function keys `_check_shape_model`,
  `_check_bean_model` re-pointed. Moved 400.
- **Y4** `effect_entries.py`. compare: none. Moved 176.
- **Y5** `entry_identities.py`, `model_attachment.py`. compare: none (test_call_engines 50 and
  test_fluent_registrations 53 import `_hoisted` at module level). Guards `_bean_model_of`,
  `_with_client_model` x2. Moved 288.
- **Y6** `detect_fields.py`, `server_entries.py`. compare: none. Moved 165.
- **Y7** `dispatch_blocks.py`. compare: none. Guards `_dispatch_receives`, `_dispatch` x4,
  `_check_mechanisms`. Measure `yaml_source.py` (about 470 estimated): if it is over 500,
  stop and report before the commit; else remove its file entry. Moved 350.

### Egress (every step [render])

- **D1** `document_model.py`. compare: none. Importers: `html.py`, `api.py`, test_render_html
  36, test_render_traces 27, test_render_assembly 28. Moved 70.
- **D2** `document_gaps.py`, `wire_cells.py`. compare: test_render
  `test_a_temporal_row_renders_its_kind_and_an_eventbus_row_does_not`,
  `test_an_actor_row_renders_verbless`, `test_an_in_process_protocol_renders_verbless` (lazy
  imports of `_VERBED_PROTOCOLS`, `_VERBLESS_PROTOCOLS`). Importer: test_render 12 (`_GAPS`).
  Guards `_wire_identity` x2, `_question_identity`. Comment: `resolve/roots.py` 96
  (`document.py::_wire_identity` -> `wire_cells.py`). Moved 179.
- **D3** `condition_words.py`. compare: none. Guard `_condition_entries`. Moved 303.
- **D4** `detail_items.py`. compare: none. Moved 161.
- **D5** `coverage_items.py`, `contract_shapes.py`. compare: `scripts/field_check.py`
  `_contracts` (its local import of `_contract_nodes`). Importers: `html.py`
  (`_shape_anchor_id`), test_render_assembly. Guard `_type_header_items`. Docstring:
  test_render_html 456. Moved 316.
- **D6** `schedule_sections.py`, `error_sections.py`. compare: none. Guards
  `_scheduled_work_sections` x5, `_job_header`, `_untied`, `_scheduled_cell`. Moved 156.
- **D7** `trace_sequence.py`. compare: none. Guards `_reached`, `_sequence_labels`,
  `_message_label` x4. Importer: test_render_traces (`_sequence_view`). Moved 175.
- **D8** `trace_candidates.py`, `trace_tables.py`. compare: none. Guards `_trace_detail`,
  `_root_addresses` x3, `_reaches_cell` x2, `_trace_sections`. Importer: test_render_traces
  (`_returned_value`, `_trace_sections`). Moved 325.
- **D9** `claim_interleave.py`, `markdown_lines.py`. compare: none. Importers: `api.py`,
  test_render_assembly. Comments: `html.py` 385, 406, 508 and the test_render_html 727
  docstring (`document._stale_sentence`, `_claim_lines`, `_verdict_lines` -> `markdown_lines`).
  File entry for document.py removed. Moved 198.

### api

- **A1** `git mv src/sextant/api.py src/sextant/api/__init__.py`, nothing else moves. compare:
  `test_jvm_names_stay_in_the_jvm_extractor` (`"api.py"` -> `"api/__init__.py"`). Ratchet keys
  (file, `_enrich`, `system_analyze`) and the 12 api guard anchors re-pointed to the package
  `__init__`; `_API` deleted (see section 4).
- **A2** `errors.py`, `results.py`. compare: none. `__init__` imports them back and gains
  `__all__` (section 4). Moved 54.
- **A3** `module_identity.py`, `module_settings.py`, `layout.py`. compare: test_composition
  `test_the_catalog_hash_changes_when_any_model_beside_the_catalogs_changes`; test_facade
  `test_a_redact_rule_only_side_b_declares_refuses_on_the_redaction_set_hash`,
  `test_git_queries_fall_back_to_unknown_when_git_is_missing`; boundary/test_diff
  `test_the_fixture_bundle_and_its_workspace_diff_empty`; test_detect_repository
  `test_a_skipped_module_leaves_the_results_of_the_one_beside_it`; test_app
  `test_a_modules_json_row_without_results_means_dir_sextant`. Guards `_workspace_dir_of`,
  `_stale_stamps`. Moved 150.
- **A4** [render] `rendering.py`, `bundles.py`, `questions.py`, `boundary_diff.py`,
  `observability_map.py`. compare: test_facade
  `test_observability_of_a_workspace_is_the_map_analyze_wrote`,
  `test_render_reads_each_skips_cause_back_from_the_metadata`. `__init__` imports `_render`,
  `_export` back for `cli/app.py`. Moved 261.
- **A5** `enrichment.py`. compare: test_composition
  `test_a_missing_home_directory_is_reported_as_a_message_not_a_stack_trace`. Guard `_enrich`;
  function key `_enrich` -> `api/enrichment.py`. Docstrings: test_composition 5-11, test_app
  798 (`api._tool_executor_for`, `api._enrich`). Moved 260.
- **A6** `system.py`. compare: none (test_link_conditions imports at module level). Guards
  `_with_conditions` x2, `system_analyze` x2; function key -> `api/system.py`. Moved 180.
- **A7** [facts] `analysis.py`; `__init__` becomes imports plus `__all__`. compare:
  `test_jvm_names_stay_in_the_jvm_extractor` (-> `"api/analysis.py"`); test_analyze_reuse
  `test_a_catalog_model_edited_resolves_again`,
  `test_a_code_file_changed_rereads_every_file_and_resolves_again`; test_collection_thresholds
  `test_a_failed_analysis_gives_the_thresholds_back`,
  `test_an_analysis_raises_the_thresholds_and_gives_them_back`; test_composition
  `test_a_duckdb_out_of_memory_under_the_cap_names_the_flag` and its nested
  `test_a_duckdb_out_of_memory_under_the_cap_names_the_flag.exhausted` (reads
  `api.DuckDbOutOfMemory`),
  `test_a_project_with_no_source_and_no_classes_is_skipped_with_its_reason`,
  `test_memory_limit_on_a_python_module_caps_the_live_duckdb`, `test_memory_shares_split`,
  `test_no_module_kind_causes_a_skip`,
  `test_skip_reason_gives_the_detectors_own_reason_before_packaging`,
  `test_skip_reason_is_none_for_an_ordinary_undetermined_jar_module`,
  `test_skip_reason_names_packaging_pom`, `test_skip_reason_puts_a_build_failure_first`;
  test_facade `test_a_reanalyze_that_dies_midway_is_refused_as_unanalyzed`;
  test_detect_repository `test_a_skipped_module_leaves_the_results_of_the_one_beside_it`,
  `test_the_registry_reads_the_jvm_builds_as_one_choice_maven_first`; test_shadow_mode
  `_reactor_lines`, `test_the_facade_records_nothing_without_the_flag`,
  `test_the_shadow_flag_survives_the_facade_and_not_only_the_stage`; test_app
  `_analyze_in_place`, `shared_folder_repo`, `test_a_one_module_folder_keeps_the_old_file_name`,
  `test_a_one_module_folder_row_names_its_own_sextant_folder`,
  `test_a_reactor_module_no_scanner_reads_is_skipped_and_the_rest_analysed`,
  `test_a_single_module_with_nothing_to_read_is_refused_by_name_not_a_traceback`,
  `test_memory_limit_reaches_the_extractor_and_duckdb`,
  `test_two_modules_of_the_root_folder_are_both_analyzed_and_read`. Guards `_skip_reason` x3,
  `_analyze_reactor` x2. Comments: `stamp_media.sql` 32
  (`api.py::_analyze_reactor` -> `api/analysis.py`), `stages/analyze.py` 183, 188, 287 and
  test_analyze_ignore 193, 249 and test_config_join 1728 (`api.py` -> `api/analysis.py`). File entry for the package
  `__init__` removed. Moved 292.

### Renames (one commit per original file; ruling 4C-names)

- **W-R**, **Y-R**, **D-R**, **A-R**: the lists below. Importers, tests that reach the renamed
  names, guard anchors and comments change in the same commit. A-R also changes the four
  `cli/app.py` calls and drops the interim private imports from `__init__`. compare: every
  renamed definition is identical (the leading `_` is ignored); differing: only the
  definitions whose bodies call a name renamed to a form that is not bare (`_of`, a verb
  phrase, the four cli names), and
  the test and script functions whose bodies name one.

### Parts

- **9B** = W1-W4, Y1-Y2 (6 steps, about 1,450 moved code lines). End: facts_diff on the
  fixtures.
- **9C** = Y3-Y7 (5 steps, about 1,380). End: facts_diff on the fixtures.
- **9D** = D1-D5 (5 steps, about 1,030). End: the render byte check on the fixtures.
- **9E** = D6-D9 (4 steps, about 855). End: the render byte check on the fixtures.
- **9F** = A1-A7 (7 steps, about 1,300 with the `__init__` rewrite). End: facts_diff and the
  render byte check on the fixtures.
- **9G** = W-R, Y-R, D-R, A-R; the "As built" section of this map; the line citations into the
  four files; the ratchet lists (measured); the group gates (facts_diff on the fixtures and the
  13 Python pins, `field_check.py` on the 19 pins, the render byte check on the 19 pins
  (`--pins`, about 80 minutes, killed at 3 hours), guard pins, HA memory peak at most 9.91 GB)
  and PR 9.

## Names that cross modules after the moves (for 9G)

Bare name unless marked `*` (ruling 4C: the bare name meets a parameter, local, field,
definition or builtin in the defining or an importing module). Names only tests reach keep
their `_`.

- **workspace (16):** `SQL_DIR`, `NAMED_QUERIES`, `FACT_ONLY`, the 8 `REDACTED_*`,
  `EXPORT_QUERIES`, `EXPORTED_TABLES`, `bound`, `run_named`, `sql_string`. No collision.
  `BundleExporter._staged_payloads` does not cross (only its owner writes it) and keeps its
  `_`.
  `FACT_QUERIES`, `DERIVED_QUERIES` are public from W1 (new names).
- **yaml_source (39):** `declared_method`, `matching_keys`, `hoisted`, `check_made_by`,
  `shape_model_of`, `with_step_model`, `with_client_model`, `bean_model_of`,
  `check_shape_model`, `check_bean_model`, `is_argument_reference`, `detect_required`,
  `detect_satisfied_by`, `slice_outside`, `detect_superseded_by`, `server_key`,
  `server_words`, `server_word`, `dispatcher`, `closed_or_absent`, `closed`, `terminals`,
  `hand_off_effect`, `returns_argument`, `environment_read`, `check_request_body`,
  `check_argument_references`, `root_kind`, `dispatch_registrations`, `dispatch_sends`,
  `dispatch_receives`, `dispatch_views`, `dispatch_implementations`, `dispatch`,
  `check_mechanisms`; `_identities` -> `identities_of`*, `_declaration_only` ->
  `is_declaration_only`*, `_required` -> `required_of`*, `_coordinates` -> `coordinates_of`*
  (each is a local or parameter in `yaml_source.py`).
- **document (52):** `GAPS`, `HEADING_MARKERS`, `NONE_RECORDED`, `wire_identity`,
  `question_identity`, `wire_address`, `peer_cell`, `short_handler`, `handler_fallback`,
  `handler_cell`, `handler_identity`, `BeanConditions`, `bean_conditions`, `masked_evidence`,
  `condition_entries`, `existence_entries`, `shared_root_condition`, `reason_words`,
  `detail_header`, `MEDIA_LEGEND`, `via_entry`, `fails_with_entry`, `library_gap_item`,
  `candidate_line`, `scheduled_work_sections`, `error_handler_sections`, `trace_sections`,
  `candidate_sites`, `candidate_entries`, `sequence_view`, `sequence_labels`, `trace_elision`,
  `type_header_items`, `understanding_items`, `config_coverage_items`,
  `unresolved_derivation_items`, `contract_nodes`, `shape_fields_table`, `shape_anchor_id`,
  `disambiguated_shape_names`, `cited_named_shapes`, `descriptor_entry`, `streaming_entry`,
  `Anchors`, `interleave`; `_runs` -> `runs_of`* (field `MachineParagraph.runs`), `_text` ->
  `text_run`* (field `MachineHeading.text`; a local of `_reason_words`), `_code` -> `code_run`*
  (parameter `code` of `_scheduled_cell`), `_media` -> `media_of`* (a local in
  `assemble_module_document`), `_format` -> `format_of`* (builtin), `_throws_by_root` ->
  `group_throws_by_root`*, `_fields_by_shape` -> `group_fields_by_shape`* (each a local and a
  parameter). `ClaimRedactionError`, `markdown_document`, `AssembledDocument` are public now.
  `_shape_display_name`, `_returned_value` are reached by tests only and keep their `_`.
- **api (22):** `_analyze` -> `analyze_with_progress`*, `_render` -> `render_from_workspace`*,
  `_export` -> `export_from_workspace`*, `_enrich` -> `enrich_outcome_of`* (the bare names are
  the public verbs; the reason for each name is in section 4);
  `modules_json_path`, `commit_of`, `remote_of`, `module_commit_of`, `catalog_hash`,
  `workspace_dir_of`, `remove_other_layout`, `remove_module_results`, `results_of`,
  `refuse_if_shared_folder`, `stale_stamps`, `refuse_if_unanalyzed`, `redactor_for`,
  `results_name_of`, `enrich_defaults_for`, `assembled_sections`, `write_rendered_outputs`,
  `stale_of`. `_skip_reason`, `_analyze_reactor`, `_memory_shares`, `_DETECTORS`,
  `_tool_executor_for`, `_reconstructed_report`, `_with_conditions`, `_fewer_collections`,
  `_ANALYZE_GC_THRESHOLDS`, `_run_analyze`, `_analyzed` are reached across modules only by
  tests: they keep their `_`.

## Tests and docs that reach moved code

Tests (all edits are imports, monkeypatch targets or names; no assertion changes): the
retargets of section 4 and the "compare:" lists above, and:
- test_render 12 (`_GAPS`), 1516, 1978, 1986 (lazy); test_render_html 36 (`DetailEntry`,
  `EnrichmentSection`, `MachineDetail`, `MachineHeading`, `MachineSection`, `_code`,
  `assemble_module_document`), docstrings 456, 727; test_render_traces 27; test_render_assembly
  28 (22 names, among them `_Anchors`, `_contract_nodes`, `_disambiguated_shape_names`,
  `_interleave`, `_runs`, `_runs_to_markdown`, `_shape_anchor_id`, `_shape_display_name`,
  `_text`, `_code`); test_render_conditions 19 and test_render_format 9
  (`render_module_document`, stays).
- test_call_engines 50, test_fluent_registrations 53 (`_hoisted` -> `entry_identities`, then
  `hoisted`); test_catalog_source 42 (`yaml_source._SAFE_LOADER`, stays). About 100 test
  files import only `YamlCatalogSource` (unchanged).
- test_workspace 33, 2945, 2946, 3041, 3044, 3049, 3477; boundary/test_source 300;
  e2e/test_vertical_slice 2006; the `open_read_only` / `READ_ONLY_TABLES` importers of W3.
  test_workspace 3127 (setitem `_NAMED_DERIVATIONS`), 3160, 3179 (`_CHUNK_ROWS`) stay.
- tests/architecture: test_file_size 17-20; test_function_size 17, 19, 21, 29, 36, 37, 38;
  test_source_rules 384 (docstring) and 399.
- Docstrings and comments naming yaml_source names: test_shape_model_is_declared_once 33
  (`yaml_source.py::_shape_model_of`), test_value_model_probe_rows 34,
  test_producer_positions_match_their_probes 112 (`_HOP_KEYS`), test_shadow_mode 705,
  test_values 2973 (`_constructor_identities`), test_call_engines 1885. Each changes in the
  step that moves the name (module) and in Y-R (name).
- `tests/architecture/test_project_register.py` 41 and 53 use `yaml_source.py` and
  `document.py` as component evidence; both files stay.

Docs and comments (records stay: docs/superpowers/, docs/research/ except "As built" and line
citations, CHANGELOG.md, scripts/probes/):
- src comments naming yaml_source names: `beans.py` 128 (`_check_injection`),
  `condition_routes.py` 41 (`_check_bean_model`), `shadow.py` 469 (`_matching_keys`),
  `made_by.py` 73, 80 (`_check_made_by`), `client_base.py` 31 (`_with_client_model`),
  `single_call/catalog_words.py` 206 (`_closed`), `values/identity.py` 77, `ports/catalogs.py`
  322; catalogs `step-models/spring-integration.yml` 13 (`_with_step_model`),
  `client-models/ktor.yml` 14 (`_with_client_model`); `yaml_source.py` 62
  (`api._catalog_hash`: A3, then A-R). `values/terms.py` 231 names `value_model`, which stays.
- D02-catalog-schema.md 428, 496, 884, 914, 1260, 2229, 7398, 7407, 7415, 7448, 7452, 7522,
  7529, 7548, 7566, 7581 name yaml_source functions; each changes with its name (the Y step for
  the module, Y-R for the name).
- src comments naming api names: `stitch/participants.py` 8 (`api._refuse_if_unanalyzed`: A3,
  A-R), `domain/version.py` 14, 27 (`api._stale_stamps`: A3, A-R), `stamp_media.sql` 32 (A7),
  `stages/analyze.py` 174 (a line citation: 9G), 183, 188, 287 (A7),
  `catalogs/spring-actuator.yml` 50 (`api.py` twice: the render and metadata reads, A4).
- Line citations into the four files (re-pointed in 9G, after the renames): REQUIREMENTS.md 416
  (`api.py` lines 389, 399, 409, the git runs -> `api/module_identity.py`); RUNBOOK.md 335
  (`workspace.py` lines 163-168, `method_visibility`, a fact query -> `fact_queries.py`);
  research/archify-comparison.md 44 (`api.py` 209-258, the typed API -> `api/results.py`) and
  80 (170-201 -> `api/errors.py`); research/structure-refactor/g8-detectors-jvm.md 320
  (`workspace.py` 208); `resolve/open_questions.py` 28 (`api.py` 768, the export ->
  `api/bundles.py`); `stages/analyze.py` 174 (`api.py` 696 -> `api/analysis.py`).
- docs/open-issues.md 995 (`workspace.py::_EXPORT_QUERIES` ->
  `export_queries.py::EXPORT_QUERIES`, 9G); docs/performance.md 310 (W4); `enrich/validate.py`
  130 (`document._DEFAULT_REDACTOR`, stays true); `value_edges.sql` 18 (`_NAMED_QUERIES` ->
  `NAMED_QUERIES`, W-R).

## Not a pure move

- `DuckDbWorkspace.__init__` builds `BundleExporter`; `export_tables`, `export_facts` become
  one-line delegations; `load_facts`, `close` call `self._exporter.forget_staged_payloads()`
  (W4). New code: `BundleExporter.__init__` (2 lines), `forget_staged_payloads` (1 line).
- `_NAMED_QUERIES` becomes the merge of two new dicts (W1): new names `FACT_QUERIES`,
  `DERIVED_QUERIES`, one new line in `named_sql.py`; key order changes (no reader depends on
  it). The `_FACT_ONLY` literal (56 names) becomes `frozenset(FACT_QUERIES)`: the split would
  otherwise create a second list of the same 56 names; its 9 per-name comments move onto the
  entries.
- `api/__init__.py`: imports plus `__all__` (from A2); the interim redundant-alias imports for
  `cli/app.py` (A4, A5, A7; dropped in A-R).
- Test and script function bodies of the "compare:" lists: retargets only.
- Later, not in this refactor: SEXTANT-603 (coupling).

## Map corrections (9A)

1. Sizes and lines measured at `a958e097` (code lines; the draft mixed physical and "loc.py"):
   document.py 2230/4265 (draft 2233/4268), yaml_source.py 1959/2937, workspace.py 1715/3286,
   api.py 1294/2317. Every line number of this map is re-read at `a958e097`.
2. Call edges from bodies (the draft used top-level names only). No import cycle at run time
   or under `TYPE_CHECKING` in any of the four new graphs (computed). The draft's yaml edges
   were wrong: the bean check does not read `_check_probe`, the shape check does not read
   `_CONDITION_KINDS`; `_terminals` is not a server entry; `_root_kind` is not a dispatch block.
3. Readers (7-readers): document `_cell` -> `error_sections` (draft: the model);
   `_NOT_IN_THE_CODE`, `_NOT_TIED_DOWN`, `_DOES_NOT_APPLY` -> `schedule_sections`;
   `_runs_to_markdown` -> `markdown_lines`; `_shape_ref` -> `contract_shapes`;
   `ClaimRedactionError` -> `claim_interleave`. yaml `_CONDITION_KINDS` -> bean check,
   `_check_probe` -> shape check, `_arg_index` -> effect entries, `_is_argument_reference` and
   `_REFERENCE_KEYS` -> argument checks, `_root_kind` -> catalog fields, `KEY_READ` stays.
   workspace `_CHUNK_ROWS`, `_CHUNKED_DERIVATIONS`, `_NAMED_DERIVATIONS`, `_FACT_VIEWS`,
   `_fact_table` and the 3 derivation temp names stay (draft: `named_sql`, `temp_tables`).
   api: the draft's `detection.py` is merged into `analysis.py` (its names' only readers).
4. State scope: `yaml_source._parsed` is a process-wide memo and stays with `_load` (draft: "no
   memo"). `_staged_payloads` keeps its per-instance scope inside `BundleExporter`.
   `api._DETECTORS` stays one list object, in `analysis.py`.
5. Classes: `DuckDbWorkspace` is split into a core plus `BundleExporter` (the file would be 547
   plus imports otherwise); the `Workspace` port's 8 methods stay on the core unchanged. The
   draft's `FactStore` and federation splits are not needed and are dropped.
6. api package: module names never equal a public name (`bundles`, `questions`,
   `boundary_diff`, `observability_map`); `__init__` re-exports 31 names with `__all__`; the
   four cli names are named by what each differs by from its public twin; every patch site
   of section 4 retargeted by F1; no entry point
   names `sextant.api`; the layers contract holds with a package.
7. Render: `field_check.py` does not compare documents byte for byte, and cannot run OLD and
   NEW from one checkout; the render byte check (`render_diff.py`, fixtures and pins) and a
   data check of module-level assignments (`data_moves.py`) are written into the Order.
8. Crossing-name renames listed per file (ruling 4C), with 15 names that are not bare.
9. Order: storage, ingress, egress, api, then renames (the draft's api order put leaves after
   `__init__` work and renames inside the steps); a "compare:" list per step; [facts] and
   [render] marks; parts 9B-9G.
10. Job sentences without "and" (the draft's document job 6 and yaml `server_entries` had one);
    every module 500 or under.
11. Tests and docs that reach moved code listed per step, with the comments in src, SQL and
    catalog files, the D02 lines and the line citations of 9G. The draft's re-exports in
    `document.py` and `workspace.py` are dropped; importers are updated.

## As built (2026-12-15)

- **Modules: 47** (43 new ones; `document.py`, `yaml_source.py` and `workspace.py` keep their
  names, `api.py` is `api/__init__.py`), 7597 code lines in all (the four files had 7198; the
  difference is mostly import blocks). Largest:
  `yaml_source.py` 486; no module is over 500 and no file of the group is in
  `test_file_size.py`. Code lines per module at the head (`scripts/code_lines.py`):
  - storage (1710): `fact_queries` 355, `derived_queries` 350, `named_sql` 32,
    `export_queries` 227, `read_only` 151, `bundle_export` 222, `workspace` 373;
  - ingress (2050): `catalog_fields` 51, `argument_checks` 98, `shape_model_check` 216,
    `bean_model_check` 192, `effect_entries` 184, `entry_identities` 165, `model_attachment`
    131, `detect_fields` 129, `server_entries` 43, `dispatch_blocks` 355, `yaml_source` 486;
  - egress (2416): `document_model` 86, `document_gaps` 90, `wire_cells` 96,
    `condition_words` 323, `detail_items` 166, `schedule_sections` 148, `error_sections` 44,
    `trace_tables` 239, `trace_candidates` 126, `trace_sequence` 187, `coverage_items` 120,
    `contract_shapes` 210, `claim_interleave` 80, `markdown_lines` 155, `document` 346;
  - api (1421): `errors` 6, `results` 51, `module_identity` 30, `layout` 120,
    `module_settings` 19, `analysis` 335, `rendering` 141, `enrichment` 282, `bundles` 67,
    `system` 201, `questions` 19, `boundary_diff` 65, `observability_map` 25, `__init__` 60.
- **Functions over 100 code lines: 7**, each listed in `test_function_size.py` at its size and
  each whole: `document.py::assemble_module_document` 237 (239 before D-R: ruff
  joined lines that the shorter names made fit), `enrichment.py::enrich_outcome_of` 194,
  `shape_model_check.py::check_shape_model` 183, `system.py::system_analyze` 128,
  `YamlCatalogSource.server_model` 111, `BundleExporter._stage_redactions` 111,
  `bean_model_check.py::check_bean_model` 110.
- **Order as run:** W1-W4, Y1-Y2 (9B), Y3-Y7 (9C), D1-D5 (9D), D6-D9 (9E), A1-A7 (9F), then
  W-R, Y-R, D-R, A-R and one commit of docs and comments (9G), as the map orders them. Two
  commits more than the steps: `_check_request_body` back to `yaml_source.py` after Y7 (9C),
  three comments of D1 (9D).
- **Renames: 128 crossing names are public** (ruling 4C-names): storage 16, ingress 38, egress
  52, api 22. 15 are not the bare name, for the collisions listed in "Names that cross
  modules": `identities_of`, `is_declaration_only`, `required_of`, `coordinates_of`;
  `runs_of`, `text_run`, `code_run`, `media_of`, `format_of`, `group_throws_by_root`,
  `group_fields_by_shape`; `analyze_with_progress`, `render_from_workspace`,
  `export_from_workspace`, `enrich_outcome_of`. An AST scan at the last rename finds 0 private
  names of a g4 module that another `src` module imports or reaches; 17 private names are
  reached by tests only and keep their `_`. `sextant.api.__all__` has 31 names: the 27 public
  ones and the four `cli/app.py` calls.
- **Map corrections:**
  - 43 new modules, not 40 (the summary table lists 43).
  - `_check_request_body` and `_BODY_CALL_KEYS` stay in `yaml_source.py`, their only reader
    (ruling 9-body): `argument_checks` 98 (map 115), `yaml_source` 486 (map 470), and 38
    crossing names, not 39. The commit is after Y7, because the file had a `HARD` entry until
    then and an entry is never raised (9C).
  - Ratchet bands: D8 brings `document.py` to 563 and A5 brings `api/__init__.py` to 587, so
    each entry moves from `HARD` to `TARGET` one step before it is removed (D9, A6; the map
    has the api one at A7). D9 also lowers the `api.py` entry, 1294 to 1292 (9E, 9F).
  - The other estimates are within 20 lines; the differences are import blocks.
  - Comments and docs that name a moved name and are in no step list were changed with their
    step: `schema_operations.py`, `schema.sql`, `endpoint_attributes.py`,
    `request_requirements.py`, `factfile.py`, `enrich/tools.py`, D01, PROJECT.md (9B);
    `html.py`, `metadata.py`, `open_questions.py`, `config_join/engine.py`,
    `derived_queries.py`, `symbols.py`, COVERAGE.md (9D); `closed_sets.py` (9E); D01, D02,
    D04, ARCHITECTURE.md, COVERAGE.md (9F). `open_questions.py` named `_candidate_sentence`,
    which is not in the code; it is `candidate_line`.
  - `value_edges.sql` is the text of one query, so W1 could not change its header without
    changing the query string; W-R changed it, and the SQL without its comments is the same.
    The header now says that `derived_queries.py` reads the file into `DERIVED_QUERIES` (the
    map expected the name `NAMED_QUERIES`).
  - `resolve/open_questions.py` 28 cites the export that carries the rows: it is the
    `open_questions` entry of `export_queries.py`, not `api/bundles.py` (which only calls it).
  - The section banners of `api.py`: the errors and results ones are one comment in their
    module, the others repeated a section title and are deleted (9F).
  - Comments that were true of one file and false after the split ("above", "below", "this
    file", "this module") are corrected in the docs commit; so is a dead constant,
    `_DOCUMENT` in `scripts/guard_check.py`, and the count of readers in
    `spring-actuator.yml`, which each move made stale, is dropped.
- **Line citations:** REQUIREMENTS.md 416, RUNBOOK.md 335, archify-comparison.md 44 and 80,
  g8-detectors-jvm.md 320, `resolve/open_questions.py` 28 and `stages/analyze.py` 174 name the
  new modules. Two in value-reading-scenarios.md (194, 261, into `test_call_engines.py`) had
  moved before this group and are re-pointed too.
