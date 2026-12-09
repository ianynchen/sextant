# G4: OI-594, A15/OI-596, OI-595 (read-only research, 2026-12-03)

Repo `fix/python-written-types` (main + docs commit 9396ac9a). No repository file changed.
"Measured" = a query or a script run on the pinned clone in `examples/`. "Estimated" = said so.
Throwaway probes were in `scratchpad/g4/` and are deleted.

---

## OI-594: a read of a class-level name leaves no complete trace, so a decorated method always `escapes`

### 1. Today's behaviour

- `receiver_binding.py:986-1006` `_Uses.name_read`: `if owner_of(field) not in self._index.module_types: return False`.
  A class-level name (`C#m.`) is never "read only where followed". The docstring states why: "its
  reads through a subclass or an object are spelled otherwise or not written at all".
- `_Uses._names_itself` (`:1028-1051`): `@dec def m` in a class body is `C#m. = dec(m)` in
  `C#<clinit>`. Where `dec` hands the function back (`_RETURNED`, e.g. HA's `callback`, which
  only does `setattr` and `return func`), the name check calls `name_read("C#m.")` -> False ->
  the function is put in `_handed_on_as_values` -> every receiver that comes from its callers
  gets one more `escapes` path -> `partial` -> B1 (`effective_calls.py:448-456`) -> no row.
- What the scanner writes for a read of an attribute (`calls.py`):
  - `self.m` / `cls.m`: `field` with symbol `{scope.owner}m.` (`calls.py:2314-2315`). The owner
    is the class of the READING method, so a read in `Sub` of `Base`'s `m` is `Sub#m.`, and a
    read in `Base` that runs on a `Sub` object is `Base#m.`.
  - `C.m` / `Sub.m` (dotted name): `_reference(target)` (`:2318-2324`), spelled by the class written.
  - `r.m` where `r`'s class is known (`r = Base()`, a typed parameter): `_defining_field`
    (`:2100-2123`) answers only a PEP 526 field (`_project_field`); a `def m` is no field, so
    it returns None -> `_parameter_read` (`:1850-1868`) writes a zero-argument call named `m`
    only where `r` is a PARAMETER of unknown class; for a local it returns None -> `_UNKNOWN`
    (`kind: unresolved`, no `source`, no name). No trace.
  - `x.m` on any other value (`self.a.m`, `f().m`, an untyped local): `_UNKNOWN`. No trace.
- Example, measured on `examples/py-home-assistant/.sextant/workspace.duckdb` (built 09:51,
  after b612b251):
  - `homeassistant/helpers/entity.py:1446` `@callback def add_to_platform_start(...)` on `Entity`.
    `bound_receivers` has 1178 `escapes` rows "may also come from callers of
    `.../entity/Entity#add_to_platform_start`, which the module hands on as a value", in 668
    caller methods of 209 integrations. buienradar `__retrieve_radar_image` ordinal 3
    (`session.get(url)`) and lifx_cloud `async_activate` ordinal 4 (`put`) are `partial` +
    `escapes` for this one cause.
  - An AST count (all non-test files of HA) finds 0 value reads of `add_to_platform_start`
    anywhere (only calls: `entity_platform.py:916`). So with a complete trace, the name is
    "read only where followed" (no read at all) and the `escapes` path goes away.
  - Note: buienradar's `@override async_camera_image` is `typing#override`, a library call with
    no value model (`call_edges.callee` NULL). That function `escapes` on its own, but that is
    not the cause of the missing row: the receiver detail names `add_to_platform_start`.

### 2. Java/Kotlin role and the value-reading-scenarios row

- Role: reading a member of a class as a value through an object or a class name.
  - JVM field read: `GETFIELD/GETSTATIC owner.name`. javac writes the QUALIFYING type (the
    static type of the receiver expression), so the JVM also spells an inherited field through
    the subclass (`Sub.f`); the scanner keeps that spelling: `MethodFlow.java:1348-1349`
    (`field.owner + "#" + field.name + "."`). Every JVM field read has a trace, because every
    JVM receiver has a static type.
  - JVM method as a value: a method reference `obj::m` / `Base::m` is an `invokedynamic` whose
    implementation handle names the method; the scanner writes it as a `lambda` entry
    (`MethodFlow.java:1436-1455`). Every read of a method as a value has a trace. Python's
    `r.handler` (a bound method) has the role of `r::handler`.
  - There is no JVM case of "a read on a receiver of unknown type". That is the Python-only part.
