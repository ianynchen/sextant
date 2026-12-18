# The three low findings on part 4's mechanisms — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Fix OI-630, OI-628 and OI-629 (a): the index refuses a late write, the walk guard sees a write into a fold's object, and `Stated` holds a frozen deep copy.

**Architecture:** Three independent edits: `base/value_index.py` (`ValueIndex.__setattr__`), the guard `tests/architecture/test_nested_walks_pass_their_reads.py` (`_written`), and `values/index_build.py` (`_stated` freezes) with `base/bean_injection.py` (serializes the frozen form).

**Tech Stack:** Python 3.12+ (`types.MappingProxyType`), pytest, `ast`.

**Spec:** `docs/superpowers/specs/2026-12-18-part4-mechanisms-design.md`

## Global Constraints

- No row changes: `scripts/facts_diff.py` main against the branch, 0 differ, on the fixtures and the 12 Python pins.
- No assertion of an existing test changes.
- Paths below without a root are under `src/sextant/application/resolve/`.
- Tests: `.venv/bin/python -m pytest -q -p no:cacheprovider -o tmp_path_retention_policy=none --basetemp=<SCRATCH>/<own> -n 8 --dist loadfile <paths> </dev/null`, with `PYTHONPATH=src` and `JAVA_HOME=/opt/homebrew/opt/openjdk@21`.

## Principles check

The design's section holds it (`docs/superpowers/specs/2026-12-18-part4-mechanisms-design.md`). In short: no new concept; the reference docs/value-reading-scenarios.md "Find it by role" has no row for these internal records, and no code shape is read differently.

## Review Focus

1. A stated word a reader serializes or type-checks (`json.dumps`, `isinstance(x, dict)`, `isinstance(x, list)`): it must behave as before; `facts_diff` on every fixture with bean models (Dagger, Spring) and the Python pins is the gate.
2. A guard rule too wide: the new rule must not flag the `Kept` writes or a local dict a function builds and returns.
3. `ValueIndex` built by `after_round` or by the test helper `tests/application/indexes.py::index_of`: both must still build.

---

### Task 1: `ValueIndex` refuses an assignment after `__init__` (OI-630)

**Files:** Modify `base/value_index.py` (`class ValueIndex`). Test: `tests/application/test_folds.py`.

- [ ] **Step 1:** `test_an_index_refuses_a_write_after_it_is_built`: `index = index_of()`; `with pytest.raises(AttributeError): index.calls = index.calls`; the same for `index._folds = {}`.
- [ ] **Step 2:** Run it. Expected: FAIL (no error raised).
- [ ] **Step 3:** `ValueIndex.__setattr__(self, name: str, value: Any) -> None`: raises `AttributeError` naming the attribute once `_folds` is set; `__init__` sets `_folds` last. A one-line comment says why (OI-630).
- [ ] **Step 4:** Run tests/application/test_folds.py and tests/application/test_receiver_binding.py. Expected: PASS.
- [ ] **Step 5:** Commit `fix(values): the value index refuses a write after it is built (OI-630)`.

### Task 2: The walk guard sees a write into an object a fold hands out (OI-628)

**Files:** Modify `tests/architecture/test_nested_walks_pass_their_reads.py` (`_written`, `_NOT_A_CACHE`).

