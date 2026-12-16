# Structure refactor of the production code

**Status:** the user ruled the open decisions on 2026-12-09 (below); the plan is the approval point. Branch `refactor/structure`, worktree
`.worktrees/structure`, from the head of `fix/python-written-types` (a8691365).

## Intent

The user, 2026-12-08/09: "One file grew by 1200 lines is just bad smell", "8000 and 3000 lines of code for
a single file? How's that good design?", "A code file that's longer than 500-800 lines of code, that's
bad smell". "Make the structure better and cleaner first before [we] talk about next steps. And create
test cases afterwards that enforce the structure so that you don't break them again."

GUIDELINES §8 already says it: "Single responsibility. If a unit needs 'and' to describe its purpose,
split it." and "Composition over inheritance … only for framework integration, sealed type hierarchies,
or exception hierarchies". "Architecture rules are enforceable … An untested rule is already being
violated." The code breaks the first two, and no test enforces them.

## What the user decided (2026-12-09)

- **Limit:** at most 800 code lines per file (hard), 500 is the target. A code line holds code. Blank
  lines, comments and docstrings do not count.
- **Test first, as a ratchet:** the structure test is written before the splitting. Today's oversized
  files are listed with today's size, and a listed size can only go down. A split removes the file from
  the list. At the end the list is empty.
- **Scope:** all production code, which is `src/sextant` (190 Python files) and the JVM extractor's
  `extractor-jvm/src/main/java`. `tests/` and `scripts/` come later as their own item.

## Measured (2026-12-09, `fix/python-written-types` a8691365)

| | Count | At the close (2026-12-15) |
|---|---|---|
| Python files over 500 code lines | 33 of 190. 22 of them are over 800. | 0 of 416. 10 are between 451 and 500. |
| The largest | values.py 5,528, fluent.py 4,070, calls.py ~2,860, render/document.py 2,233, shapes/chains.py 2,059, yaml_source.py 1,959, libraries.py 1,882, duckdb/workspace.py 1,715, config_join.py 1,630, combinator.py 1,478, mounts.py 1,459, api.py 1,294 | engines/derived_resource.py 499, python/imports.py 498, yaml_source.py 486, values/index_tables.py 483, config_join/catalog_words.py 478, dispatch_hops.py 477 |
| Classes over 500 lines | 12: `_Walk` 5,326, `BodyReader` ~2,400, `Libraries` 1,494, `MavenDetector` 1,338, `MountReader` 1,054, … | 4: `YamlCatalogSource` 686, `ToolExecutor` 531, `Walk` 519, `Windows` 508. These are physical lines, docstrings included, as in the first count. |
| Functions over 100 lines | 79 by physical lines; by code lines 37 over 100 and 3 over 300: fluent `_derive_captured` 545, `value_index()` 428, `single_call.run` 405 (the earlier "five over 300" counted physical lines) | 88 by physical lines; by code lines 34 over 100 and 0 over 300. The largest: `presence_verdicts` 269, fluent `run` 258, combinator `validate_matches` 250. With Java's one they are the 35 of `FUNCTIONS` (OI-618) |
| Java | `MethodFlow.java` ~1,013 and `ClassScanner.java` ~808 code lines | 30 files, 0 over 500. The largest: `Main.java` 381, `FlowGraph.java` 312. `MethodFlow.java` is 48 and `ClassScanner.java` 120. One method is over 100 code lines, as at the start: `visitMethod` 160 |
| Inheritance | 97 classes have a base. 92 are allowed kinds: pydantic `BaseModel`, `Protocol` ports, `StrEnum`, `NamedTuple`, `TypedDict`, `yaml.SafeLoader`, and exceptions. Not allowed, or not decided: `_Writer(BodyReader)` (implementation inheritance), `_ClaimBase` ×4, `Part(CallArgument)`, `Narrowed(Part)`, `_Eliminated(TypeRef)` | 106 classes have a base: 99 of an allowed kind and 7 in the three sealed hierarchies. `INHERITANCE_BREAKS` is empty |
| Private names that cross modules | 97 names in 155 places (counted at the close, on a8691365) | 19 names in 57 places, the list of `test_crossing_names_are_public.py`. SEXTANT-603 empties it |

The last column is the head of `refactor/structure-close`, counted as the first one was: files and
functions by `scripts/code_lines.py` and the lists of the structure tests, classes and physical lines
by an AST count that gives 12, 79 and 97 again on a8691365. `HARD` and `TARGET` are empty.

## Approaches

