# Structure Refactor Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Every production file is at most 800 code lines, with 500 as the target. Every module and class has one job, built by composition. Structure tests enforce the limits so that they cannot grow back.

**Architecture:** The tests and the tools come first (a ratchet). Then the files are split group by group, as the maps in `docs/research/structure-refactor/` describe. A big class becomes a core that keeps the scoped state, plus collaborators that hold the core. Every step is checked: a pure move by an AST compare, a rewire by a byte-identical facts diff, and all of them by the suite, lint, the guard anchors and the pins.

**Tech Stack:** Python 3.13 (ast, tokenize, pytest, import-linter), Java 21 (the JVM extractor, Gradle build).

**Spec:** `docs/superpowers/specs/2026-12-09-structure-refactor-design.md`. Read its "Decided by the user" and "Calls I made" sections. The group maps are in `docs/research/structure-refactor/g*.md`.

## Global Constraints

- **The limit for a file:** at most 800 code lines (hard), with 500 as the target. A code line holds code. Blank lines, comments and docstrings do not count. Java counts in the same way (`//`, `/* */` and Javadoc do not count).
- **The limit for a function:** a ratchet at 100 code lines. In this plan, take apart only the functions over 300 code lines (`fluent._derive_captured`, `values.value_index`, `single_call.run`) and any function that keeps its file over 500.
- **Behaviour:** no row, no fact and no rendered document changes. A pure move must pass `scripts/compare_moves.py`. A rewire must pass `scripts/facts_diff.py` byte-identical.
- **Structure:** one job per module and per class, described in one sentence with no "and". Composition. The allowed bases are the framework bases (`BaseModel`, `Protocol`, `StrEnum`, `NamedTuple`, `TypedDict`, `yaml.SafeLoader`, ASM visitors in Java), exceptions, and the named sealed hierarchies.
- **Names:** a name that another module imports has no leading `_`.
- **Tests:** in a test that reaches into moved code, edit only the imports, the monkeypatch targets and the source paths. No re-export keeps an old private path alive.
- **State scope:** each memo, cache, budget and flag keeps its exact scope.
- **Import contracts:** `lint-imports` shows 4 kept. A big module becomes a package of the same name, and its `__init__.py` re-exports only the names other packages import today.
- **Gates per commit** (the user, 2026-12-10: the full suite once per part, not per commit, "but don't sacrifice quality"):
  - `scripts/compare_moves.py`, with every difference explained in the commit body;
  - `scripts/facts_diff.py` on the fixtures (facts and every `workspace.duckdb` table), all the same;
  - `PYTHONPATH=src PATH=.venv/bin:$PATH scripts/check.sh --lint` (without `PYTHONPATH=src`, `lint-imports` reads the checkout the shared `.venv` points at);
  - all of `tests/architecture`, and the tests of the package the commit changes.
- **Gates per part** (a task is cut into parts that one context can hold; each part is reviewed): the full suite `.venv/bin/python -m pytest tests -q -n 6 --dist loadfile -p no:cacheprovider` after the last code commit (baseline in the worktree: 8381 passed, 11 skipped, 7 xfailed). A red suite is bisected, fixed in a new commit and run again before the review.
- **Gates per group (before its PR):**
  - all 13 Python pins and all 6 JVM pins: `.venv/bin/python scripts/field_check.py <pin>`, run from the main checkout `/Users/yining/programming/ai/sextant` with `PYTHONPATH=<frozen copy>/src`, where the frozen copy is `git archive HEAD src | tar -x -C <dir>`;
  - the HA peak memory footprint at most 9.91 GB (`/usr/bin/time -l`, peak memory footprint), with the time recorded and not gated.
- **Branches and PRs:** each task is its own branch, made from the branch before it, and gets its own PR whose base is that branch. Task 1's base is `fix/python-written-types` (PR #141). Do not push to an open PR's branch.
- **Repository rules:** commit messages end with `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`, and PR bodies end with `🤖 Generated with [Claude Code](https://claude.com/claude-code)`. Never commit `.serena/`. Never a bare `git stash`. Put `.venv/bin` on PATH when you commit.

## Principles check

