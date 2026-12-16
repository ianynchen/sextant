# Coupling, Part 1: Layers Inside Resolve — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** `application/resolve/` is six packages, each importing only from the ones below it, with tests and contracts that keep it so.

**Architecture:** First the ratchet tests, so that every later step is measured. Then a small tool moves the modules into `base/`, `rules/` and `passes/` and rewrites every reference. Then the names that passes and engines take from an engine move down, the small import circles open, and import-linter holds the order. No logic changes.

**Tech Stack:** Python 3.13 (`ast`, pytest), import-linter 2.15, git.

**Spec:** `docs/superpowers/specs/2026-12-16-coupling-design.md` (approved by the user 2026-12-16), Part 1 and "New structure tests". Issue SEXTANT-603.

**The other parts:** the design has eight parts, one pull request each. Each gets its own plan, written from the merged code of the part before it, because every part moves the code the next one edits.

## Global Constraints

- **Behaviour:** no row, fact or document changes. Every moved function passes `scripts/compare_moves.py BASE HEAD`, and each difference is explained in the commit body.
- **Order of the layers, top to bottom:** `passes`, `engines`, `rules`, `shapes`, `values`, `base`. No engine imports another engine.
- **Sizes:** a file at most 500 code lines, a function at most 100 unless `test_function_size.py` lists it. An entry of a size list moves with its file and never grows.
- **Names:** a name another module imports has no leading `_`. No re-export keeps an old path alive.
- **Tests:** a test that reaches into moved code gets a new import, a new monkeypatch target or a new source path, and nothing else.
- **Circles:** type-only imports and imports inside a function count.
- **State:** no cache, memo or flag changes its scope in this part.
- **History stays:** no file under `docs/superpowers/` or `docs/research/`, and no past entry of `CHANGELOG.md`, is rewritten.
- **Gates per commit:** `scripts/compare_moves.py`; `scripts/facts_diff.py OLD_SRC NEW_SRC` on the fixtures, all the same; `PYTHONPATH=src PATH=$PWD/.venv/bin:$PATH scripts/check.sh --lint`; all of `tests/architecture`; the tests of the package the commit changes.
- **Gates at the end of the part:** Task 7.
- **Environment:** `JAVA_HOME=/opt/homebrew/opt/openjdk@21` with its `bin` first in PATH, and `PYTHONPATH=src` for commits. Nobody installs into the shared `.venv`.
- **Git:** branch `refactor/coupling`. Never a bare `git stash`. Never commit `.serena/` or `.superpowers/`. Commits end with `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`.
- **Deletes:** no `rm`. `git mv` and `git rm` only.

## Principles check

- **Instance of:** GUIDELINES §8, "dependencies flow inward", "single responsibility" and "architecture rules are enforceable".
- **Existing mechanisms reused:** import-linter `layers` with `exhaustive` (as the outer contract), `tests/architecture/ratchet.py`, `compare_moves.py`, `facts_diff.py`, `repoint_guards.py`.
- **Removing the cause beats detecting it:** copies become one definition, so no test compares them.
- **New concepts (GUIDELINES §8.9):** none. No fact, word, reason, row or rule. No row of docs/value-reading-scenarios.md changes its answer; only the file paths in it change.

## Review Focus

1. **A monkeypatch that patches the old module path.** The test stays green and checks nothing. `test_monkeypatch_targets_are_definitions` must run after every move (Task 2, step 6).
2. **A module path written as text**, for example `"application/resolve/pipeline.py"` in `test_call_edges_drawn_last.py` or a guard path in `guard_check.py`. A check that looks for a file that is gone can pass with nothing to read. Task 2 has the test for it.
3. **An old short path in a comment or document** (`resolve/dispatch.py`). About 500 places name one. The reader of the code is sent to a file that is not there. Task 2 has the test for it.
4. **Two definitions merged that only look the same.** `_field_types` in `injected_client.py` and in `fluent/answering.py` use different keys. They stay two (Task 3).
5. **A workspace kept from before the move.** The resolve stamp and the fact cache must behave as they do today: the same version reads its workspace again, a new version resolves again (Task 7, step 4).

---

### Task 1: The structure tests, with today's breaks listed

**Files:**
- Create: `scripts/import_graph.py`
- Create tests: `tests/architecture/test_import_circles.py`, `test_parameter_count.py`, `test_module_state.py`, `test_catalog_word_readers.py`, `tests/scripts/test_import_graph.py`
- Modify: `GUIDELINES.md` §8 (one line naming the new limits and tests)

