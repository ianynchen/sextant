# Python: follow what the code writes (written types, tests, objects, facts)

Date: 2026-12-03. State: approved by the user, 2026-12-06. Branch `fix/python-written-types`, one
PR right after PR #139 (user, 2026-12-02).

## 1. Why

The user's rules: follow the call graph; a wrong `resolved` row is a lie, and a missing row where
the code shows the call is also a false statement. The audit of 2026-12-02
(`docs/superpowers/research/2026-12-02-python-written-types-audit.md`) found places where the
code writes a type or a value, the assignments and calls connect it, and Sextant still answers
`partial`, `unresolved` or gives no row. This branch removes them, and the older wrong-row and
fact gaps PR #139 logged.

## 2. Rulings that bind this design

- **Trust the written type** (2026-12-02): a type the code writes (a parameter annotation, a
  written return, a field assigned from either), carried by the assignments, IS the type of a
  call's owner. R40's caution does not apply to call owners. Never offered as an option again.
- **Read `a or b`, `a and b`, `x if c else y` as tests** (2026-12-03): the language's own rule,
  a test on `a` (or `c`) and one write per arm, with the existing guard form (R2 per path).
- **Scope** (2026-12-02/03): audit A3-A16 and B1; OI-590, OI-591, OI-594, OI-595, OI-596. Not
  C1-C3 (OI-497, OI-558, OI-559) and not the user's "not supported" rulings C4a-c.
- **Decisions of 2026-12-03:**
  - D1 = A: `guards` on each candidate of a `merge` argument (A9 for locals).
  - D2 = A: an `attribute` key on an `unresolved` argument entry (OI-594).
  - D3 = A: the derived import root (A15 / OI-596), added to §3e of the Python reader design.
- **Standing:** rule 1 "the unit is the path, never the cross product"; "enumerable is exact";
  rule 4 "no model of a library method"; no new concept without the user; field pins catch what
  the suite cannot; per-file reuse; test code is not read ("my rule is don't parse test file; I
  never said what's test file", 2026-12-03; "if only test cases use, they are part of test
  code; they need to be scanned if they are referenced by non-test code", 2026-11-26).

## 3. What was measured

Four read-only research reports, kept in `docs/superpowers/research/`:
`2026-12-03-written-types-research-G1a.md` (A3, A4, A5, A16), `-G1b.md` (A6, A7, A8, A11-A14),
`-G2-G3.md` (A9, A10, B1, OI-590, OI-591), `-G4.md` (OI-594, A15/OI-596, OI-595). Each gives,
per item: today's behaviour at `main` d27a9021 with file:line, the Java/Kotlin role and the
value-reading row, the smallest fix, the wrong-row risk, and counts. The builder reads them for
the details this document summarizes.

The main measurement: on the pins these items add mostly call-graph owners and edges, and few
endpoint rows. Endpoint effects measured: B1 13 call sites (Home Assistant 12, radio-transcription
1); OI-594 the 12 missing Home Assistant rows; OI-595 Socorro 69 production files read again;
A15 radio-transcription 161 imports in 7 members resolve; A3-A14, A16 close to 0 new endpoint
rows. The value is the call graph itself ("complete call graph is the job").

## 4. Design, by part

Each part names its existing mechanism; "new" marks the two approved fact keys.

### 4a. Facts the scanner writes (one schema change, one full re-scan)

1. **A9 per arm (D1).** `a or b`, `a and b`, `x if c else y`, and a name set in both arms of an
   `if`:
   - written to a FIELD or a module name: one `field_write` per arm, each with `guards` = the
     outer guards + the arm's guard (`_guard(test, holds, scope)`), as `if`-arm writes are today;
   - inlined into a call ARGUMENT (a local): the `merge` argument's candidates each carry
     `guards` (**new key on a merge candidate**, the same `CallGuard` list and rules as
     `field_write.guards`; D1).
   - a `return` of such an expression: one `method_return` per arm, each with its `guards` (the
     existing `MethodReturnFact.guards`), as for a field;
   - a merge anywhere else in the argument grammar (an element of a concat or f-string, an array
     element, a receiver): the same `guards` key on its candidates, since it is the same `merge`
     entry of the same grammar (controller's call, §8).
   Table of arms: `a or b` → `a` under `{test: a, holds: true}`, `b` under `{test: a, holds:
   false}`; `a and b` → `a` under `a` false, `b` under `a` true; `x if c else y` → `x` under `c`
   true, `y` under `c` false; chains nest. A merge with no test (`try`/`except`, a loop join, all
   JVM merges) stays unguarded and ruling 7 applies to it unchanged.
2. **OI-594 reads (D2).** `r.m` where `r`'s class is known and a module class defines `m` (a
   `def` or a class-body write): the existing `field` entry for the receiver's STATIC class `C#m.` (the JVM qualifying type; the
   resolver finds `m` in C's lookup order and fans over the subtypes of C that override it;
   corrected 2026-12-06, controller ruling R12; a declared PEP 526 field keeps the defining
   class) (extend `_defining_field` from declared fields to class-body members).
   `x.m` on a value of unknown class: `{"kind": "unresolved", "attribute": "m"}` (**new key**;
   D2).