- **GUIDELINES §8:** the plan implements single responsibility, composition and "architecture rules are enforceable" (the ratchet tests). Inheritance is allowed only for the kinds §8 names, and the sealed hierarchies are written in docs/ARCHITECTURE.md.
- **No new concept for the output:** no fact, word, reason or truth rule. No row of docs/value-reading-scenarios.md changes, because every step is checked byte-identical (facts) or row-identical (pins).
- **Removing the cause beats detecting it:** code that is identical in two engines becomes one module. Different behaviour is never merged.
- **Existing mechanisms reused:** import-linter, `guard_check.py` (re-pointed, not replaced), `field_check.py` pins, and the `tests/architecture/` folder.

## Review Focus

1. **A monkeypatch that patches a name nothing calls any more** (it lands on a re-export or on an old module): the test stays green and checks nothing. Task 1 adds `test_monkeypatch_targets_are_definitions`.
2. **A memo whose scope changed** in a split (per walk becomes per index, or the reverse): rows differ only on a large corpus. The pins and HA run per group; the widened `test_nested_walks_pass_their_reads` runs per commit.
3. **A guard anchor moved to the wrong file** (the text occurs in two places): `test_guard_pins` checks the number of occurrences per path; `scripts/repoint_guards.py` refuses an ambiguous match.
4. **An import cycle that only `__init__.py` re-exports hide:** Task 1 adds `test_every_module_imports_alone`, which imports every module in a fresh interpreter.
5. **Java output changes from member order** (a moved method changes the order of the output): the byte-identical output diff of the extractor on the JVM fixtures, per commit in Task 11.

---

### Task 1: The tools and the structure tests (branch `refactor/structure-tests`, PR 1)

**Files:**
- Create: `scripts/code_lines.py`, `scripts/compare_moves.py`, `scripts/facts_diff.py`, `scripts/repoint_guards.py`
- Create tests: `tests/architecture/test_file_size.py`, `test_function_size.py`, `test_inheritance.py`, `test_monkeypatch_targets_are_definitions.py`, `test_every_module_imports_alone.py`, and `tests/scripts/test_structure_tools.py`
- Modify: `tests/architecture/test_nested_walks_pass_their_reads.py`, `docs/ARCHITECTURE.md` (a "Sealed hierarchies" section), and `GUIDELINES.md` §8 (one line that names the limits and the tests)

**Interfaces (produces):**
- `scripts/code_lines.py`:
  - `code_lines(path: Path) -> int`, for `.py` and `.java`;
  - `function_code_lines(path: Path) -> dict[str, int]`, keyed by qualified name (`Class.method`, `outer.inner`);
  - a CLI: `code_lines.py [--functions] [--over N] <dir>...`.
- `scripts/compare_moves.py BASE HEAD [--files old.py ...]`:
  - For every def and class in the old files at BASE, it finds the definition at HEAD by qualified name, under any module of the same package tree. It compares the ASTs after it normalises these rewrites:
    - `self.<m>(` becomes `self.<held>.<m>(` or `<held>.<m>(`;
    - a method becomes a function that takes the former `self` state as its first parameter;
    - docstrings and the leading `_` of names are ignored.
  - It prints compared / identical / differing / missing / new counts, and the differing names.
  - Exit 1 if any definition is missing.
- `scripts/facts_diff.py OLD_SRC NEW_SRC [--repo PATH ...]`:
  - It runs `sextant module analyze` with `PYTHONPATH=OLD_SRC`, then with `NEW_SRC`, each into a fresh workspace. The repos are every directory under `fixtures/` and the 13 Python pin repos, passed by `--repo`.
  - It compares every facts `.jsonl` file byte for byte.
  - Exit 1 on any difference, and it prints the first differing line per file.
- `scripts/repoint_guards.py`:
  - For every `Edit` in `scripts/guard_check.py` whose `find` no longer occurs `occurrences` times in its `path`, it finds the single file under `src/` where it does, and rewrites `path` in place.
  - It refuses (exit 1, names the guard) when there is no such file, or more than one.