- Looked up: "A function handed to a call, a nested function" -> row "A value a nested function
  captured ... A function handed on as a value adds the `escapes` path only where it reaches
  code the walk does not read (ruled 2026-12-02) ... a module decorator that hands it back to its
  own name, an import of it, a `b = a` binding, and `setattr(obj, name, f)` ... each only where
  every read of the name as a value is followed. A field write ..., a return, a library call,
  and a class-level name (its reads cannot all be found) keep `escapes`".
- Looked up: "Handler as a method reference" -> row "A bound method reference | the target's
  parameter is `external`, never the captured receiver | `TV:2295`" (the JVM `obj::m` role).
- Looked up: "A class attribute read on the method's own object" (ruled 2026-12-03, row 183):
  the lookup-order rule for a class attribute read on `self`. It is the rule the reader needs
  to map `Sub#m.` to the class that defines `m`.

### 3. Smallest fix

Two parts. Part A uses only existing mechanisms; part B needs one new fact key.

- **A. Reader (no scanner change):** in `_Uses.name_read`, for a class-level `C#m.`, count as
  reads of it every `field` read spelled `X#m.` where X is C, a class below C, or a class
  above C (`type_hierarchy` / the lookup order the 2026-12-03 rule already uses). Over-counting
  (a read that runs on another class's `m`) is safe: it can only keep `escapes`. A literal
  `getattr(obj, "m")` (a call on `builtins#getattr` with a string argument; the site exists) is a
  read of `m` too, and is not followed.
- **B. Scanner, the untraced reads:**
  - B1 (existing kind): `r.m` where `r`'s class is known and a class of the module defines
    `m` (a `def`, or a class-body write): write `field` `D#m.` for the defining class D, as
    `_defining_field` already does for a PEP 526 field ("as a JVM GETFIELD names it",
    `calls.py:2333`). Extend `_defining_field` from "declared field" to "class-body member".
    Same `field` kind, no format change.
  - B2 (new): `x.m` on a value of unknown class: write the attribute name on the `unresolved`
    entry, for example `{"kind": "unresolved", "attribute": "m"}`. The reader then takes a
    class-level name `C#m.` as read-only-where-followed only where no such entry names `m`
    (or where each one is itself followed, as an argument is today).
  - Why B2 cannot be done with existing capabilities: `_parameter_read`'s "call named as the
    attribute" is the only existing trace for an untyped receiver, and the resolver binds it
    as a CALL: on a local holding an object of a class with a method `m`, it would draw a
    call edge to `m` that the code does not make (a lie on the trace). The `unresolved` kind
    has no field for a name. `symbol` is a full symbol (`owner#name.`), and a symbol with no
    owner would change its grammar for every reader.
- Then `name_read` for `C#m.` = every read found by A and B1 is followed, and no B2 entry names
  `m` (or each one is followed). Module-level names keep today's exact check.
- Dynamic reads (`getattr(obj, name)` with a non-literal name, `vars()`, `__dict__`,
  `inspect.getmembers`) are not traced. That is the same as for a module-level name today
  (`getattr(module, name)`). Record it as an issue. Do not design for it now.

### 4. How the fix could make a wrong row, and the guard

- A missed read gives a wrong `resolved`: a class-level function handed to a library through a
  read the trace does not hold. Guards: A counts reads through every class above and below C;
  B2 makes every untyped read of the name visible; a name match is enough to keep `escapes`
  (no type needed). The remaining hole is dynamic `getattr`. Real HA shape:
  `getattr(entity, func)(**data)` CALLS the method in project code. That does not hand it to a
  library, so it is no `escapes` case.
- B1 changes the VALUE of `r.m` from `unresolved` to "the function". Other readers (a handler
  capture, `subscribe(path, r.cb)`) then name a handler where today they name none. That is the
  bound-method role of `TV:2295`, already ruled. But it moves rows: run `field_check.py` on every
  pin.
- Tests to write first: `r = Base(); lib(r.handler)` keeps `escapes`; `Sub.handler` handed to a
  library keeps `escapes`; `@callback def m` with no read gives the row; an untyped
  `x.handler` handed to a library keeps `escapes` (B2).

### 5. Counts

- OI-594's own count: 12 true py-home-assistant outbound rows missing (from the OI, not
  measured again).