3. **A11.** A value of written type `type[X]` keeps the scanner's own `TYPE_OF[X]` form, so a
   syntax call on it (`x()`, `x[k]`, `for v in x`) reads `X`'s methods (research G1b §A11).
4. **A15 import root (D3).** The scanner, before it names a module's files: where a non-test
   file of module folder F imports `p(n-k+1)....pn.X` with the first k parts EXACTLY F's path
   from ancestor A_k and `X` a file or package of F, and no file of F imports a file of F by its
   short name, and the build files name no root, F's names take the prefix (root A_k). F keeps
   only its own files. Short-name and full-path imports together: today's root, and a note.
5. **OI-595 test files.** A file is test code when pytest collects it (`conftest.py`, a
   `python_files` match or the default `test_*.py`/`*_test.py`), or when it is in a folder named
   `tests`/`test`, unless a non-test file imports it: a file non-test code imports is read,
   whatever its name or folder (the user's 2026-11-26 words carry no name limit). Being below
   `testpaths` alone does not make a file test code (it only tells pytest where to look).
   "Non-test code" is every file this rule does not make test code, `scripts/` and
   `.devcontainer/` included, as today (they are read now). Measured: Socorro 69 files, polar
   12, weblate 2 move to production; 0 move the other way; the name-matched files imported by
   non-test code are counted again in the build. Rows from polar's `tests/fixtures/*` (imported
   by `scripts/seeds_load.py`) are calls of code the repository runs, and are judged true if the
   code makes them.
6. The fact schema version is bumped once for 1-3, so per-file reuse re-scans everything.
   `docs/components/D00-fact-schema.md` states the two new keys.

### 4b. The engines: B1

`bound_positions` (`effective_calls.py`) and its readers take a SET of owners for a call site:
several known owners give one catalog row each (`narrowed` where the set is closed), "enumerable
is exact"; a known owner beside an open path gives the row at `partial` (controller's call, the
existing meaning of `partial`). `call_edges` already draws one edge per owner. Row identity
does not change (the owner is part of what each row matched).

### 4c. The value walk and the binding

1. **A9/A10 reading.** A guarded arm is read by the existing chain (`_tested`, `_decided`, R2
   per caller path; `_under` where not decided). Where a guard's value IS the arm's own value
   (`a` of `a or b` / `a and b`), it is decided on the answer the walk already has for that arm
   (`None`, `False`, `0`, `""`, an empty written list are false). This replaces PR #139's
   `None`-drop shortcut (`_typed_candidates`) for values and owners alike. `single_call` walks a
   `merge` url/channel argument (`assembled_kinds`, `single_call.py` ~853); the fluent slot
   reader is checked the same way.