1. **Composition (chosen).** A big class becomes a small **core**: the one object that keeps the state
   whose scope matters (memo, budget, depth, cycle guard, per-file flags). Around it are
   **collaborators**, each with one job. Each collaborator holds the core, and calls go through the
   core's small, named interface. A module of plain functions stays a module of functions, cut by job.
   This follows GUIDELINES §8. It costs more files and some calls that go through the core.
2. **Functions that take the big object as their first argument.** It is the same cut with fewer types.
   But every module reaches into the object's private state, so no boundary is enforced. Rejected.
3. **Mixins.** GUIDELINES §8 forbids them. Rejected.

## The design

### The rules every split follows

- **One job per module and per class.** Each one is described in one sentence with no "and".
- **Composition** as in approach 1. No new base class except the allowed kinds.
- **The import contracts stay kept:** cli → api → outer groups → application → domain, and outer groups
  never import one another. A new module stays in the package of its code. A big module becomes a
  package of the same name (for example `engines/fluent/`), so callers' imports stay valid through
  `__init__.py`.
- **State keeps its exact scope.** A per-walk memo stays per walk, and a per-index memo stays per index.
- **Public names where names cross modules.** A name that another module imports loses its leading `_`.
- **Each new file:** at most 500 code lines (target). The hard limit is 800, and only with a reason.

### How every step is checked

1. **Pure moves.** A script (`scripts/compare_moves.py`, written first) compares every function and class
   of the old file with its new place, after it normalises the mechanical rewrite (`self.x(…)` becomes
   `self._core.x(…)`, a method becomes a function). Every difference must be explained in the commit.
2. **Rewires that are not pure moves.** Examples: `_Writer(BodyReader)` to composition, the class splits
   of `MountReader` and `ModelNames`, and functions taken out of the five functions over 300 code lines.
   These are checked by a **facts diff**: the scanner's facts for every test fixture and every pinned
   corpus must be byte-identical before and after.
3. **Every step:** full suite, lint (ruff, mypy, import contracts), and `scripts/guard_check.py` with its
   anchors re-pointed. A helper that finds an anchor by name, not by path, is written first.
4. **At each group's end:** all 13 Python pins and all 6 JVM pins on a frozen copy (rows identical), and
   the HA memory gate (peak footprint at most 9.91 GB).
5. **Java:** the jar is rebuilt with JDK 21, and the extractor's output on the JVM fixtures is
   byte-identical before and after.

### The structure tests (written first, task 1)

- `tests/architecture/test_file_size.py`. No production file (Python or Java) is over 800 code lines.
  Files over 500 are listed by name with their size, and the size can only go down. A new file over 500
  fails. The counter is `scripts/code_lines.py`, shared by the test and by people.
- `tests/architecture/test_inheritance.py`. Every class with a base must have an allowed base, from an
  explicit list: the framework bases above, exceptions, `Protocol`, and named sealed hierarchies.
  Each sealed hierarchy is also written in docs/ARCHITECTURE.md (GUIDELINES §8). Today's breaks are
  listed and can only go away.
- `tests/architecture/test_nested_walks_pass_their_reads.py` is widened first, so that it finds walk code
  in every module of the value walk, not only as `values._Walk`. Otherwise the split would make it pass
  without checking anything.
- The existing import contracts stay as they are.

### The groups (detail: one map per group in `docs/research/structure-refactor/`)