- Measured (DB): the single cause `Entity#add_to_platform_start` gives 1178 `escapes`
  `bound_receivers` rows over 668 caller methods, 209 integrations.
- Measured (AST, HA non-test files): 4023 `@callback` methods in classes (2094 names). 738
  of those names are read as a value on `self`/`cls` (1451 reads; part A must follow them).
  81 names are read as a value on another receiver (710 reads; B1/B2 traces; by name, so this
  number is an upper bound).
- Cost: B2 adds one key to entries the scanner already writes (arguments, returns, field writes).
  It adds no rows.

### 6. Schema and dependencies

- Part A: no schema change. B1: no format change, but a scanner change, so every file is read
  again once (the reuse key holds Sextant's code). B2: **fact format change** (one optional key
  on `CallArgument`, `domain/facts.py:435`; `FACT_SCHEMA_VERSION` bump -> full re-scan once).
  "Format changes needed by the call graph approved in principle" applies, but it is a new
  fact field, so it goes to the user (principles gate).
- Depends on nothing else in this group. A12/B1 (one bound owner at `resolved`) is what
  turns the removed `escapes` path into a row.

---

## A15 / OI-596: a member module that imports its own files by the full package path

### 1. Today's behaviour

- `detect/python.py:411-446` `import_roots`: the setuptools `package-dir` / `packages.find.where`,
  hatch wheel `packages`, Poetry `packages.from`, `setup.cfg` `package_dir` / `find.where`;
  else `src/` where it holds `.py` files; else the module folder. The detector reads build files
  only (module docstring, `:5-10`). The only `.py` read is a text search for `sys.path` changes,
  and its result is only a note (`:518-529`).
- `imports.py:296-300` `owns`: the dotted path is matched against the module's own paths
  (relative to the import root).
- Example, measured: `examples/py-radio-transcription/backend/pipeline/transcription/pyproject.toml`
  has `[tool.setuptools] packages = []` -> no named root, no `src/` -> root = the member folder,
  so `processor.py` is module `processor`. `main.py:24` imports
  `backend.pipeline.transcription.processor`; `owns("backend/pipeline/transcription/processor")`
  is False, so the import names a library that is not there, and calls through it have no
  owner (audit A15: `common/gcp_helper.py` ->
  `backend.pipeline.common.clients.pubsub_client.PubSubClient`, a type no class).

### 2. What Python does; the Java/Kotlin role

- The real program: `backend/pipeline/transcription/Dockerfile`: `WORKDIR /app`,
  `ENV PYTHONPATH=/app`, `COPY backend/ ./backend/`,
  `CMD ["uvicorn", "backend.pipeline.transcription.main:app", ...]`. `sys.path` holds the
  repository root, so `backend` is a top-level package. The services' Dockerfiles do the same
  (`ENV PYTHONPATH=/app`). Locally, pytest runs at the repository root (root `pyproject.toml`,
  `[tool.pytest.ini_options]`). In its default `prepend` import mode, pytest puts the first
  folder above the test file that holds no `__init__.py` on `sys.path`: `backend/__init__.py`
  and `backend/pipeline/__init__.py` exist, so that folder is the repository root.
- The member's own `pyproject.toml` installs nothing (`packages = []`). The import works only
  because the run directory is the parent folder.
- Java/Kotlin role: the source root of a module (`src/main/java`). A Java class's package is
  written in the file (`package a.b.c;`) and must match the folder below the source root, so
  the root is derived from the code: `path = root / package / Class.java`. Python has no
  `package` line; the module's own absolute imports have the same role.
- Looked up: "import root / source root / module path" -> searched "Find it by role", "Mounts
  and prefixes", "Fields...", "Code that is not there": no row. The nearest: "Code that is not
  there | reasons `external`, `escapes`. A library that a project uses IS there." The design
  rule is §3e of `2026-11-06-python-reader-design.md` (the `import_roots` docstring cites it).