2. **Written types (type reader only; values unchanged):**
   - A3 (a): a library decorator factory (`lru_cache(...)`, tenacity `retry(...)`): the
     scanner's `_solve`/`_match` fill a `Callable[...]` parameter from a function argument's
     written signature. A3 (b) and A5: the scanner's function type-variable solver extended to
     module functions (one rule, shared; the resolver calls it, not a copy). The import contract
     forbids `application` to import `ingress`, so the shared rule moves to `domain` (on facts,
     not AST nodes).
   - A4: `_typed_returns` on the branch that reaches a function body through a value; not where
     a `result_calls` value model (`contextmanager`) stands for the function.
   - A6: the scanner's rule for a library class-body annotation (no `__get__` in the declared
     class's lookup order, read through the headers) in `_plain_attribute`; no `external` write
     kept beside a declared type.
   - A7: `self.x: T` in a method makes the same field symbol as a class-body `x: T`; an empty
     `{}`/`[]` write takes the declared type.
   - A8: `_from_outside` gives each dropped parameter write the classes its parameter is written
     to hold (type reader only; values stay OI-222).
   - A12: an in-memory `arguments` field on the walk's `Answer`, merged in `_mapped` (no fact
     change). After A11.
   - A13: `typing.cast`'s argument 0 has type `type[C]` (typeshed states `cast(typ: type[_T],
     val) -> _T`); `_match` binds `type[V]` to `type[C]` as `V = C`.
   - A14: `assert isinstance(v, C)` is read as `if not isinstance(v, C): raise`. On `self.x`,
     narrowing inside the body holds until the method writes `self.x` or calls a method on
     `self` (controller's call).
   - A16 (an overloaded `__get__`): NOT built. Measured count 0 (the one project class is set
     at run time with `setattr`); by "issues real input cannot trigger get logged, not fixed"
     it is logged (OI-598), not built (controller's call, §8).
3. **OI-594 reading.** `_Uses.name_read` counts as reads of a class-level `C#m.` every `field`
   read `X#m.` with X in C's hierarchy (above or below), every `attribute: m` entry, and a
   literal `getattr(obj, "m")`. A name is "read only where followed" when each such read is
   followed. Over-counting can only keep `escapes`.
4. **OI-590.** The own-object step is carried through a call on `self` (a `virtual` call with no
   receiver), so reads in a helper on `self` stay on the class of the object the method runs on.
5. **OI-591.** `_built_as` follows a setter call's receiver to its constructions, the role of
   the JVM getter walk's `_object_writes`; a receiver it cannot place gives `inexact`, as on the
   JVM.

## 4d. Cost (GUIDELINES §8.7)

The largest corpus is py-home-assistant (resolve 1,070-1,490 s on recent runs). Each new pass
and how often it runs:
- A9 per arm: 1,294 merge field writes (917 in HA) become two or more guarded writes each;
  read by the existing chain, so the cost is the extra paths.
- OI-591: one object walk per setter call the walk crosses.
- OI-594: per `escapes` check, the reads of one class-level name across its hierarchy (about
  2,094 `@callback` names in HA), read once into an index, not per use.
- OI-595: promotion rounds until no file is added (bounded by the file count; one import graph).
- A15: the scanner reads a member's import lines before it names files; the prefix enters each
  file's reuse key (`scanner.py` `_inputs`).
