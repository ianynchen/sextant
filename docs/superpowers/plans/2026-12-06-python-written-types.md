# Python: follow what the code writes — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Where Python code writes a type or a value and its assignments and calls connect it, Sextant follows it and gives the true row (audit A3-A15, B1; OI-590, OI-591, OI-594, OI-595, OI-596).

**Architecture:** First the facts the scanner writes (one schema bump, 28 -> 29): per-arm tests (D1), the `attribute` key (D2), `TYPE_OF` kept (A11), the derived import root (D3), the test-file rule. Then the engines take a set of owners (B1). Then the value walk and binding read the new facts and the written types. Then the per-object fixes, the pins and the documents.

**Tech Stack:** Python 3.12+ (`ast` scanner), DuckDB workspace, pytest, uv; JVM extractor unchanged.

**Spec:** `docs/superpowers/specs/2026-12-03-python-written-types-design.md` (approved 2026-12-06). Research with file:line, examples and counts: `docs/superpowers/research/2026-12-03-written-types-research-{G1a,G1b,G2-G3,G4}.md` — each task names its section; read it before the task.

## Global Constraints

- New concepts allowed: ONLY `guards` on a `merge` candidate (D1), `attribute` on an `unresolved` argument (D2), the derived import root (D3). Anything else new: STOP and report.
- Written types are used for the OWNER of a call; VALUES (URLs, names, paths) keep their existing rules, except A9 (per-arm reading applies to values and owners).
- A wrong `resolved` row is a lie; a lost true row is also false. An open path stays open (`partial`, `inexact`, `escapes`, `external`).
- Rule 1: the unit is the path, never the cross product. Rule 4: no model of a library method's body (written signatures only).
- `FACT_SCHEMA_VERSION` goes from 28 to 29 once (`src/sextant/domain/version.py:378`, with its history line); every fact change of Tasks 1-4 is in that one version.
- Cost budget: on py-home-assistant, resolve time and peak memory each rise at most 15% over the baseline recorded in Task 1 Step 0; Tasks 6, 7, 11, 12 measure it; over budget: STOP and report.
- Timeboxes: full suite (`.venv/bin/python -m pytest tests -q -n 6 --dist loadfile -p no:cacheprovider`) about 8 min, kill at 20; py-home-assistant pin about 25-30 min, kill at 75; all pins about 90 min, kill at 180. Long runs in the background with a foreground wait loop; never end a turn while a job runs.
- Each task: failing test first (keep the RED output), code, `scripts/check.sh --lint`, full suite, commit with `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`. Never `git add .serena/`; never `git stash`. Every other test whose expectation changes is read, judged true, and named in the commit message.

## Review Focus

1. A guarded arm whose test is NOT decided (an undecided parameter, a settings value): both arms stay, each on its path, never one dropped — Task 7 test `test_an_undecided_or_keeps_both_arms`.
2. A class defining a method `m` AND a subclass overriding it, read as `r.m` on a local of the base type: the `field` must name the class whose `m` runs for that object, never a fixed one where the type is open — Task 2 test `test_a_member_read_names_the_defining_class`.
3. A module with BOTH full-path and short-name self-imports: today's root and a note, never a guessed prefix — Task 4 test `test_mixed_self_imports_keep_the_root`.
4. A `conftest.py` or `test_*.py` that a production file imports: read as production — Task 5 test `test_a_test_named_file_imported_by_production_is_read`.
5. Two owners on two paths of one call where one owner's catalog matches and the other's does not: one row (the matching owner) at `partial`, never a row for the non-matching owner — Task 6 test `test_two_owners_one_catalog_gives_one_partial_row`.

---

### Task 1: Per-arm tests in the facts (D1, A9 facts)

Research: G2-G3 §A9/A10 (1)-(3).