**Interfaces (produces), in `scripts/import_graph.py`:**
- `modules(src: Path) -> dict[str, Path]`: dotted name (`sextant.domain.symbols`) to file; a package is its `__init__.py`.
- `edges(src: Path) -> dict[str, dict[str, set[str]]]`: importer to imported module to names. Every `import` statement counts (under `TYPE_CHECKING` and inside a function too). A name taken from a package that re-exports it counts as an import of the module that defines it.
- `circles(src: Path) -> list[frozenset[str]]`: each strongly connected set of two or more modules, largest first.
- `wide_functions(src: Path, limit: int = 8) -> dict[str, int]`: `"<repo path>::<qualified name>"` to the number of parameters, positional-only, plain and keyword-only, without `self` or `cls`.

The measure script `.superpowers/coupling/coupling.py` in the main checkout (git-ignored) has the same graph and can be copied from.

- [ ] **Step 1: Write the tool tests** (`tests/scripts/test_import_graph.py`), each on a small package in `tmp_path`:
  - `test_a_type_only_import_closes_a_circle`: `a.py` imports `b` under `TYPE_CHECKING`, `b.py` imports `a`. `circles(src) == [frozenset({"sextant.a", "sextant.b"})]`.
  - `test_an_import_inside_a_function_closes_a_circle`: the same with the import in a function body.
  - `test_a_name_re_exported_by_a_package_is_an_import_of_its_module`: `pkg/__init__.py` has `from sextant.pkg.one import x`, `reader.py` has `from sextant.pkg import x`. `"sextant.pkg.one" in edges(src)["sextant.reader"]`.
  - `test_wide_functions_do_not_count_self`: a method with `self` and 8 parameters is absent; one with `self` and 9 is `{...: 9}`.
- [ ] **Step 2:** Run `.venv/bin/python -m pytest tests/scripts/test_import_graph.py -q -p no:cacheprovider`. Expected: FAIL, no module.
- [ ] **Step 3:** Write `scripts/import_graph.py`. Run step 2 again. Expected: 4 passed.
- [ ] **Step 4: Write the four ratchet tests.** Each has a literal list of today's breaks, fails on a new one, and fails on a listed one that is gone (`ratchet.ratchet` for sizes, set equality for the others). Each also has one test on planted source that shows a new break is found.
  - `test_import_circles.py`: `CIRCLES: list[frozenset[str]]`, today five, of 18, 16, 3, 3 and 2 modules. A circle that shrinks must be written smaller.
  - `test_parameter_count.py`: `WIDE: dict[str, int]`, today 28 entries. The list is the output of `wide_functions`.
  - `test_module_state.py`: `STATE: set[str]`, today exactly `effective_calls._BOUND`, `shapes/call_facts._BOUND_INDEX`, `shapes/client_base._BUILT`, `shapes/client_options._READERS` and `values/index_build._INDEX_BY_WORKSPACE`. A break is a name bound at module level to a container or a call, which a function of the file changes (an item set or deleted, `global`, or `append`, `add`, `pop`, `clear`, `update`, `setdefault`, `extend`, `remove`, `discard`, `insert`, `popitem`). `functools.cache` and `lru_cache` on a function are no break: they keep the answer of a pure function.
  - `test_catalog_word_readers.py`: `READERS: set[str]`, every module under `src/sextant/application` and `src/sextant/api` that reads an attribute named `matches`. Today 50 of them are in `application/resolve`. Name the parts of the design that empty each list in its docstring.
- [ ] **Step 5:** Run `.venv/bin/python -m pytest tests/architecture tests/scripts -q -p no:cacheprovider`. Expected: all pass.
- [ ] **Step 6:** Commit: `test: ratchets for import circles, wide functions, module state and catalog words`.

### Task 2: The modules move into `base/`, `rules/`, `passes/` and `values/`