- Ratchet data, kept in the test modules as dicts:
  - `HARD: dict[str, int]` (path → code lines, over 800);
  - `TARGET: dict[str, tuple[int, str]]` (path → (lines, reason), 501 to 800);
  - `FUNCTIONS: dict[str, int]` ("path::qualname" → code lines, over 100);
  - `INHERITANCE_BREAKS: dict[str, str]` ("path::Class" → base).

- [x] **Step 1: Write the tool tests first** (`tests/scripts/test_structure_tools.py`)
  - `test_code_lines_skips_blank_comment_and_docstring`: a temp `.py` with a module docstring, a function docstring, 2 comments, 3 blank lines and 4 code lines gives `4`. A temp `.java` with Javadoc, `//`, `/* */` and 3 code lines gives `3`.
  - `test_function_code_lines_counts_nested_in_the_outer`: `def f():` with an inner `def g():` gives `f` with all its lines and `f.g` with its own.
  - `test_compare_moves_sees_a_pure_move_as_identical`: two commits in a temp git repo. `a.py` has `class W` with `m`. Then `m` moves to `b.py` as class `M`, which holds `w`. The result is identical 1, missing 0.
  - `test_compare_moves_reports_a_changed_body`: the same, with one constant changed. The result is differing 1.
  - `test_repoint_guards_refuses_an_ambiguous_anchor`: the anchor text is in 2 files, so the exit code is 1.