**Files:**
- Modify: `src/sextant/domain/facts.py` (`CallArgument`: optional `guards: list[CallGuard]` on a candidate of a `merge`; `CallGuard` is defined after `CallArgument` — use a forward reference and `model_rebuild`), `src/sextant/domain/version.py` (29, history line naming D1, D2, A11 of this plan), `src/sextant/ingress/extract/python/calls.py` (BoolOp `:2383-2390`, IfExp `:2369-2381`, `_join`/`_one_of` `:3328-3344`, the field/module write path, the return path), `docs/components/D00-fact-schema.md` (§5: the key, version 29)
- Test: `tests/ingress/extract/python/test_guards.py`

**Interfaces:**
- Produces: a `merge` `CallArgument` whose `candidates[i].guards` is the arm's guard list; a field or module write of such an expression is one `FieldWriteFact` per arm with `guards` = outer + arm guard; a `return` of it is one `MethodReturnFact` per arm with `guards`. Arm table: `a or b` -> `a` under `{test: a, holds: true}`, `b` under `{test: a, holds: false}`; `a and b` -> `a` under `a` false, `b` under `a` true; `x if c else y` -> `x` under `c` true, `y` under `c` false; a name set in both arms of an `if` -> each arm's value under that arm's test; chains nest. A merge with no test (try/except, loop join) has no `guards`.

- [ ] **Step 0: Baseline.** On `main` d27a9021 run `.venv/bin/python scripts/field_check.py py-home-assistant` with `/usr/bin/time -l`; record the resolve time (the `resolve` line of analyze) and the peak memory in the task report. These are the budget base for all later tasks.
- [ ] **Step 1: Failing tests** in `test_guards.py`:
  - `test_or_in_a_call_argument_guards_each_candidate`: `def f(o): url = o or "https://d.example/p"; requests.get(url)` -> the `get` site's arg 0 is a `merge` with candidates `[parameter 0 guarded {test: "o", holds: True}, string "https://d.example/p" guarded {test: "o", holds: False}]`.
  - `test_and_and_ifexp_arms`: `a and b`, `x if c else y` give the arm table above.
  - `test_a_field_write_of_or_is_one_write_per_arm`: `self.url = u or D` -> two `field_write` facts on `C#url.`, guards as the table.
  - `test_a_return_of_or_is_one_return_per_arm`: `def g(self): return self._u or DEFAULT` -> two returns with guards.
  - `test_a_name_set_in_both_if_arms`: `if c: n = "a" else: n = "b"; call(n)` -> merge candidates guarded by `c` true / false.
  - `test_a_merge_with_no_test_has_no_guards`: try/except join -> candidates without `guards`.
  - `test_fact_schema_is_29`.
- [ ] **Step 2:** Run the file; FAIL.
- [ ] **Step 3:** Implement with the existing `_guard(test, holds, scope)`; the field/return split reuses the `if`-arm write path.
- [ ] **Step 4:** Run the file, then the full suite. The walk does not read the new key yet; expected: no row change. Expectation changes only from the split field writes: judge each.
- [ ] **Step 5:** Lint, commit.

### Task 2: Member reads in the facts (D2, OI-594 facts)

Research: G4 §OI-594 (1)-(3).

**Files:**
- Modify: `src/sextant/domain/facts.py` (`CallArgument`: optional `attribute: str` on kind `unresolved`), `src/sextant/ingress/extract/python/calls.py` (`_defining_field` `:2100-2123`: a class-body member — a `def` or a class-body write — of the receiver's known class gives `field` `D#m.` for the DEFINING class D found in the receiver class's lookup order; a read `x.m` on a value of unknown class gives `{"kind": "unresolved", "attribute": "m"}`), `docs/components/D00-fact-schema.md`
- Test: `tests/ingress/extract/python/test_attribute_reads.py`

**Interfaces:**
- Produces: `CallArgument.attribute` (name read on an unknown receiver); `field` entries for `r.m` naming the defining class.

