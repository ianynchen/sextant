# Coupling, Part 3: A Catalog Word Has One Owner — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Every word of a catalog is read once, checked once and typed, in one owner module, so that a new word is one field with its check and the code that uses it.

**Architecture:** Each engine is a package with one module `words.py`, which turns `catalog.matches` into a frozen record. A block that several styles share has one owner module in `shapes/` or `rules/`, and the engine's record holds that module's record. `Engine.read(catalog)` runs for every loaded catalog before any table is emptied, and the engine's other functions take the record.

**Tech Stack:** Python 3.13 (frozen dataclasses, PEP 695 generics, `ast`, pytest), mypy, import-linter 2.15, git.

**Spec:** `docs/superpowers/specs/2026-12-16-coupling-design.md` (approved by the user 2026-12-16), Part 3, "The 28 wide functions" (row 3) and "New structure tests". Issue SEXTANT-603. Branch `refactor/coupling-3-words` from `main` 625624b1 (Part 2 = #159, merged).

## Global Constraints

- **Behaviour:** no row, fact or document changes. **One visible change, approved with the design:** a wrong word in a catalog that is *skipped* is refused before any table is emptied.
- **Messages:** every refusal keeps its text and its `CatalogError` type. Where one file has two mistakes, another one of the two can be named first.
- **Who reads `catalog.matches`:** `engines/<engine>/words.py`, the shared owners that this plan names, `ingress/catalogs`, `stitch/gateway.py`, and `passes/shadow.py` (the one permanent exception). Nobody else, and no function outside these takes the dictionary or a part of it.
- **How deep a record goes:** every key that the catalog format names is a field, at each level (`steps[].returns_receiver` is `Step.returns_receiver`). A mapping whose keys are the catalog author's own data stays a `Mapping` with typed values (`media_values.values`, `verb_values.fields`). The form of one capture or argument reference (`arg0`, `{arg, keyword}`) stays the value that `argument_reference` and the capture rules read.
- **No field that nothing uses.** A word with one legal value (`members: overridden_public_methods`) is checked and gets no field.
- **Absent, null and empty:** each record gives every reader the answer it gets today. A list keeps the file's order, because the first match wins.
- **Pure:** `words_of(catalog)` and each shared reader take the catalog alone. What needs facts (`Dispatch.heirs`, the type hierarchy) is joined at the engine's run.
- **No new query, and no read of a word per row or per call site.**
- **Vocabulary:** no catalog word is added, removed or renamed. `tests/architecture/vocabulary.yml` does not change.
- **Sizes:** a file at most 500 code lines, a function at most 100 unless listed, at most 8 parameters unless listed. The lists only get shorter. Where `words.py` would pass 500, the checks go to `word_checks.py` beside it, which takes blocks and never the catalog's dictionary.
- **Tests:** a test that calls changed code gets a new import, a new called name or a record built from the same values. No assertion changes, except in the tests this plan names.
- **History stays:** no file under `docs/superpowers/` or `docs/research/`, and no past entry of `CHANGELOG.md`, is rewritten.
- **Gates per commit:** the tests of the packages it changes, all of `tests/architecture`, `scripts/check.sh --lint`, and `scripts/facts_diff.py OLD_SRC NEW_SRC` on the fixtures (all the same).
- **Gates at the end of the part:** Task 12. Memory: Home Assistant's peak footprint is at most 9.91 GB. Time: at most 5% more than `main`.
- **Environment:** `JAVA_HOME=/opt/homebrew/opt/openjdk@21` with its `bin` first in PATH, and `PYTHONPATH=src`. Nobody installs into the shared `.venv`.
- **Disk:** every temporary file is in the session's scratchpad and is deleted when its task is complete. pytest runs with `-p no:cacheprovider -o tmp_path_retention_policy=none --basetemp=<scratchpad>/bt`.
- **Git:** never a bare `git stash`. Never commit `.serena/` or `.superpowers/`. A file moves with `git mv`. Commits end with `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`.

## Principles check

- **Instance of:** GUIDELINES §8: single responsibility, "extension points are explicit interfaces", "architecture rules are enforceable"; §8.7, "compute once, read many".
- **Existing mechanisms reused:** `shapes/mount_rules.py` already turns `mount` and `router_holds` into `MountRules`, and is the model for every other block; `Resolve.kept`; `tests/architecture/test_catalog_word_readers.py` (the ratchet that this part empties); `facts_diff.py`, `field_check.py`, `guard_check.py`, `repoint_guards.py`.
- **Removing the cause beats detecting it:** `_WIDENED_KEYS` is a hand-written list of 21 keys. It forgot one once, and a broken file then emptied a table. When every word is read before a table is emptied, there is no list to forget.
- **Looked up:** no code shape gets a new answer. docs/value-reading-scenarios.md, "Role → existing catalog word(s)": every row keeps its word. Only file paths in that file change.
- **New concepts (GUIDELINES §8.9):** none. No fact, word, reason, row or rule.
- **Measured first (625624b1):** 52 modules of `application` and `api` read the dictionary (`READERS` has 56, and 4 of them only call a method of the same name), about 125 reads. The 149 shipped catalogs that have a style pass today's early check in 1 ms. 9 catalogs (`dispatch` with a `key`) are run by no engine, and 4 of them have no `roots`.

## Review Focus

1. **A user's own catalog with a broken word, in a workspace that was analyzed before.** The run must stop, and every table must still hold the rows of the last run. Test: Task 1, step 1.
2. **A user's catalog that is valid today and is refused tomorrow.** Some checks run today only under a condition (a `root_kind`, a direction, a catalog that an engine runs). Read for every catalog, they must keep that condition. Tests: Task 1, step 1 (all 149 shipped catalogs that have a style), and each task's condition tests.
3. **Two readers of one word with two defaults.** For example, `request_body` absent is "no rule" for one reader and an empty block for another. Test: Tasks 2 to 5, step 1 (the table of absent, `null` and empty).
4. **The order of a list.** Two `methods` rows or two `steps` can match one call, and the first wins. A record that keys them by name loses one. Test: Task 2 and Task 7, step 1.
5. **A name in a list and a name alone.** `owner: X` and `owner: [X, Y]` are both legal at the 21 widened keys, and a reader that takes the first name loses the second. The test of the 21 keys (`test_endpoints.py`) stays, with its own list.

---

### Task 1: `Engine.read`, and every catalog read before a table is emptied

**Files:**
- Create: `src/sextant/application/resolve/passes/declared_catalogs.py`, `tests/application/test_declared_catalogs.py`
- Modify: `engines/engine.py`, every engine's module that binds `ENGINE`, `passes/endpoints.py`, `passes/pipeline.py`, `passes/service_identity.py`, `passes/environment_divergence.py`, `tests/application/resolving.py`, `tests/application/test_engine_contract.py`, `tests/architecture/test_catalog_word_readers.py`

**Interfaces (produces):**

```python
# engines/engine.py
@dataclass(frozen=True)
class Gaps[W]:
    ask: Callable[[Resolve, Catalog, W], list[dict[str, Any]]]
    gated: bool

@dataclass(frozen=True)
class Engine[W]:
    style: str
    read: Callable[[Catalog], W]                      # refuses a broken word; reads no facts
    derive: Callable[[Resolve, Catalog, W], None]
    turn: Callable[[Catalog, W], Turn] = observed
    mints_endpoints: Callable[[Catalog, W], bool] = addressed
    dependency_gated: bool = False
    prepare: Callable[[Resolve, Sequence[tuple[Catalog, W]]], None] | None = None
    gaps: Gaps[W] | None = None

def whole(catalog: Catalog) -> Catalog                # `read` of an engine that has no words yet; Task 11 deletes it

# passes/declared_catalogs.py
@dataclass(frozen=True)
class Declared:
    catalog: Catalog
    engine: Engine[Any]
    words: Any
    runs: bool                                        # False for what `_reads_by_a_later_pass` names

def declared_catalogs(resolve: Resolve) -> tuple[Declared, ...]   # asked with `resolve.kept(declared_catalogs)`
```

- `declared_catalogs` holds `_engine_for`, `_wire_identity_checked` (only where `runs`) and, until Task 11, `_shape_checked`. `_reads_by_a_later_pass` moves there.
- `pipeline.resolve` asks `resolve.kept(declared_catalogs)` after it builds the `Resolve` and before the loop over `PASSES`. So a broken catalog leaves every derived table as it was. Today six tables of `endpoints.PASS.empties` are already empty when the check runs.
- The three resets inside `derive_endpoints` (`endpoints`, `route_requirements`, `channel_bindings`) move to `PASS.empties`, with their reasons as comments there. Check first, as in Part 2, that nothing between the old place and the new one reads these tables.
- `service_identity` and `environment_divergence` ask for `declared_catalogs` and give each catalog's words to `gaps.ask`. The two rules for which catalogs are asked do not change.
- `tests/application/resolving.py`: `derive_endpoints` reads the declared catalogs, empties `PASS.empties`, then derives. `run_engine(derive, workspace, catalog, catalogs=None)` reads the words with the `read` of the catalog's engine, so its 84 callers do not change.
- `test_catalog_word_readers.py` counts a read of the attribute and not a call of a method `matches(...)`. `enrich.tools`, `stages.analyze`, `shapes.mount_holds` and `fluent.routers` leave the list.

- [ ] **Step 1: Write the failing tests** (`test_declared_catalogs.py`):
  - `test_a_broken_word_leaves_every_table_of_the_last_run`: resolve `orders-service`, then resolve again with one more catalog whose `class_level` is `sideways`. `CatalogError`, and every derived table is equal to the one before.
  - `test_a_broken_word_of_a_skipped_catalog_is_refused`: the same catalog with `requires: [not_there]`. `CatalogError`, the same text.
  - `test_every_shipped_catalog_is_read`: 149 catalogs with a style (one of the 150 has none), `runs` is False for exactly these 9: `akka-actor-handlers`, `pekko-actor-handlers`, `cdi-async-events`, `cdi-events`, `spring-events`, `guava-queues`, `jdk-blocking-queue`, `kotlinx-channels`, `kotlinx-flows`.
  - In `test_engine_contract.py`, the planted engine gets a `read` that returns a record. Its `derive` must receive that same object (`is`).
- [ ] **Step 2:** Run them. Expected: FAIL, no module `passes.declared_catalogs`.
- [ ] **Step 3:** Implement, with `read=whole` for all 14 engines.
- [ ] **Step 4:** Run the tests of `tests/application` and `tests/architecture`. Expected: pass. Gates, then commit: `refactor: every catalog is read before a table is emptied`.

### Task 2: The words of a chain

**Files:**
- Owner: `shapes/chain_entries.py`, with `shapes/chain_capture_rules.py` and `shapes/class_paths.py` as its readers of one entry
- Modify: `shapes/chains.py`, `chain_captures.py`, `chain_context.py`, `chain_forks.py`, `chain_joins.py`, `chain_match.py`, `chain_walk.py`, `made_by.py`, `engines/fluent/` (`engine.py`, `class_views.py`, `routers.py`, `urls.py`, `verbs.py`, `entry_points.py`), `engines/scheduled_chain/` (`catalog_words.py`, `engine.py`), `passes/dispatch_registrations.py`
- Test: `tests/application/test_chain_words.py` (new), `tests/architecture/test_published_parts_are_complete.py`

**Interfaces (produces), in `shapes/chain_entries.py`:**

```python
@dataclass(frozen=True)
class Root:  owners, method, descriptor, captures, direction, compose, method_annotation, continue_via
@dataclass(frozen=True)
class Step:  method, owners, descriptor, receiver_arg, captures, repeats, collects, when, poisons, continue_via, returns_receiver
@dataclass(frozen=True)
class ChainWords:
    roots: tuple[Root, ...]; bean_roots: tuple[Root, ...]; steps: tuple[Step, ...]
    terminals: Terminals                # names, `via_argument`, the terminals that return their receiver
    undeclared: Undeclared              # owners, poisons
    annotations: tuple[HandlerAnnotation, ...]; class_labels: tuple[ClassLabel, ...]
    supertype: tuple[str, ...]
    router_object: RouterObject | None  # `shapes/rooting.py`'s tuple, with names

def chain_words(catalog: Catalog) -> ChainWords
def with_heirs(words: ChainWords, dispatch: Dispatch) -> ChainWords
```

- The fields of `Root` and `Step` are the keys of the dictionaries that `declared_entries` builds today, with the same names, types and comments. `declared_entries`, `undeclared_steps` and `terminal_index` go. So does the second validation in `chains.chain_ends`.
- `chain_ends(resolve, catalog, words, published=None, pairs_every_send=False)` and `configuring_calls(words, sites)`.
- `scheduled_chain.walks` and `made_by` build a second `Catalog` with a changed `matches` today, only to walk other steps. They give `dataclasses.replace(words, steps=..., terminals=...)`.
- The refusal in `bean_table` of a catalog that has a `bean_via` and no `bean_model` is asked in `chain_words` too, so a skipped catalog is refused.
- `_standalone_rows` (`dispatch_registrations.py`) reads `words.steps`. It accepts a catalog that has no `roots`.
- The chain modules still name no endpoint word (`test_chain_walk_module.py`).

- [ ] **Step 1: Write the failing tests** (`test_chain_words.py`):
  - `test_a_catalog_with_no_roots_is_read`: `guava-queues.yml`, `words.roots == ()`.
  - `test_steps_of_one_name_stay_apart_in_file_order`: every `handle` step of `spring-integration-amqp.yml`.
  - `test_absent_null_and_empty_read_as_today`: for `beans`, `steps`, `terminal`, `undeclared_steps`, `annotations`, `class_label`, the answer for each of the three spellings, taken from `main` first and written in the test.
- [ ] **Step 2:** Run them. Expected: FAIL, no name `chain_words`.
- [ ] **Step 3:** Implement.
- [ ] **Step 4: Prove the read.** A script in the scratchpad loads every shipped catalog in the frozen `main` and in the new code, and compares `declared_entries`, `terminal_index` and `undeclared_steps` of the one with the records of the other, field by field. Expected: equal for every catalog that has a chain. Record the count.
- [ ] **Step 5:** Tests of `tests/application` and `tests/architecture`. Gates, then commit: `refactor: the words of a chain are one record`.

### Task 3: The other blocks that shapes own

**Files:** the owners in the table; `engines/fluent/`, `engines/single_call/`, `engines/annotation_driven/`, `passes/` where they read the block; `tests/application/test_shared_words.py` (new)

| Block | Owner, and what it produces |
|---|---|
| `mount`, `router_holds`, `router_type`, `served_only_mounted`, `root_setting` | `shapes/mount_rules.py`: `mount_rules_of(catalog)` (the record `MountRules` exists) |
| `client_base` | `shapes/client_base_key.py`: `client_base_of(catalog) -> ClientBase \| None`, with `Rung`, `Setter`, `MaySetBase` |
| `request_body` | `shapes/request_body.py`: `request_body_of(catalog) -> RequestBody \| None`. `body_parameter`, `body_calls` and `declares_container` take the record. `body_parameter` no longer checks the block for each handler |
| `path_join`, `verbless_serves` | `shapes/inbound_routes.py`: `path_join_of(catalog)`, `verbless_serves_of(holder, source, style)` |
| `field_sources` | `shapes/call_facts.py`: `field_sources_of(catalog) -> FieldSources \| None`; `field_facts(workspace, sources)` |
| `type_carriers` | `shapes/call_facts.py`: `type_carriers_of(catalog) -> tuple[str, ...]` (two copies today) |
| `made_by` | `shapes/made_by.py`: `made_by_of(catalog) -> MadeBy \| None` |
| `passes_on`, `handler_methods`, `framework_handlers` | `shapes/pass_through.py`: `pass_through_of(catalog)` (the record `PassThroughRule` exists) |

- [ ] **Step 1: Write the failing tests** (`test_shared_words.py`): for each block, its answer where the word is absent, `null` and empty, taken from `main` first; `test_request_body_is_read_once`: a module with three Spring MVC handlers, and a counting `request_body_of` put in with `monkeypatch`; one call for the catalog, not one for each handler.
- [ ] **Step 2:** Run them. Expected: FAIL, the new names do not exist.
- [ ] **Step 3:** Implement, one commit for each row of the table.
- [ ] **Step 4:** Compare old and new readers on every shipped catalog, as in Task 2, step 4. Gates for each commit: `refactor: <block> is read by one module`.

### Task 4: The blocks that rules own

**Files:**
- Create: `rules/request_params.py` (the owner of `request_params`, from `parameter_annotations.py`, `request_param_calls.py` and `parameter_rules.py`)
- Modify: `rules/request_reads.py`, `rules/client_keys.py`, `rules/parameter_annotations.py`, `rules/request_param_calls.py`, `rules/parameter_rules.py`, `passes/request_requirements.py`, `passes/rpc_hops.py`, `engines/fluent/parameters.py`
- Test: `tests/application/test_shared_words.py`

**Interfaces (produces):**
- `request_params_of(catalog) -> RequestParams`, with `annotated: Mapping[str, AnnotatedParam]`, `calls: Mapping[tuple[str, str], CallParam]` and `unmarked: UnmarkedParam | None`. Which of the first two is filled stays decided by the style, as `_CALL_STYLES` decides today.
- `request_reads_of(catalog) -> tuple[RequestRead, ...]`. `request_reads(catalogs)` joins them, each with its catalog's id.
- `client_keys_of(catalog) -> ClientKeys | None` (`stub_supertype`, `call_owner`). `validate_client_keys` goes.

`request_reads` can stand in a catalog of any style, so `declared_catalogs` calls `request_reads_of` for every catalog.

- [ ] **Step 1: Write the failing tests:** the table of absent, `null` and empty for the three blocks; `test_a_broken_request_read_of_a_skipped_catalog_is_refused`.
- [ ] **Step 2:** Run them. Expected: FAIL.
- [ ] **Step 3:** Implement. Compare on every shipped catalog. Gates, then one commit for each block.

### Task 5: `annotation_driven`, and the passes that read `mapping`

**Files:**
- Create: `rules/mapping_words.py` (the owner of `mapping` and `type_annotation`)
- Move: `engines/annotation_driven/catalog_words.py` → `words.py`
- Modify: `engines/annotation_driven/` (`engine.py`, `direction.py`, `corroboration.py`, `registrations.py`), `rules/effective_uses.py`, `passes/protocol_hint.py`, `passes/routing_conflicts.py`, `passes/request_requirements.py`, `passes/endpoint_attributes.py`

**Interfaces (produces):**
- `mapping_words(catalog) -> MappingWords | None`, one field for each key of `mapping` (`params_for` lists 30 of them; `duplicate`, `custom_condition`, `request_requirement_attrs`, `inherit_siblings`, `inherit_unoverridden` and `class_level` are the ones that other modules read). `annotations` is `tuple[MappedAnnotation, ...]`.
- `type_gate_of(catalog) -> tuple[str, ...] | None`.
- `AnnotationWords(mapping, type_gate, declared_on, reply, corroborates, metadata_from, made_by, request_body, request_params, direction_rule)`. `direction_rule` is in the record because the check of `metadata_from` needs it. `direction.py` evaluates it against the facts.
- `params_for(workspace, catalog, words)` gives the same dictionary as today, key for key. The SQL does not change.
- `metadata_words(catalog)` stays callable for a catalog of any style, as `endpoint_attributes.py` does today, and `declared_catalogs` calls it for every catalog.

- [ ] **Step 1: Write the failing tests:** `test_params_are_the_same_dictionary`: for the 41 shipped catalogs of the style, `params_for` on `orders-service` equals a JSON file written from `main` (in the scratchpad; the test that stays in the repository pins `spring-mvc.yml` and `quarkus-rest.yml`); `test_a_bare_prefix_annotation_is_no_prefix` (`jakarta-jws-client.yml`).
- [ ] **Step 2:** Run them. Expected: FAIL.
- [ ] **Step 3:** Implement: first `mapping_words` and its six readers outside the engine (one commit), then the engine (one commit). Gates for each.

### Task 6: The eight small engines

**Files:** `error_advice.py`, `injected_client.py`, `interface_implementation.py`, `scheduled_work.py`, `schema_operations.py`, `supertype_dispatch.py`: each becomes a package of `__init__.py` (exports what is imported from it today), `engine.py` (`git mv`) and `words.py`. `supertype_derived/` and `derived_resource/`: `catalog_words.py` → `words.py`.

| Engine | Its record holds |
|---|---|
| `error_advice` | `handler_annotations`, `advice_annotations`, `controller_annotations`, `scope_from`, `status: StatusFrom \| None`, `exception_roots` |
| `injected_client` | `field_annotations`, `service_name_call`, `interface_client: InterfaceClient \| None`, `served_by_annotation` |
| `interface_implementation` | `interfaces`, `handler_method`, `registration: Registration` (owners, method, positions, `channel_via`, `started_by`, activation) |
| `scheduled_work` | `annotations`, `containers`, `triggers`, `disabled` |
| `schema_operations` | `operations: SchemaOperations` |
| `supertype_dispatch` | `supertypes`, `address: AddressFrom`, `dispatch: tuple[DispatchedMethod, ...]`, `bypassed_by: tuple[Selector, ...]` |
| `supertype_derived` | `marker: Marker`, `service_supertype`, `served_by_annotation`, `binding_method`, `delegating_bean: DelegatingBean \| None`, `client: ClientKeys \| None` |
| `derived_resource` | one field for each of its 12 words, `routes: tuple[DerivedRoute, ...]`, `strategies` |

`passes/rpc_hops.py` takes the `marker` from `supertype_derived.words`. The class names that a test imports keep their import path through `__init__.py`.

- [ ] **Step 1:** For each engine, write the failing test first: `words_of(<its shipped catalog>)` equals the record written out in the test. This pins one real file for each style.
- [ ] **Step 2:** Run it. Expected: FAIL, no module `words`.
- [ ] **Step 3:** Implement. `read=words_of` replaces `whole`. One commit for each engine, each with its gates: `refactor: <engine> reads its words into one record`.

### Task 7: `single_call` and `scheduled_chain`

**Files:** both packages, `passes/dispatch_hops.py`

- `SingleCallWords(owners, methods, client_base, address_separator, default_address, type_carriers, record_wrappers, field_sources)`. `methods` is `tuple[MethodRow, ...]` in file order, after `_hoisted_methods`. `MethodRow` has one field for each key of a row, and `channel_via_forms` is a method of it.
- `SingleCallRun` keeps `words` in place of `owners`, `methods`, `client_base`, `address_separator` and `default_address`.
- `matching_method` returns a `MethodRow`. Its rule (arity, descriptor, the first match) does not change.
- `dispatch_hops._keyed_methods` reads `words.methods` of `single_call`. Its refusal moves to `words_of`, under the same condition (one `channel_via` entry has a `class_arg`).
- `ScheduledChainWords(chain: ChainWords, job_rules: JobRules, kinds, literal_expression, default_group, default_schedule)`. `JobRules` and `Schedule` exist.

- [ ] **Step 1: Write the failing tests:** `words_of` of `akka-cluster-sharding.yml`, `spring-ws-template.yml` and `quartz.yml` equals the record in the test; `test_rows_of_one_name_stay_apart`: the six `send` rows of `spring-kafka-template.yml`, in file order.
- [ ] **Step 2:** Run them. Expected: FAIL.
- [ ] **Step 3:** Implement. One commit for each engine, with its gates.

### Task 8: `combinator`

**Files:** the package `engines/combinator/`

- `CombinatorWords(entries, body_entries, verbs, prefixes, origins, continuations, media, media_owners, media_values, media_getters, verb_getters, verb_fields, all_methods, request_requirements, composers, chain_composers, negators, path_join)`. Each rule is a record (`Entry`, `Rule`, `Requirement` from `model.py`, `Continuation` from `model.py`).
- `TreeContext` holds `words` and, beside it, only what comes from the facts (`by_caller`, `by_bare_caller`, `method_symbols`, `linked_bodies`, `deep_chains`) and the name sets that are built from the rules.
- `validate_matches`, `_validate_overloads` and `_validate_continuations` run inside `words_of`.

- [ ] **Step 1: Write the failing tests:** `words_of` of `ktor-routing.yml` and `spring-cloud-gateway.yml`, for `entries`, `prefixes` and `continuations`; the composers with two rules of one name keep the last one's role, as the dictionary does today.
- [ ] **Step 2:** Run them. Expected: FAIL.
- [ ] **Step 3:** Implement. Gates, then commit.

### Task 9: `config_join`, the media block and the gateway's block

**Files:** the package `engines/config_join/` (`catalog_words.py` and `words.py` become `words.py` and, over the size limit, `word_checks.py`), `passes/format.py`, `application/stitch/gateway.py`, `api/system.py`

- `ConfigJoinWords(address: AddressFromConfig | None, indexed: Indexed | None, media: MediaFromConfig | None, all_methods)`. `AddressFromConfig` holds `binding: BeanBinding | ChannelBinding` and `wiring: Wiring | None`. The three kinds of address that `run`, `gaps`, `_turn` and `derives_rows` tell apart by looking at keys become the type of the field.
- `_turn(catalog, words)`, `writes_only_the_channel_edge(words)` and `derives_rows(catalog, words)` read the record. The words are checked by then, so the defensive reads go.
- `format.py` takes `MediaFromConfig` from the declared catalogs of the style. Its comment "a second copy of that check" goes with the defensive reads.
- `stitch/gateway.py`: `route_model(catalog: Catalog) -> RouteModel | None`. `api/system.py` gives the catalog and reads no dictionary. It is an owner of its own because `stitch` does not import resolve.

- [ ] **Step 1: Write the failing tests:** `words_of` of `spring-cloud-stream.yml`, `smallrye-reactive-messaging.yml`, `spring-integration.yml` and `spring-cloud-gateway-properties.yml`, each with the type of its binding; the turn of each of the five shipped catalogs (as in Part 2, with words).
- [ ] **Step 2:** Run them. Expected: FAIL.
- [ ] **Step 3:** Implement. Gates, then commit. The tests of `test_stitch_gateway.py` give a catalog in place of its `matches`.

### Task 10: `fluent`

**Files:** the package `engines/fluent/` (`catalog_words.py` → `words.py`), `passes/declared_catalogs.py`

- `FluentWords(chain: ChainWords, mounts: MountRules | None, client_base, request_body, parameters: ParameterRules | None, field_sources, type_carriers, call_wrappers, verb_fields, refuses_unrooted, verbless_serves, pathless_serves, path_prefix, path_join, class_dispatch, pass_through, response_none_types, path_fallback)`.
- `DeriveContext` holds `words` in place of the nine fields that copy one of them (`verb_fields`, `client_base`, `refuses_unrooted`, `roots`, `verbless_serves`, `pathless_serves`, `path_prefix`, `class_dispatch`, `parameter_rules`). The reasons that are comments there move to the fields of the record.
- `response_fallback_of` needs facts for `ancestors` and `returns`: the record holds the checked `none_types`, and the run builds `ResponseFallback`.
- The conditions stay: `parameters` only for an inbound catalog, the refusal of `path_fallback` only where there is no `root_kind`, and `with_heirs` for the mounts only where there is no `root_kind`.
- The 6 `fluent` catalogs that no engine runs are read with the same function. Where a check does not hold for them, its condition is written in `words_of` with the reason, and not by a flag from outside.

- [ ] **Step 1: Write the failing tests:** `words_of` of `fastapi.yml`, `vertx-web.yml`, `django.yml` and `click.yml`, for the words that each is known for; `test_the_parameters_of_an_outbound_catalog_are_not_read`.
- [ ] **Step 2:** Run them. Expected: FAIL.
- [ ] **Step 3:** Implement. Compare every old reader with the record on the 32 shipped catalogs. Gates, then commit. `run` (`engine.py`, 258 lines) and `class_dispatch_of` (103) are in the list of long functions: the entry of each gets shorter or leaves.

### Task 11: The seven wide functions, and the last readers

**Files:** `engines/fluent/` (`rows.py`, `row_parts.py`, `served_paths.py`, `identities.py`, `class_views.py`), `engines/engine.py`, `passes/settings_modules.py`, `rules/config.py`, `passes/declared_catalogs.py`, `tests/architecture/test_parameter_count.py`, `tests/architecture/test_catalog_word_readers.py`, `tests/application/test_endpoints.py`, new `tests/architecture/test_words_have_types.py`

```python
@dataclass(frozen=True)
class RowAddress:   direction, verb, peer, path, path_kind, resolution, query, prefix
@dataclass(frozen=True)
class RowReads:     columns, captures, answering, last_handler, read, source, alternatives
@dataclass(frozen=True)
class HandlerRead:  captures, rule, site            # what `class_view` read the handler from
```

| Function | Now | Takes after |
|---|---|---|
| `_derive_row` | 16 | `(reads, address, context)` |
| `kept_row` | 14 | `(reads, address, parts, context)` |
| `_write_variants` | 11 | `(reads, parts, row, metadata, prefix, kept, context)` |
| `row_parts` | 10 | `(reads, address, context)` |
| `served_path` | 10 | `(address, columns, captures, context) -> RowAddress \| None` |
| `accepted_path` | 9 | `(address, columns, context) -> RowAddress \| None` |
| `_owner_rows` | 9 | `(owners, passed, written, handler, narrowed, unsure, context)` |

`test_words_have_types.py`: each record of an owner module is a frozen dataclass, and no field's type contains `Any` or `dict`. `UNTYPED` lists the exceptions, each with its reason (the form of a capture, and nothing else that this plan knows). The list only gets shorter.

- [ ] **Step 1:** Delete the seven entries from `WIDE`. Run `test_parameter_count.py`. Expected: FAIL for the seven.
- [ ] **Step 2:** Narrow them, one commit for each file. Tests of the package each time.
- [ ] **Step 3:** `settings_modules._settings_named` reads the word that a config model names. `rules/config.py`, which reads the config model, gets `settings_named(catalogs) -> frozenset[str]` and becomes its owner.
- [ ] **Step 4:** Delete `whole`, `_WIDENED_KEYS`, `_at` and `_shape_checked`. The test of the 21 keys in `test_endpoints.py` keeps the list and the walk, as its own.
- [ ] **Step 5:** `READERS` becomes `OWNERS`: the 14 `words.py`, the shared owners of Tasks 2 to 5, `rules/config.py`, `stitch/gateway.py`, and `shadow` with its reason. Write `test_words_have_types.py`, and prove with a planted record that it finds an `Any`. Gates, then commit: `refactor: only the owner of a word reads it`.

### Task 12: The end of the part

- [ ] **Step 1:** Documents: the paths in docs/value-reading-scenarios.md and D02 that name a moved module, `docs/components/M04-resolver.md` (`Engine.read`, and when a broken catalog is refused), ARCHITECTURE §7, and an entry in `CHANGELOG.md` for the one visible change.
- [ ] **Step 2:** `scripts/repoint_guards.py`, then `scripts/guard_check.py` for every guard whose path or text changed. Expected: 0 survived, apart from OI-610 (known).
- [ ] **Step 3:** One review of the whole branch by a fresh reviewer, started before the long gates. Fixes.
- [ ] **Step 4:** The full suite, one time. Expected: no failure, about 24 minutes, hard limit 75.
- [ ] **Step 5:** `scripts/facts_diff.py` between `main` and the branch, on the fixtures and the 13 Python pins (about 9 minutes), and `scripts/field_check.py` on the 19 pins (about 45 minutes). Expected: 0 differ, 19 `ok`.
- [ ] **Step 6:** Home Assistant, cold. Memory at most 9.91 GB (`main`: 9,479,250,296 B). Time by instructions retired (`main`: 25,843,870,834,601). More than 5% stops the part until the cause is found.
- [ ] **Step 7:** Count again what an addition touches, and put before and after in the pull request: modules that read the dictionary (52 → the owners), words read in more than one module (32 of 78 → 0), wide functions (22 → 15).
- [ ] **Step 8:** The pull request `refactor: a catalog word has one owner (SEXTANT-603, part 3 of 8)` against `main`. Merging is the user's decision. Delete every temporary file.

## What this plan does not do

- The other blocks of a catalog (`config_model`, `bean_model`, `value_model`, `shape_model`, `protocol_hint`, `format_fixed`) are fields of `Catalog`, not of `matches`. They stay as they are. The design does not name them.
- `ingress/catalogs` still reads `matches`, to hoist `dispatch_*` and the client models at load. It may not import resolve.
- `boundary/vocabulary.py::kinds_fed_by` still names three styles (see Part 2).
- The value index (Part 4).
