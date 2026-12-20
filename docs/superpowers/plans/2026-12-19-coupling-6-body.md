# Coupling, Part 6: The Python Body Reader Without a Circle — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A job of the Python body reader can be read, tested and changed without the other seventeen. Today the 18 modules of `ingress/extract/python/` named in `tests/architecture/test_import_circles.py` are one circle, because every job takes the whole `BodyReader`, and `BodyReader` builds every job.

**Architecture:** A leaf module, `reading.py`, holds `Reading`, the Protocol of the three entries of the recursion (`value`, `read`, `invoke`), and `FileState`, the record of what several jobs write or read (the facts, the counters, the context). Each job takes `FileState`, `Reading` where it recurses, and by name the jobs it uses. `BodyReader` builds the jobs from the bottom up and is the `Reading`. Three small moves remove the two circles that are left. Then `Expressions.value` and `Statements._statement` become tables from the node's type to the method that reads it.

**Tech Stack:** Python 3.12 floor (CI) and 3.14 (local), `typing.Protocol`, dataclasses, `ast`, pytest, mypy, import-linter, git.

**Spec:** `docs/superpowers/specs/2026-12-16-coupling-design.md` (approved by the user 2026-12-16), Part 6, "Performance", "The result for each addition" (row "A Python expression form"), "The parts as pull requests" (row 6: "the order in which facts are written"). Issue SEXTANT-603. Branch `refactor/coupling-6-body` from `main` cee4f6c3 (Part 5 #165, and #166–#168 merged).

## Global Constraints

- **Behaviour:** no fact, row or document changes. The facts of a file are written in the same order as today.
- **No job holds the whole reader.** After Task 3 no module of the 18 imports `body_reader`, and none takes `BodyReader`.
- **What is replaced during a read stays in `FileState`.** `Declarations.module` replaces the hierarchy, the local classes and the declared types, and `Guards` sets `rereading`. A job reads them from `FileState` each time and never keeps a copy.
- **No new pass over a tree, and no work per node.** The tables are module constants, built once at import.
- **Vocabulary:** no fact, catalog word, reason or row is added. `tests/architecture/vocabulary.yml` does not change.
- **Sizes:** a file at most 500 code lines, a function at most 100 unless listed, at most 8 parameters unless listed (`self` not counted). The lists only get shorter.
- **Tests:** a test changes only where it names a moved method or builds a job. No assertion changes, except in the ratchets this plan names.
- **History stays:** nothing under `docs/superpowers/` or `docs/research/`, and no past entry of `CHANGELOG.md`, is rewritten.
- **Gates per commit:** `tests/ingress/extract/python`, all of `tests/architecture`, `scripts/check.sh --lint`, and `scripts/facts_diff.py OLD_SRC NEW_SRC` on the fixtures (0 differ). OLD_SRC is `git archive cee4f6c3 src` in the scratchpad, with the JVM jar copied in.
- **Gates per task:** also `facts_diff.py` on `py-healthchecks`, `py-redash`, `py-mealie` and `py-zulip`, and a cold analysis of `py-zulip` under `/usr/bin/time -l`: instructions retired and peak footprint at most 5% above the branch's start. A higher number stops the task until the cause is found.
- **Gates at the end of the part:** Task 5. Home Assistant: peak footprint at most 9.91 GB, instructions at most 5% above Part 5 (25,096,086,164,631; peak 9,363,054,464 B). If it is over, measure `main` cee4f6c3 first: #166–#168 merged after that number.
- **Environment:** `JAVA_HOME=/opt/homebrew/opt/openjdk@21` with its `bin` first in PATH, `PATH=<main checkout>/.venv/bin:$PATH`, and `PYTHONPATH=<worktree>/src` (the commit hook needs it). Nobody installs into the shared `.venv`.
- **Disk:** the worktree, the ledger, the briefs and every temporary file are in the session's scratchpad. No superpowers `sdd-workspace`, `task-brief`, `task-start`, `task-done` or `review-package` script runs (they write under the repository). Each agent has its own `--basetemp`. A task deletes its temporary files when it is complete.
- **Git:** never a bare `git stash`. Never commit `.serena/` or `.superpowers/`. Commits end with `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`.

## Principles check

- **Instance of:** GUIDELINES §8: single responsibility, composition, "dependencies flow inward", "extension points are explicit interfaces", "architecture rules are enforceable". The same pattern as Part 5 (`Walking`, the parts by name).
- **Existing mechanisms reused:** the leaf Protocol of Part 5; `scripts/import_graph.py` and the ratchets `test_import_circles.py`, `test_parameter_count.py`, `test_function_size.py`; `facts_diff.py`, `field_check.py`.
- **Removing the cause beats detecting it:** a job that takes only the jobs it uses cannot reach the others, so no test has to look for such a reach.
- **Looked up:** internal structure, no code shape read differently → docs/value-reading-scenarios.md "Find it by role": searched "A value comes through a helper, a return, a field, a branch" and the other rows: no row changes, and the file names no module of this part.
- **New concepts (GUIDELINES §8.9):** none that a reader of the output sees. `Reading`, `FileState`, `ExpressionJobs` and `StatementJobs` are names in code.
- **Measured first (cee4f6c3):**
  - Every job takes `BodyReader` (an import under `TYPE_CHECKING`), and `BodyReader` imports every job: that is the circle of 18.
  - What each job asks of another, through `self._reader` (aliases counted): `module_types` and `written_returns` ask nothing of a job. `names` → `module_types`, `returns`, and `callees.on_value` (in `attribute_read`, `parameter_read`). `callees` → `names` (10 methods), `returns`, `module_types`. `awaits` → `callees`, `names`, `returns`. `protocols` → `awaits`, `callees`, `names`. `stores` → `names`, `protocols`. `containers` → `module_types`, `names`, `protocols`, `stores`. `guards` → `names`. `call_sites` → `callees`, `names`, `protocols`, `returns`, `stores`, `expressions.format`. `branches` → `protocols`, `stores`. `body_imports` → `stores`, `declarations.symbol`. `function_bodies` → `names`, `protocols`, `stores`, `declarations.symbol`, `declarations.functions.signature`. `function_declarations` → `bodies` (6 methods), `calls.apply`, `calls.decorators`, `module_types`, `stores`, `declarations.symbol`. `declarations` → `bodies`, `calls`, `module_types`, `protocols`, `stores`, and it builds `FunctionDeclarations`. `expressions` → 10 jobs. `statements` → 10 jobs and `declarations.functions`. Each also calls `expressions.value`, `statements.read` or `calls.invoke`; `hierarchy` and `narrowing` are held by the reader.
  - Without `value`, `read` and `invoke`, two circles are left, as the design measured: `callees ↔ names`, and `call_sites`, `declarations`, `expressions`, `function_bodies`, `function_declarations`.
  - `FunctionDeclarations.signature` reads no state of its own. `Names.attribute_read` and `Names.parameter_read` are the only places where `names` asks `callees`.
  - No guard of `scripts/guard_check.py` anchors in these modules. No test imports one of the moved methods.

## Review Focus

1. **The order of the facts.** A table that tries the cases of one node type in another order than the chain writes calls in another order, or writes a call the chain did not reach. Test: Task 4, step 1 (the order test), and `facts_diff` on every fixture and pin.
2. **A node the code builds itself.** `isinstance` matched a subclass; a table keyed by `type(node)` does not. The reader builds nodes (`list(x)` read as `[*x]`, `x += v` as `x = x + v`, `type X = v` as `X = v`, `_as_load`). Test: Task 4, step 1.
3. **A job that keeps what a read replaces.** The hierarchy is replaced by `Declarations.module`; a job that took it by name would look classes up in an empty hierarchy. Test: the tests that Task 3, step 1 finds.
4. **The flag `rereading`.** It is set by `Guards` and read by the methods that move to `Callees`. A copy taken at construction is always false, and a guard's test read again would write its calls twice. Test: `tests/ingress/extract/python/test_libraries.py::test_a_library_attribute_read_in_an_if_test_is_written_once` stays green in Tasks 2 and 3.
5. **Several readings of one file.** `file_facts` builds a new reader up to `limit` times. Each reading must start from a new `FileState`. Test: Task 1, step 1.

---

### Task 1: `Reading` and `FileState`

**Files:**
- Create: `src/sextant/ingress/extract/python/reading.py`, `tests/ingress/extract/python/test_reading.py`
- Modify: `body_reader.py`, `structure.py`, `declarations.py`, and the 17 jobs (shared state only)

**Interfaces:**
- Produces: `Reading(Protocol)` with `value(self, node: ast.expr, scope: Scope) -> CallArgument`, `read(self, body: Iterable[ast.stmt], scope: Scope) -> None`, and `invoke(self, callee: Callee, arguments: list[CallArgument], scope: Scope, *, unpacked: bool = False, types: list[TypeRef | None] | None = None) -> CallArgument` (copied from `Expressions.value`, `Statements.read`, `CallSites.invoke`).
- Produces: `FileState` — `@dataclass(slots=True)`, `context: FileContext` and, with the comments that `BodyReader.__init__` has today, `facts`, `methods`, `lists`, `read_once`, `never_runs`, `compared`, `rereading`, `own_returns`, `own_fields`, `local_classes`, `hierarchy: Hierarchy` (`field(init=False)`, set by `BodyReader`), and the counters. Methods: `body(caller: str) -> Body`, `full(descriptor: str) -> str` (moved from `BodyReader`), and `symbol(...)` with the signature of `Declarations.symbol` today (moved).
- `reading.py` imports only `domain.facts`, `frames`, `calls`, `class_hierarchy`: no job.
- `BodyReader.state: FileState`. `BodyReader` keeps its jobs as attributes and gets `value`, `read`, `invoke`, each one line to the job.

- [ ] **Step 1: Write the failing tests** in `test_reading.py`, with a `FileContext("app/m", False, index, "p ", "d")` whose index is built as `test_libraries.py` builds one near line 1249:
  - `test_a_method_has_one_set_of_counters`: `state.body("m") is state.body("m")`, and `state.body("n") is not state.body("m")`.
  - `test_a_symbol_is_written_with_its_whole_name`: `state.symbol("app/m#C#", ConstructKind.CLASS, "app/m#", 1, 2)` appends one `SymbolFact` with `symbol == "p app/m#C#"`, `enclosing == "p app/m#"`, `document_id == "d"`.
  - `test_each_reading_has_its_own_state`: two `BodyReader(context, set(), None)` have different `state` and different `state.facts`.
- [ ] **Step 2:** Run them. Expected: FAIL (no module `reading`).
- [ ] **Step 3:** Write `reading.py`. `BodyReader` builds `self.state` and sets `self.state.hierarchy` where it sets `self.hierarchy` today. In each job, `__init__` keeps `self._state = reader.state`, and every read of shared state is `self._state.<name>` (`facts`, `context`, `methods`, `lists`, `read_once`, `never_runs`, `compared`, `rereading`, `own_returns`, `own_fields`, `local_classes`, `hierarchy`, `body`, `full`). `Declarations.symbol` goes; its callers (`body_imports`, `function_bodies`, `function_declarations`, `declarations`) call `self._state.symbol`. `structure.py` reads `reader.state.facts`. Jobs still take the reader here.
- [ ] **Step 4:** Run the gates per commit. Expected: PASS, 0 differ. The circle is unchanged.
- [ ] **Step 5:** Commit `refactor(python): Reading and FileState hold the shared state of one reading`.

### Task 2: The three moves

**Files:**
- Create: `src/sextant/ingress/extract/python/signatures.py`
- Modify: `names.py`, `callees.py`, `expressions.py`, `call_sites.py`, `function_declarations.py`, `function_bodies.py`, `declarations.py`, `statements.py`, `body_reader.py`

**Interfaces:**
- `Names.attribute_read` and `Names.parameter_read` → `Callees.attribute_read`, `Callees.parameter_read`, unchanged. Callers: `callees.py` itself, `expressions.py` (`self._reader.callees...`).
- `Expressions.format` → `CallSites.format`, unchanged. It reads its arguments with `self._reader.expressions.value` until Task 3 and with `Reading.value` after; `_FORMAT` and `_HOLE` go with it where `format` alone uses them (`_concat` keeps `_HOLE`).
- `FunctionDeclarations.signature` → `signatures.signature(node, types, *, skip_first, values=None) -> Signature`, a module function, unchanged. `_wire_signature` stays.
- `Declarations.functions` goes. `BodyReader.functions = FunctionDeclarations(self)`; `statements.py` calls `self._reader.functions.function`.

- [ ] **Step 1: The check first.** Copy the measure of the uses between jobs to the scratchpad (`deps.py`: `self._reader.<job>.<method>` and the aliases `reader = self._reader`, `names = self._reader.names`; `value`, `read`, `invoke` left out). Run it. Expected: the two circles of the Principles check.
- [ ] **Step 2:** Move the four methods and the job. `callees.py` stays under 500 code lines.
- [ ] **Step 3:** Run `deps.py` again. Expected: no circle. Then the gates per commit. Expected: PASS, 0 differ.
- [ ] **Step 4:** Commit `refactor(python): three moves leave the jobs of the body reader without a circle`.

### Task 3: Each job takes what it uses, and no job imports the reader

**Files:**
- Modify: the 17 jobs, `body_reader.py`, `tests/architecture/test_import_circles.py`

**Interfaces (each constructor; `state: FileState`, `reading: Reading`):**
- `ModuleTypes(state, rebound, module_types)`, `WrittenReturns(state)`, `Names(state, module_types, returns)`, `Callees(state, reading, names, returns, module_types)`, `Awaits(state, reading, callees, names, returns)`, `Protocols(reading, awaits, callees, names)`, `Stores(state, reading, names, protocols)`, `Containers(state, reading, module_types, names, protocols, stores)`, `Guards(state, reading, names)`, `CallSites(state, reading, callees, names, protocols, returns, stores)`, `Branches(reading, protocols, stores)`, `BodyImports(state, stores)`, `FunctionBodies(state, reading, names, protocols, stores)`, `FunctionDeclarations(state, bodies, calls, module_types, stores)`, `Declarations(state, reading, bodies, calls, module_types, protocols, stores)`.
- `Expressions(state, jobs: ExpressionJobs)`; `ExpressionJobs` is a frozen dataclass in `expressions.py` with `awaits`, `bodies`, `calls`, `containers`, `guards`, `names`, `narrowing`, `protocols`, `returns`, `stores`.
- `Statements(state, reading, jobs: StatementJobs)`; `StatementJobs` is a frozen dataclass in `statements.py` with `bodies`, `branches`, `callees`, `declarations`, `functions`, `guards`, `imports`, `narrowing`, `protocols`, `stores`.
- `Narrowing(names.targets, names.is_self, lambda symbol: state.hierarchy.order(symbol))`.
- `BodyReader.__init__` builds them in the order above, passing itself as `reading`, and sets `state.hierarchy = Hierarchy(declarations.shape_or_none)` once `declarations` exists. A use the measure missed goes in by name where the job stays at 8 parameters or fewer; else it stops the task.

- [ ] **Step 1: Find the guard of the hierarchy.** For a moment, make `Declarations.module` leave `state.hierarchy` as `BodyReader` built it, run `tests/ingress/extract/python`, and write in the ledger the tests that fail. Undo it. Expected: at least one fails (a member found through a parent class, for example in `test_generics.py`). If none fails, stop: the guard of Review Focus 3 must be written first.
- [ ] **Step 2: Write the failing test.** In `test_import_circles.py`, `CIRCLES` becomes `[]`. Run it. Expected: FAIL (the circle of 18).
- [ ] **Step 3:** Change the constructors and the uses (`self._reader.names.targets` → `self._names.targets`, `self._reader.expressions.value` → `self._reading.value`, `self._reader.statements.read` → `self._reading.read`, `self._reader.calls.invoke` → `self._reading.invoke` where the job does not hold `calls`). Remove every `TYPE_CHECKING` import of `body_reader`. One commit for the jobs up to `BodyImports` in the order above, one for the rest.
- [ ] **Step 4:** Run the gates per task. Expected: PASS, `CIRCLES == []`, `test_parameter_count.py` green with no new entry, 0 differ, `py-zulip` within 5%.
- [ ] **Step 5:** Commits `refactor(python): the lower jobs take what they use` and `refactor(python): no job of the body reader holds the reader`.

### Task 4: An expression form and a statement form are one method and one line

**Files:**
- Modify: `expressions.py`, `statements.py`, `tests/architecture/test_function_size.py`
- Test: `tests/ingress/extract/python/test_reading.py`

**Interfaces:**
- `_READS: dict[type[ast.expr], Callable[[Expressions, Any, Scope], CallArgument]]`, a module constant after the class. `Expressions.value` keeps the `read_once` check, then `reader = _READS.get(type(node))` and calls it; a type not in the table reads its child expressions and is `UNKNOWN`, as the end of the chain does today.
- One method per node type, each holding the cases of its type in the order of today's chain, and falling to the child read where today's chain falls through: `Call` (`list(x)`, then `calls.call`), `BinOp` (`+` only), `UnaryOp` (`-<int>` only), `Name`, `Attribute` (self field, `attribute_read`, dotted, the typed field), `Compare` (left an attribute only), and one each for `Constant`, `JoinedStr`, `List`/`Tuple`, `Dict`/`Set`, `Lambda`, `IfExp`, `BoolOp`, `Await`, `Yield`, `NamedExpr`, the four comprehensions, `Subscript`. `Name` and `Attribute` share one helper for the dotted case.
- `_STATEMENTS: dict[type[ast.stmt], Callable[[Statements, Any, Scope], None]]` likewise. `_statement` keeps the `type X = v` rewrite and `flow.statement()`, then dispatches; a type not in the table does nothing, as today.

- [ ] **Step 1: Write the failing tests.**
  - In `test_function_size.py`, remove `Expressions.value` (176) and `Statements._statement` (158) from `FUNCTIONS`.
  - In `test_reading.py`, `test_the_facts_of_every_form_keep_their_order`: one file that uses each form of both tables, the rebuilt ones included (`list(x)`, `x[f()] += g()`, `type X = f()`, `del x[0]`, `with a() as b:`, `match`, `assert`), read with `file_facts`; the facts equal a list frozen from `main` cee4f6c3 in `tests/ingress/extract/python/expected/every_form.json` (written once from `main` with `model_dump(mode="json")`).
- [ ] **Step 2:** Run them. Expected: the size test FAILS (two functions over 100, not listed); the order test PASSES and must stay green.
- [ ] **Step 3:** Write the tables, one commit for each file.
- [ ] **Step 4:** Run the gates per task. Expected: PASS, 0 differ, `py-zulip` within 5% (a table lookup costs no more than the chain).
- [ ] **Step 5:** Commits `refactor(python): an expression form is one method and one line of a table` and `refactor(python): a statement form is one method and one line of a table`.

### Task 5: The end of the part

- [ ] **Step 1:** Documents: `docs/components/M03-scanner.md` ("Calls, values and returns in every body": `Reading`, `FileState`, the jobs by name, the tables), the docstrings of `body_reader.py` and `narrowing.py`, and every comment that names a moved method (`BodyReader.never_runs` → `FileState.never_runs`, `FunctionBodies.read_function` stays). `CHANGELOG.md`, under Changed: part 6.
- [ ] **Step 2:** One review of the whole branch by a fresh reviewer on the most capable model, started before the long gates, with this plan's Review Focus. Fixes.
- [ ] **Step 3:** The full suite, one time. Expected: no failure, about 16 minutes, hard limit 75. Then `tests/ingress/extract/python` and `tests/architecture` on Python 3.12 (a scratch uv venv).
- [ ] **Step 4:** `facts_diff.py` between `main` and the branch on the fixtures and the 12 Python pins, then on Home Assistant with `--jobs 1`, and `field_check.py` on the 19 pins. Expected: 0 differ, 19 `ok`.
- [ ] **Step 5:** Home Assistant, cold, on a `cp -cR` clone in the scratchpad with `.sextant` deleted. Memory at most 9.91 GB, instructions at most 5% above Part 5.
- [ ] **Step 6:** Count again, and put before and after in the pull request: the circle of 18 → none; jobs that hold the whole reader 17 → 0; functions over 100 lines in these modules (`Expressions.value` 176, `Statements._statement` 158 → off the list); the `isinstance` chain of `value` (about 25 tests) → one table.
- [ ] **Step 7:** The pull request `refactor: the Python body reader without a circle (SEXTANT-603, part 6 of 8)` against `main`. Merging is the user's decision. Delete every temporary file; the worktree goes when the pull request merges.

## Calls I made (correct any)

1. **`callees ↔ names` opens by moving `attribute_read` and `parameter_read` to `Callees`, not `Names.local`.** `callees` uses ten methods of `Names`, so moving `local` leaves the circle. `names` asks `callees` only in those two methods, and each builds a call on a value, which is the job of `Callees`. The design leaves "which small method goes where" to the builder.
2. **`FunctionBodies.write_return` and `.read_lambda` stay.** The big circle opens without them: `signature` reads no state, so it becomes a function of a leaf module, and `function_bodies` no longer needs `declarations`. Fewer moves than the design names.
3. **`Declarations.symbol` moves to `FileState`.** It writes one fact from the shared state alone, and a free function would take 9 parameters.
4. **The shared state is a record beside `Reading`, not entries of it.** The design gives `Reading` three entries; the facts, the counters and the context are data that several jobs write, not a recursion.
5. **`ExpressionJobs` and `StatementJobs`.** The two dispatchers use ten jobs each. With the state that is 11 and 12 parameters, over the limit of 8, so each takes its jobs as one named record, defined in its own module.
6. **The hierarchy lives in `FileState`**, because `Declarations.module` replaces it during a read.
7. **The order test freezes the facts of `main` in a file.** `facts_diff` checks the fixtures; this test checks every form, the rebuilt nodes included, in the per-commit gate.

## What this plan does not do

- Part 7 (tables) and Part 8 (report and sections).
- `Callees.callee` (130 lines) and `PythonScanner.scan` (217) stay on the size list (OI-618).
- No other module of `ingress/extract/python/` changes, apart from `structure.py`.