| Group | Files | New modules | Largest after | Special risk |
|---|---|---|---|---|
| g1 value walk | values.py, value_index.py, written_types.py | 23, in `resolve/value_walk/` | ~490 (`value_index()` alone 428) | core `_Walk` keeps memo, budget, depth and cycle guard, with a 6-method interface and 12 collaborators; 99 guard anchors |
| g2 fluent | engines/fluent.py, supertype_derived.py | 23 (two packages) | ~645 → ~430 after `_derive_captured` is taken apart | 70 guard edits; a test monkeypatch target |
| g3a body reader | calls.py, structure.py, typing_rules.py (+ R2's modules) | 25 | ~335 | `_Writer(BodyReader)` rewire of a ~2,400-line class with 13 jobs in one call loop; checked by the facts diff |
| g3b libraries | libraries.py, imports.py, project.py, detect/python.py | 12 | ~440 | `_inside`/`_recording` flags stay on one core |
| g4 outer layers | render/document.py, yaml_source.py, duckdb/workspace.py, api.py | 45 (`api.py` becomes package `sextant/api/`) | ~430 | tests monkeypatch `api` private names; ~63 guard anchors; the Workspace port's interface does not change |
| g5 shapes | chains, mounts, client_base, arguments, expansion, model_fields | 31 | ~425 | a 10-function recursion loop moves as one; 108 guard anchors |
| g6 engines | config_join, combinator, scheduled_chain, single_call, annotation_driven | 37 (+ shared `resolve/agreed_config.py` for code that is identical in two engines today) | ~490 (`run` alone 405) | 92 guard edits; 181 private names cross modules |
| g7 resolve passes | bean_conditions, request_requirements, receiver_binding, dispatch_registrations, path_prefix, beans | 18 | ~330 | map drafted from definitions only: a deeper pass on call edges before its plan step |
| g8 detectors + JVM | detect/maven.py, detect/gradle.py, MethodFlow.java, ClassScanner.java | 22 | ~300 | Java output byte-identical; `AttributeLedgerTest` reads the Java sources as text |

In all, about 236 new modules. The files between 500 and 800 code lines are in the same groups.

### Order

1. Tooling and tests: `scripts/code_lines.py`, `scripts/compare_moves.py`, the guard-anchor helper, the
   two structure tests (ratchet), and the widened walk test.
2. g1 (value walk) and g3a (body reader) first. They are the largest, and the pending written-types work
   lands on them.
3. Then g2, g6, g5, g7, g3b, g4, g8. Each group is one series of commits, and the gates pass after each
   commit.
4. At the end the ratchet lists are empty, and every group's pins and the HA gate pass.

## Non-goals and anti-goals

- No behaviour change. Anti-goal: a split that changes a row, a fact or a rendered document.
- No new feature, no catalog change, no change to the fact or graph schema.
- `tests/` and `scripts/` are not in scope (the user's ruling). Their own item comes later.

## Constraints

- All pins identical, the HA footprint at most 9.91 GB, and the JVM output byte-identical.
- The pending written-types work (R3, R4, the `await` fix, the user's decisions 1–11) waits until the
  structure is done, as the user ruled.
- Never commit `.serena/`. Never a bare `git stash`.

## Principles check

- **What is it an instance of?** GUIDELINES §8 single responsibility and composition. The tests are §8
  "Architecture rules are enforceable". No new concept for the reader of the output: no fact, word, rule
  or reason. No row of docs/value-reading-scenarios.md changes, because no shape is read differently.
- **Removing the cause beats detecting it:** the identical code in two engines (`config_values`,
  `agreed`) becomes one module. Different behaviour is never merged.
- **Existing mechanism reused:** the import-linter contracts, `scripts/guard_check.py` (re-pointed, not
  replaced), `field_check.py` pins, and the architecture test folder.
- **Measured first:** the counts above come from `code_lines.py` on the real tree. The maps come from
  reading the code.

## Decided by the user (2026-12-09)

1. **Function size:** a ratchet at 100 code lines per function in the structure test. Today's functions
   over 100 are listed, their sizes only go down, and no new function is over 100. In this refactor only
   the functions over 300 code lines are taken apart (3: `_derive_captured`, `value_index()`,
   `single_call.run`), plus any function that keeps its file over 500. The others are their own item.
2. **Rewires:** yes. `_Writer(BodyReader)` goes to composition, `MountReader` and `ModelNames` are split,
   and the functions above are taken apart. Each step is checked by the byte-identical facts diff and
   the pins.
3. **Domain-model subclasses** (`Part`, `Narrowed`, `_Eliminated`, the `_ClaimBase` claims) are sealed
   hierarchies. They are recorded in docs/ARCHITECTURE.md and allowed by name in the inheritance test.
4. **Merge path:** stacked PRs. The written-types PR is open (#141), with its open items listed. The
   refactor is one PR per step, each stacked on the one before it. The open written-types items are
   fixed after the refactor, on the new structure.

## Calls I made after the builder check (correct any)

- **Tests that reach into moved code.** The builder edits only their imports, monkeypatch targets and
  source paths (for example `AttributeLedgerTest`), and nothing else in them. No re-export keeps an old
  private path alive, because a monkeypatch on a re-export does not reach the code: the test stays green
  and checks nothing.
- **Speed.** The user ruled on 2026-12-07: "I never set any time constraints, just memory limits." The
  HA time is recorded after g1 and after g3a, for information only. The gate is the 9.91 GB footprint.
- **500 to 800 code lines.** The test has two lists. The hard list (files over 800) only gets smaller and
  is empty at the end. The target list (files between 501 and 800) has a written reason per file and also
  only gets smaller. A new file over 500 fails.
- **`main` during the work:** the 33 files are not changed on `main` while the refactor runs.

## Left to the builder

- Exact module names inside each group (the maps propose them).
- The commit cut inside a group, as long as the gates pass after each commit.