- [ ] **Step 1: Failing tests:**
  - `test_a_member_read_on_a_typed_local_is_a_field`: `class B: def m(self): ...`; `def f(): r = B(); g(r.m)` -> arg 0 `{kind: field, symbol: "app/main/B#m."}`.
  - `test_a_member_read_names_the_defining_class` (Review Focus 2): `class Base: def m...`; `class Sub(Base): def m...`; `def f(r: Base): g(r.m)` -> the existing rule for a typed parameter's member (state what `_defining_field` gives for an open lookup, never `Sub#m.` alone); and `r = Sub(); g(r.m)` -> `Sub#m.`.
  - `test_a_member_read_on_an_unknown_value_names_the_attribute`: `def f(x): g(x.handler)` -> `{kind: unresolved, attribute: "handler"}`.
  - `test_an_unresolved_entry_has_no_attribute_by_default`.
- [ ] **Step 2:** FAIL. **Step 3:** implement. **Step 4:** file + full suite; no row change expected (the reader comes in Task 11). **Step 5:** lint, commit.

### Task 3: `type[X]` kept in the facts (A11 facts)

Research: G1b §A11.

**Files:** Modify `src/sextant/ingress/extract/python/typing_rules.py` (`:385`) and where a declared value of `type[X]` is written, so the fact keeps the scanner's `TYPE_OF[X]` form. Test: `tests/ingress/extract/python/test_declared_types.py`.

- [ ] **Step 1: Failing test** `test_a_type_of_x_value_keeps_its_form`: `def f(c: type[Client]): c()` -> the declared value of `c` is `TYPE_OF[Client]` (the exact form the scanner uses for `type[...]` elsewhere — read it and assert it).
- [ ] **Step 2:** FAIL. **Step 3:** implement. **Step 4:** file + full suite (R37 still applies in the reader until Task 10: expected no row change). **Step 5:** lint, commit.

### Task 4: The derived import root (D3, A15 / OI-596)

Research: G4 §A15 (1)-(5).

**Files:** Modify `src/sextant/ingress/extract/python/scanner.py` (where module names are made from file paths; the prefix enters `_inputs`, the reuse key) and `imports.py` (`owns` `:296-300` answers with the prefix); `docs/superpowers/specs/2026-11-06-python-reader-design.md` §3e (the rule, "approved by the user 2026-12-03, D3"). Test: create `tests/ingress/extract/python/test_import_root.py`.

**Interfaces:**
- Produces: `import_prefix(module_folder: Path, repository_root: Path, files: Sequence[Path]) -> str | None` in `src/sextant/ingress/extract/python/imports.py` — the dotted prefix (`"backend.pipeline.transcription"`) or None. Rule: an absolute import in a non-test file of F reads `p(n-k+1). ... .pn.X` with the first k parts EXACTLY F's path from ancestor A_k and X a file or package of F; and no file of F imports a file of F by its short name; and the build files name no root (the existing `import_roots` rules come first).

- [ ] **Step 1: Failing tests:**
  - `test_full_path_self_imports_give_the_prefix`: tree `backend/__init__.py`, `backend/pipeline/__init__.py`, `backend/pipeline/transcription/{pyproject.toml (packages = []), main.py: "from backend.pipeline.transcription.processor import P", processor.py: "class P: ..."}` -> module names `backend.pipeline.transcription.processor`; the import resolves to `P`.
  - `test_mixed_self_imports_keep_the_root` (Review Focus 3): the same plus `import processor` in `main.py` -> names without prefix, and a note.
  - `test_a_library_with_the_same_first_name_is_not_a_root`: an import `backend.other` where `other` is not a file of F -> no prefix.
  - `test_the_prefix_is_part_of_the_reuse_key`.
- [ ] **Step 2:** FAIL. **Step 3:** implement. **Step 4:** file + full suite. **Step 5:** lint, commit.

### Task 5: Which files are test code (OI-595)

Research: G4 §OI-595.

**Files:** Modify `src/sextant/ingress/extract/python/pytest_collection.py` (and its module docstring), `scripts/probes/pytest_collection.md` (correct line 61: our derivation, not a user ruling). Test: `tests/ingress/extract/python/test_pytest_collection.py`.