- [x] **Step 2:** Run them. Expected: FAIL (no modules).
- [x] **Step 3:** Write the four scripts to the interfaces above. Copy the counting rules from `.superpowers/refactor-maps/loc.py`, which the measurements used. `facts_diff.py` finds where `module analyze` writes its facts (`application/stages/analyze.py`, `write_fact_file`).
- [x] **Step 4:** Run the tool tests. Expected: PASS.
- [x] **Step 5: Write the structure tests, filled from today's tree:**
  - `test_file_size.py`: every `src/sextant/**/*.py` and every `extractor-jvm/src/main/java/**/*.java`. Over 800 must be in `HARD`, with a size at most the listed size. 501 to 800 must be in `TARGET`, with a size at most the listed size and the reason `"not yet split (structure refactor)"`. A listed file now under its band fails with "remove it from the list". There are 2 more tests: a file at 801 that is not listed fails, and a file at 500 passes.
  - `test_function_size.py`: the same ratchet over `function_code_lines`, at 100.
  - `test_inheritance.py`:
    - It imports every module and checks every class defined there. Each direct base must be in `ALLOWED_BASES` (pydantic `BaseModel`, `typing.Protocol`, `enum.StrEnum`, `typing.NamedTuple`, `typing.TypedDict`, `yaml.SafeLoader`), or be a subclass of `BaseException`, or be in `SEALED` (`CallArgument`→`Part`→`Narrowed`, `TypeRef`→`_Eliminated`, `_ClaimBase` and its 4 claims). Otherwise it must be in `INHERITANCE_BREAKS`, which holds only `ingress/extract/python/structure.py::_Writer` → `BodyReader`.
    - A class whose base is another class of the same sealed hierarchy passes.
    - Java: every `extends` must be an ASM visitor class or `Exception`, from a source scan.
  - `test_monkeypatch_targets_are_definitions.py`: every `monkeypatch.setattr(<module>, "<name>", …)` in `tests/` must name an attribute that is DEFINED in `<module>` (its `__module__`, or an assignment in the module's source), not imported into it.
  - `test_every_module_imports_alone.py`: every `sextant.*` module imports in a fresh `python -c` subprocess. Batch the modules in a few processes, so the test stays under 60 s.
  - Widen `test_nested_walks_pass_their_reads.py` to scan every module under `application/resolve/` that defines a method taking the walk, instead of only `values._Walk`. It must still pass today.
  - `docs/ARCHITECTURE.md` gets a "Sealed hierarchies" section with the 3 hierarchies above. `GUIDELINES.md` §8 gets one line: "Size: at most 800 code lines per file (500 target) and 100 per function; `tests/architecture/test_file_size.py` and `test_function_size.py` enforce it."
- [x] **Step 6:** Prove the tests can fail, then revert each change:
  - add 900 code lines to a scratch file under `src/`: `test_file_size` FAILS;
  - add a `class X(dict)`: `test_inheritance` FAILS;
  - patch an imported name in a test: `test_monkeypatch_targets` FAILS.
- [x] **Step 7:** Run the full suite and lint. The baseline counts must hold, plus the new tests. A monkeypatch that already patches an imported name today is a finding: fix its target, and list it in the report.
- [x] **Step 8:** Commit, then open PR 1 with base `fix/python-written-types`.

### Task 2: g1, the value walk (branch `refactor/structure-g1`, PR 2)

**Map:** `docs/research/structure-refactor/g1-resolver-walk.md`. Follow its "Proposed modules" and "Order". The target is a new package `application/resolve/value_walk/`, with `_Walk` as the core (memo, budget, depth, cycle guard) and a 6-method interface for its 12 collaborators.
- [x] **Step 1:** Run `test_nested_walks_pass_their_reads` (widened in Task 1). It must find the walk methods in their new modules at every step.
- [x] **Step 2:** One commit per collaborator, in the map's order. After each one, run `compare_moves.py <prev> HEAD --files src/sextant/application/resolve/values.py` (0 missing, every difference explained in the commit body), `repoint_guards.py`, and the per-commit gates.
- [x] **Step 3:** Take apart `value_index()` (428 code lines) into functions of at most 100 code lines each, in `index_build.py`. This is a rewire, so run `facts_diff.py` (byte-identical) and the pins on its commit.
- [x] **Step 4:** Names that cross modules lose their `_` (one commit). Update the function names in `docs/components/M04-resolver.md`, D00 and D02 where they appear.
- [x] **Step 5:** Update the ratchet lists: remove `values.py`, and add nothing new. Then run the group gates (19 pins and HA, with the HA time recorded). Open PR 2 with base `refactor/structure-tests`.

### Task 3: g3a, the body reader (branch `refactor/structure-g3a`, PR 3)

**Map:** `g3a-python-body-reader.md`. `BodyReader` becomes a core plus 17 collaborators (`awaits.py` is its own job). `structure._Writer(BodyReader)` becomes `Declarations` and `FunctionDeclarations`, which HOLD a reader.
- [x] Do the pure moves first, each with `compare_moves.py`.
- [x] Then the `_Writer` rewire. Its shared state (`rereading`, `compared`, `never_runs`, `read_once`) has one owner, which the map names. Check this commit with `facts_diff.py` (byte-identical over fixtures and the 13 Python pins).
- [x] Remove `structure.py::_Writer` from `INHERITANCE_BREAKS`, so the list is empty.
- [x] Retarget the 3 tests the map names. `_WIRE_TYPES` stays in `typing_rules.py`, because `pydantic.yml` names that file.
- [x] Update the ratchet lists, run the group gates, and open PR 3.

### Task 4: g2, fluent (branch `refactor/structure-g2`, PR 4)

**Map:** `g2-fluent.md`. `engines/fluent.py` becomes the package `engines/fluent/` (20 modules), and `supertype_derived.py` becomes a package (3 modules).
- [x] Do the pure moves with `compare_moves.py`. Retarget the `fluent._client_of` monkeypatch to its defining module.
- [x] Take apart `_derive_captured` (545 code lines) into functions of at most 100 code lines each: map steps 8b and 8c, then the rest. Check it with `facts_diff.py`, and then run `repoint_guards.py` and rewrite by hand the guard anchors whose indentation changed.
- [x] Update the ratchet lists, run the group gates, and open PR 4.

### Task 5: g6, the engines (branch `refactor/structure-g6`, PR 5)

**Map:** `g6-engines.md`. `config_join`, `combinator`, `scheduled_chain`, `single_call` and `annotation_driven` each become a package. The shared `resolve/agreed_config.py` holds only `config_values` and `agreed`, which are identical in two engines today. Check that they are identical with `compare_moves.py` before you merge them.
- [x] Take apart `single_call.run` (405 code lines) into a per-run core plus steps of at most 100 code lines, checked with `facts_diff.py`.
- [x] Retarget the monkeypatches in `test_call_engines.py` that the map names. Rename the 181 crossing names, with one commit per engine.
- [x] Update the ratchet lists, run the group gates, and open PR 5.

### Task 6: g5, the shapes (branch `refactor/structure-g5`, PR 6)

**Map:** `g5-shapes.md`. The 10-function recursion loop of `chains.py` moves as one unit to `chain_walk.py`. `chains._rootless_walk` and `chains._walk_back` stay in `chains.py`, because tests patch them.
- [x] Split the `MountReader` and `ModelNames` classes, and make `_hole_at` and `_placed` module functions. These are rewires, so check them with `facts_diff.py`.
- [x] Retarget the 4 monkeypatches the map names, and re-point the 108 guard anchors.
- [x] Update the ratchet lists, run the group gates, and open PR 6.

### Task 7: g7, the resolve passes (branch `refactor/structure-g7`, PR 7)

**Map:** `g7-resolve-passes.md`. It was drafted from definitions only.
- [x] **Step 1:** Before you move anything, read the call edges between the map's jobs in the 6 files, and correct the map in place (commit it). Check the `beans.py` recipe code for an import cycle.
- [x] **Step 2:** Do the moves with `compare_moves.py`. `_presence_verdicts` (269 code lines) moves whole, and stays listed in `test_function_size`.
- [x] **Step 3:** Update the ratchet lists, run the group gates, and open PR 7.

### Task 8: g3b, the libraries (branch `refactor/structure-g3b`, PR 8)

**Map:** `g3b-python-libraries.md`. A small `Libraries` core keeps the `_inside` and `_recording` flags. No collaborator keeps a copy of them; each one reads them through the core.
- [x] Do the moves with `compare_moves.py`. Run `facts_diff.py` on the commits that touch the flags.
- [x] Update the ratchet lists, run the group gates, and open PR 8.

### Task 9: g4, the outer layers (branch `refactor/structure-g4`, PR 9)

**Map:** `g4-outer-layers.md`. `render/document.py`, `yaml_source.py`, `duckdb/workspace.py` and `api.py` are split, and `api.py` becomes the package `sextant/api/`.
- [x] The public `sextant.api` names stay importable, and so do the names `cli/app.py` uses (`_analyze`, `_render`, `_export`, `_enrich`: make them public and update `cli/app.py`).
- [x] Retarget the `monkeypatch.setattr(api, …)` calls to the defining modules.
- [x] The `Workspace` port's interface does not change.
- [x] Rendering is checked by a byte-identical `render` output on the fixtures and the pins, through the existing `field_check.py` document checks.
- [x] Update the ratchet lists, run the group gates, and open PR 9.

### Task 10: The files between 500 and 800 that no group covers (branch `refactor/structure-rest`, PR 10)

- [x] Run `code_lines.py --over 500 src/sextant`. For each file still listed in `TARGET`, either split it by the rules (with its map written into `docs/research/structure-refactor/rest.md` first), or write its reason in `TARGET`. A reason is accepted only if it names why one job needs more than 500 code lines.
- [x] Update the ratchet lists, run the group gates, and open PR 10.

As built: no such file was left after the groups, so this task had no work and no pull request.

### Task 11: g8, the detectors and the JVM extractor (branch `refactor/structure-g8`, PR 11)

**Map:** `g8-detectors-jvm.md`.
- [x] **The Maven and Gradle detectors:** plain function moves (they hold no state). `GradleDetector._invoke` and `_run_once` stay on the class, because tests patch them.
- [x] **Java:** split `MethodFlow.java` into 8 classes and `ClassScanner.java` into 6. After each commit:
  - rebuild the jar with JDK 21 (see `scripts/` and the memory note "Build fixtures with JDK 21");
  - check that the extractor's output on every JVM fixture is byte-identical to the output before Task 11;
  - update `AttributeLedgerTest`'s file list and the 2 tokens in `AttributeLedger.java`.
- [x] Update the ratchet lists (the Java entries), run the group gates (the 6 JVM pins), and open PR 11.

### Task 12: Close the ratchet

- [x] `HARD` is empty. `TARGET` holds only files with a written reason. `INHERITANCE_BREAKS` is empty. `FUNCTIONS` lists only the functions this plan did not take apart (they are a later item).
- [x] Rewrite the "Measured" table in the design with the final counts.
- [x] A final whole-stack review on the most capable model: `fix/python-written-types..refactor/structure-g8`.
