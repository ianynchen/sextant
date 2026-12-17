# Coupling, Part 2: The Run, Its Passes and Its Engines — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A new engine or a new pass is one module and one line in one tuple, and everything a resolve keeps belongs to that resolve.

**Architecture:** `Resolve` (in `base/run.py`) is the one object of a run and keeps what its builders make, so the five module-level caches go. `Engine` and `Pass` are frozen dataclasses of functions and data. Each feature's module defines one constant, and `ENGINES` and `PASSES` list the constants by hand, in order.

**Tech Stack:** Python 3.13 (dataclasses, `ast`, pytest), DuckDB, import-linter 2.15, git.

**Spec:** `docs/superpowers/specs/2026-12-16-coupling-design.md` (approved by the user 2026-12-16), Part 2, "The 28 wide functions" (row 2) and "New structure tests". Issue SEXTANT-603. Branch `refactor/coupling-2-run` from `main` 6211e084 (Part 1 = #158, merged).

## Global Constraints

- **Behaviour:** no row, fact or document changes. The order of the passes and of the catalogs does not change.
- **Who takes `Resolve`:** a function that asks for something kept, or that calls one that does. A function that reads only facts and tables keeps its `workspace` parameter. Every engine's `derive` takes it, because the contract does.
- **`base/run.py` names nothing above `base`.** The module that owns a builder owns the function that asks for it.
- **No field that nothing uses.** `Engine.read` and the words come in Part 3, not here.
- **No new query and no call per row.** `Pass` and `Engine` are called once per run or per catalog.
- **Sizes:** a file at most 500 code lines, a function at most 100 unless listed, at most 8 parameters unless listed. The lists only get shorter.
- **Tests:** a test that calls changed code gets a new import or a new called name. No assertion changes, except in the tests this plan names.
- **History stays:** no file under `docs/superpowers/` or `docs/research/`, and no past entry of `CHANGELOG.md`, is rewritten.
- **Gates per commit:** the tests of the packages it changes, all of `tests/architecture`, `scripts/check.sh --lint`, and `scripts/facts_diff.py OLD_SRC NEW_SRC` on the fixtures (all the same).
- **Gates at the end of the part:** Task 7. Memory: Home Assistant's peak footprint is at most 9.91 GB. Time: at most 5% more than `main`.
- **Environment:** `JAVA_HOME=/opt/homebrew/opt/openjdk@21` with its `bin` first in PATH, and `PYTHONPATH=src`. Nobody installs into the shared `.venv`.
- **Disk:** every temporary file is in the session's scratchpad and is deleted when its task is complete. pytest runs with `-p no:cacheprovider -o tmp_path_retention_policy=none --basetemp=<scratchpad>/bt`.
- **Git:** never a bare `git stash`. Never commit `.serena/` or `.superpowers/`. Commits end with `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`.

## Principles check

- **Instance of:** GUIDELINES §8: "no new global or static mutable state", "extension points are explicit interfaces", "composition over inheritance"; §8.7, "compute once, read many".
- **Existing mechanisms reused:** `Workspace.once` is the model of `Resolve.kept`; `tests/architecture/ratchet.py`; import-linter; `facts_diff.py`, `field_check.py`, `guard_check.py`, `repoint_guards.py`.
- **Removing the cause beats detecting it:** the 12 callers of `cached_value_index` each passed the catalogs' six inputs, and a test checked that none forgot one. The index now takes them from the run, so the test goes.
- **Code shapes read:** none is read differently. No row of docs/value-reading-scenarios.md changes its answer.
- **New concepts (GUIDELINES §8.9):** none. No fact, word, reason, row or rule.

## Review Focus

1. **A workspace that is resolved again** (a person analyzes the same module after a change). Every table still holds the rows of the last run. A reset that moved behind its first reader, or that is lost, shows the old rows. A fresh fixture cannot show it. Test: Task 4, step 1.
2. **An answer asked for while the binding runs** must not survive it. The value index asks for the settled owners before any owner is bound. If that empty answer is kept, every Python row behind an unowned call is lost. Test: Task 1, step 1, and Task 2, step 1.
3. **Two modules in one process** (`--workspace`). Nothing of the first run may answer in the second. Test: Task 1, step 1.
4. **A catalog with a broken word** must not empty the endpoints of the last run. The three resets inside `derive_endpoints` stay behind the check of the catalogs (Task 3).
5. **Two catalogs that claim one address.** The turn decides which row survives. `Turn` must give today's order for every shipped catalog (Task 3, step 4).

---

### Task 1: `Resolve` keeps the bound owners

**Files:**
- Create: `src/sextant/application/resolve/base/run.py`, `tests/application/test_run.py`, `tests/application/resolving.py`
- Modify: `base/effective_calls.py`, `shapes/call_facts.py`, `shapes/chains.py`, `engines/fluent/` and `engines/single_call/` (the contexts), every engine's entry point, `passes/endpoints.py`, `passes/pipeline.py`, and the passes that reach the changed functions

**Interfaces (produces):**

```python
# base/run.py
class Resolve:
    def __init__(self, workspace: Workspace, catalogs: Sequence[Catalog] = (),
                 capabilities: Collection[str] = (), *, shadow: bool = False) -> None
    workspace: Workspace; catalogs: tuple[Catalog, ...]; capabilities: frozenset[str]; shadow: bool
    def kept[T](self, build: Callable[["Resolve"], T]) -> T   # built(self) once, until bindings_changed()
    def bindings_changed(self) -> None                         # drops everything kept
```

- `effective_calls`: `bound_positions(resolve)`, `open_positions(resolve)`, `branched_positions(resolve)`, `settled_owners(resolve)`. `_bound(resolve)` is their builder.
- `call_facts.bound_call_site_index(resolve)`; `fluent/routers.py::bound_owners(resolve)`, asked with `resolve.kept(bound_owners)`. Today `class_views.py` asks for it with `workspace.once`, which refuses a derived table, and it works only because another reader asked first.
- Every engine's `run` (and `annotation_driven.insert`, `.stage`) takes `(resolve, catalog)`, and `gaps` likewise. `DeriveContext`, `SingleCallRun` and the context of `scheduled_chain` hold `resolve` in place of `workspace`.
- `scheduled_work.run` and `scheduled_chain.run` lose their `catalogs` parameter: they read `resolve.catalogs`. `_READS_THE_CONFIG_MODEL` and `_bound` of `endpoints.py` go.
- `derive_endpoints(resolve) -> tuple[list[SkippedCatalog], dict[str, int]]` is the one entry (`derive_endpoints_with_runs` goes).
- `tests/application/resolving.py` holds today's signatures for tests, each one building a `Resolve`: `derive_endpoints(workspace, catalogs, capabilities)`, `run_engine(derive, workspace, catalog, catalogs=None)`, `derive_shapes`, `derive_endpoint_shapes`, `bind_parse_calls`, `chain_ends`.

- [ ] **Step 1: Write the failing tests** (`tests/application/test_run.py`):
  - `test_kept_is_built_once`: a builder that counts its calls; two asks give the same object, count 1.
  - `test_a_changed_binding_drops_what_is_kept`: ask, `bindings_changed()`, ask; count 2.
  - `test_two_runs_share_nothing`: two `Resolve` on one workspace; each builds its own.
  - `test_the_owners_asked_for_before_the_binding_do_not_survive_it`: on the workspace of `test_effective_calls.py:1051`, `bound_positions(run) == {}` before the rows of `bound_receivers` are written, then `bindings_changed()`, then `== {"x/A#": [0, 1, 2], "x/B#": [0, 2]}`.
- [ ] **Step 2:** Run `pytest tests/application/test_run.py`. Expected: FAIL, no module `base.run`.
- [ ] **Step 3:** Write `base/run.py`. Change the functions above. `receiver_binding._write` calls `resolve.bindings_changed()` where it calls `forget_bound_positions` today. `_BOUND`, `_BOUND_INDEX` and `forget_bound_positions` go. Remove both names from `STATE` in `tests/architecture/test_module_state.py`.
- [ ] **Step 4:** Run the tests of `tests/application` and `tests/architecture`. Expected: pass. Gates, then commit: `refactor: a run owns the owners its binding gave`.

### Task 2: The run owns its value index

**Files:** `values/index_build.py`, `values/readers.py`, `values/__init__.py`, the 12 modules that call `cached_value_index`, `passes/receiver_binding.py`, `passes/shadow.py`, `shapes/client_base.py`, `shapes/client_options.py`, `scripts/measure_value_walk.py`, `scripts/probes/cp37_join_product/product_sizes.py`, `tests/application/resolving.py`
- Remove: `tests/architecture/test_value_index_callers.py`

**Interfaces (produces), in `values/`:**
- `value_index(resolve, leaves_out: frozenset[str] = frozenset()) -> ValueIndex`. It takes the five inputs from the run's first catalog (each catalog carries the same ones). With no catalog it builds as today with none given.
- `shared_index(resolve) -> ValueIndex`, which is `resolve.kept(value_index)`.
- Two named constants, each with the reason in its comment: `BINDING_LEAVES_OUT = frozenset({"not_hand_offs", "hand_off_effects"})` and `SHADOW_LEAVES_OUT = frozenset({"returns_arguments"})`. The three indexes stay three.
- `resolve_site(index, site, identities=(), branches=True)`, `resolve_positions(index, positions, ...)`, `resolve_positions_on_paths(index, positions, ...)`. They used the workspace only to build an index when none was handed in, and no caller in `src` does that.
- `resolving.py` gains `value_index(workspace, **stated)` and `resolve_site(workspace, site, index=None, ...)`, with today's signatures.

- [ ] **Step 1: Write the failing tests** (`tests/application/test_run.py`):
  - `test_one_index_for_every_asker_of_a_run`: `shared_index(run) is shared_index(run)`.
  - `test_the_index_is_built_from_the_run_s_catalogs`: a catalog with one `not_hand_offs` owner; `shared_index(run).not_hand_offs` holds it, and `value_index(run, BINDING_LEAVES_OUT).not_hand_offs` is empty.
  - `test_the_index_asked_for_before_the_binding_does_not_survive_it`: a Python module with one call on an unowned receiver; after `bind_until_settled(run)`, `shared_index(run).bound_owners` holds its owner.
- [ ] **Step 2:** Run them. Expected: FAIL, `shared_index` is not defined.
- [ ] **Step 3:** Implement. `bind_until_settled(resolve, *, incremental=True)` and `_every_round_whole` call `resolve.bindings_changed()` where they call `reset_value_index` today. `_INDEX_BY_WORKSPACE`, `cached_value_index`, `reset_value_index` and the unused `bind_receivers` function go.
- [ ] **Step 4:** `_BUILT` and `_READERS` become `resolve.kept` of a builder that gives an empty memo, so they live as long as the index they were read from. `STATE` is then the empty set. Update `_MODULE_STATE` in `test_nested_walks_pass_their_reads.py`: its entry goes.
- [ ] **Step 5:** Run the tests of `tests/application`, `tests/e2e` and `tests/architecture`. Expected: pass. Gates, then commit: `refactor: a run owns its value index`.

### Task 3: `Engine`

**Files:**
- Create: `src/sextant/application/resolve/engines/engine.py`, `tests/application/test_engine_contract.py`
- Modify: every engine module (its `ENGINE`), `engines/__init__.py`, `passes/endpoints.py`, `passes/service_identity.py`, `passes/environment_divergence.py`, `base/dependencies.py`, `pyproject.toml`, `scripts/guard_check.py`, `docs/ARCHITECTURE.md` §7, `docs/components/D02-catalog-schema.md` (lines 987 and 5639), `docs/components/M04-resolver.md`

**Interfaces (produces):**

```python
# engines/engine.py
class Turn(IntEnum): CHANNEL_NAMES = 0; OBSERVED = 1; LATE = 2; STAMPS = 3

@dataclass(frozen=True)
class Gaps:
    ask: Callable[[Resolve, Catalog], list[dict[str, Any]]]
    gated: bool          # False: asked of a skipped catalog too (service_identity); True: only where it ran

@dataclass(frozen=True)
class Engine:
    style: str
    derive: Callable[[Resolve, Catalog], None]
    turn: Callable[[Catalog], Turn] = observed
    mints_endpoints: Callable[[Catalog], bool] = addressed     # `catalog.root_kind is None`
    dependency_gated: bool = False
    prepare: Callable[[Resolve, Sequence[Catalog]], None] | None = None
    gaps: Gaps | None = None

# engines/__init__.py
ENGINES: tuple[Engine, ...]            # the 14
def engine_of(style: str) -> Engine | None
```

| Engine | What its constant states beside `style` and `derive` |
|---|---|
| `annotation_driven` | `prepare=stage`, `gaps=Gaps(gaps, gated=False)` |
| `config_join` | `turn`: the channel index alone is `CHANNEL_NAMES`, a catalog that derives rows is `LATE`, any other is `STAMPS`; `mints_endpoints=derives_rows`; `dependency_gated=True`; `gaps=Gaps(gaps, gated=False)` |
| `derived_resource` | `turn=late`, `dependency_gated=True`, `gaps=Gaps(gaps, gated=True)` |
| `schema_operations` | `turn=late` |
| `supertype_derived`, `injected_client` | `gaps=Gaps(gaps, gated=False)` |
| `scheduled_work`, `scheduled_chain`, `error_advice` | `mints_endpoints=never` |
| `combinator`, `fluent`, `interface_implementation`, `single_call`, `supertype_dispatch` | nothing more |

- The order of the catalogs is `(engine.turn(catalog), direction != "inbound", str(source))`.
- `dependency_gate(workspace, catalog, style_gated: bool)` and `unmet_dependency` likewise: `base` no longer names a style. `config_join`'s two own calls pass `True`.
- `_ENGINES`, `_RUNS_LAST`, `_DERIVES_ROWS`, `_WRITES_ONLY_THE_CHANNEL_EDGE`, `_STAGED`, `_NON_WIRE`, both `_GAP_ENGINES` and `DEPENDENCY_GATED` go. The reason written above each moves to the constant it explains. `_WIDENED_KEYS`, `_shape_checked` and the three resets inside `derive_endpoints` stay until Part 3, which reads every catalog's words before a table is emptied.
- `pyproject.toml`: the independence contract gets `ignore_imports = ["sextant.application.resolve.engines.** -> sextant.application.resolve.engines.engine"]`.

- [ ] **Step 1: Write the failing tests** (`test_engine_contract.py`):
  - `test_every_engine_module_is_listed_once`: the modules under `engines/` that bind `ENGINE` (read with `ast`) are those of `ENGINES`, and no style is there twice.
  - `test_each_catalog_takes_its_turn`: for the shipped catalogs, `config_join`'s channel index is `CHANNEL_NAMES`, `spring-kafka-media.yml` is `STAMPS`, the `derived_resource` and `schema_operations` catalogs are `LATE`, and every catalog of the ten other styles is `OBSERVED`.
  - `test_an_engine_defined_in_this_test_runs`: a small `Engine` of style `planted` that inserts one endpoint row, put in with `monkeypatch.setattr(engines, "ENGINES", (*engines.ENGINES, PLANTED))`. A catalog of that style gives the row; with the engine taken out, the catalog is refused with `has no engine`.
- [ ] **Step 2:** Run them. Expected: FAIL, no module `engines.engine`.
- [ ] **Step 3:** Implement. `test_derived_resource.py::test_the_style_runs_after_every_observed_endpoint_style` is rewritten to `derived_resource.ENGINE.turn(catalog) is Turn.LATE`.
- [ ] **Step 4: Prove the order.** A script in the scratchpad loads every shipped catalog, asks the frozen `main` for its sort key and the new code for its own, and compares the two lists of catalog ids. Expected: equal. Record the count.
- [ ] **Step 5:** `scripts/repoint_guards.py`, and write again by hand the guards whose text is gone (the `stage` call among them). Run `scripts/guard_check.py` for them. Expected: 0 survived.
- [ ] **Step 6:** Update the four documents. ARCHITECTURE §7 says that `Engine` is in `resolve/engines/engine.py`, because its functions take `Resolve` and no outer group implements it. Gates, then commit: `refactor: an engine states all that is true of it`.

### Task 4: `Pass`

**Files:**
- Modify: `base/run.py`, each module that owns a pass, `passes/__init__.py` (`PASSES`), `passes/pipeline.py`, `scripts/guard_check.py`, `docs/components/M04-resolver.md`, `docs/open-issues.md`
- Create: `tests/application/test_pass_contract.py`
- Rewrite to the new contract: `tests/architecture/test_call_edges_drawn_last.py`, `tests/application/test_roots.py::test_the_root_pass_runs_below_the_reclassification_it_copies_from`

**Interfaces (produces), in `base/run.py`:**

```python
@dataclass(frozen=True)
class After:   name: str; because: str
@dataclass(frozen=True)
class Outcome: skipped, catalogs_run, unexpanded_types, value_resolutions   # each empty by default
    def joined(self, other: "Outcome | None") -> "Outcome"
@dataclass(frozen=True)
class Pass:
    name: str                                    # as the log prints it today
    run: Callable[[Resolve], Outcome | None]
    empties: tuple[str, ...] = ()                # `<table>_reset`, derived just before `run`
    after: tuple[After, ...] = ()
```

`Pass` is in `base`, not in `passes/`, because three passes live below that package (`resolve_config` in `rules/`, `derive_endpoint_shapes` and `bind_parse_calls` in `shapes/`) and each owns its constant. `SkippedCatalog` moves to `base/run.py` with it. A pass function that asks for nothing kept keeps its signature, and the constant says what it takes from the run: `PASS = Pass("record_roots", lambda run: record_roots(run.workspace), after=(...))`.

`PASSES`, in this order, with what each must follow. The reasons are the comments of `pipeline.py` today, and they move with them:

| Pass | Empties first | After |
|---|---|---|
| `resolve_config` | | |
| `record_return_flows` | | |
| `record_call_edges` | `bound_receivers` | |
| `bind_receivers` | | `record_call_edges` |
| `record_module_config` | | `resolve_config`, `bind_receivers` |
| `derive_endpoints` | `scheduled_work`, `error_handlers`, `roots`, `endpoint_metadata`, `endpoint_existence`, `open_questions` | `record_module_config` |
| `record_self_calls` | | `derive_endpoints` |
| `record_rpc_hops` | `hops` | `derive_endpoints`, `bind_receivers` |
| `record_dispatch_registrations` | | `bind_receivers` |
| `record_dispatch_hops` | | `record_dispatch_registrations`, `record_rpc_hops` |
| `record_key_handlers` | | `record_self_calls`, `record_dispatch_registrations` |
| `apply_path_prefixes` | | `derive_endpoints`, `record_key_handlers` |
| `derive_endpoint_shapes` | | `derive_endpoints` |
| `bind_parse_calls` | | `derive_endpoints` |
| `record_service_identity_gaps` | | `record_self_calls` |
| `record_environment_divergence` | | `derive_endpoints` |
| `apply_protocol_hints` | | `derive_endpoints` |
| `record_request_requirements` | | `apply_protocol_hints` |
| `record_bean_conditions` | `bean_conditions` | `record_module_config`, `bind_receivers` |
| `record_resolved_schedules` | | `record_module_config`, `derive_endpoints` |
| `record_endpoint_attributes` | | `apply_protocol_hints` |
| `record_self_exchange` | | `apply_path_prefixes`, `apply_protocol_hints` |
| `record_routing_conflicts` | | `apply_path_prefixes`, `apply_protocol_hints` |
| `record_roots` | | `apply_path_prefixes`, `apply_protocol_hints` |
| `resolve_format` | | `derive_endpoint_shapes`, `bind_parse_calls`, `apply_protocol_hints` |
| `record_reachability` | | `bind_receivers`, `record_roots` |
| `record_value_resolutions` | | `record_reachability` |

Nine resets move from a line of `pipeline.py` to the pass that needs the empty table, so some run later than today. Before the move, check that nothing between the old place and the new one reads the table: the queries, the derivations and the views they name. The result goes in the ledger.

`pipeline.resolve` then loads the facts, builds the `Resolve`, runs the loop over `PASSES` and reports. Its signature and `ResolveReport` do not change (Part 8 does the report).

- [ ] **Step 1: Write the tests:**
  - `test_a_second_resolve_of_one_workspace_gives_the_same_tables` (the `orders-service` fixture): call `pipeline.resolve` two times on one workspace, and compare every derived table. It must pass on today's code first. Then take out one `empties` entry at a time: the test must fail for `hops`, `roots`, `scheduled_work`, `error_handlers`, `endpoint_metadata` and `open_questions`. Where a table's insert is insert-if-absent, plant one old row before the second resolve instead.
  - `test_every_pass_is_listed_once`: every module of `resolve/` that binds a `Pass` (read with `ast`) has it in `PASSES`.
  - `test_every_pass_follows_what_it_states`: for each `after`, the name is in `PASSES` and stands before. A planted list with the two turned round is found.
  - `test_a_pass_defined_in_this_test_runs`: a small `Pass`, put in with `monkeypatch`, runs once and at its place.
- [ ] **Step 2:** Run them. Expected: the first passes, the three others FAIL, no name `Pass`.
- [ ] **Step 3:** Implement. `test_pipeline.py`'s list of the logged pass names passes with no change.
- [ ] **Step 4:** Rewrite the two order tests of `pipeline.py`'s text: they read `PASSES`. `record_call_edges` has two callers in `src`, its own constant and the binder. Anchor the guards of `pipeline.py` (five edits) on the new text. `scripts/guard_check.py` for them: 0 survived.
- [ ] **Step 5:** OI-620 (SEXTANT-614) is closed by the first test of step 1: mark its row in `docs/open-issues.md` and close it in Plane. Gates, then commit: `refactor: a pass states what it empties and what it follows`.

### Task 5: The wide functions of this part, and the two modules that were carried over

**Files:** as in the table, `tests/architecture/test_parameter_count.py`, `scripts/probes/w11_javax_jakarta/sweep.py`

| Function | Now | How it is narrowed |
|---|---|---|
| `supertype_derived/matching.py::_bound` | 10 | `resolve` replaces the workspace and five catalog inputs (Task 2 does it) |
| `shapes/mounts.py::MountReader.__init__` | 10 | It asks for `dispatch` and the bound owners itself, where `rules.holds` |
| `rules/parameter_rules.py::read_dependant` | 10 | `RecipeReads(bodies, parameters, markers, recipe_calls)` and `RouteReads(variables, scalar, address, models)`, two frozen records |
| `rules/effective_annotations.py::_resolve_method` | 9 | `MappedHierarchy(methods_by_type, interfaces_of, supertype_of, annotations_by_target, mapping_fqns)`, frozen, with the method `resolve(key, type_symbol, visited)` |
| `shapes/request_body.py::body_parameter` | 9 | `BodyContext(owner, paths, index, members)`, frozen: what the rule reads beside the signature |
| `shapes/shape_rows.py::rows_of` | 10 | `RowNotes(dropped, output_only, renamed)`: the three sets it fills |

- [ ] **Step 1:** Delete the six entries from `WIDE`. Run `pytest tests/architecture/test_parameter_count.py`. Expected: FAIL for each one that is still wide.
- [ ] **Step 2:** Narrow them, in one commit for each file. A test that calls `body_parameter` builds the record from the same values. Run the tests of the package each time.
- [ ] **Step 3:** `rules/field_types.py` and `rules/implemented_interfaces.py` read one table of facts and no rule: `scripts/move_modules.py` moves them to `base/`. The import contracts are kept.
- [ ] **Step 4:** Gates, then commit: `refactor: the wide functions of passes and engines take records`.

### Task 6: Does the binding leave out what it should not?

The design asks for an issue with a measurement. This task changes no product code.

- [ ] **Step 1:** In a frozen copy of `src` in the scratchpad, set `BINDING_LEAVES_OUT` to the empty set. Run `scripts/facts_diff.py` between the branch and the copy, on the fixtures and the 13 Python pins. For each difference in `bound_receivers` and `endpoints`, read the source line and say which of the two answers is true.
- [ ] **Step 2:** Log it as OI-621 in Plane (project Sextant, label and state as the other open issues) and in the id map of `docs/open-issues.md`: the count of changed rows, the true answer of each kind, and the severity that follows from it. A wrong `resolved` row in the output of today is Major and goes to the user at once. Commit: `docs: log OI-621 (what the binding's index leaves out)`.

### Task 7: The end of the part

- [ ] **Step 1:** `scripts/guard_check.py` for every guard whose path or text changed. Expected: 0 survived, apart from OI-610 (known).
- [ ] **Step 2:** The full suite, one time. Expected: no failure, about 24 minutes, hard limit 75.
- [ ] **Step 3:** `scripts/facts_diff.py` between `main` and the branch, on 48 fixtures and 13 Python pins (about 9 minutes; the two fixtures that fail alike on `main` are known), and `scripts/field_check.py` on the 19 pins (about 45 minutes). Expected: 0 differ, 19 `ok`.
- [ ] **Step 4:** A kept workspace of `fixtures/orders-fastapi`: analyze with `main`, then with the branch. The documents are identical.
- [ ] **Step 5:** Home Assistant, cold, with the log of the passes at INFO. Memory at most 9.91 GB (`main`: 9,373,196,568 B). Time: compare the instructions retired (`main`: 25,896,085,999,877), because the clock of this machine moves by more than 5% between two equal runs; the clock time (1,720 s) is recorded too. More than 5% stops the part until the cause is found.
- [ ] **Step 6:** Count again what an addition touches, and put before and after in the pull request: an engine (1 module and up to 9 tables in 4 files → 1 module and 1 line), a pass (3 or 4 places → 1 module and 1 line; a new count in the report still needs a field of `Outcome` until Part 8), state at module level (5 → 0), wide functions (28 → 22).
- [ ] **Step 7:** One review of the whole branch by a fresh reviewer, fixes, then the pull request `refactor: one object per run, pass and engine (SEXTANT-603, part 2 of 8)` against `main`. Merging is the user's decision. Delete every temporary file.

## What this plan does not do

- `Engine.read` and the owners of the catalog words (Part 3). Until then an engine still reads `catalog.matches`, and `_WIDENED_KEYS` stays.
- The value index's 87 fields (Part 4) and the report (Part 8).
- `kinds_fed_by` in `boundary/vocabulary.py` names three styles: a style whose rows are a new *kind of boundary* adds the kind there. That is a new concept in the output and always stops for the user.