**Interfaces:**
- Produces: a file is test code when pytest collects it (`conftest.py`, a `python_files` match, else `test_*.py`/`*_test.py`) or it is in a folder named `tests`/`test`; EXCEPT a file a non-test file imports, which is read, whatever its name or folder (repeat until no file changes class). Below `testpaths` alone is not test code. `scripts/` and `.devcontainer/` are non-test code.

- [ ] **Step 1: Failing tests:**
  - `test_testpaths_alone_does_not_make_test_code`: `pytest.ini: testpaths = pkg/`; `pkg/service.py` -> production; `pkg/tests/test_x.py` -> test.
  - `test_a_tests_folder_file_imported_by_production_is_read`: `scripts/seed.py` imports `tests/fixtures/data.py` -> `data.py` production.
  - `test_a_test_named_file_imported_by_production_is_read` (Review Focus 4): `app/main.py` imports `app/test_utils.py` -> production.
  - `test_a_helper_only_tests_import_stays_test_code`: `tests/helpers.py` imported only by `tests/test_a.py` -> test.
- [ ] **Step 2:** FAIL. **Step 3:** implement. **Step 4:** file + full suite. **Step 5:** lint, commit.

### Task 6: The engines take a set of owners (B1)

Research: G2-G3 §B1.

**Files:** Modify `src/sextant/application/resolve/effective_calls.py` (`bound_positions` `:429-470`: owner -> positions where every RESOLVED path names a known owner; a site gets each known owner; it is marked `partial` where another path is open), and its readers (`engines/single_call.py` ~`:479`, `engines/fluent.py` ~`:2806`, `shapes/arguments.py` ~`:1513`, `values.py` `value_index` `bound_owners`). Test: `tests/application/test_effective_calls.py`, `tests/application/test_python_outbound.py`.

**Interfaces:**
- Produces: `bound_positions(workspace) -> dict[str, list[int]]` keeps its signature (a position may now appear under several owners); new `open_positions(workspace) -> frozenset[int]`: positions with at least one open binding path. A row minted from a position in `open_positions` is `partial`.

- [ ] **Step 1: Failing tests:**
  - `test_two_known_owners_give_one_row_each`: `def send(s): s.get("https://a.example/x")`, called with `requests.Session()` and with `httpx.Client()` -> one row per catalog, both `resolved`.
  - `test_a_known_owner_beside_an_open_path_is_partial`: the same with a third caller passing an untyped parameter -> the rows exist, `partial`.
  - `test_two_owners_one_catalog_gives_one_partial_row` (Review Focus 5): owners `requests.Session` and a module class with a `get` method -> one requests row, `partial` only if the module path is open; no row for the module class.
- [ ] **Step 2:** FAIL. **Step 3:** implement. **Step 4:** file + full suite; HA pin: record counts, judge new rows, cost vs budget. **Step 5:** lint, commit.

### Task 7: Reading the per-arm tests (A9/A10 reading)

Research: G2-G3 §A9/A10 (3).

**Files:** Modify `src/sextant/application/resolve/values.py` (`_merged` ~`:4887`, `_typed_candidates` ~`:4950` (removed for guarded merges), `_branched` ~`:4964`, `_binding_writes` ~`:8318`, `_ran` ~`:8285`), `engines/single_call.py` (`assembled_kinds` ~`:853`: walk a `merge` url/channel argument), the fluent slot reader (check and match). Docs: `docs/components/M04-resolver.md` (the `None` shortcut replaced), `docs/value-reading-scenarios.md` ("Branches": `a or b` rows). Test: `tests/application/test_values.py`, `tests/application/test_python_outbound.py`, `tests/application/test_declared_receivers.py`.

**Interfaces:**
- Consumes: Task 1's guarded candidates and per-arm writes; Task 6.
- Produces: each guarded candidate read on its own path by `_tested`/`_decided` (R2 per caller path); where a guard's value IS the arm's value (`a` of `a or b`/`a and b`), decided on the walk's answer for that arm (`None`, `False`, `0`, `""`, empty written list are false); undecided: `_under` names the test.

