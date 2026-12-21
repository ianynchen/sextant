# Coupling, Part 8: A Document Section Owns What It Reads — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking. In this repository the plan workspace is the session scratchpad, and the superpowers `sdd-*` and `task-*` scripts are not run.

**Goal:** A section of the document is one module that states the tables it reads and builds its own blocks. `resolve` returns counts and no rows. No function in `src` takes more than 8 parameters.

**Architecture:** `ResolveReport` loses its 11 lists. One function in `api/` loads the rows that the sections, `metadata.json` and the index state that they read. `egress/render/section.py` holds the records `Document`, `Section` and `Built`; `egress/render/sections/` has one module per section, and `SECTIONS` is their order. The function that joins them turns each section's offsets into positions of the document. The last 10 wide functions take records.

**Tech Stack:** Python 3.12 floor (CI) and 3.14 (local), dataclasses, DuckDB 1.5.5 (`uv.lock`), pytest, mypy, import-linter, git.

**Spec:** `docs/superpowers/specs/2026-12-16-coupling-design.md` (approved by the user 2026-12-16), Part 8, "Performance", "How each part is checked", "The 28 wide functions" (row 8), "New structure tests".

## Global Constraints

- **Behaviour:** no fact, row, bundle, `metadata.json` or document changes. `architecture.md` and `architecture.html` are byte-identical, with and without an overlay.
- **No new query per run, except one that replaces eleven:** `endpoint_count` (`SELECT count(*)`) replaces the 11 table reads of `report_of`. A table is read once per command, however many sections state it.
- **A shared index is built once per document.** `bean_conditions` is read by four sections, and it is built one time, as today.
- **The renderer cannot reach the workspace.** The import-linter contract "Egress is read-only" stays. A section gets rows.
- **No option, flag, exit code or printed line changes.** The verbs of `sextant.api` (`analyze`, `render`, `enrich`, `export`, `diff`, `query`) and `analyze_with_progress` keep their signatures.
- **Vocabulary:** no fact, catalog word, reason or row is added. `tests/architecture/vocabulary.yml` does not change.
- **Sizes:** a file at most 500 code lines, a function at most 100 unless listed, at most 8 parameters. No new entry on a list. No mutable state at module level. No import circle.
- **Comments move, they are not lost.** Each comment of `assemble_module_document` goes to the section or function it explains.
- **Tests:** a test changes only where it imports a moved name, or calls a function whose parameters became a record. About 170 calls and 70 reports in `tests/` use the old parameter lists; `tests/documents.py` and `tests/stages.py` take the old lists and build the records, so only imports change. **No assertion changes.**
- **History stays:** nothing under `docs/superpowers/` or `docs/research/`, and no past entry of `CHANGELOG.md`, is rewritten.
- **Gates per commit:** `tests/egress`, `tests/api`, `tests/cli`, `tests/application/test_pipeline.py`, all of `tests/architecture`, `scripts/check.sh --lint`, and `scripts/facts_diff.py OLD_SRC NEW_SRC --bundles` on the 48 fixtures (0 differ; `gradle-android` and `orders-pubsub` fail with both trees).
- **Gates per task:** also `facts_diff.py --bundles` on `py-healthchecks`, `py-redash`, `py-mealie`, `py-zulip` and `mall-admin`. A difference that is only the order of two rows of one symbol in `symbols` is OI-633; run that repository again to show it.
- **Gates at the end of the part:** Task 6. Home Assistant: peak footprint at most 9.91 GB, instructions at most 5% above Part 7 (25,131,542,724,010; peak 9,096,240,856 B).
- **Environment:** `JAVA_HOME=/opt/homebrew/opt/openjdk@21` with its `bin` first in PATH, `PATH=<main checkout>/.venv/bin:$PATH`, `PYTHONPATH=<worktree>/src` (the commit hook needs it). `tests/e2e/test_sextant_reads_itself.py` needs a `.venv` in the worktree (`uv sync --frozen --extra dev`). No `pip install` into the shared `.venv`.
- **Disk:** the worktree, the ledger and every temporary file are in the session's scratchpad, and are deleted at the end of each stage.
- **Git:** never a bare `git stash`. Never commit `.serena/` or `.superpowers/`. Commits end with `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`.

## Principles check