### 3. Smallest fix (a rule derived from the code)

Rule: for a module folder F at path `p1/.../pn` below the repository root, ancestor A_k is the
folder k levels above F. A_k is the import root where:
1. an absolute import in a non-test file of F is `p(n-k+1). ... .pn.X...`, with the first k parts
   EXACTLY F's path from A_k (an exact path match, not a name match), and `X` a file or package
   of F;
2. no import in F's files names a file of F by its short name (`import processor`). Where both
   kinds appear, the program is run in two ways: keep today's root and write a note;
3. the build files name no root (the existing rules come first).

The root then moves to A_k. Only the module's NAMES gain the prefix: F's own files stay the
module's files (`owns` still answers from F's files), so files of A_k outside F do not join
the module. Siblings (`backend.pipeline.common.*` from the transcription member) then name
paths outside the module and go to the library lookup as today (a separate question, OI-? "a
workspace sibling the Dockerfile copies"; not in this item).

Where: the detector reads no `.py` (rule 1 of its docstring), so either (a) the detector reads
the import lines of F's files (a change to the detector's "what it reads", text or `ast`, as the
`sys.path` search already reads `.py` text), or (b) the scanner decides the prefix before it
names the files (it already parses every file). (b) keeps the detector as it is. Either way it
is a derived rule, not a new word. It changes §3e of the design, so the user must approve it.

Not chosen: reading the Dockerfile's `PYTHONPATH`/`WORKDIR`/`COPY`/`CMD`. It is the real run
directory, but it is a new input with a shell-like grammar, and the self-imports already state
the same fact in the code.

### 4. How it could make a wrong root, and the guard

- A library whose top-level name equals F's first folder name: rule 1 needs the WHOLE prefix to
  be F's own path AND the rest to name a file of F, so a library match must copy F's folder path
  and file names. Probability: very low.
- A member run both from its own folder (Cloud Functions deploy the folder) and from the parent:
  rule 2 keeps today's root and writes a note. Measured: 0 short-name self-imports in every
  radio-transcription member.
- Symbols of these members change (`processor#...` -> `backend/pipeline/transcription/processor#...`).
  Handler names in the rows change once. That is correct, because they now match the
  Dockerfile's `backend.pipeline.transcription.main:app`.

### 5. Counts (measured, AST on every analysed member)

| Project / member | files | self-imports by full path | by short name |
|---|---|---|---|
| radio-transcription `backend/pipeline/common` | 55 | 41 | 0 |
| `backend/pipeline/evaluation` | 11 | 6 | 0 |
| `backend/pipeline/feed_change_webhook` | 11 | 10 | 0 |
| `backend/pipeline/normalization` | 11 | 3 | 0 |
| `backend/pipeline/notification` | 8 | 5 | 0 |
| `backend/pipeline/segmentation` | 35 | 67 | 0 |
| `backend/pipeline/transcription` | 19 | 29 | 0 |
| `backend/services/audio_segments` | 6 | 2 | 0 |
| `backend/services/feeds` | 9 | 5 | 0 |
| `backend/services/rules`, `local-whisper-api`, `model` | 81 | 0 | 0 |
| HA `packages/*`, `script/*` (6 members) | 150 | 0 | 121 (pytest-homeassistant 6, pylint-home-assistant 115) |
| polar `server`; rag-playground `backend` + 4 members | 1411; 44 | 0 | 5908; 21 |

8 of 13 radio-transcription members, 168 imports, change. 0 changes on every other pin. A module
at a repository root cannot have the shape. The rows gained are not measured (the audit's
task-7 shapes 1, 3, 4 on radio-transcription).

### 6. Schema and dependencies

No fact schema change. The 8 members' module paths change, so their files are read again once.
After that, per-file reuse holds. A design change to §3e (the user approves). It does not depend
on OI-594 or OI-595.

---

## OI-595: the definition of a test file

### 1. Today's behaviour

