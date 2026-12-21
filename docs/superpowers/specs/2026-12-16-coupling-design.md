# Less coupling: each addition is one method or one module

**Status:** approach B chosen, and this design approved, by the user on 2026-12-16.
Issue SEXTANT-603. Branch `refactor/coupling`, worktree `.worktrees/structure`, from `main` 5094f3fe.
**Built:** all 8 parts, one pull request each: #158, #159, #162, #164, #165, #169, #170, and part 8.

## Intent

The user, 2026-12-16: "I want loose coupling and better encapsulation, such that adding function becomes
adding a class method or a module, rather than tangle code in multiple places. I'm willing to sacrifice
some readability for performance as well as extensibility and cleaner structure."

The structure refactor (#143–#157) made every file small. It did not separate the files from one another:
an addition still edits shared lists, shared dictionaries and long functions that every other addition
edits too.

## Measured (2026-12-16, `main` 5094f3fe)

The "before" column is `main` before the structure refactor (09eb39d4). Scripts and their output:
`.superpowers/coupling/2026-12-16/` in the main checkout (git-ignored). Task 1 of the plan moves the ones
the tests need to `scripts/`.

| | Before | Now |
|---|---|---|
| Largest import circle, type-only imports included | 3 modules | 18 (Python body reader), then 16 (value walk), 3, 3, 2 |
| Largest import circle at run time | 3 | 6 (value walk), then 3, 2 |
| Functions with more than 8 parameters | 20 | 28 |
| Private names that cross modules | 97 names, 155 places | 19 names, 57 places |

What an addition touches today:

| Addition | What is edited, with the evidence |
|---|---|
| A published table | `config_existence` (3c7234e6) edited 11 files: the schema, a reset, two inserts, the derivation map, the read query, the export query, two mask lists, the report, the API's copy of the report, the renderer |
| An engine | Its module and up to 9 central tables in 4 files: `_ENGINES`, `_RUNS_LAST`, `_DERIVES_ROWS`, `_WRITES_ONLY_THE_CHANNEL_EDGE`, `_STAGED`, `_NON_WIRE` / `_READS_THE_CONFIG_MODEL` (`endpoints.py`), `DEPENDENCY_GATED` (`dependencies.py`), `_GAP_ENGINES` (one in `service_identity.py`, one in `environment_divergence.py`) |
| A catalog word | `Catalog.matches` is an untyped dictionary that 50 modules of resolve read. 29 of its 78 words are read in more than one module; `mapping` is read in 9 |
| A resolve pass | An import, a reset at the right place, a call at the right line of `pipeline.resolve`, and often a field of `ResolveReport` that is filled in two places (`report_of`, `api/rendering.py`) |
| A table of facts for the value walk | A field of `ValueIndex` (87 fields, imported by 74 modules), and its line in a builder that takes 12 or 13 parameters. 43 of the 87 fields have exactly one reader |

Three more findings:

- **Resolve has no layers.** `values`, `shapes` and the 62 modules in the folder `resolve/` import one
  another in both directions. But the modules are almost layered: `values` reaches no module of `shapes`
  and no engine, `shapes` reaches no engine, and the folder `resolve/` mixes 13 modules that lie below
  `shapes`, 11 that lie between `shapes` and the engines, and 38 that lie above the engines.
- **Five caches are global mutable state** (GUIDELINES §8 forbids it): `_INDEX_BY_WORKSPACE`, `_BOUND`,
  `_BUILT`, `_BOUND_INDEX`, `_READERS`. 12 places call `cached_value_index`, each with the same catalog
  parameters, and the cache ignores them after the first call.
- **`by_name` means "this is Python".** The flag says that a call binds its arguments by name. It also
  decides whether class receivers, generic bases, type headers and settings fields are read. A third
  language cannot set one of them without the others.

## Approaches

| | What | Trade-off |
|---|---|---|
| A | Layers only: move modules, open the circles, test both | Lowest risk. A table still costs 11 edits |
| **B (chosen)** | A, and each feature owns all of itself behind a small contract | Reaches the goal. Changes real code, and the order of a run is read from a list of parts, not from one long function |
| C | Each rule registers itself and a general engine finds and runs it | One file per addition, but the order of rules decides which row survives, and it would be hidden. One call per rule and row is slow |

## The design

### The shape of every contract

One pattern, used five times: **a frozen dataclass of plain functions and data, one constant of it in the
module that owns the feature, and one tuple that lists the constants.** For example:

```python
# engines/derived_resource.py
ENGINE = Engine(style="derived_resource", read=words_of, derive=derive, turn=always(Turn.LATE), dependency_gated=True)

# engines/__init__.py
ENGINES: tuple[Engine, ...] = (annotation_driven.ENGINE, ..., derived_resource.ENGINE)
```

- No base class, so GUIDELINES §8 "composition over inheritance" holds and a default is a field default.
- The list is written by hand and read in one place. Nothing registers itself when it is imported, so no
  module changes global state, and the order is visible.
- An addition is one module and one line in one tuple. A missing line is found by a test: every module of
  the package that defines the constant must be in the tuple.

### Part 1 — Layers inside resolve

`application/resolve/` becomes six packages. Each imports only from packages below it.

| Package | Holds | From today |
|---|---|---|
| `passes/` | What runs once per resolve, after or around the engines, and `pipeline.py`, `endpoints.py` | 38 modules of `resolve/` |
| `engines/` | One engine per catalog style. **No engine imports another engine** | as today |
| `rules/` | What several engines and passes ask beyond a shape: configuration, conditions, request parameters | `active_profiles`, `agreed_config`, `condition_evidence`, `condition_types`, `config`, `effective_annotations`, `parameter_annotations`, `parameter_rules`, `registration_conditions`, `request_param_calls`, `request_reads` |
| `shapes/` | Routes, chains, mounts, payloads | as today |
| `values/` | The value walk, and `parameter_markers` (it is in the walk's circle today) | as today |
| `base/` | The index of facts and the small readers that everything stands on | `bean_injection`, `beans`, `capabilities`, `conditions`, `dependencies`, `dispatch`, `effective_calls`, `open_questions`, `settings_fields`, `type_lattice`, `value_index`, `written_types` |

- An import-linter contract (`layers`, exhaustive) holds the order, and an `independence` contract holds
  "no engine imports another".
- No import goes up today. Two go from engine to engine, and those names move down: `_field_types` and
  `annotated_symbols`. The names that passes take from inside an engine move down too:
  `effective_annotation_uses`, `handler_of`, `CLIENT_KEYS` and `validate_client_keys`. `metadata_from`
  needs its engine's direction rule, so it moves with the words in Part 3.
- The small circles open: `contracts` ↔ `parse_binding` ↔ `payload_rooting`, `imports` ↔ `typing_rules` ↔
  `generic_classes`, `agents` ↔ `agents.tradewind` (`DEFAULT_MAX_TURNS` moves to a module of its own).
- The 19 private names that cross modules get public names, so the list of
  `test_crossing_names_are_public.py` is empty.
- The identical copies that the final review listed become one definition each (`_implemented_interfaces`,
  `_mime_list`, `_stale_sentence`, `_alternatives`, `VIRTUAL`). Where one public name has two meanings
  (`supertypes_of`, `question_identity`, `LITERAL_KINDS`, `OBJECT`, `call_of`, `named`, `verb_of`), each
  meaning gets its own name.

This part only moves and renames.

### Part 2 — The resolve, its passes and its engines

**`Resolve`** is the one object of a run: the workspace, the loaded catalogs, the capabilities, and what
the run keeps. It lives in `base/run.py`, and it names nothing above `base`:

- `resolve.kept(build)` gives `build(resolve)`, built the first time and kept until
  `resolve.bindings_changed()`. It is the mechanism of `Workspace.once`, which refuses these builders
  because they read a derived table (`bound_receivers`). `bindings_changed()` is called where
  `reset_value_index` and `forget_bound_positions` are called today.
- The module that owns a builder also owns the function that asks for it. For example, `values/` has
  `shared_index(resolve)`, which is `resolve.kept(build_shared_index)`. So `base` does not import `values`.
- This replaces `_INDEX_BY_WORKSPACE`, `_BOUND` and `_BOUND_INDEX`. The two others, `_BUILT` and
  `_READERS`, are tied to one value index today, and they become folds of that index (Part 4). Until Part
  4, they too are kept by `Resolve`.
- **Who takes it:** a function that asks for something kept, or that calls one that does. A function that
  reads only facts and tables keeps its `workspace` parameter.

**There are three value indexes, not one, and they stay three.** The shared index is for everything that
runs after the binding. The binding builds its own, without `not_hand_offs` and `hand_off_effects`
(`receiver_binding.py`), and the shadow pass builds its own, without `returns_arguments` (`shadow.py`).
One index for all would change which receivers are bound, so it would change rows. Each of the three
becomes a named constant that states what it leaves out. Whether the binding *should* leave these out is a
question about the answers, not about the structure: Part 2 records it as an issue, with a measurement.

**`Pass`** has a name, `run(resolve) -> Outcome`, the tables it empties first, and `after`: the passes it
must follow, with the reason. `PASSES` is the order, written by hand as today. A test checks every `after`
against it, so the reasons that are comments in `pipeline.py` today become facts that a test reads. The
order is not computed from `after`: several orders would satisfy it, and the order decides which of two
rows survives.

**`Engine`** has:

| Field | Replaces |
|---|---|
| `style`, `derive(resolve, catalog, words)` | `_ENGINES`, `_bound`, `_READS_THE_CONFIG_MODEL` |
| `read(catalog) -> words` (Part 3) | the checks at the start of each `run`, and the engine's lines of `_WIDENED_KEYS` |
| `turn(catalog, words) -> Turn`: `CHANNEL_NAMES`, `OBSERVED`, `LATE`, `STAMPS` | `_WRITES_ONLY_THE_CHANNEL_EDGE`, `_RUNS_LAST`, `_DERIVES_ROWS`. Within a turn, inbound first and then the file name, as today |
| `mints_endpoints(catalog, words)` | `_NON_WIRE`, `_derives_endpoint_rows` |
| `dependency_gated` | `DEPENDENCY_GATED` |
| `prepare(resolve, batch)` | `_STAGED` and the direct call of `annotation_driven.stage` |
| `gaps`: `Gaps(ask, gated)` or nothing | The two `_GAP_ENGINES`. `gated=False` (four styles): asked of every catalog, a skipped one too, as `service_identity.py` does. `gated=True` (`derived_resource`): asked only where the catalog ran, as `environment_divergence.py` does. The two passes stay, and each keeps its own rule for equal questions |

ARCHITECTURE §7 has listed `Engine` as a Protocol in `application/ports` since the first design, and none
exists. The contract lives in `resolve/engines/engine.py`, because its functions take `Resolve` and no
outer group implements it. ARCHITECTURE §7 says that from this part on.

### Part 3 — A catalog word has one owner

Each engine has one module, `words.py`, that turns `catalog.matches` into a frozen dataclass: every word
is read once, checked once, and has a type. A block that several styles share (`roots` and `steps`,
`mount`, `client_base`, `request_params`, `request_body`, `path_join`, `mapping`'s shared keys) has one
owner module in `shapes/` or `rules/`, and the engine's record holds that record.

- Every engine, pass and shape takes the record, never the dictionary. A test allows `.matches` only in
  the owner modules and in `ingress/catalogs`.
- Three readers have no fixed word, and each has its answer:
  - `settings_modules.py` reads the word that a config model names. The module that reads the config model
    owns it.
  - `stitch/gateway.py` (`route_model`) is an owner too. It takes the catalog, so `api/system.py` no longer
    reads the dictionary.
  - `shadow.py` walks every word of every style on purpose, to find a new one without a change. It is the
    one permanent exception, and the test names it with this reason. It writes a review table that nothing
    reads.
- `Engine.read` runs for every loaded catalog before any table is emptied, as `_shape_checked` does today.
- **One visible change:** a wrong word in a catalog that is *skipped* (its capability is missing) is
  refused when the catalogs load. Today most words are checked only when the engine runs, so the mistake
  stays hidden until the capability arrives. `_shape_checked` already states this rule for its own keys.
  Shipped catalogs are all valid, so only a user's own broken catalog sees it.

Adding a word is then one field and its check in the owner module, and the code that uses it.

### Part 4 — The value index holds records, and a reader owns its own tables

- The index keeps what it is built from as records that exist already in `values/index_reads.py`:
  `calls` (`CallSites`), `edges` (`ValueEdges`), `declared` (`Declarations`), `writes` (`FieldWrites`),
  `reached` (`CallEdges`), and one new record `stated` for what the catalogs state. They are no longer
  copied into 87 fields.
- A table that one module reads is built by that module: `index.fold(build)` gives `build(index)`, built
  the first time it is asked for and kept for the life of the index. It is `Workspace.once` for the
  index. A run that never asks never pays.
- A memo that one collaborator owns lives with that collaborator through the same call.
- **What a binding round does to a fold.** A round changes four tables of the index: `callers`, `callees`,
  `called_at` and `reached`. Each fold states one of three rules, and they are the three that
  `receiver_binding.py` applies today:

  | Rule | Meaning | Today |
  |---|---|---|
  | dropped (the default) | Built again after the round | `objects`, `recipes_read`, `markers_kept` |
  | kept | It reads none of the four tables, so it is carried to the next round | `declared_memo`, `slots_memo`, and the single-reader tables |
  | filtered, with a function | The entries that read nothing that changed are carried | `suffixes` (`suffixes_kept`) |

  A forgotten rule is then slow and never wrong. A test builds each "kept" fold on an index whose four
  tables refuse to be read. If one reads them, that is a fault of today: it is brought up, not hidden.
  The binding with `incremental=False` still gives the same table as the normal one (the test exists).
- **`CallRules` replaces `by_name`.** It is one record, chosen once from the fact `module.lookup`, with one
  field per question: are arguments bound by name, what is the lookup order, do classes receive calls, are
  there type headers, are there settings objects. Code asks the question it needs. A new language is one
  new constant. This records no new fact and no new word: `module.lookup` keeps its two values.

### Part 5 — The value walk without a circle

Each collaborator holds the whole `Walk` today and reaches every other collaborator through it. The calls
between them are few (18 methods), and they make no circle apart from two methods.

- `values/walking.py` is a leaf module with the Protocol `Walking`: what a collaborator may ask of the
  walk (`resolve`, `entry`, `entered_window`, `depends`, `depended`).
- Each collaborator takes `Walking`, and by name the collaborators it uses. The core builds them from the
  bottom up.
- `Objects.frame_in` and `Bindings.from_outside` move to modules below both of their callers. With these
  two moves the graph has no circle (measured).
- The 19 parameters of `Walk` become `Reader`, a frozen record of what one kind of reader asks for.
  `readers.py` holds one constant per kind.

### Part 6 — The Python body reader without a circle

Reading Python is recursive: a statement holds expressions, and an expression can hold a body. That
recursion goes through one leaf Protocol, `Reading`, with three entries: `value(expression)`,
`read(statements)` and `invoke(call)`. Each collaborator takes `Reading`, and by name the collaborators it
uses.

With these three entries, two circles are left (measured): `callees` ↔ `names`, and `bodies`, `calls`,
`declarations`, `expressions`, `functions`. Small moves open them (`Names.local`, `Expressions.format`,
`Declarations.symbol` and `.functions`, `FunctionBodies.write_return` and `.read_lambda`). The plan names
the target of each.

`Expressions.value` is one chain of about 20 `isinstance` tests. It becomes a table from the node's type
to the method that reads it. A new expression form is one method and one line. `Statements.read` likewise.

### Part 7 — A table owns all of itself

`storage/duckdb/tables/` has one module per table and per view. Each holds one `Table`:

```python
TABLE = Table(
    name="config_existence",
    columns=(
        Column("environment", "TEXT", PLAIN),
        Column("expression", "TEXT", JSON_GRAMMAR),   # how the export masks it
        ...
    ),
    order=("environment", "key", "route", "position", "via", "kind", "expression"),
)
```

- `Table` gives the `CREATE` statement, the reset, the plain insert, the ordered read, and the export with
  its masks. A statement with real logic (`derive_endpoints.sql`, `insert_resolved_config.sql`) stays a
  `.sql` file that the table's module names.
- **Every column states how the export masks it, and there is no default.** Today a new column must be
  added by hand to the right `UNION` list in `bundle_export.py`. It was forgotten once for a column that held a
  credential, and only a review of the bundle found it (the comment there records it). With this part, a column without a mask cannot be
  written.
- **A mask also stages the values it masks, with one stated exception.** The export first collects the
  values to mask, and then replaces them. A view that only passes on a column of a base table states
  `carried("bean_conditions", "evidence")`: the same mask, and no second evaluation of the view. A test on
  a fixture with a secret in each kind of column checks that every value of a carried column is a value of
  the column it names, so a carried column cannot mask nothing.
- The names that the rest of the code asks for (`config_existence_insert`, `config_existence`) stay, so
  the `Workspace` port does not change.
- `schema.sql`, `_NAMED_DERIVATIONS`, `EXPORT_QUERIES` and the mask lists go away. The reasons written as
  comments in `schema.sql` move to the columns they explain.

### Part 8 — A document section owns what it reads

`egress/render/sections/` has one module per section of the document. A `Section` has the tables it
`reads` and `build(document) -> Built`. `SECTIONS` is the order of the document.

- `Built` holds the blocks, and the places where an overlay claim can go, as offsets in these blocks. The
  function that joins the sections turns the offsets into positions of the document.
- A section never depends on what another section did. The one case today is the attribution that the
  outbound section does not repeat. It becomes a function of the rows (`attributed_inbound(document)`),
  which both sections call.
- `ResolveReport` keeps its counts (and gets `endpoint_count`, which the progress line and the summary
  print), and it loses its 11 lists of rows. `resolve` returns no rows.
- The rows are loaded in `api/`, by one function that reads the tables that the sections, the index and
  `metadata.json` declare. `analyze` and `render` both call it, where today each fills every field
  itself. `application` does not learn what a document needs.
- The 15 parameters of `assemble_module_document` become one record, `Document`.
- The renderer still cannot reach the workspace. It gets rows.

### The result for each addition

| Addition | Today | After |
|---|---|---|
| A published table | 11 files | The table's module, the pass that fills it, the section that shows it. The schema version line (`domain/version.py`) stays, as D01 asks |
| An engine | its module and up to 9 shared tables | Its module and 1 line |
| A catalog word | often 3 to 9 files | Its owner module and the code that uses it. The documents and the vocabulary approval stay (GUIDELINES §5.1, §8.9) |
| A pass | 3 or 4 places in the pipeline and the report | Its module and 1 line |
| A fact table of the walk | `ValueIndex`, a builder, a record | One function in the module that reads it |
| A Python expression form | a branch in a chain of 190 lines | One method and 1 line |

**A limit that stays:** a new fact from source code has two sides, the language reader that writes it and
the code in resolve that reads it. That line is the isolation between languages and resolve.

## Performance

GUIDELINES §8.7: cost is a design input. The gates, for each part:

- **Memory:** the Home Assistant peak footprint is at most 9.91 GB (the ruled budget). It was
  8,991,629,400 B on #156.
- **Time:** the time of resolve on Home Assistant is measured before and after Parts 2, 4, 5 and 6, on the
  same machine. A part that is more than 5% slower does not merge until the cause is found.
- **No new read or pass.** No part adds a query, or a call per row. `Pass`, `Engine`, `Table` and `Section`
  are called once per run or per catalog. `fold` is one dictionary read per walk, not per position: a
  collaborator asks when it is built.

The baseline for the time gate, Home Assistant on 5094f3fe (2026-12-16, one run, other sessions active on
the machine): 1,827 s in all, and the peak memory footprint is 8,654,627,216 B.

| Pass | Time | Parts that touch it |
|---|---|---|
| `bind_receivers` | 1,158.6 s (round 1: 223 s for 45,353 sites; round 2: 848 s for 2,762; then 56 s, 4 s, 1 s) | 4, 5 |
| `derive_endpoints` | 354.5 s | 2, 3, 4, 5 |
| `record_service_identity_gaps` | 31.1 s | 2, 3 |
| `record_routing_conflicts` | 29.1 s | 2 |
| `load_facts` | 18.5 s | 7 |
| `derive_endpoint_shapes` | 15.7 s | 2, 3 |
| Every other pass | 11.2 s or less each | |

So the time of a resolve is the value walk. The rules for folds in a binding round (Part 4) decide most of
it: a fold that is dropped where it is kept today is built again in five rounds.

## How each part is checked

As in the structure refactor, and with its tools:

1. **No row, fact or document changes.** `facts_diff.py` on the 48 fixtures after each code commit (facts,
   and every table of the workspace). At the end of each part: the 13 Python and 6 JVM pins, identical
   rows and identical documents.
2. Part 7: the description of every table and view (`DESCRIBE`) and each bundle are identical before and
   after. For the masks, the bundle of a fixture with a secret in each kind of column is identical.
3. The full suite once per part, lint, `guard_check.py` on the changed files, and one review per part.
4. Tests that reach into moved code get a new import or a new target and nothing else. A test of
   `pipeline`, `endpoints` or a loader list that this design removes is rewritten to the new contract, and
   the part's report names it.
   About 75 calls in tests run one engine directly (`config_join.run(workspace, catalog)`, 65 of them in
   `test_config_join.py`). A helper in `tests/` builds the `Resolve` and the words and calls the engine, and
   only the called name changes. No assertion changes.

### The 28 wide functions, and the part that narrows each

A function is narrowed in the part that rewrites what it takes. No option, flag or public signature
changes.

| Part | Functions |
|---|---|
| 2 | `_resolve_method`, `read_dependant`, `_bound` (`supertype_derived`), `_body_parameter`, `rows_of`, the constructor in `mounts.py` |
| 3 | The 7 of the fluent engine (`_derive_row`, `kept_row`, `_write_variants`, `served_path`, `accepted_path`, `row_parts`, `_owner_rows`) |
| 4 | `_fact_tables`, `_catalog_tables` |
| 5 | `Walk`, `producer_paths`, `producers_of` |
| 8 | `render_module_document`, `assemble_module_document`, `write_index`, `write_metadata`, `write_manifest`, `analyze`, `validate_and_finish`, `enrich_outcome_of`, `_run_analyze`, `_analyzed` (the last five pass the same options one by one. They take one record, defined in `application`, because `application` cannot import the `AnalyzeOptions` of `api`) |

### New structure tests

Each is a ratchet, as the size tests are: today's breaks are listed, and the list only gets shorter.

| Test | At the end |
|---|---|
| No import circle in `src/sextant`, type-only imports included | empty list |
| A function has at most 8 parameters (`self` not counted) | empty list |
| The layers of resolve, and engines that do not import one another | import-linter contracts |
| `.matches` is read only by the owners of words | the owners, and `shadow.py` |
| No mutable state at module level | empty list |
| **An addition is one place** | A test defines, in the test file alone, a small engine, a pass, a table with a masked column, a section and a fold, and runs them end to end. It edits nothing in `src` |

## The parts as pull requests

Eight pull requests, in this order. Each one stands alone, and work can stop after any of them.

| PR | Part | Kind | Main risk |
|---|---|---|---|
| 1 | Layers, names, the structure tests | moves | 126 test and script files import resolve |
| 2 | `Resolve`, `Pass`, `Engine` | rewire | the order of the engines, and the life of a cache |
| 3 | Words | rewire | the largest: 50 readers. One commit per engine |
| 4 | The value index, `CallRules` | rewire | memory and time |
| 5 | The value walk | rewire | a lost dependency record gives a wrong `resolved`. `test_nested_walks_pass_their_reads` guards it and is widened first |
| 6 | The Python body reader | rewire | the order in which facts are written |
| 7 | Tables | rewire | the masks |
| 8 | Report and sections | rewire | byte-identical documents |

## Non-goals

- No new output: no new fact, catalog word, row, table, or line in a document.
- The catalog format, the fact format and the workspace schema do not change. A workspace from before
  opens as it does today.
- The JVM extractor (Java) is not in scope. Its size was corrected in #156, and its coupling was not
  measured here.
- The 35 functions over 100 code lines (OI-618) are taken apart only where a part rewrites them.
- No new language and no new framework. This work makes room for them.

**Anti-goals:** a framework for plug-ins; a computed order; a contract with a field that nothing uses; a
wrapper that only passes a call on.

## Principles check

- **What is it an instance of?** GUIDELINES §8: single responsibility, composition, "extension points are
  explicit interfaces", "no new global or static mutable state", "dependencies flow inward", and
  "architecture rules are enforceable".
- **Existing mechanism reused:** import-linter (`layers` with `exhaustive`, as in the outer contract);
  `Workspace.once` is the model of `fold`; the records of `values/index_reads.py`; the ratchet of
  `tests/architecture/ratchet.py`; `facts_diff.py`, `field_check.py`, `guard_check.py`.
- **Removing the cause beats detecting it:** a table's masks live on its columns, so no test has to find a
  forgotten one; the report is built by one function, so two copies cannot differ.
- **Code shapes read:** none is read differently, so no row of docs/value-reading-scenarios.md changes.
  The walk keeps every rule of that file. The word table there names files that move, and each part
  updates the paths it moves.
- **New concepts (GUIDELINES §8.9):** none that a reader of the output can see. `Turn`, `Pass`, `Table`,
  `CallRules` and the others are names in code. No entry of `vocabulary.yml` changes.
- **Measured first:** the numbers above come from the code of 5094f3fe and from the commits named.

## Calls I made (correct any)

1. **The order of passes stays a list written by hand.** The short description of approach B said that the
   order is read from what each part declares. Each pass declares what it must follow, and a test checks
   the list. A computed order could change which row survives without anyone seeing it.
2. **A frozen record of functions, not an abstract class.** It gives the same "one object per feature",
   with no inheritance and no empty methods.
3. **A wrong word in a skipped catalog is refused at load** (Part 3).
4. **The 5% limit on time.** The earlier ruling set a limit on memory only. This one follows from the
   user's new word on performance.
5. **The order of the pull requests** puts the safe moves first and the value walk after its index.
6. **The three value indexes stay three** (Part 2), because one would change rows.
7. **A fold is dropped by a binding round unless it states that it can be kept** (Part 4).
8. **`shadow.py` is the one permanent exception** to "a catalog word has one owner" (Part 3).
9. **`analyze` and the stages are narrowed too** (Part 8), so the test for 8 parameters has no exceptions.

## Left to the builder

- Names of modules and records that this document does not fix.
- The cut of commits inside a part, as long as the checks of the part pass.
- Which small method goes where in Part 6, as long as the circle test passes.