**Files:**
- Create: `scripts/move_modules.py`, `tests/scripts/test_move_modules.py`, `tests/architecture/test_named_paths_exist.py`
- Create: `src/sextant/application/resolve/{base,rules,passes}/__init__.py` (a docstring that states the package's one job, and no re-export)
- Move: the 62 modules of `src/sextant/application/resolve/*.py`, as the table says
- Modify: every file that names a moved module

| To | Modules |
|---|---|
| `base/` (12) | `bean_injection`, `beans`, `capabilities`, `conditions`, `dependencies`, `dispatch`, `effective_calls`, `open_questions`, `settings_fields`, `type_lattice`, `value_index`, `written_types` |
| `rules/` (11) | `active_profiles`, `agreed_config`, `condition_evidence`, `condition_types`, `config`, `effective_annotations`, `parameter_annotations`, `parameter_rules`, `registration_conditions`, `request_param_calls`, `request_reads` |
| `values/` (1) | `parameter_markers` |
| `passes/` (38) | every other module: `bean_conditions`, `call_edges`, `channel_bindings`, `condition_routes`, `configured_prefix`, `dispatch_cases`, `dispatch_hops`, `dispatch_object_keys`, `dispatch_registrations`, `endpoint_attributes`, `endpoints`, `environment_divergence`, `format`, `handed_on_values`, `path_prefix`, `pipeline`, `prefix_installers`, `prefix_questions`, `presence_verdicts`, `protocol_hint`, `reachability`, `receiver_binding`, `receiver_ends`, `receiver_paths`, `request_requirements`, `resolved_peers`, `resolved_schedules`, `return_flow`, `roots`, `route_facts`, `routing_conflicts`, `rpc_hops`, `self_calls`, `self_exchange`, `service_identity`, `settings_modules`, `shadow`, `terminals` |

**Interfaces (produces):**
- `scripts/move_modules.py --to <package> <module>...`: does `git mv`, then rewrites each reference in `src`, `tests`, `scripts`, `docs` (not `docs/superpowers`, not `docs/research`), `GUIDELINES.md`, `AGENTS.md`, `README.md`, `CONTEXT.md` and `pyproject.toml`. It rewrites these forms and prints the count of each:
  - `sextant.application.resolve.<module>` with a word boundary after it;
  - `from sextant.application.resolve import <module>` (an import of several modules is split when they go to different packages);
  - `application/resolve/<module>.py` and `resolve/<module>.py`.
- It refuses (exit 1, prints the place) when an `import` it cannot rewrite names a moved module.

- [ ] **Step 1: Write the tool tests** on a temp git repository with a module `resolve/one.py`:
  - `test_each_form_of_a_reference_is_rewritten`: a file with the three forms above reads `resolve.base.one`, `from sextant.application.resolve.base import one` and `resolve/base/one.py` after the move.
  - `test_a_longer_name_is_left_alone`: `sextant.application.resolve.one_more` does not change.
  - `test_history_is_left_alone`: a file under `docs/superpowers/` does not change.
- [ ] **Step 2: Write `test_named_paths_exist.py`:** in `src`, `tests/architecture` and `scripts/guard_check.py`, every text of the form `resolve/<path>.py` names a file that exists under `src/sextant/application/`. Today's breaks: correct each one in this step (the structure refactor left a few, for example `values.py:NNNN` citations), so the test has no list.
- [ ] **Step 3:** Run both. Expected: the tool tests FAIL (no tool); `test_named_paths_exist` passes after the corrections.
- [ ] **Step 4:** Write the tool. The tool tests pass.
- [ ] **Step 5: Move one package per commit,** in this order: `base`, `values`, `rules`, `passes`. After each: `ruff check --select I --fix src tests scripts` and `ruff format` on the changed files (the import order changes with the names), then the size and structure lists of `tests/architecture` follow the moved paths.
- [ ] **Step 6:** After each commit run the gates per commit. `compare_moves.py` must show 0 differing and 0 missing. `.venv/bin/python -m pytest tests/architecture tests/application -q -n 6 --dist loadfile -p no:cacheprovider`: all pass.
- [ ] **Step 7:** Commits: `refactor: resolve/<package>/ holds …` with the one job of the package in the subject.

### Task 3: What passes and engines take from an engine moves down

**Files:**
- Move: `engines/annotation_driven/effective_uses.py` to `rules/effective_uses.py`, with `CONTAINER` and `mapping_annotation` from `engines/annotation_driven/catalog_words.py` (it needs both; `annotation_driven` then imports them from `rules`)
- Create: `rules/handlers.py` (`handler_of` from `engines/combinator/routes.py`), `rules/client_keys.py` (`CLIENT_KEYS`, `validate_client_keys` from `engines/supertype_derived/catalog_words.py`), `rules/annotated_symbols.py` (`annotated_symbols` from `engines/supertype_derived/matching.py`), `rules/field_types.py` (`_field_types` of `engines/injected_client.py`, public as `field_types_by_symbol`)
- Modify: `passes/{dispatch_registrations,endpoint_attributes,request_requirements,routing_conflicts,rpc_hops}.py`, `engines/{injected_client.py,combinator/routes.py,config_join/channels.py,supertype_derived/…,annotation_driven/…}`

`metadata_from` stays in `annotation_driven` until Part 3: it needs that engine's direction rule, and a pass may import an engine. The `_field_types` of `fluent/answering.py` has another key (the bare field) and stays.

- [ ] **Step 1:** Add the contract to `pyproject.toml`:

```toml
[[tool.importlinter.contracts]]
name = "No engine imports another engine"
type = "independence"
modules = ["sextant.application.resolve.engines.*"]
```

- [ ] **Step 2:** Run `PYTHONPATH=src PATH=$PWD/.venv/bin:$PATH lint-imports`. Expected: BROKEN, with exactly two imports: `injected_client -> supertype_derived.matching` and `config_join.channels -> injected_client` (measured 2026-12-16).
- [ ] **Step 3:** Move the names. Update each importer. No re-export in an engine's `__init__.py` for a name that left.
- [ ] **Step 4:** Run the gates per commit. `lint-imports` shows 5 kept, 0 broken. Commit: `refactor: rules several engines and passes ask live in resolve/rules`.

### Task 4: The small circles open

**Files:**
- Create: `shapes/payload_descriptors.py` (`payload_descriptor` and `_payload_descriptor` of `contracts.py`), `shapes/request_body.py` (`_body_parameter`, `_body_type`, `_path_variables`, `_paths_by_owner`, `_owns`, `_is_bound`, `body_calls`, `body_calls_of`, `declares_container`, `is_scalar` and the constants only they use)
- Create: `ingress/extract/python/type_refs.py` (`BUILTINS`, `UNION`, `ANY`, `NONE`, `TUPLE`, `UNANNOTATED`, `known`, `union_of` with its `_union`, from `typing_rules.py`), `ingress/extract/python/class_hierarchy.py` (`ClassShape`, `Hierarchy`, `substitute`, `parameter_mapping`, `_c3`, `_is_variable` and the Python root type, from `generic_classes.py`)
- Create: `agents/defaults.py` (`DEFAULT_MAX_TURNS` with its comment)
- Modify: `shapes/{contracts,parse_binding,payload_rooting}.py`, `ingress/extract/python/{imports,typing_rules,generic_classes}.py`, `agents/{__init__,tradewind}.py`, `api/enrichment.py`, and the importers

- [ ] **Step 1:** Take the three circles (contracts, typing, agents) out of `CIRCLES` in `test_import_circles.py`. Run it. Expected: FAIL, names the three.
- [ ] **Step 2: The shapes circle.** `contracts.py` imports `parse_request_roots` at the top of the file, no longer inside `_parse_request_roots`. `parse_binding.py` and `payload_rooting.py` import from the two new modules, never from `contracts.py`. Gates, then commit.
- [ ] **Step 3: The typing circle.** `imports.py` imports `ClassShape` and `Hierarchy` from `class_hierarchy.py`, which imports only `type_refs.py` and `domain`. Gates (`tests/ingress/extract/python` too), then commit.
- [ ] **Step 4: The agents circle.** `AGENT_REGISTRY` keeps its lazy import of `tradewind`. `tests/architecture/test_agents_confinement.py` passes. Gates, then commit.
- [ ] **Step 5:** `test_import_circles.py` passes with two circles left (18 and 16; Parts 5 and 6 open them).

### Task 5: import-linter holds the order

**Files:**
- Modify: `pyproject.toml` (the layers contract), `docs/ARCHITECTURE.md` (the module table and the enforcement table), `tests/architecture/test_layering.py`

```toml
[[tool.importlinter.contracts]]
name = "Resolve: passes -> engines -> rules -> shapes -> values -> base"
type = "layers"
containers = ["sextant.application.resolve"]
layers = ["passes", "engines", "rules", "shapes", "values", "base"]
exhaustive = true
```

- [ ] **Step 1:** Add the contract. Run `PYTHONPATH=src PATH=$PWD/.venv/bin:$PATH .venv/bin/lint-imports`. Expected: `Contracts: 6 kept, 0 broken.`
- [ ] **Step 2: Prove that both resolve contracts can fail.** In a scratch copy of `src` (not in the worktree), add `from sextant.application.resolve.passes import roots` to a module of `base/`, and an import of `engines/error_advice` to `engines/scheduled_work.py`. Each must break its contract. Record the two outputs in the report.
- [ ] **Step 3:** In `docs/ARCHITECTURE.md`, the `resolve/` line becomes the six packages with one line each. Commit: `build: import contracts hold the layers of resolve`.

### Task 6: One name, one definition, one meaning

**Files:** the owners below and their importers, `tests/architecture/test_crossing_names_are_public.py`.

**6a. The 19 private names that cross modules become public** (the leading `_` goes). The list is `PRIVATE_CROSSINGS`; three of them say too little without their module, so their public names are fixed here: `_site` is `call_ended_at`, `_agreed` is `agreed_value`, `_ANNOTATED` is `ANNOTATED_FORMS`. Where the public name is taken in the owner module (`payload_descriptor` is), the private one becomes `payload_descriptor_under` (it takes the wrappers).

- [ ] **Step 1:** Empty `PRIVATE_CROSSINGS`. Run the test. Expected: FAIL, 57 places.
- [ ] **Step 2:** Rename. The test passes with an empty dict; then the dict and the ratchet half of the test go, and the rule stays. Gates, then commit.

**6b. Copies become one definition:**

| Copies | The one definition |
|---|---|
| `_implemented_interfaces` (`interface_implementation.py`, `config_join/bindings.py`) | `rules/implemented_interfaces.py::implemented_interfaces`, with the longer docstring |
| `_mime_list` (`format.py`, `protocol_hint.py`) | `passes/media_types.py::mime_list` |
| `_stale_sentence` (`html.py`, `markdown_lines.py`) | `egress/render/stale_sentence.py::stale_sentence` |
| `_alternatives` (`library_overloads.py`, `typing_rules.py`) | `typing_rules.py::alternatives` |
| `VIRTUAL` / `_VIRTUAL` (`receiver_paths.py`, `effective_calls.py`, `call_edges.py`) | `base/dispatch.py::VIRTUAL` |

The bodies of the first four pairs are equal by AST, and the three constants hold one value (checked 2026-12-16). `site_key` and `Selector`, which the final review of the structure refactor also listed, have one definition already.

- [ ] **Step 3:** Merge, gates, commit.

**6c. A public name with two meanings gets two names:**

| Today | New names |
|---|---|
| `supertypes_of` | `route_facts.py`: `supertype_closure`; `call_facts.py`: `supertype_reference_by_type` |
| `question_identity` | `domain/enrichment.py` keeps it; `wire_cells.py`: `question_text` |
| `LITERAL_KINDS` | `request_param_calls.py`: `OPTIONAL_VALUE_KINDS`; `values/terms.py`: `ANSWER_KIND_OF`; `domain/type_solving.py`: `ARGUMENT_VALUE_KINDS` |
| `OBJECT` | `dispatch.py`: `JAVA_OBJECT`; `class_hierarchy.py`: `PYTHON_OBJECT` |
| `call_of` | `values/rows.py`: `overload_of`; `model_class_facts.py`: `owner_and_name_of` |
| `named` | `values/rows.py`: `owner_and_name`; `model_class_facts.py`: `written_or_generated` |
| `verb_of` | `fluent/verbs.py`: `captured_verb`; `single_call/arguments.py`: `declared_verb` |

- [ ] **Step 4:** Rename. `test_language_confinement.py` names the text of the `OBJECT` line: give it the new text. Gates, commit: `refactor: one name for one meaning`.

### Task 7: The end of the part

- [ ] **Step 1:** `scripts/repoint_guards.py`, then `scripts/guard_check.py` for every guard whose path moved. Expected: 0 survived (`fluent.root-owner-is-the-declared-type` is OI-610, known).
- [ ] **Step 2:** The full suite: `.venv/bin/python -m pytest tests -q -n 6 --dist loadfile -p no:cacheprovider --basetemp <scratchpad>/<own>`. Expected: no failure, 19 to 30 minutes, hard limit 75.
- [ ] **Step 3:** The 13 Python and 6 JVM pins, `.venv/bin/python scripts/field_check.py <pin>` from the main checkout with `PYTHONPATH=<frozen copy>/src`. Expected: 19 `ok`.
- [ ] **Step 4:** On a copy of `fixtures/orders-fastapi`: analyze with `main`, then with this branch. It must finish, and the document must be identical. This is a person who upgrades with a kept workspace.
- [ ] **Step 5:** Home Assistant: peak memory footprint at most 9.91 GB. The time is recorded and not gated in this part, which changes no logic.
- [ ] **Step 6:** Update the paths in `docs/value-reading-scenarios.md`, `docs/components/`, `docs/coverage/` that the tool did not reach. `test_source_citations.py` passes.
- [ ] **Step 7:** One review of the whole branch, fixes, then the pull request `refactor: layers inside resolve (SEXTANT-603, part 1 of 8)` against `main`. Merging is the user's decision.

## What this plan does not do

- `Resolve`, `Pass` and `Engine` (Part 2), the words (Part 3) and everything after them.
- The circles of 18 and 16 modules, and the 28 wide functions. They are listed, and the lists only get shorter.
- The roughly 50 one-line constants that are written several times (`_INIT`, `_REDACTOR`). Most name a value of the fact grammar for one reader. They are not coupling, and a shared constants module would be.