- `pytest_collection.py:93-102` `holds`: a file is test code where it is a `conftest.py`, or it
  is in a folder named `tests`/`test`, or it is below a `testpaths` entry, or its name matches
  `python_files`. `holds_folder` (`:83-88`) prunes `tests`/`test` folders and `testpaths`
  entries. Used by `scanner.py:499-526` `_python_files`.
- The probe (`scripts/probes/pytest_collection.md`) shows that pytest COLLECTS only
  name-matching files below `testpaths`. "Every file below `testpaths`" and "a folder named
  `tests`" are our own additions ("The user's ruling adds to what pytest collects").
- Example: Socorro `pytest.ini` `testpaths = socorro/` -> all 191 files below `socorro/` are
  test code, the production package among them.

### 2. Java/Kotlin role

- Role: the test source set (`src/test/java`, Gradle `testImplementation`). The JVM scanner
  reads only the compiled main output, so a test helper is test code by WHERE it is. A main
  class that a test uses is main code. A test class that main code uses does not compile
  (main cannot see the test set). So "a file production references is production" is the
  JVM's compile rule. Python has no source set.
- Looked up: "Test code" -> the row "A module that holds the settings of one deployment ... The
  module the pytest settings name with that key ... is test settings: no environment and no
  builder (the role of `src/test/resources/application-test.yml`, which is never read; ruled
  2026-11-26)". No row defines a test FILE. Searched "Find it by role", "Code that is not
  there": no row.

### 3. The derived rule, measured; then the smallest fix

**3a. The rule as briefed (import references only) is wrong on real code.** Script: today's
`PytestCollection` against "collected (`conftest.py` or a `python_files` match) ∪ files whose
every importer is test code; a file with no importer is production" (greatest fixed point over
the module's own `import` graph):

| Pin | files | test today | derived | test->prod | prod->test |
|---|---|---|---|---|---|
| bookwyrm | 790 | 206 | 215 | 17 | 26 |
| ctfd | 357 | 124 | 109 | 17 | 2 |
| dispatch | 717 | 59 | 76 | 1 | 18 |
| healthchecks | 658 | 237 | 221 | 35 | 19 |
| home-assistant | 20649 | 9314 | 9830 | 524 | **1040** |
| mealie | 705 | 209 | 212 | 5 | 8 |
| polar `server` | 2053 | 648 | 693 | 109 | **154** |
| radio-transcription | 451 | 185 | 282 | 20 | **117** |
| rag-playground `backend` | 32 | 6 | 13 | 1 | 8 |
| redash | 309 | 109 | 142 | 8 | 41 |
| tecken | 167 | 27 | 46 | 1 | 20 |
| weblate | 1317 | 287 | 451 | 3 | **167** |
| zulip | 2050 | 185 | 295 | 2 | **112** |
| Socorro | 358 | 191 | 117 | 74 | 0 |

The prod->test column is production code loaded BY A STRING, which only tests import:
`polar/app.py` (uvicorn `polar.app:app`), HA integrations (the loader imports
`homeassistant.components.<domain>` by name; `homeassistant/__main__.py`), weblate's Django
apps (`admin.py`, `apps.py`, `urls.py`, management commands: INSTALLED_APPS strings), zulip
`zerver/views/*` (URL conf strings), radio-transcription `backend/pipeline/common/*` (Docker CMD
strings). The test->prod column is mostly `tests/**/__init__.py` with no importer. Taking those
files as test code would drop real routes and calls (a missing row where the code shows the
call is false). The import graph cannot see deployment references (a Dockerfile `CMD`, an
INSTALLED_APPS string, an entry point, `importlib.import_module(f"...{x}")`).

**3b. The rule that holds (measured).** Python's own definition plus the user's 2026-11-26
sentence, applied only where a file is ALREADY a test candidate by location:
- test code = what pytest collects or loads: a `conftest.py`, or a name that matches
  `python_files` (default `test_*.py`, `*_test.py`);