- [ ] **Step 1:** `test_a_write_into_an_object_a_fold_hands_out_is_found`, parametrized over the bodies `held.found = {}`, `held.found, held.building = {}, False`, `held.found[k] = 1`: a tree of `class Rec: ...`, `def rec(index) -> Rec: return Rec()`, `def ask(index): return index.fold(rec)` and `def planted(held: Rec, k): <body>`. Assert `"fold(rec).found"` is in the attributes `_written` yields (`fold(rec).building` too for the tuple body).
- [ ] **Step 2:** Run it. Expected: FAIL (`_written` yields nothing).
- [ ] **Step 3:** In `_written`: map each fold builder of the module (a function passed as the first argument of a `.fold(...)` call whose return annotation names a class) to that class; a parameter or local annotated with the class names `fold(<builder>)`; a write to an attribute of it (assign, tuple assign, augmented assign) yields `fold(<builder>).<attribute>`, and a write to an item of that attribute yields the same.
- [ ] **Step 4:** Run the new test and `test_every_cache_a_walk_reads_keeps_its_answers_with_their_reads`. Expected: the first PASS; the second FAILS naming `parameter_markers.built_markers writes fold(markers_read).found` and `... .building`.
- [ ] **Step 5:** Add both to `_NOT_A_CACHE` with the spec's reasons (`found`: read only by `root_walks.parameter_markers`, a root walk with no asker, an asker reads `held.kept`; `building`: a re-entry guard). Run `tests/architecture`. Expected: PASS. Run `scripts/guard_check.py` for this guard. Expected: 0 survived.
- [ ] **Step 6:** Commit `test(guard): a write into an object a fold hands out is a cache write (OI-628)`.

### Task 3: `Stated` holds a frozen deep copy (OI-629)

**Files:** Modify `values/index_build.py` (`_stated`), `base/bean_injection.py` (`injected_parameters`). Test: `tests/application/test_folds.py`.

- [ ] **Step 1:** `test_the_stated_words_are_a_frozen_copy_of_the_catalog`: a catalog stand-in (`SimpleNamespace`) with `hand_off_effects=({"owner": "a", "hands_to": [{"owner": "b"}]},)`, `bean_models={"m": {"recipe_calls": [{"owner": "x"}]}}`, `returns_arguments=({"form": "f", "owner": "o", "method": "m", "arg": 0},)`, `not_hand_offs=("n",)`, `value_annotations=("v",)`; `stated = index_build._stated(SimpleNamespace(catalogs=[catalog]), frozenset())`. Assert: `stated.bean_models["m"]["recipe_calls"] == ({"owner": "x"},)`; writing `stated.bean_models["m"]["k"]`, `stated.hand_off_effects[0]["hands_to"][0]["owner"]` and `stated.returns_arguments[0]["form"]` raises `TypeError`; the catalog's own dicts are unchanged and not the same objects.
- [ ] **Step 2:** Run it. Expected: FAIL.
- [ ] **Step 3:** `_frozen(value: Any) -> Any` beside `_stated`: a mapping → `MappingProxyType` of its frozen items, a list or tuple → a tuple of frozen items, anything else as it is. `_stated` freezes `hand_off_effects`, `returns_arguments` and `bean_models`.
- [ ] **Step 4:** Run the new test, then tests/application. Expected: the new test PASS; any test that reaches `injected_parameters` FAILS with `TypeError: Object of type mappingproxy is not JSON serializable` (if none fails, say so in the ledger: the next step is still made, for the serialization the readers do).
- [ ] **Step 5:** `injected_parameters`: `json.dumps(models, sort_keys=True, default=dict)`. Run tests/application and tests/architecture. Expected: PASS.
- [ ] **Step 6:** Commit `fix(values): Stated holds a frozen deep copy of the catalog's words (OI-629)`.

### Task 4: The end

- [ ] **Step 1:** `docs/open-issues.md`: mark OI-628, OI-629, OI-630 and OI-631 closed in their rows (`· **CLOSED 2026-12-18** (...)`, as OI-621's row); close SEXTANT-622, -623, -624 in Plane after merge.
- [ ] **Step 2:** Whole-branch review by a fresh reviewer (opus).
- [ ] **Step 3:** `facts_diff.py` main against the branch on the fixtures and the 12 Python pins. Expected: 0 differ. Full suite once. Expected: no failure.
- [ ] **Step 4:** PR `fix: the three low findings on part 4's mechanisms (OI-628, OI-629, OI-630)`; merging is the user's. Delete every temporary file.
