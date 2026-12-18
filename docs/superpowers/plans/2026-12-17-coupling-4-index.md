# Coupling, Part 4: The Value Index Holds Records, and a Reader Owns Its Tables — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A new table or memo of the value walk is one function in the module that reads it. Today it is a field of `ValueIndex`, a parameter and an entry in the builder, and often a line in the binding round.

**Architecture:** The index is two objects. `Code` holds what was read from the facts and the catalogs, which no binding round changes. `ValueIndex` holds its `Code` and the one record that a round does change, `CallEdges`. Each has `fold(build)`, which builds a table at the first ask and keeps it. So what a round does to a table follows from the object that builds it: a fold of `Code` cannot reach the call edges, and it stays; a fold of the index is built again. `CallRules`, chosen once from `module.lookup`, replaces `by_name` and the comparisons with `"c3"`.

**Tech Stack:** Python 3.14 (frozen dataclasses with slots, PEP 695 generics, `ast`, pytest), mypy, import-linter, git.

**Spec:** `docs/superpowers/specs/2026-12-16-coupling-design.md` (approved by the user 2026-12-16), Part 4, "Performance", "The 28 wide functions" (row 4). Issue SEXTANT-603. Branch `refactor/coupling-4-index` from the merged Part 3 (#162).

## Global Constraints

- **Behaviour:** no row, fact or document changes.
- **What a fold may hold:** the records it reads. Never the `Code`, the index or the `Resolve`. A fold that holds its index keeps the index of the last round in memory until the garbage collector runs, and `analyze` raises the thresholds of the collector.
- **What a fold of `Code` may read:** the records, `Dispatch`, the catalogs' statements, and fact queries. Never a derived table.
- **Who asks:** a collaborator of the walk asks for its folds in its constructor and holds the answer. No `fold(...)` call inside a function that runs per position.
- **No new query, and no pass over the call sites for each walk.** A fold may read all call sites once for each index.
- **Records** are frozen dataclasses with `slots=True`, with their final, unchangeable values (tuples and frozensets). The readers convert, not the index.
- **The three indexes stay three** (shared, binding, shadow). What each leaves out does not change here, apart from OI-621 (Task 6).
- **Vocabulary:** no fact, catalog word, reason or row is added. `tests/architecture/vocabulary.yml` does not change.
- **Sizes:** a file at most 500 code lines, a function at most 100 unless listed, at most 8 parameters unless listed. The lists only get shorter.
- **Tests:** a test that reads a moved field gets the new path and nothing else. No assertion changes, except in the tests this plan names.
- **History stays:** nothing under `docs/superpowers/` or `docs/research/`, and no past entry of `CHANGELOG.md`, is rewritten.
- **Gates per commit:** the tests of the packages it changes, all of `tests/architecture`, `scripts/check.sh --lint`, `scripts/facts_diff.py OLD_SRC NEW_SRC` on the fixtures (0 differ).
- **Gates per task:** also `facts_diff.py` on `py-healthchecks`, `py-redash` and `py-mealie` (these three have the most rounds), and a cold analysis of `py-zulip` under `/usr/bin/time -l`: instructions retired and peak footprint at most 5% above the branch's start. A higher number stops the task until the cause is found.
- **Gates at the end of the part:** Task 8. Home Assistant: peak footprint at most 9.91 GB, instructions at most 5% above `main`.
- **Environment:** `JAVA_HOME=/opt/homebrew/opt/openjdk@21` with its `bin` first in PATH, and `PYTHONPATH=src`. Nobody installs into the shared `.venv`. Run an analysis from a folder that is not the parent of the project, until #163 is merged.
- **Disk:** every temporary file is in the session's scratchpad and is deleted when its task is complete. Each agent has its own `--basetemp`.
- **Git:** never a bare `git stash`. Never commit `.serena/` or `.superpowers/`. Commits end with `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`.

## Principles check

- **Instance of:** GUIDELINES §8: single responsibility, composition, "no new global or static mutable state"; §8.7, "compute once, read many".
- **Existing mechanisms reused:** `Workspace.once` and `Resolve.kept` (a value keyed by its builder) are the model of `fold`; `Kept` and `suffixes_kept` do not change; the readers of `values/index_reads.py` already give most of the records; `tests/architecture/test_nested_walks_pass_their_reads.py`.
- **Removing the cause beats detecting it:** the design gives each fold a stated rule and a test that looks for a wrong one. Here the rule follows from the object, so a kept table that reads the call edges cannot be written. Nobody can forget the rule.
- **Looked up:** no code shape gets a new answer. docs/value-reading-scenarios.md: no row changes, only file paths.
- **New concepts (GUIDELINES §8.9):** none. `Code`, `CallRules` and the records are names in code.
- **Measured first (bd1e289f):**
  - `ValueIndex` has 87 fields. 43 of them are read by one module, and 56 modules import the index. A table added today is in at least three places of three modules.
  - The question "does this module bind by name, or look up by C3?" is asked on 51 lines of 10 modules.
  - **Two tables are out of date in the later binding rounds today.** `unscanned` and `changed_lists` are built from the call edges and are carried from round to round. After the last round of eight Python repositories, `changed_lists` misses 3 names (healthchecks), 9 (redash), 21 (mealie), 2 (dispatch), 14 (zulip) and 0 on the three others. `unscanned` has one pair too many on healthchecks and bookwyrm.
  - With both tables built again in each round, and every call walked again where one changed, 0 rows differ on the seven repositories measured (healthchecks, ctfd, redash, bookwyrm, mealie, dispatch, zulip; bound receivers, call edges, endpoints and their metadata). So the correction has no visible effect on them.

## Review Focus

1. **A path kept from round 1 that rests on a list which round 2 finds changed.** Today it stays "known". The answer must be the one of a whole binding. Test: Task 6, step 1.
2. **Memory across rounds.** The old round's tables must be free when the next round starts, with the garbage collector off. Test: Task 3, step 1, and Task 6, step 1.
3. **A fold asked while it is being built.** `parameter_markers` starts walks that reach parameters, and these ask for the markers again. The inner ask must get "being built", as today, and never a second build or a recursion. Test: Task 3, step 1.
4. **A module of the JVM.** Every question of `CallRules` has the answer that `by_name=False` gives today, and no table of written types is built for it. Test: Task 1, step 1, and the JVM fixtures.
5. **A reader that asks after the binding.** The shared index is built after `bindings_changed`. A fold that asks `settled_owners` late would see another binding than its index. `bound_owners` stays read when the index is built. Test: Task 2, step 1.

---

### Task 1: `CallRules`

**Files:**
- Create: `src/sextant/application/resolve/base/call_rules.py`, `tests/application/test_call_rules.py`, `tests/architecture/test_lookup_is_asked_once.py`
- Modify: `base/dispatch.py`, `base/value_index.py`, `values/index_build.py`, `values/index_reads.py`, `values/index_tables.py`, `values/class_reads.py`, `values/elements.py`, `values/stated.py`, `passes/receiver_binding.py`, `shapes/shape_fields.py`

**Interfaces (produces):**

```python
# base/call_rules.py
@dataclass(frozen=True, slots=True)
class CallRules:
    c3_order: bool                  # a type's parents are searched in C3 order, else the JVM's
    arguments_by_name: bool         # a call may name its arguments
    classes_receive_calls: bool     # `Base.m(self, x)`: a call through the class hands over `self`
    captures_follow_parameters: bool  # a nested function's captures come after its written parameters
    attributes_by_name: bool        # an object's attributes are one namespace over its classes
    lists_change_in_place: bool     # a held list is read, so a call made on it matters
    written_types: bool             # a written annotation is read as a type
    type_headers: bool              # a library class is described by its header
    settings_objects: bool          # a settings class states configuration keys

JVM: CallRules      # every field False
PYTHON: CallRules   # every field True
def rules_of(lookup: Lookup) -> CallRules
```

- `Dispatch.lookup` stays the fact. `Dispatch.rules` (a property) gives `rules_of(self.lookup)`. `ValueIndex.rules` replaces `by_name`; a hand-built index with no dispatch has `JVM`.
- Each place asks the question that it needs. The map: arguments → `arguments_by_name`; `class_receivers_of` → `classes_receive_calls`; `bind_captures` and `elements.py:88` → `captures_follow_parameters`; `namespace_of`, `bound_functions`, `own_object`, `_own_classes`, `named_functions`, the class-body default in `read_field_writes` → `attributes_by_name`; `changed_lists` → `lists_change_in_place`; `declared_parameters`, `declared_returns`, `declared_fields` → `written_types`; `descriptor_tables`, `class_parameters`, `generic_bases`, `shape_fields._described` → `type_headers`; `settings_fields` → `settings_objects`; `Dispatch` and `stated._stated_on_ancestor` → `c3_order`.

- [ ] **Step 1: Write the failing tests.** `test_the_rules_of_each_lookup` (the two values of the fact, all fields; a JVM module answers every question with False). `test_lookup_is_asked_once`: in `application/resolve`, only `call_rules.py` and `dispatch_of` compare with `"c3"` or `"jvm"`.
- [ ] **Step 2:** Run them. Expected: FAIL, no module `base.call_rules`; then the list of 12 lines that compare.
- [ ] **Step 3:** Implement. Parameters named `by_name` become `rules: CallRules`.
- [ ] **Step 4:** Run `tests/application` and `tests/architecture`. Expected: pass. Gates, then commit: `refactor: a module's call rules are asked by question`.

### Task 2: The index holds records

**Files:**
- Create: `base/index_records.py`, `base/argument_slots.py`, `tests/application/indexes.py`
- Modify: `base/value_index.py`, `values/index_build.py`, `values/index_reads.py`, and every module that reads a moved field (51 read `sites`)
- Test: `tests/application/test_value_index.py` (new), `tests/architecture/test_nested_walks_pass_their_reads.py`, the four tests that build an index by hand (`test_path_prefix.py`, `test_walk_cost.py`, `test_walk_provisional.py`)

**Interfaces (produces):**

```python
# base/index_records.py — frozen, slots
class CallSites:     sites, receivers, parameter_receivers, rows, bound_owners
class ValueEdges:    producers, returns, writers, captured_as
class Declarations:  parameters, parameter_types, call_parameters, instance_methods, coroutines,
                     declared_parameters, evaluated, declared_returns, declared_fields, static_fields
class FieldWrites:   constants, produced, stored, stored_parameters, replaceable, init_writes, writers_under
class MethodReturns: values, returning
class CallEdges:     callers, callees, called_at, reached        # the four tables of a binding round

# base/value_index.py
class Code:          calls, edges, declared, writes, returned, dispatch, rules, workspace
class ValueIndex:
    def __init__(self, code: Code, call_edges: CallEdges) -> None
    # code, call_edges, and the records of `code` by the same names: `index.calls.sites`
```

- `callers` moves from `ValueEdges` to `CallEdges`, because a round changes it. `read_call_edges` gives it complete: the bindings by place or by name, and the captures.
- The records are in `base`, because the index is there and `base` imports nothing above it. The functions that read them stay in `values/index_reads.py`.
- The design calls the record of the edges `reached`. It is `call_edges` here, because it has a table `reached`.
- `argument_slots.py` gets `parameter_slots`, `argument_slot`, `call_slots`, `UNFILLED`, `UNPACKED_*`. `argument_slots`, `argument_slot` and `parameter_of` become methods of `Code`, with the memo `_slots`.
- The other fields stay fields of `ValueIndex` until Tasks 3 to 5. `_fact_tables` goes.
- `tests/application/indexes.py`: `index_of(*, sites=..., producers=..., ...) -> ValueIndex`, every other table empty.

- [ ] **Step 1: Widen the guard first.** In `test_nested_walks_pass_their_reads.py`, `_index_reads` and `_ROUND_CHANGES` accept `index.call_edges.callers` beside `index.callers`. Plant a read with no record in each of the two forms. Expected: both are found.
- [ ] **Step 2: Write the failing tests:** `test_no_record_can_be_changed` (each field of each record is a tuple, a frozenset, a mapping or a scalar, and assignment fails); `test_the_bound_owners_are_those_of_the_index_s_start`.
- [ ] **Step 3:** Run them. Expected: FAIL.
- [ ] **Step 4:** Implement, one commit for each record. Change the readers with a script that uses `ast` positions, and let mypy find what it misses.
- [ ] **Step 5:** Remove the old form from the guard of Step 1. Delete `_fact_tables` from `WIDE`. Gates, then commit: `refactor: the value index holds records`.

### Task 3: `fold`, and the memos

**Files:** `base/value_index.py`, `base/written_types.py`, `values/class_reads.py`, `values/objects.py`, `values/recipes.py`, `values/parameter_markers.py`, `values/core.py`, `shapes/client_options.py`, `shapes/client_base.py`; new `tests/application/test_folds.py`

**Interfaces (produces):**

```python
class Code:
    def fold[T](self, build: Callable[[Code], T]) -> T
        """`build(self)`, built at the first ask and kept as long as this is."""

class ValueIndex:
    def fold[T](self, build: Callable[[ValueIndex], T],
                carried: Callable[[T, frozenset[Any]], T] | None = None) -> T
        """The same for a table that reads the call edges. A binding round drops it, or, with
        `carried`, gives the next index `carried(value, changed)`."""
    def after_round(self, call_edges: CallEdges, changed: frozenset[Any]) -> ValueIndex
```

| Memo today | After | Rule |
|---|---|---|
| `namespaces`, `bound_functions`, `own_objects`, `class_values`, `types_below` | attributes of `ClassReads`, a fold of `Code` in `class_reads.py`. Its functions become its methods | kept |
| `declared_memo`, `mappings` | attributes of `TypeReads`, a fold of `Code` in `written_types.py` | kept |
| `objects`, `recipes_read`, `markers`, `markers_kept` | folds of the index, in `objects.py`, `recipes.py`, `parameter_markers.py` | dropped |
| `suffixes` | a fold of the index in `core.py`, `carried=suffixes_kept` | filtered |
| `_readers` (`client_options`), `_bases_read` (`client_base`), kept by `Resolve` | folds of the index in the same modules | dropped |

- `ClassReads` and `TypeReads` hold the records and the dispatch that they read, not the `Code`. `named_functions`, `super_called` and `init_supers` move into `ClassReads` too: no other module reads them, apart from `stated.py`, which asks `ClassReads`.
- `parameter_markers` keeps its guard "being built" as a state of its own fold, not as an entry in a list.

- [ ] **Step 1: Write the failing tests** (`test_folds.py`): a fold is built once for each index; a fold of `Code` is the same object after `after_round`; a fold of the index is not, and one with `carried` gets `(value, changed)`; `test_an_index_is_free_when_it_is_dropped` (resolve `orders-fastapi` with the garbage collector off, keep weak references to each index and each `Code`, and every one is dead after `bindings_changed`); `test_the_markers_are_asked_while_they_are_built`.
- [ ] **Step 2:** Run them. Expected: FAIL, no `fold`.
- [ ] **Step 3:** Implement, one commit for each row of the table. `_READS_NOTHING_A_ROUND_CHANGES` in the guard loses each name that becomes an attribute of a fold of `Code`, and the guard checks that no such class takes the index.
- [ ] **Step 4:** `test_a_fold_of_the_code_reads_facts_alone`: build each fold that a resolve of `orders-fastapi` asked for again, inside `workspace.once`, which refuses a derived table. Gates, then commit.

### Task 4: A table belongs to the module that reads it

**Files:** the owners below, `values/index_build.py`, `values/index_tables.py` (empty at the end, then deleted), new `values/hand_offs.py`, `tests/application/test_folds.py`

| Owner | Tables |
|---|---|
| `values/hand_offs.py` (read by `windows.py` and `readers.py`) | `handed`, `nested`, for values and for parameters, `value_types`, `unread_receivers`, `lambda_types`: one record `HandOffs`, one read of the call sites |
| `values/objects.py` | `constructed_below` |
| `values/elements.py` | `hands_on` |
| `values/writes.py` | `changed_lists` (a fold of the index, see Task 6) |
| `values/control_flow.py` | `never_return` |
| `values/identity.py` | `heirs` |
| `values/parameters.py` | `yielded_values` |
| `values/parameter_markers.py` | `parameter_values` |
| `base/written_types.py` (`TypeReads`) | `class_parameters`, `generic_bases`, `descriptors`, `module_types`, `function_returns`, `header_overloads`, `header_methods`, `header_bodies` |
| `base/value_index.py` | `constructed` (a fold of `Code`) and `unscanned` (a fold of the index), each read by five modules, as functions |
| `shapes/pass_through.py`, `values/objects.py` | `superclasses`, through `workspace.once` |

- `class_receivers` stays in a record (`CallSites`), because `callers` is built with it.
- A module that reads another owner's table asks that owner's function, for example `never_return(index.code)`.

- [ ] **Step 1: Write the failing test** `test_an_index_builds_no_table_that_nobody_asked_for`: after `value_index(resolve)` the index and its `Code` have no fold. After one `resolve_site` of a literal argument, `HandOffs` is not among them.
- [ ] **Step 2:** Run it. Expected: FAIL, because the fields are built at once.
- [ ] **Step 3:** Implement, one commit for each row of the table, and the gates for each. `HandOffs` reads `calls.rows` in the order of the query, as `read_call_sites` does today.
- [ ] **Step 4:** Delete `index_tables.py`. Repoint its five guards.

### Task 5: What the catalogs state

**Files:** new `values/statements.py`; `values/index_build.py`, `base/value_index.py`, `values/stated.py`, `values/windows.py`, `values/hand_offs.py`, `values/core.py`, `values/parameters.py`, `values/recipes.py`, `passes/settings_modules.py`, `passes/dispatch_object_keys.py`, `shapes/router_identity.py`; `tests/architecture/test_parameter_count.py`

```python
# base/index_records.py — what the first catalog of the run states, less what this index leaves out
class Stated:  not_hand_offs, hand_off_effects, returns_arguments, bean_models, value_annotations
# values/statements.py — folds of `Code` over `code.stated`
class StatedReturns:  by_call, names, elements, unwritten, new, environment_reads, key_reads, model
    def of(self, row: Mapping[str, Any]) -> tuple[str, int] | None      # today `ValueIndex.stated_of`
```

- `hand_off_effects` as a set (`stated`) and `stated_hands` go to `hand_offs.py`. `injected` goes to `parameters.py`, `recipes` to `recipes.py`, `settings_fields` to `core.py`, `placeholders` to `StatedReturns.model`.
- `_catalog_tables` goes, with its entry in `WIDE`. `index_build.py` then builds the records and nothing else: `value_index(resolve, leaves_out) -> ValueIndex`.

- [ ] **Step 1:** Delete `_catalog_tables` from `WIDE`. Write `test_an_index_states_what_its_catalogs_state_less_what_it_leaves_out` for the three indexes. Expected: FAIL.
- [ ] **Step 2:** Implement. `ValueIndex` has no field now but `code`, `call_edges` and its folds. Write `test_the_index_has_no_other_field`.
- [ ] **Step 3:** Gates, then commit: `refactor: what the catalogs state is one record`.

### Task 6: The binding round

**Files:** `passes/receiver_binding.py`, `values/writes.py`, `values/index_build.py`, `tests/application/test_receiver_binding.py`, `tests/architecture/test_nested_walks_pass_their_reads.py`, `docs/open-issues.md`

- `_with_new_callers` gives a new `CallEdges` and asks `index.after_round(call_edges, changed)`. It names no table and no memo. The part that adds edges to a `CallEdges` moves beside `read_call_edges`, and both use it, so there is one rule for "an edge is a caller".
- **The two tables that are out of date today.** Both are folds of the index, so each round builds them again. For `changed_lists` a walk also records its read, `(READ_LISTS, symbol)`, and the round puts each symbol whose answer changed into `changed`. So a path that read an old answer is walked again. `unscanned` gets no record: a walk is handed the whole set as its stops, and one pair changed in 2 of 8 repositories with no effect on a row. That is OI-624.
- **OI-621:** build the binding's index with nothing left out. If no row changes on the fixtures and on the 13 Python pins, `BINDING_LEAVES_OUT` goes and the issue is closed. If one changes, it stays, and the row goes to the user.

- [ ] **Step 1: Write the failing tests:**
  - `test_a_list_changed_by_a_call_bound_later_is_not_known`: `KINDS = [Cfg]`, a call `r.keep(KINDS)` whose receiver is bound in round 1, `def keep(self, v): v.append(Other)`, and a receiver that is read through an element of `KINDS`. The round-by-round table must be the table of `incremental=False`. If the test passes before the change, the shape does not reach the fault: find one that does, or report that none exists, and say so in the pull request.
  - `test_a_round_names_no_table`: `receiver_binding.py` reads no name of a fold.
- [ ] **Step 2:** Run them. Expected: FAIL.
- [ ] **Step 3:** Implement. Gates, and the facts of all 13 Python pins. Commit: `refactor: a binding round changes the call edges and nothing else`, and one commit for OI-621.
- [ ] **Step 4:** Home Assistant, cold, one time now: the design names this part as the risk for memory and time.

### Task 7: The proof that an addition is one place

**Files:** `tests/application/test_folds.py`, `tests/architecture/test_lookup_is_asked_once.py`

- [ ] **Step 1:** `test_a_new_table_is_one_function`: in the test file alone, a table over the call sites and a table over the call edges, asked through `fold`, and the second one built again after a binding round. The test edits nothing in `src`. This is the fold's part of the design's test "An addition is one place".
- [ ] **Step 2:** `test_a_new_language_is_one_constant`: a third `CallRules` with `arguments_by_name` alone. `Code.argument_slots` binds by name, and no other question changes.
- [ ] **Step 3:** Commit.

### Task 8: The end of the part

- [ ] **Step 1:** Documents: the paths in docs/value-reading-scenarios.md, `docs/components/M04-resolver.md` (the index, `Code`, folds, the rule of a round), the docstring of `values/__init__.py`, and the 40 comments that name `ValueIndex.<field>`.
- [ ] **Step 2:** `scripts/repoint_guards.py`, then `scripts/guard_check.py` for every guard whose path or text changed. Expected: 0 survived, apart from OI-610 (known).
- [ ] **Step 3:** One review of the whole branch by a fresh reviewer, started before the long gates. Fixes.
- [ ] **Step 4:** The full suite, one time. Expected: no failure, about 25 minutes, hard limit 75.
- [ ] **Step 5:** `facts_diff.py` between `main` and the branch on the fixtures and the 13 Python pins (about 10 minutes), and `field_check.py` on the 19 pins (about 45 minutes). Expected: 0 differ, 19 `ok`.
- [ ] **Step 6:** Home Assistant, cold. Memory at most 9.91 GB (Part 3: 9,533,333,592 B). Instructions at most 5% above Part 3 (25,317,903,539,879).
- [ ] **Step 7:** Count again, and put before and after in the pull request: fields of `ValueIndex` (87 → 2 and the folds), places that a new table touches (3 → 1), lines that ask for the lookup rule (51 → the questions, and one module that compares), wide functions (15 → 13).
- [ ] **Step 8:** The pull request `refactor: the value index holds records (SEXTANT-603, part 4 of 8)` against `main`. Merging is the user's decision. Delete every temporary file.

## Calls I made (correct any)

1. **The rule of a fold follows from its object** (`Code` or the index), where the design has a stated rule and a test. The default is still "slow and never wrong", because a table that needs the call edges can only be a fold of the index.
2. **The records move to `base`.** The design names them in `values/index_reads.py`, but the index is in `base`, which imports nothing above it. The readers stay.
3. **`changed_lists` gets the missing record of its read.** The design says that a fault of today is brought up and not hidden. No row of eight repositories changes, so the plan corrects it, and the pull request says so.

## What this plan does not do

- `Walk`, `producer_paths` and `producers_of`, and the circle between the walk and its collaborators (Part 5).
- `index.dispatch` can still be `None` for an index that a test builds by hand (39 tests for it in the code). Part 5 rewrites most of these functions.
- The reference mode of the binding (`incremental=False`), which tests use alone, does not settle in eight rounds on healthchecks, mealie and zulip: two calls of `get_checks` in healthchecks lose and get their owner in turn. The shipped mode settles, and the endpoints are the same. That is OI-625.
