# Coupling, Part 5: The Value Walk Without a Circle — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A part of the value walk can be read, tested and changed without the other fifteen modules of the walk. Today the 16 modules of `values/` named in `tests/architecture/test_import_circles.py` are one circle, because every part holds the whole `Walk` and reaches every other part through it.

**Architecture:** A leaf module, `values/walking.py`, holds two things: `Reader`, a frozen record of what one kind of reader asks of the walk (the 14 options that are parameters of `Walk` today), and `Walking`, the Protocol of what a part may ask of the walk it serves. Each part takes `Walking`, the `Reader`, and by name the parts it uses. `Walk` builds the parts from the bottom up. Two methods move down (`Objects.frame_in`, `Bindings.from_outside`), and a walk that a part starts inside the walk is started by the walk itself (`Walking.inside`). Then no module below `core` imports `core` or `readers`.

**Tech Stack:** Python 3.14 (frozen dataclasses with slots, `typing.Protocol`, `weakref.proxy`, `ast`, pytest), mypy, import-linter, git.

**Spec:** `docs/superpowers/specs/2026-12-16-coupling-design.md` (approved by the user 2026-12-16), Part 5, "Performance", "The 28 wide functions" (row 5), "The parts as pull requests" (row 5: "a lost dependency record gives a wrong `resolved`. `test_nested_walks_pass_their_reads` guards it and is widened first"). Issue SEXTANT-603. Branch `refactor/coupling-5-walk` from `main` 89d58ddc (Part 4 merged, #164).

## Global Constraints

- **Behaviour:** no row, fact or document changes.
- **The read stack:** a walk started inside a walk is handed the asker's read stack (`deps`), always. After this part a part cannot start one any other way: it asks `walk.inside(...)`.
- **No strong reference from a part to the walk.** A part holds the `weakref.proxy` that `Walk.__init__` makes, as today. A strong one keeps every dropped index in memory until the garbage collector runs (Part 4, Task 3).
- **What stays outside `Reader`:** `index`, `deps`, `shared`, `asking`, `together`. They belong to one walk, not to a kind of reader.
- **No new query, and no work per position.** A part asks for its folds and its parts in its constructor and holds them.
- **Vocabulary:** no fact, catalog word, reason or row is added. `tests/architecture/vocabulary.yml` does not change.
- **Sizes:** a file at most 500 code lines, a function at most 100 unless listed, at most 8 parameters unless listed. The lists only get shorter. `readers.py` (612) and `core.py` (680) must not grow.
- **Tests:** a test that builds a walk or calls a reader gets the new call (a `Reader` in place of keywords) and nothing else. No assertion changes, except in the tests this plan names.
- **History stays:** nothing under `docs/superpowers/` or `docs/research/`, and no past entry of `CHANGELOG.md`, is rewritten.
- **Gates per commit:** the tests of the packages it changes, all of `tests/architecture`, `scripts/check.sh --lint`, `scripts/facts_diff.py OLD_SRC NEW_SRC` on the fixtures (0 differ).
- **Gates per task:** also `facts_diff.py` on `py-healthchecks`, `py-redash` and `py-mealie`, and a cold analysis of `py-zulip` under `/usr/bin/time -l`: instructions retired and peak footprint at most 5% above the branch's start. A higher number stops the task until the cause is found.
- **Gates at the end of the part:** Task 6. Home Assistant: peak footprint at most 9.91 GB, instructions at most 5% above Part 4 (25,289,923,115,742; peak 9,494,683,664 B).
- **Environment:** `JAVA_HOME=/opt/homebrew/opt/openjdk@21` with its `bin` first in PATH, and `PYTHONPATH=src`. Nobody installs into the shared `.venv`.
- **Disk:** every temporary file is in the session's scratchpad and is deleted when its task is complete. Each agent has its own `--basetemp`.
- **Git:** never a bare `git stash`. Never commit `.serena/` or `.superpowers/`. Commits end with `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`.

## Principles check

- **Instance of:** GUIDELINES §8: single responsibility, composition, "dependencies flow inward", "extension points are explicit interfaces", "architecture rules are enforceable".
- **Existing mechanisms reused:** the `weakref.proxy` of Part 4; the read stack `deps` and `Kept`; `scripts/import_graph.py` and the ratchets `test_import_circles.py`, `test_parameter_count.py`; `test_nested_walks_pass_their_reads.py`.
- **Removing the cause beats detecting it:** today the guard checks that each nested walk is handed `deps`. After this part a part cannot start a walk without its walk, and `inside` hands the stack itself.
- **Looked up:** internal structure, no code shape read differently. docs/value-reading-scenarios.md "Find it by role": no row changes, only file paths.
- **New concepts (GUIDELINES §8.9):** none that a reader of the output sees. `Reader` and `Walking` are names in code.
- **Measured first (89d58ddc):**
  - What each part asks of the walk, through `self._walk`: `identity` asks nothing of another part; `decided` → `objects.frame_in`; `windows` → `identity`; `elements` → `windows`; `merges` → `producers`, `decided`; `stated` → `elements`; `returns` → `decided`; `producers` → `windows`, `returns`, `identity`; `parameters` → `bindings`, `objects.frame_in`; `writes` → `decided`, `identity`; `bindings` → `writes`, `objects`, `identity`; `objects` → `writes`, `identity`, `bindings.from_outside`. Only `objects ↔ bindings` and `decided → objects → writes → decided` are circles, and the two moves open both.
  - **The import circle has three more paths back into `core`**, which the design did not count: nested walks. `objects` calls `producer_paths` and builds `Walk` (an object walk); `parameter_markers` calls `producer_paths` (`_ends`, `_metadata`, `producing_calls`); `recipes` builds `Walk` (`recipe_values_for`). Each imports inside a function ("the walk's module imports this one"), and the circle test counts those imports.
  - Parts read `walk._index` (37 places) and `walk._deps` (3).
  - 50 calls in `src` build a walk or call `producer_paths`/`producers_of`. The flags they pass fall in 9 combinations (Task 2).

## Review Focus

1. **A walk started inside a walk that loses the asker's reads.** A kept answer without the reads it rests on survives a binding round that changed them: a wrong `resolved`. Test: Task 4, step 1.
2. **An object walk's frames.** `base` and the reads of the asker's frames belong to the object walk that was started, never to its asker or to a sibling. Test: Task 3, step 1.
3. **A reader kind with a flag that its caller did not pass before.** `producer_paths` always set `parameters_apart=True`; the walks built directly (`resolve_site`, the hand-off reader, the recipe walk, the object walk) did not. Test: Task 2, step 1, and `facts_diff` on every fixture.
4. **Memory.** A part that holds the walk itself, not the proxy, keeps every dropped index alive. Test: `tests/application/test_folds.py::test_an_index_is_free_when_it_is_dropped` stays green in every task.
5. **A walk part asked through `Walking` that the guard does not see.** The guard finds walk code by the type `Walk`. A part typed `Walking` must be checked as walk code before any part changes. Test: Task 1, step 1.

---

### Task 1: `Reader`, `Walking`, and the guard sees them

**Files:**
- Create: `src/sextant/application/resolve/values/walking.py`, `tests/application/test_walking.py`
- Modify: `tests/architecture/test_nested_walks_pass_their_reads.py`

**Interfaces:**
- Produces: `Reader` — `@dataclass(frozen=True, slots=True)`, fields with today's defaults of `Walk.__init__`: `identities: Identities = ()`, `declared: frozenset[tuple[str, str]] = frozenset()`, `branches: bool = True`, `along_receivers: bool = False`, `past_accessors: Ancestors | None = None`, `which_object: bool = False`, `configuring: frozenset[tuple[str, str, str]] = frozenset()`, `stop_at_parameters_of: frozenset[str] = frozenset()`, `parameters_apart: bool = False`, `counting: Counting = None`, `read_sites: frozenset[tuple[str, int]] = frozenset()`, `functions: bool = False`, `declared_sites: frozenset[tuple[str, int]] = frozenset()`, `declared_types: bool = False`. `__post_init__` converts the sets to frozensets and `identities` to a tuple, as `Walk.__init__` does today.
- Produces: `Walking(Protocol)` — what a part asks of its walk: `index: ValueIndex` and `deps: list[set[Any]]` (read-only properties), `reader: Reader`, `cuts: int`, `resolve(position, trail, frames)`, `entry(...)`, `entered_window(callee, parameter)`, `depends(read)`, `depended(site)`, `at(site, slot)`, `of_site(site, slot, trail, frames)`, and `inside(reader: Reader, *, shared: Any = None, asking: frozenset[tuple[str, tuple[str, int]]] = frozenset(), base: int | None = None) -> Walking` (a walk started inside this one, handed this walk's `deps`; `base` as `Objects.base` is today). Signatures copied from `Walk`.
- `walking.py` imports nothing of `values` except `terms`, `paths` and `control_flow` (the leaves), and `base`.

- [ ] **Step 1: The guard first.** In `test_nested_walks_pass_their_reads.py`: `Walking` joins `_WALK_CLASSES`; a call `<walk>.inside(...)` counts as a walk start that is handed its stack. Tests: `test_a_part_built_with_walking_is_checked_as_walk_code` (as `test_a_collaborator_built_with_the_walk_is_checked_as_walk_code`, with `walk: "Walking"`), and `test_a_walk_started_with_inside_is_handed_its_stack` (a function that calls `self._walk.inside(...)` is not in `missing`; one that calls `producer_paths(...)` without `deps` still is).
- [ ] **Step 2:** Run them. Expected: FAIL (`Walking` unknown, `inside` not a start).
- [ ] **Step 3:** `values/walking.py` with `Reader` and `Walking`. `tests/application/test_walking.py::test_a_default_reader_is_the_value_walk`: `Reader()` has the defaults listed above, and `Reader(declared={("a", "b")}).declared` is a `frozenset`.
- [ ] **Step 4:** Run them and all of `tests/architecture`. Expected: PASS. Nothing else changes yet.
- [ ] **Step 5:** Commit `refactor(values): Reader and Walking, and the walk guard sees them`.

### Task 2: A reader is a `Reader`

**Files:**
- Modify: `values/core.py` (`Walk.__init__`), `values/readers.py`, `values/recipes.py`, `values/objects.py`, `values/parameter_markers.py`, every caller in `src` (50 calls: `passes/`, `shapes/`, `engines/fluent/`, `engines/scheduled_chain/`), the parts that read a reader's field through the walk (`identity`, `windows`, `merges`, `stated`, `returns`, `producers`, `parameters`, `writes`, `bindings`), `tests/architecture/test_parameter_count.py`, and the tests that build a walk (`test_values.py` 21, `test_walk_cost.py` 3, `test_walk_provisional.py`, `test_receiver_binding.py` 2, `test_scheduled_chain.py`, `tests/e2e/test_rest_inbound_delivered.py`).
- Test: `tests/application/test_walking.py`

**Interfaces:**
- Consumes: `Reader` (Task 1).
- Produces: `Walk(index: ValueIndex, reader: Reader = VALUE, *, deps: list[set[Any]], shared: Any = None, asking: frozenset[...] = frozenset(), together: Mapping[...] | None = None)`; `walk.reader`. A part reads `self._walk.reader.<field>` (or holds `walk.reader` from its constructor) where it read `self._walk.<field>`.
- Produces: `producer_paths(index, site, slot, reader: Reader, *, shared: Any = None, reads: set[Any] | None = None, deps: list[set[Any]] | None = None)` and `producers_of(index, site, slot, reader: Reader)`. Both `assert reader.parameters_apart`, as both set it today.
- Produces, in `values/readers.py`, one constant per combination of flags passed today (measured on 89d58ddc):

  | Constant | Flags | Used by today |
  |---|---|---|
  | `VALUE` | none | `resolve_site`, `resolve_positions*`, the reader at `readers.py:606` |
  | `CALL` | `functions` | the hand-off reader, `recipe_values_for` |
  | `OBJECT_WALK` | `which_object` | the object walk of `Objects` |
  | `PRODUCER` | `parameters_apart` | `producers_of`, and `producer_paths` with no flag |
  | `PRODUCER_CALL` | `parameters_apart`, `functions` | `producer_paths(..., functions=True)` |
  | `PRODUCER_OBJECT` | `parameters_apart`, `which_object` | `producer_paths(..., which_object=True)` |
  | `PRODUCER_CALLED_OBJECT` | `parameters_apart`, `functions`, `which_object` | `passes/receiver_paths.py:114` |
  | `TYPE` | `parameters_apart`, `functions`, `which_object`, `declared_types` | `passes/receiver_paths.py:151` |
  | `CHAIN` | `parameters_apart`, `along_receivers` | `shapes/chains.py`, `engines/scheduled_chain/schedules.py` |

  A set read from a catalog (`declared`, `configuring`, `past_accessors`, `stop_at_parameters_of`, `read_sites`, `declared_sites`, `counting`, `identities`) and `branches=False` are filled at the call: `replace(PRODUCER_OBJECT, declared=declared)`.

- [ ] **Step 1: The test.** `test_walking.py::test_each_reader_kind_has_the_flags_its_callers_passed`: the table above, as assertions on the nine constants (each flag of each constant, and every other flag at its default).
- [ ] **Step 2:** Run it. Expected: FAIL (no constants).
- [ ] **Step 3:** The change, one commit per group if it helps the reviewer: `Walk` and `readers.py`; the parts; the callers in `src`; the tests. `test_parameter_count.py`: remove `Walk.__init__`, `producer_paths`, `producers_of` (13 → 10).
- [ ] **Step 4:** Run the tests of `values`, `shapes`, `engines`, `passes`, all of `tests/architecture`, lint, mypy, `facts_diff` on the fixtures. Expected: PASS, 0 differ.
- [ ] **Step 5:** The task gates (three Python pins, zulip cost). Commit `refactor(values): a reader is a Reader (13 → 10 wide functions)`.

### Task 3: The two methods move down

**Files:**
- Create: `values/asker_frames.py`, `values/outside.py`
- Modify: `values/objects.py`, `values/bindings.py`, `values/decided.py`, `values/parameters.py`, `values/core.py`
- Test: `tests/application/test_walking.py`

**Interfaces:**
- Produces: `AskerFrames` in `values/asker_frames.py` — the state of an object walk that `Objects` holds today (`base: int | None`, `reads: list[tuple[Any, ...]]`) and `frame_in(frames, method) -> tuple[str, int] | None`, unchanged. `Objects`, `Decided` and `Parameters` take the walk's one `AskerFrames`; `Objects` writes its `LAST` and `WHOLE` reads into it as today.
- Produces: `OutsideReads` in `values/outside.py` — `from_outside(symbol, trail, frames) -> tuple[Reached, ...]`, unchanged, built with the walk, the reader, the index and `BindingWrites`. `Objects` takes it by name; `Bindings` calls it where it called its own method.

- [ ] **Step 1: The test.** `test_walking.py::test_an_object_walk_reads_its_own_frames`: the program of `tests/application/test_values.py::test_one_getter_in_a_helper_reads_each_callers_own_object_on_one_index` (one getter in a helper, two callers, each with its own object), read from both callers on one index. Each object walk has its own `AskerFrames`, whose `base` is the depth of the frames it was started in, and the root walk's `AskerFrames` has `base is None` and no reads after both.
- [ ] **Step 2:** Run it. Expected: FAIL (no `AskerFrames`).
- [ ] **Step 3:** Move the two methods and their state; `Walk.__init__` builds `AskerFrames` and `OutsideReads` and hands them in. The nested object walk sets `base` on its own `AskerFrames`.
- [ ] **Step 4:** Run the tests and `facts_diff` on the fixtures. Expected: PASS, 0 differ.
- [ ] **Step 5:** Commit `refactor(values): frame_in and from_outside below their callers`.

### Task 4: Each part takes `Walking` and its parts, and no part imports the walk

**Files:**
- Create: `values/root_walks.py` (above `core`: the entries that start a walk with no asker)
- Modify: every part (`identity`, `decided`, `windows`, `elements`, `merges`, `stated`, `returns`, `producers`, `parameters`, `writes`, `bindings`, `objects`), `values/core.py`, `values/readers.py`, `values/recipes.py`, `values/parameter_markers.py`, `values/paths.py`, `values/__init__.py`, `engines/fluent/parameters.py`, `tests/architecture/test_import_circles.py`
- Test: `tests/application/test_walking.py`

**Interfaces:**
- Consumes: `Walking`, `Reader` (Task 1), `AskerFrames`, `OutsideReads` (Task 3).
- Produces: each part's constructor takes `walk: Walking`, and by name the parts and helpers it uses, no other: for example `Producers(walk, windows: Windows, returns: Returns, identity: CallIdentity)`. `Walk.__init__` builds them in this order: `CallIdentity`, `AskerFrames`, `Decided`, `Windows`, `Elements`, `Returns`, `Producers`, `Merges`, `StatedValues`, `BindingWrites`, `OutsideReads`, `Objects`, `Bindings`, `Parameters`. A part keeps the public attribute of `Walk` that names it (`walk.objects`, ...) for the code above `core`.
- Produces: `Walk.inside(reader, *, shared=None, asking=frozenset(), base=None) -> Walk`, a `Walk` over the same index with `deps=self._deps`.
- Produces: `ends_with_paths(walked: tuple[Reached, ...], index: ValueIndex) -> tuple[tuple[Producer, Path], ...]` in `values/paths.py`: the second half of `producer_paths`, unchanged. `producer_paths` calls it.
- Produces: `markers_of(...)` and `recipe_values_for(...)` take the asking `walk: Walking` where they took `deps` (and `asker`), and start their walks with `walk.inside(...)`. `Objects` starts its two walks with `self._walk.inside(...)`.
- Moves to `values/root_walks.py`: the entries that start walks with no asker — `producing_calls` and `parameter_markers` (from `parameter_markers`), `recipe_values` and `recipe_bodies` (from `recipes`). Each is unchanged, except that where it handed `deps=[]` it now builds one root walk, `Walk(index, deps=[])`, and hands it in as the asker (`Walk(index, deps=[]).inside(...)` is the walk `producer_paths(..., deps=[])` built). `values/__init__.py` and `engines/fluent/parameters.py` import them from there; `tests/application/test_folds.py::test_the_markers_are_asked_while_they_are_built` patches the new definitions.

- [ ] **Step 1: The test.** `test_walking.py::test_a_walk_started_inside_hands_its_reads_to_the_asker`: the program of `tests/application/test_folds.py::test_the_markers_are_asked_while_they_are_built`. A walk with `deps=[record]` reads the value of `marked` (a parameter of `inner`); its marker walk, a nested walk, reaches `given`, a parameter of `outer`, and reads the callers of `outer`. Assert `(READ_CALLERS, <outer>)` is in `record`. Then `test_import_circles.py`: remove the value-walk circle from `CIRCLES`.
- [ ] **Step 2:** Run them. Expected: the first PASSES today (it pins the behaviour before the move; say so in the report), the second FAILS (the circle is there).
- [ ] **Step 3:** The change, in commits a reviewer can follow: (a) `inside`, `ends_with_paths`, and the nested walks through `inside`; (b) the three entries to `root_walks.py`; (c) the parts take `Walking` and their parts, built bottom-up; no part module imports `core` or `readers`, not even inside a function.
- [ ] **Step 4:** Run the tests, all of `tests/architecture` (the guard now finds every nested start as `inside`), lint, mypy, `facts_diff` on the fixtures. Expected: PASS, 0 differ, the value-walk circle gone and no new circle.
- [ ] **Step 5:** The task gates (three Python pins, zulip cost). Commit.

### Task 5: The proof that a part is one module

**Files:** `tests/application/test_walking.py`

- [ ] **Step 1:** `test_a_new_part_is_one_class`: in the test file alone, a part built with a `Walking` (a stub that answers `resolve` with a fixed answer and records `depends`) and one other part, asked and checked, with no `Walk`, no index build and nothing edited in `src`. This is the walk's part of the design's test "An addition is one place".
- [ ] **Step 2:** Commit.

### Task 6: The end of the part

- [ ] **Step 1:** Documents: the paths in docs/value-reading-scenarios.md and `docs/components/M04-resolver.md` (the parts, `Walking`, `Reader`, `inside`), the docstring of `values/__init__.py`, and every comment that names `producer_paths(..., <flag>=True)` or a moved method.
- [ ] **Step 2:** `scripts/repoint_guards.py`, then `scripts/guard_check.py` for every guard whose path or text changed. Expected: 0 survived, apart from OI-610 (known).
- [ ] **Step 3:** One review of the whole branch by a fresh reviewer, started before the long gates. Fixes.
- [ ] **Step 4:** The full suite, one time. Expected: no failure, about 16 minutes, hard limit 75.
- [ ] **Step 5:** `facts_diff.py` between `main` and the branch on the fixtures and the 12 Python pins, then on Home Assistant with `--jobs 1`, and `field_check.py` on the 19 pins. Expected: 0 differ, 19 `ok`.
- [ ] **Step 6:** Home Assistant, cold. Memory at most 9.91 GB, instructions at most 5% above Part 4.
- [ ] **Step 7:** Count again, and put before and after in the pull request: the value-walk circle (16 modules → none), wide functions (13 → 10), parts that hold the whole walk (12 → 0; each holds `Walking` and its named parts), places that start a walk inside a walk without `inside` (5 → 0).
- [ ] **Step 8:** The pull request `refactor: the value walk without a circle (SEXTANT-603, part 5 of 8)` against `main`. Merging is the user's decision. Delete every temporary file.

## Calls I made (correct any)

1. **A walk starts the walks inside it (`Walking.inside`).** The design says the two moves leave no circle. That holds for the calls between the parts, but the import circle also runs through three nested walks (`objects`, `parameter_markers`, `recipes`), which import `core` or `readers` inside a function. `inside` opens them, and it hands on the asker's read stack by itself, so the guard's rule "every nested walk is handed `deps`" can no longer be broken. The cost: `Walking` has more members than the five the design names (`inside`, `at`, `of_site`, `cuts`, `index`, `deps`, `reader` too).
2. **`index`, `deps`, `shared`, `asking` and `together` are not in `Reader`.** They belong to one walk. `Reader` holds only what a kind of reader asks for.
3. **One constant per combination of flags used today**, and the sets read from a catalog filled at the call with `replace`. Nine constants, not one per caller.
4. **Four entries move up to a new module `values/root_walks.py`**, and each builds one root walk to start its walks from, because `readers.py` and `core.py` are over the 500-line target and must not grow.
5. **Each part keeps its attribute on `Walk`** (`walk.objects`, ...), because code above `core` reads them. Only the parts stop reaching one another through the walk.

## What this plan does not do

- OI-628, OI-629, OI-630 (low findings on the mechanisms of Part 4). They are fixed in a small pull request of their own, after this one, as ruled for low findings on new mechanisms.
- `index.dispatch` can still be `None` for an index that a test builds by hand.
- The 35 functions over 100 code lines (OI-618), apart from those this part rewrites.