- **Instance of:** GUIDELINES §8: single responsibility, "extension points are explicit interfaces", "architecture rules are enforceable". The pattern of Parts 2 to 7: one frozen record per feature, one constant per module, one tuple that lists them.
- **Existing mechanisms reused:** `Resolve.kept` is the model of `Document.kept`; `report_of` builds the report for `render` too; `EnrichmentAnswers` already holds the text, transcript and partial flags that `validate_and_finish` takes one by one; the stage's `AnalyzeResult` already holds seven of the parameters of `write_metadata`; the bundle comparison of `facts_diff.py`.
- **Removing the cause beats detecting it:** `report_of` and `_reconstructed_report` fill the same 11 fields in two places. After this part there are no such fields.
- **Looked up:** internal structure, no code shape read differently → `docs/value-reading-scenarios.md` "Find it by role": searched "document", "section", "render": no row.
- **New concepts (GUIDELINES §8.9):** none that a reader of the output sees. `Document`, `Section`, `Built` and `Block` are names in code.
- **Measured first (7cbd7f0e):**
  - `assemble_module_document`: 15 parameters, 237 code lines, 11 sections. Only tests call `render_module_document`.
  - The 11 lists are read by: the renderer (all 11), `write_metadata` (`endpoints`, `shapes`), and `len(report.endpoints)` in four places. Every other table of the document is passed as a parameter.
  - `facts_diff.py` compares facts, tables and bundles. **It never renders and does not read `metadata.json`**, so today it cannot see the main risk of this part.
  - The wide functions left: 10. The contract tests for an engine, a pass, a table and a fold that a test defines exist (`test_engine_contract.py`, `test_pass_contract.py`, `test_tables.py`, `test_folds.py`). Only the section is missing.

## Review Focus

1. A claim anchored beside the open questions, in a module with no open question: it goes after the outbound endpoints, where it goes today. Test in Task 3.
2. A row with direction `both` and a library attribution: the outbound section does not repeat it. An outbound identity on two rows states it once. Test in Task 3.
3. A `metadata.json` written by an older Sextant, without `catalogs_run`, `feeds`, `cause` or `dependency_source`: `render` still works. Test in Task 2.
4. A module with nothing to report: each section says `None found.` or is absent exactly as today. Golden files and the comparison of Task 3, step 1.
5. A repository's own `redact:` rule: it reaches every section, not only the built-in set. Test in Task 3.

---

### Task 1: `facts_diff` compares the documents

**Files:**
- Modify: `scripts/facts_diff.py`
- Test: `tests/scripts/test_structure_tools.py`

**Interfaces:**
- `--bundles` runs `sextant module render` before `sextant module export`, so the bundle holds `render/architecture.md` and `render/architecture.html`, and they are compared byte for byte. A render that fails is a file `<name>/render failed`, as a failed export is.
- `_results` also returns `metadata.json`, without `--bundles` too.