**Budget (controller's call):** on py-home-assistant, the resolve time and the peak memory each
rise by at most 15% over `main` d27a9021; each engine task measures it, and a task over budget
stops and reports.

## 4e. How the call graph is checked

`field_check.py` compares rows, not edges. Per the standing rule "independent code baseline
against the render": after the build, an independent reader takes a sample of the new owners
and edges on three pins (home-assistant, weblate, radio-transcription), reads the code, and
judges each true or false; a false edge is a finding. Socorro becomes a pin if it installs with
`uv` within 30 minutes (it has a tracked lock; the `field_check.py` sidecar may replace it);
otherwise its test-file change is covered by a detector test on its real tree layout
(controller's calls).

## 5. Order (dependencies)

1. Facts (4a), with the schema bump; the scanner tests.
2. B1 (4b): without it no other part gives rows.
3. A9/A10 reading (4c.1).
4. Written types (4c.2): A13, A14, A6, A7, A8, A3/A5, A4, A11 then A12, A16.
5. OI-594 reading (4c.3).
6. OI-590, OI-591 (4c.4-5).
7. Pins and documents.

## 6. Goals, non-goals

- Goal: each item's shape, in a test, gives the row the code states; zero wrong `resolved` rows
  on every pin; the 12 Home Assistant rows of OI-594 back; Socorro's production package read;
  radio-transcription's 161 member imports resolve.
- Goal: no new concept beyond D1 and D2's fact keys and D3's rule.
- Not in this branch: C1-C3 (OI-497, OI-558, OI-559); C4a-c (the user's "not supported");
  OI-592, OI-593; OI-598 (A16, count 0); OI-597 (a member's import of a SIBLING member, logged 2026-12-03); A10's lazy
  init across two methods (`__init__` writes `self.p = p`, `send` writes `self.p = P()` under
  `if self.p is None`), which needs a flow fact: logged as a gap with its count in the build.
- Anti-goal: any row that turns `resolved` on a value the code does not fix, to gain a row.

## 7. Done when

- Each item has a failing test first, then passes; the full suite and `scripts/check.sh` pass.
- All field pins (Python and JVM) run fresh after the schema bump; every changed row is read and
  judged true; expectations and notes updated.
- Docs: `D00` (two keys), §3e of the Python reader design (D3), `M04` (R37 for call owners, the
  `None`-drop replaced), `docs/value-reading-scenarios.md` rows for each part, COVERAGE,
  CHANGELOG; OI-590, OI-591, OI-594, OI-595, OI-596 closed in Plane and `open-issues.md`.
- Per-task reviews, the final review, and its fix wave.

## 8. Calls the controller made (for the user to check)

1. B1: a known owner beside an open path gives the row at `partial` (the row exists; its owner
   is not proven on every path). Several known owners and no open path: one row each.
2. A11: `type[X]` kept as `TYPE_OF[X]`, so a syntax call on a declared value reads `X`; this
   removes R37's premise for call owners, under "trust the written type".
3. A14: narrowing on `self.x` inside an `isinstance` body holds until the method writes `self.x`
   or calls a method on `self`.
4. A16: logged as OI-598, not built (count 0).
5. A9: the `guards` key of D1 applies to every `merge` of the argument grammar, and `return`s
   use the existing `method_return.guards`.
6. OI-595: a file non-test code imports is read whatever its name; `scripts/` and
   `.devcontainer/` stay non-test code, as today.
7. Cost budget 15% on py-home-assistant (§4d); the edge check by an independent reader (§4e);
   Socorro pinned if it installs.

## Principles check

Reference: `docs/value-reading-scenarios.md` and the four research reports, which quote its rows
for each item ("Branches", "A test on a value the code fixes", "A function handed to a call",
"A class attribute read on the method's own object", "Code that is not there", and the
"no row" searches).

| Rule | How the design follows it |
|---|---|
| Follow the call graph | every part follows an assignment, a call or a written type the code states |
| Trust the written type | 4c.2 uses written types for call owners only; values are unchanged |
| A wrong `resolved` is a lie | each part keeps an open path open (`partial`, `inexact`, `escapes`); 4c.3 over-counts only toward `escapes` |
| Rule 1, the path | OI-590/591 and A9 read per path, never a cross product |
| Rule 4, no library model | A13 and A3 use the library's written signatures, not its bodies |
| No new concept without the user | D1, D2 approved 2026-12-03; D3 approved 2026-12-03; every other part uses existing forms |
| Measured first | §3 |