- [ ] **Step 1: Failing tests:**
  - `test_or_with_a_none_caller_gives_the_default`: `def send(o=None): requests.get(o or "https://d.example/p")`; `send()` -> `GET d.example /p resolved`.
  - `test_or_with_a_literal_caller_gives_the_literal`: `send("https://x.example/q")` -> `GET x.example /q resolved` and no `d.example` row on that path.
  - `test_an_undecided_or_keeps_both_arms` (Review Focus 1): `o` from `os.environ.get("U")` -> both arms, each on its path (the default `resolved`, the other as the walk answers), never one dropped.
  - `test_ifexp_none_arm_stays_a_path`: `x = P() if c else None; x.publish(...)` with `c` undecided -> the owner row at `partial` (A10 shape).
  - `test_a_field_or_reads_per_arm`: `self.url = u or D` read in another method.
  - The PR #139 `None`-drop tests in `test_declared_receivers.py` / `test_python_pubsub.py` still pass (now by R2).
- [ ] **Step 2:** FAIL. **Step 3:** implement. **Step 4:** file + full suite; HA pin: counts, judgments, cost. **Step 5:** lint, commit.

### Task 8: Written types, part 1 (A13, A14, A6, A7, A8)

Research: G1b §A13, §A14, §A6, §A7, §A8.

**Files:** `ingress/extract/python/calls.py` (A13 `:165-170`; A14 `:1201-1255`), `ingress/extract/python/structure.py` (A7 `:436-447`, `:1115-1123`), `application/resolve/values.py` (A6 `_plain_attribute` ~`:7605-7640`; A8 `_from_outside` ~`:7714`). Test: `tests/application/test_declared_receivers.py`, `tests/ingress/extract/python/test_declared_types.py`.

- [ ] **Step 1: Failing tests** (owner of the call, exact):
  - A13 `test_cast_gives_its_type`: `c = cast(Client, make()); c.get(u)` -> owner `Client`.
  - A14 `test_assert_isinstance_narrows`: `assert isinstance(s, Session); s.get(u)` -> `Session`. `test_isinstance_on_a_field_holds_until_written_or_a_self_call`: inside `if isinstance(self.s, Session):` the call is `Session`; after `self.s = other()` or `self.reset()` in the body it is not narrowed.
  - A6 `test_a_library_class_body_annotation_is_the_type`: a module class `class C(LibBase)` where `LibBase` writes `session: Session` (via a stub library) -> `self.session.get` owner `Session`; no `external` beside it.
  - A7 `test_self_annotated_write_is_the_field_type`: `self.s: Session = make()` then `self.s.get(u)` -> `Session`; `self.items: dict[str, Client] = {}` -> declared type.
  - A8 `test_a_field_from_a_typed_parameter_on_an_outside_object`: `class W: def __init__(self, s: Session): self.s = s` with no caller in the module, `W.run` reads `self.s.get(u)` -> owner `Session` (values unchanged: the URL row as before).
- [ ] **Step 2:** FAIL. **Step 3:** implement each with the research's existing mechanism. **Step 4:** files + full suite. **Step 5:** lint, commit.

### Task 9: Written types, part 2 (A3, A5, A4)

Research: G1a §A3, §A5, §A4.

**Files:** create `src/sextant/domain/type_solving.py` (the function type-variable solver on facts, moved from the scanner's `_solve`/`_match` in `ingress/extract/python/libraries.py`/`calls.py`; the scanner calls it from there, the resolver calls the same function — import contract: `application` and `ingress` import `domain`, never each other); `ingress/extract/python/calls.py` (A3 (a): fill a `Callable[...]` parameter from a function argument's written signature); `application/resolve/values.py` (A4: `_typed_returns` on the branch that reaches a function body through a value ~`:6475-6500`, not where a `result_calls` model stands for it; A3 (b)/A5: a project decorator factory's and a module function's type variable filled by the shared solver). Test: `tests/application/test_declared_receivers.py`, `tests/ingress/extract/python/test_generics.py`.