- [ ] **Step 1: Write the failing tests:** `test_a_metadata_file_that_differs_is_found` (two result folders whose `metadata.json` differ in one count → a difference naming `metadata.json`) and `test_a_bundle_is_exported_after_its_documents_are_rendered` (the subprocess calls, recorded with the pattern the file's other tests use: `render` before `export`, same workspace).
- [ ] **Step 2:** Run them. Expected: FAIL.
- [ ] **Step 3:** Change the script and its docstring.
- [ ] **Step 4:** Run the tests, then `--bundles` on the fixtures with the same tree on both sides. Expected: PASS, 0 differ. This also shows that the documents do not vary from run to run.
- [ ] **Step 5:** Commit `test(facts_diff): compare the rendered documents and metadata.json`.

### Task 2: The rows leave the report

**Files:**
- Create: `src/sextant/egress/render/section.py` (`Document` only), `src/sextant/api/rows.py`, `tests/documents.py`
- Modify: `application/resolve/passes/pipeline.py`, `application/stages/analyze.py`, `storage/duckdb/derived_queries.py`, `api/rendering.py`, `api/analysis.py`, `egress/render/document.py`, `egress/render/metadata.py`, `egress/render/condition_words.py`, `egress/render/trace_candidates.py`, `tests/architecture/test_parameter_count.py`
- Test: `tests/api/test_facade.py`, `tests/application/test_pass_contract.py`; imports in `tests/egress/`, `tests/cli/test_app.py`, `tests/application/test_pipeline.py` and `tests/application/conftest.py`

**Interfaces:**
- `ResolveReport`: `facts_loaded`, `endpoint_count: int = 0`, `skipped_catalogs`, `catalogs_run`, `coverage`, `unexpanded_types`, `value_resolutions`. The comments of the 11 lists go to the modules of their tables where those do not say it already.
- `derived_queries.py`: `"endpoint_count": "SELECT count(*) AS endpoints FROM endpoints"`. `report_of` reads it. The progress line and both `ModuleOutcome`s use `report.endpoint_count`.
- `api/rows.py`: `rows_of(workspace: Workspace, names: Iterable[str]) -> dict[str, list[dict[str, object]]]`, each name read once.
- `Document` (frozen): `module: ModuleModel`, `report: ResolveReport`, `commit: str`, `rows: Mapping[str, Sequence[dict[str, object]]]`, `uncovered: tuple[str, ...] = ()`, `libraries_not_scanned: tuple[str, ...] = ()`, `traces: Sequence[Trace] = ()`, `redactor: Redactor = DEFAULT_REDACTOR`, `overlay: EnrichmentOverlay | None = None`, `stale: frozenset[int] = frozenset()`; and `kept[T](build: Callable[[Document], T]) -> T`, the same contract as `Resolve.kept`. A table that was not loaded raises `KeyError` with its name; it is never an empty list.
- `assemble_module_document(document: Document) -> AssembledDocument`. `render_module_document` goes from `src`: only tests call it. `DOCUMENT_READS: tuple[str, ...]` in `document.py` holds the 17 names until Task 3 (the 11 of the report, and `shape_fields`, `type_hierarchy`, `resolved_config`, `open_questions`, `library_symbols`, `reachable_throws`).
- `bean_conditions(document: Document)` and `candidate_sites(document: Document)`.
- `write_metadata(path: Path, result: AnalyzeResult, rows: Mapping[str, Sequence[dict[str, object]]], commit: str, catalog_hash: str | None = None)`, with the stage's `AnalyzeResult`, and `METADATA_READS = ("endpoints", "resolved_config", "shapes")` beside it.
- `api/rendering.py`: `_reconstructed_report` calls `report_of`, with `catalogs_run` from `metadata.json` where it has one.
- `tests/documents.py`: `Report` (the old field list of `ResolveReport`, rows included), and `render_module_document`, `assemble_module_document`, `write_metadata` with their old parameters, which build the new records and give every table of `DOCUMENT_READS` that is not named an empty list. `tests/application/`: `resolved_fixture` and `_resolved_fixture` return `Report`, filled from the workspace.

- [ ] **Step 1: Write the failing tests:**
  - `test_the_report_counts_the_endpoints_and_holds_no_row` (`test_pass_contract.py`): after a resolve of the fixture facts, `report.endpoint_count == len(workspace.query("endpoints"))`, it is above 0, and no field of the report is a list of dictionaries.
  - `test_render_reads_a_metadata_file_of_an_older_sextant` (`test_facade.py`): analyse a small fixture, remove `catalogs_run`, `module.dependency_source`, `module.dependency_source_reason`, and `feeds` and `cause` of each skipped catalog from `metadata.json`; `render` writes both documents. It passes before the change too, and it stays as a pin.
  - Run them. Expected: the first FAILS.
- [ ] **Step 2:** Write `Document`, `rows_of` and the test helpers, and change the callers. Take `assemble_module_document`, `render_module_document` and `write_metadata` off `WIDE`.
- [ ] **Step 3:** Run the gates per task. Expected: PASS, 0 differ.
- [ ] **Step 4:** Commit `refactor(render): the rows leave the resolve report`.

### Task 3: One module per section

**Files:**
- Create: `src/sextant/egress/render/sections/__init__.py` (`SECTIONS`, `DOCUMENT_READS`) and, in it, `title.py`, `coverage.py`, `structure.py`, `inbound.py`, `outbound.py`, `scheduled_work.py`, `error_handling.py`, `traces.py`, `open_questions.py`, `known_gaps.py`, `skipped_catalogs.py`
- Move into them (`git mv`): `coverage_items.py` → `coverage.py`, `schedule_sections.py` → `scheduled_work.py`, `error_sections.py` → `error_handling.py`
- Modify: `section.py`, `document.py`, `document_model.py`, `claim_interleave.py`, `html.py`, `markdown_lines.py`, `trace_tables.py`, `detail_items.py`, `scripts/guard_check.py`, `tests/architecture/test_function_size.py`
- Test: `tests/egress/test_sections.py`, `tests/egress/test_render_assembly.py`

**Interfaces:**
- `document_model.Section` (a type alias for the parts of a document) becomes `Block`, because `Section` is now the record. `AssembledDocument = tuple[Block, ...]`.
- `section.py`:
  - `Place = Anchor | ConfigListing | tuple[str | None, ...]`: an anchor, the coverage listing where a config verdict goes (`CONFIG_LISTING`, one sentinel), or the identity of an open question.
  - `Built(blocks: tuple[Block, ...], places: tuple[tuple[Place, int], ...] = ())`: an offset counts the blocks of this section that come before the claim.
  - `Section(name: str, reads: tuple[str, ...], build: Callable[[Document], Built])`.
- Each module binds one `SECTION`. The order of `SECTIONS` is the order of the document today: title, coverage, structure, inbound, outbound, scheduled work, error handling, traces, open questions, known gaps, skipped catalogs.
- The places: coverage gives `CONFIG_LISTING` at its end; structure gives `AFTER_COMPONENT_OVERVIEW`; outbound gives `AFTER_ENDPOINT_TABLE`; open questions gives each question's identity after its own list, and `BESIDE_OPEN_QUESTION` at its end, only when it has a row.
- `claim_interleave.Anchors` becomes the joined places, `dict[Place, int]`, and the length of the document. The first section or question that gives a place owns it, as the loop over `beside_question` does today. A claim beside the questions goes to its own question, else to `BESIDE_OPEN_QUESTION`, else to `AFTER_ENDPOINT_TABLE`.
- `assemble_module_document(document: Document, sections: tuple[Section, ...] = SECTIONS)` joins and interleaves, and does nothing else. `DOCUMENT_READS` is the sorted set of every `reads`.
- `detail_items.attributed_inbound(document) -> frozenset[str]`: the wire identities of the inbound rows that have a `Via` entry. The outbound section starts from it. The inbound section has no state to share.
- `inbound.py` is four functions besides `build`: the table, the shared condition, one endpoint's detail block, and `### Shapes`. None is over 100 lines. `assemble_module_document` leaves the list of `test_function_size.py`.

- [ ] **Step 1: The comparison first.** A script in the scratchpad (not committed) renders markdown and HTML with the tree of Task 2 and with the working tree, from the same workspaces (`orders-service`, `orders-fastapi`, `py-healthchecks`), each without an overlay and with one that holds a claim at every `Anchor`, a verdict on the first and on the last open question, and a config verdict. Expected: byte-identical. It runs after each section that moves.
- [ ] **Step 2: Write the tests**, in `test_sections.py` where no other file is named:
  - `test_a_section_reads_exactly_the_tables_it_states`: on the workspace of `fixtures/orders-service`, each section builds from a mapping that records the names asked for; they equal `reads`. (A missing name would otherwise be hidden by another section that states it, and an extra one loads a table for nothing.)
  - `test_every_module_of_the_package_is_in_the_list`: each module of `sections/` binds `SECTION`, and `SECTIONS` holds each once.
  - `test_every_table_a_section_states_is_a_named_read`: each name is in `NAMED_QUERIES`.
  - `test_an_addition_is_one_place`: a section written in the test, with one table, two blocks and one place; `assemble_module_document(document, (*SECTIONS, extra))` gives its blocks at the end, and a verdict on the question its place names lands between them. Nothing in `src` is edited.
  - In `test_render_assembly.py`, because they pin what is true today: `test_a_claim_about_the_questions_with_no_question_lands_after_the_endpoints`, `test_an_attribution_of_a_row_in_both_directions_is_stated_once`, `test_two_outbound_rows_of_one_identity_state_their_attribution_once`.
  - Also there, `test_the_modules_own_rule_masks_every_section`: a `redact:` rule for the word `zebra`, and `zebra` in an endpoint path, a peer, a schedule expression, a bean condition's evidence, a question's path and a traced root's address; the document does not hold `zebra`.
  - Run them. Expected: the first four FAIL (no package). The four in `test_render_assembly.py` pass before the sections move, and after.
- [ ] **Step 3:** Write the section modules, one by one, with the comparison after each. Point the guards that edit `document.py` (3), `coverage_items.py` (1) and `schedule_sections.py` (8) at the new modules, and run them. Expected: each is caught.
- [ ] **Step 4:** Run the gates per task. Expected: PASS, 0 differ.
- [ ] **Step 5:** Commit `refactor(render): each section of the document owns what it reads`.

### Task 4: The bundle's writers take rows and records

**Files:**
- Modify: `egress/export/index.py`, `egress/export/manifest.py`, `api/bundles.py`, `tests/documents.py`, `tests/architecture/test_parameter_count.py`
- Test: imports in `tests/egress/test_index.py`, `tests/egress/test_manifest.py`, `tests/storage/test_workspace.py`

**Interfaces:**
- `index.py`: `INDEX_READS`, the nine reads it needs, as the workspace names them: `located_symbols`, `located_documents`, `call_edges`, `implementations`, `located_annotations`, `endpoints`, `roots`, `shapes`, `shape_fields`. `write_index(bundle: Path, rows: Mapping[str, Sequence[dict[str, object]]], *, source_roots: Sequence[str], module_root: Path, redactor: Redactor) -> list[str]`.
- `manifest.py`: `Contents(tables: list[str], facts_files: int, render: Sequence[str] = (), index: Sequence[str] = ())`, frozen. `write_manifest(path, metadata, source, catalog_hash, redaction_set_hash, module_commit, contents: Contents)`.
- `api/bundles.py` loads with `rows_of(workspace, INDEX_READS)`.

- [ ] **Step 1:** Take both functions off `WIDE`. Run `test_parameter_count.py`. Expected: FAIL.
- [ ] **Step 2:** Change both functions and the caller, and add the old parameter lists to `tests/documents.py`. The script inside `test_index.py` that runs in its own process calls the new signature.
- [ ] **Step 3:** Run the gates per task. Expected: PASS, 0 differ.
- [ ] **Step 4:** Commit `refactor(export): the index takes rows, and the manifest its contents`.

### Task 5: The stages take records

**Files:**
- Modify: `application/stages/analyze.py`, `application/stages/enrich.py`, `api/analysis.py`, `api/enrichment.py`, `api/results.py`, `api/__init__.py`, `cli/app.py`, `tests/architecture/test_parameter_count.py`, `scripts/guard_check.py` where a guard's text changes
- Create: `tests/stages.py`
- Test: imports in the test files that call the stage's `analyze` or `validate_and_finish`; `tests/application/test_shadow_mode.py`

**Interfaces:**
- `stages/analyze.py`:
  - `Adapters(detectors, scanners, catalogs, readers=(), interpret=None)`, frozen: what the composition root chooses.
  - `AnalyzeChoices(allow_resolve: bool = False, shadow: bool = False, ignore_root: Path | None = None, resolve_inputs: str | None = None)`, frozen: what one run asks for. The comments of today's parameters go to the fields.
  - `analyze(path: Path, workspace: Workspace, adapters: Adapters, fact_root: Path, progress: Progress, choices: AnalyzeChoices = AnalyzeChoices()) -> AnalyzeResult`.
- `api/analysis.py`: `analyze_with_progress` keeps its signature and builds one `AnalyzeOptions`, which `_analyze_reactor`, `_run_analyze` and `_analyzed` take in place of three separate parameters.
- `stages/enrich.py`: `RunLabel(agent: str, model: str, instructions_hash: str, workspace_fingerprint: str, run_at: str | None = None)`, frozen. `validate_and_finish(answers: EnrichmentAnswers, workspace: Workspace, module_root: Path, redactor: Redactor, label: RunLabel) -> EnrichResult`. An `--ingest` file becomes an `EnrichmentAnswers` with an empty transcript.
- `api/results.py`: `EnrichOptions(agent: str | None = None, model: str | None = None, max_turns: int | None = None, auth: str | None = None, dry_run: bool = False, ingest: Path | None = None)`, frozen, beside `AnalyzeOptions` and exported from `sextant.api` for `cli/app.py`. `enrich_outcome_of(path: Path, *, workspace_dir: Path | None, options: EnrichOptions, on_report: Callable[[str], None] | None = None)`.

- [ ] **Step 1:** Empty `WIDE`. Run `test_parameter_count.py`. Expected: FAIL with the five functions.
- [ ] **Step 2:** Change the stages, their callers and the test helper. `test_the_shadow_flag_survives_the_facade_and_not_only_the_stage` stays as it is and must pass: it proves that no option is lost on the way.
- [ ] **Step 3:** Add `test_every_option_of_the_command_reaches_the_stage` (`tests/api/test_composition.py`): with the stage replaced by a recorder, `analyze_with_progress(allow_resolve=True, shadow=True, memory_limit_mb=2048)` gives a stage call whose choices hold the first two, a DuckDB share of 768 MB, and an `ignore_root` equal to the analysed root. Remove one option from the code by hand and see the test fail, then put it back.
- [ ] **Step 4:** Run the gates per task, and the guards on the files of this task. Expected: PASS, 0 differ, each guard caught.
- [ ] **Step 5:** Commit `refactor(stages): the analyze and enrich stages take records`.

### Task 6: The end of the part, and of the refactor

- [ ] **Step 1:** Documents: `docs/components/M07-renderer.md` (where a section is declared, how to add one), `docs/components/M04-resolver.md` (what the report holds), `docs/ARCHITECTURE.md`, `docs/PROJECT.md`, `docs/components/D05-manifest-and-state.md` where they name moved code; comments in `src/` that name `document.py` for a section. The spec gets a line under Status: all 8 parts are built, with their pull requests. `CHANGELOG.md`, under Changed: "**A document section owns what it reads** (SEXTANT-603, part 8 of 8)…".
- [ ] **Step 2:** One review of the whole branch by a fresh reviewer on the most capable model, started before the long gates, with this plan's Review Focus. Fixes.
- [ ] **Step 3:** The full suite, one time, with a `.venv` in the worktree. Expected: no failure, about 27 minutes, hard limit 75. Then `tests/egress`, `tests/api` and `tests/architecture` on Python 3.12 (a scratch uv venv with the `dev` extra, and `uv pip install --no-deps .`).
- [ ] **Step 4:** `facts_diff.py --bundles` between `main` and the branch on the fixtures and the 12 Python pins, then on Home Assistant with `--jobs 1`, and `field_check.py` on the 19 pins. The old side is `main`, and the script is the branch's, so the documents of `main` and of the branch are compared. Expected: 0 differ except OI-633, 19 `ok`.
- [ ] **Step 5:** Home Assistant, cold, on a `cp -cR` clone in the scratchpad with `.sextant` deleted, under `/usr/bin/time -l` with no `timeout`. Memory at most 9.91 GB, instructions at most 5% above Part 7. Then `module render` on that workspace with both trees: peak and instructions of the branch at most 5% above `main`.
- [ ] **Step 6:** Measure the whole refactor again with `scripts/import_graph.py`, and put it in the pull request beside the "Measured" table of the spec: the largest import circle, functions with more than 8 parameters, private names that cross modules, and what each addition of the table "The result for each addition" touches now, counted in the code.
- [ ] **Step 7:** The pull request `refactor: a document section owns what it reads (SEXTANT-603, part 8 of 8)` against `main`. Merging is the user's decision. Delete every temporary file; the worktree goes when the pull request merges. SEXTANT-603 is closed after the merge.

## Calls I made (correct any)

1. **`facts_diff.py` renders before it exports** (Task 1). Without it, no gate of this part would see a changed document.
2. **`Document` has `kept(build)`.** The spec makes each section a function of the rows. Four sections need the index of bean conditions, and without `kept` it would be built four times.
3. **`Document`, `Section` and `Built` live in `egress/render/section.py`, not in `sections/`.** The modules that the sections call need `Document`. Inside the package that would be an import circle.
4. **`render_module_document` leaves `src`.** Only tests call it. The product writes markdown and HTML from one assembly in `api/rendering.py`.
5. **`trace_tables.py`, `contract_shapes.py`, `detail_items.py` and `condition_words.py` stay where they are.** Several sections or `field_check.py` use them. `sections/traces.py` calls `trace_sections`.
6. **`write_metadata` takes the stage's `AnalyzeResult`.** It holds seven of the twelve parameters already.
7. **`enrich_outcome_of` changes its signature, and `EnrichOptions` is a new public name of `sextant.api`.** The spec lists this function among those to narrow. It is the function that the CLI wraps, and the contract of the library is the verb `enrich`, which does not change. The record is in `api`, not in `application` as the spec says for the group, because no code in `application` uses it.
8. **Two records for the analyze stage** (`Adapters`, `AnalyzeChoices`), where the spec says one. One holds what the composition root chooses, the other what one run asks for. One record for both would mix them.

## What this plan does not do

- `system.py` (the system document) keeps its own assembly. The spec names the module document only.
- `enrich_outcome_of` (194 lines) and the stage's `analyze` (194 lines) stay on the list of long functions (OI-618). Only their parameters change.
- The memory cap and Python messaging. They come after this part.