- a file in a folder named `tests`/`test` is test code, unless a non-test file imports it
  (fixed point: a promoted helper's own imports promote too);
- `testpaths` is NOT a test location by itself. pytest only looks there; it collects only
  name-matching files there;
- every other file is production, imported or not (the deployment may load it by a string).

| Pin | test today | rule 3b | test->prod | prod->test |
|---|---|---|---|---|
| bookwyrm, ctfd, dispatch, healthchecks, home-assistant, mealie, radio-transcription, rag-playground, redash, tecken, zulip | as today | same | 0 | 0 |
| polar `server` | 648 | 636 | 12 | 0 |
| weblate | 287 | 285 | 2 | 0 |
| Socorro | 191 | 122 | 69 | 0 |

- Socorro's 69: the production package (`socorro/processor/*` with `processor_app.py`, which
  `bin/run_processor.sh` runs as a script; `socorro/external/*`, `socorro/lib/*`,
  `socorro/signature/*`, ...). This is the OI-595 fix.
- **Test helpers that would become production (measured):** polar `tests/fixtures/*` (11 files
  + `tests/__init__.py`), because `scripts/seeds_load.py:144-145` (a dev seed script,
  `pyproject.toml` task `seeds_load`) imports them. weblate `weblate/trans/tests/browser.py` +
  `__init__.py`, because `.devcontainer/doctor.py:29` (a dev-container check) imports them.
  By the user's words these are "referenced by non-test code", so they are scanned. Risk:
  `tests/fixtures/stripe.py` imports `stripe` and builds objects, `redis.py` uses `fakeredis`.
  They could give outbound rows that are fixtures, not the program's calls. Not measured.
  Record it. A dev script is not test code by any rule we have. Whether `scripts/` and
  `.devcontainer/` are production is a separate question for the user.

### 4. How the fix could make a wrong row

- 3a: drops real production (above). Do not build it.
- 3b: a production file in a `tests` folder that only a string loads (no import) stays test, as
  today (no change). A helper that only a dev script imports becomes production (polar 12,
  weblate 2). A file outside test folders that only tests use stays production, as today.
  Rows from it are the risk that exists today.
- The relative-import and `__init__` handling in the probe is approximate (one root plus `src/`).
  The design must use the scanner's own import resolution (`imports.py`).

### 5. Cost under per-file reuse

- References needed: only the imports OF production files that point INTO test-folder files.
  Production files are parsed by the scan anyway. For a kept (unchanged) file, the reuse record
  already keeps the `is_module`/`owns` questions it asked (`imports.py:291-311`
  `asked`/`answers`, `ReuseRecord.detail`). Its imports of module paths are among them, so no
  new parse is needed. This must be verified in the design: today a test-folder file is not in
  `index.modules`, so the question is asked but answers False.
- Order: scan production files, collect the module paths they import that are test-folder files,
  add those files, scan them, repeat until no file is added (one or two rounds on the pins).
- A class flip (a production file starts or stops importing a helper) is a file added to or
  removed from the scan. The existing per-file record handles that. Measured parse cost if
  re-parsed instead: `ast.parse` of 11,073 HA files = 7.8 s (the probe on 20,649 files: 20.7 s).

### 6. Schema and dependencies

No fact schema change. `pytest_collection.py` changes (`testpaths` no longer prunes;
`tests`/`test` folders become candidates, not final), plus a promotion step in
`scanner.py:_python_files`. Socorro's whole package is read for the first time (69 files).
Measure field pins and Socorro yield after. Independent of OI-594. The Socorro clone has no
`.sextant` result yet, so its rows are not measured.

---

## Summary

| Item | Existing mechanism fixes it | New concept | Count | Fact schema change |
|---|---|---|---|---|
| OI-594 | partly (A: hierarchy mapping in the reader; B1: `field` read on a typed object) | one optional `attribute` key on an `unresolved` entry (B2), for untyped reads | 12 rows (OI); 1178 `escapes` paths / 668 methods / 209 integrations from one cause (measured) | yes (B2), full re-scan once |
| A15/OI-596 | yes, a derived rule (self-import prefix = the folder path; changes §3e) | none (a design change, not a word) | 8 of 13 radio-transcription members, 168 imports; 0 elsewhere (measured) | no |
| OI-595 | yes (pytest's own rule + "imported by production" promotion, test folders only) | none; the import-only rule as briefed is refused by the data | Socorro 69, polar 12, weblate 2 test->prod; 0 prod->test (measured) | no |