**Interfaces:**
- Produces: `solve_type_variables(parameters: Sequence[TypeRef], arguments: Sequence[TypeRef]) -> Mapping[str, TypeRef]` in `domain/type_solving.py` (names from the moved code may stay if they already exist; the module and its one entry point are fixed).

- [ ] **Step 1: Failing tests:**
  - A3a `test_a_library_decorator_factory_keeps_the_return`: `@lru_cache(maxsize=1) def client() -> Session: ...`; `client().get(u)` -> `Session`.
  - A3b/A5 `test_a_project_decorator_factory_keeps_the_return`: `def singleton(key): def deco(f: Callable[P, T]) -> Callable[P, T]: ...; return deco`; `@singleton("k") def client() -> Session`; `client().get(u)` -> `Session`.
  - A5 `test_a_module_function_type_variable_is_filled`: `def first[T](xs: list[T]) -> T`; `first([Session()]).get(u)` -> `Session`.
  - A4 `test_a_function_called_through_a_value_gives_its_written_return`: `f = make_client; f().get(u)` -> `Session`; and a `@contextmanager` function keeps its value model.
- [ ] **Step 2:** FAIL. **Step 3:** move the solver (no behaviour change for the scanner: its tests must pass unchanged), then extend. **Step 4:** files + full suite + `scripts/check.sh --lint` (import contracts). **Step 5:** commit.

### Task 10: `TYPE_OF` reading and type arguments (A11, A12)

Research: G1b §A11, §A12.

**Files:** `application/resolve/receiver_binding.py` (the R37 branch `:533-547` removed for call owners), `application/resolve/values.py` (`Answer` gains an in-memory `arguments: tuple[TypeRef, ...]`, merged in `_mapped` ~`:7400`; `bound_owner` ~`:3733`). Docs: `M04-resolver.md` (R37 for call owners, ruling 2026-12-02). Test: `tests/application/test_declared_receivers.py`.

- [ ] **Step 1: Failing tests:**
  - A11 `test_a_syntax_call_on_a_type_of_value_reads_its_class`: `def f(c: type[Client]): c().get(u)` -> `Client`; `for v in values: v.get(u)` with `values: list[Client]`.
  - A12 `test_a_dict_value_type_is_carried`: `clients: dict[str, Client] = {...}; clients["a"].get(u)` -> `Client`; `list[Client]` with `[0]` and iteration.
- [ ] **Step 2:** FAIL. **Step 3:** implement. **Step 4:** full suite; HA pin counts and cost. **Step 5:** lint, commit.

### Task 11: Every read of a name is followed (OI-594 reading)

Research: G4 §OI-594 (3) A.

**Files:** `application/resolve/receiver_binding.py` (`_Uses.name_read` ~`:986-1006`, `_names_itself` ~`:1028-1051`). Docs: `docs/value-reading-scenarios.md` (the "function handed on" row). Test: `tests/application/test_receiver_binding.py`, `tests/application/test_python_outbound.py`.

**Interfaces:**
- Consumes: Task 2's `field` member reads and `attribute` entries.
- Produces: the reads of a class-level `C#m.` are every `field` read `X#m.` with X in C's hierarchy (above or below), every `{unresolved, attribute: "m"}` entry, and a `getattr(obj, "m")` with a literal name; a name is read only where followed when each is followed.

- [ ] **Step 1: Failing tests:**
  - `test_a_decorated_method_never_read_as_a_value_does_not_escape`: `class Entity: @callback def start(self): self.session.get(u)` (the `callback` of `tests/...` with `setattr`) called directly -> the `get` row `resolved`.
  - `test_a_decorated_method_read_on_an_unknown_value_escapes`: plus `def reg(x): lib.register(x.start)` -> no `resolved` row.
  - `test_a_read_through_a_subclass_spelling_is_counted`: `Sub.start` handed to `atexit.register` -> no `resolved` row.
- [ ] **Step 2:** FAIL. **Step 3:** implement. **Step 4:** full suite; HA pin: the 12 OI-594 rows (buienradar, worxlandroid, mjpeg ×4, amcrest, cast, webostv, wiim, openalpr_cloud, lifx_cloud) back, each judged; cost. **Step 5:** lint, commit.

### Task 12: Per-object reads through helpers and setters (OI-590, OI-591)

Research: G2-G3 §OI-590, §OI-591; the probes there.

**Files:** `application/resolve/values.py` (`_OBJECT_OF` step carried through a `virtual` call on `self` with no receiver; `_built_as` follows a setter call's receiver to its constructions, the `_object_writes` role; an unplaceable receiver gives `inexact`). Docs: `docs/value-reading-scenarios.md` rows 182-183 (the limits become the rule). Test: `tests/application/test_python_outbound.py`.

- [ ] **Step 1: Failing tests** (the OI's exact probes):
  - OI-590 `test_a_read_through_a_helper_on_self_stays_on_its_class`: `Base` (`verb='GET'`, `url='https://a.example/p'`), `B(Base)` (`POST`, `https://b.example/q`), `def go(self): requests.request(self.verb, self.build_url())`, `def build_url(self): return self.url` -> exactly `GET a.example/p` on Base and `POST b.example/q` on B.
  - OI-591 `test_a_field_set_by_a_setter_stays_on_its_object`: `Base.configure(self, url): self.url = f"{url}/x"`, `A#go`/`B#go` read `self.url`, `a = A(); a.configure("https://a.example")`, `b = B(); b.configure("https://b.example")` -> A gets only a.example/x, B only b.example/x.
  - `test_a_setter_on_an_unplaced_receiver_is_inexact`.
- [ ] **Step 2:** FAIL. **Step 3:** implement. **Step 4:** full suite; HA pin cost. **Step 5:** lint, commit.

### Task 13: Pins, the edge check, documents, issues

**Files:** `scripts/field-expectations/*.json` (every changed pin), possibly `py-socorro.json` + `.uv.lock`; `docs/COVERAGE.md` (regenerate with `python scripts/coverage_matrix.py`, then `--check`), `docs/value-reading-scenarios.md` (rows for every task not yet added), `CHANGELOG.md`, `docs/open-issues.md` (OI-590, OI-591, OI-594, OI-595, OI-596 closed, with the commit).

- [ ] **Step 1:** Socorro: clone `mozilla-services/socorro` under `examples/py-socorro`; if it installs with `uv` (sidecar lock allowed) within 30 minutes, write the pin with hand-written expected rows for its `pull` and `publish` first; else record why and rely on Task 5's tests.
- [ ] **Step 2:** All pins fresh (Python and JVM). Every changed row read and judged true; expectations and notes updated. A wrong `resolved` row or a lost true row: STOP and report.
- [ ] **Step 3:** The edge check (design §4e): an independent reader samples 30 new owners/edges on each of py-home-assistant, py-weblate, py-radio-transcription (`call_edges` of this branch minus `main`'s), reads the code at each, and judges true/false; record the sample and results in the task report; a false edge is a finding.
- [ ] **Step 4:** Documents and `coverage_matrix.py --check`; `scripts/check.sh` full gate.
- [ ] **Step 5:** Commit.

## Principles check

Reference: `docs/value-reading-scenarios.md` and the spec's Principles check, which maps each part to its row and mechanism; the research reports quote the rows per item. This plan adds no shape the spec does not list.

| Rule | How the plan follows it |
|---|---|
| No new concept without the user | Global Constraints: only D1, D2, D3; else STOP |
| Follow the call graph / trust the written type | Tasks 8-10 use written types for owners only |
| A wrong `resolved` is a lie | Review Focus 1, 2, 5; every task keeps open paths open |
| Field pins catch what the suite cannot | HA pin in Tasks 6, 7, 10, 11, 12; all pins in Task 13 |
| Optimize early | cost budget from the Task 1 baseline |
