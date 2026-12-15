# Refactor map g3b: Python libraries, imports, project headers, Python detector

Read from `HEAD` `508589c7` (corrected in part 8A; the draft was read at b2c334ea, before the
`calls.py` split and the g5-g7 rulings). "Code" = code lines (`scripts/code_lines.py`);
line numbers are physical lines of `508589c7`, decorators included.

**How this map was made (8A).** An AST pass over every top-level unit and every method of
`Libraries`, `ProjectHeaders`, `_BuildFiles` and `PythonDetector` reads every name a unit loads
(module names, `self.<attr>` reads and writes, string annotations), and groups them by the
proposed module of each unit: "Calls between modules" below is that pass's output. Readers of a
crossing name were checked in every `src`, `tests` and `scripts` file. Cycles: Tarjan over every
import statement of `src/sextant` (any level, `TYPE_CHECKING` included). Estimates = moved code
lines + new glue + an import block (one line per `from` statement that fits in 100 columns, else
names + 2); treat the import part as +-5. None of the four files has `from __future__ import
annotations`: an annotation is evaluated when its `def` or class runs (Python 3.12 floor), so an
annotation-only read is a run-time import edge.

**Rules this map follows.** One job per module and per class, in one sentence with no "and".
A name goes where its readers are (ruling 7-readers); a name read by two or more modules sits in
the lowest module they all import and is that module's entry point. No import cycle, at run time
or under `TYPE_CHECKING`. Moves first, then one rename commit per original file (ruling
4C-names; a name another module already gives another object is not taken, as in g7). Every
memo, cache, budget and flag keeps its scope.

## Summary

| File now | Code | Proposed files (est. code) |
|---|---|---|
| ingress/extract/python/libraries.py | 1880 | library_files 284, library_tables 175, library_core 22, library_overloads 335, library_calls 450, library_attributes 120, library_headers 417, libraries 255 |
| ingress/extract/python/imports.py | 678 | version_tests 113, import_roots 78, imports 498 |
| ingress/extract/python/project.py | 578 | module_header 134, project_types 158, project 335 |
| ingress/detect/python.py | 571 | python_build_files 198, python_environments 93, python 300 |

13 new modules; the 4 files keep their names. Largest: `imports.py` 498 (2 under the target;
the step measures it), `library_calls.py` 450. No function is over 100 code lines except
`_class_bodies` (102, listed; moves whole to `library_headers.py`). No class is taken apart
inside a job: `Libraries` and `ProjectHeaders` become a core plus collaborators built once per
core.

Import graph, leaf first (every edge counted, `TYPE_CHECKING` too; arrows are "imports"):
`version_tests` <- `imports` <- `library_files` <- `library_tables` <- `library_core` <-
`library_overloads` <- {`library_calls`, `library_attributes`, `library_headers`} <-
`libraries`; `import_roots` is a leaf; `module_header` <- `project_types` <- `project`;
`python_build_files` <- `python_environments` <- `python`. No new module imports `libraries.py`,
`project.py` or `detect/python.py`, at run time or under `TYPE_CHECKING`.

Today's package-level cycle that touches these files: `imports` <-> `generic_classes` <->
`typing_rules` (`imports.py` imports `ClassShape`, `Hierarchy` under `TYPE_CHECKING`;
`generic_classes` imports `imports.is_typing`, `typing_rules` imports `imports.resolve` and
others). It is older than g3b and no step adds to it: the protocols that read `ClassShape` stay
in `imports.py`. Recorded, not fixed here (§3): it is in the scope of SEXTANT-603, the
coupling follow-up after this plan.

---------------------------------------------------------------------------------------------------
## 1. `ingress/extract/python/libraries.py` (1880 code, 2427 physical)

**Size.** Class `Libraries` 249-1742 (1242). Functions over 50: `_class_bodies` 1347-1463 (102,
listed in `test_function_size`), `headers` 1125-1230 (82), `_fits_type` 905-994 (82),
`_built_class` 2248-2311 (54), `_choose` 752-814 (52), `_construct` 622-672 (51). Imports 80.

**Jobs** (lines, code).
- F. Find where a library module's file comes from (245, + the files part
  of `__init__`): consts `_TYPED_MARKER` 135, `_STUB_METADATA` 136, `_SOURCE_SUFFIXES` 137,
  `_VERSIONS_LINE` 139; `_Provider` 160-169, `_Source` 172-177; methods `identity` 313-321,
  `fingerprint` 323-341, `_target_of` 1582-1590, `_source` 1636-1652, `_is_file` 1654-1661,
  `_names` 1663-1674, `_available` 1676-1687, `_provider` 1689-1727, `_other_distributions`
  1729-1742; functions `_normalize` 1985-1987, `_site_packages` 1990-1994, `_python_version`
  1997-2012, `_RELEASE`/`_LEVELS` 2016-2017, `_python_release` 2020-2046, `_stdlib_versions`
  2049-2059, `_version` 2062-2064, `record_files` 2067-2087, `top_level_names` 2090-2109,
  `_name_and_version` 2112-2124, `_covers` 2127-2128, `_stub_version` 2131-2134. `__init__`
  lines 259-278 (`_typeshed` .. `_others`), 284-285 (`_providers`, `_sources`), 294
  (`_listings`).
- T. Read the top-level bindings of a library module's tree (169):
  `_Entry` 182, `_Table` 185-207; functions `_bind` 1820-1821, `_bound` 1824-1858, `_bindings`
  1861-1906, `_listed` 1909-1918, `_either` 1921-1934, `_alias_name` 1941-1942, `_from_base`
  1945-1953, `_statements` 1956-1973; methods that use no `self` state, which become module
  functions: `_class_body` 1549-1563, `_class_node` 1565-1580.
- C. Follow a library name to its definition (the core, 180 with all of `__init__`):
  `__init__` 252-311 (the rest: `notes` 280, `_inside` 283, `_table_cap` 288, `_binding` 290,
  `_tables` 291, `_index` 296, `_recording` 302, `_shapes` 305, `hierarchy` 311),
  `_version_tests` 343-350, `member` 354-388, `shape_of` 674-690, `_defining` 1488-1510,
  `_entry` 1512-1535, `_exports` 1537-1543, `_is_class` 1545-1547, `_names_a_class` 1592-1598,
  `_scope` 1600-1607, `_table` 1609-1634; function `_distinct` 1937-1938.
- A. Read the type a library variable or attribute is written to hold (105): `variable_type`
  390-420, `attribute_type` 422-461; `_OTHER` 2377, `_UNTYPED_PROPERTY` 2379,
  `_written_attribute` 2382-2427.
- K. Give the type a library call, construction or metaclass call returns (410): `_Function`
  246; methods `call_returns` 463-489, `_call_returns` 491-532, `defines_coroutine` 534-547,
  `metaclass_call` 549-602, `construct` 604-620, `_construct` 622-672, `_defining_class`
  692-716, `_gives_a_class` 718-729, `_function` 731-748, `_filled` 816-845, `_solve` 847-866,
  `_as_base` 868-879, `_unimported` 881-890, `_is_imported_variable` 892-903; `_UNPACKED` 2188,
  `_INSTANCE` 2193, `_CALL` 2195, `_makes_type_variable` 2198-2205, `_member_name` 2208-2210,
  `_argument_key` 2213-2217, `_type_key` 2220-2224, `_symbols_of` 2231-2238, `_built_class`
  2248-2311, `_callable` 2314-2342. `__init__` lines 301, 307, 309-310 (`_functions`,
  `_variables`, `_answers`, `_made`).
- O. Choose the overloads a call's arguments fit (314): methods `_choose` 752-814, `_fits_type`
  905-994, `_members` 996-998, `_fits` 1000-1043, `_fits_form` 1045-1088, `_open_callable`
  1090-1097, `_is_any` 1099-1104, `_alias` 1106-1121; `_TYPE_OF` 152, `_PROMOTIONS` 153-157,
  `_is_overload` 2140-2145, `_bind_arguments` 2148-2180, `_TYPING` 2183, `_CALLABLE_MODULES`
  2184, `_DEPTH` 2186, `_RECEIVER` 2191, `_type_at` 2227-2228, `_any_fits` 2241-2245,
  `_is_callable_form` 2345-2347, `_is_type_variable` 2350-2359, `_alternatives` 2362-2365,
  `_is_name` 2368-2369, `_text` 2372-2373.
- H. Write the type headers of the library types a module refers to (376): methods `headers`
  1125-1230, `_generics` 1232-1254, `_declaration` 1256-1283, `_class_declaration` 1285-1321,
  `_in_order` 1323-1345 (static), `_class_bodies` 1347-1463, `_module_symbols` 1465-1484;
  `_PACKAGE_MANAGER` 134, `_C3_ROOT` 142, `_TYPE_KINDS` 145-147, `_Declared` 210-222, `_Bodies`
  225-235, `_WholeModule` 238-240, `WHOLE_MODULE` 243, `referenced_types` 1748-1775,
  `called_types` 1778-1801, `_type_symbols` 1804-1807, `_argument_symbols` 1810-1814,
  `_prefix` 1979-1982. `__init__` line 299 (`_symbols`).
No rest.

**Calls between jobs (measured).** `self.x` = a method or attribute of `Libraries` today.
- C -> F (`self._source`, `self._provider`, `self._target_of`, `self._declared`,
  `self._stdlib`, `self._python`, `self._release`; in `__init__` `_Provider`, `_Source`,
  `_STUB_METADATA`, `_normalize`, `_python_release`, `_python_version`, `_site_packages`,
  `_stdlib_versions`, `top_level_names`, which move with F's part of `__init__`);
  T (`_Entry`, `_Table`, `_bind`, `_statements`, `self._class_body`, `self._class_node`);
  K (`_Function`, annotation of `_functions`, which moves with K). C reads nothing of A, O, H.
- A -> C (`self.member`, `self._table`, `self._scope`, `self.shape_of`, `self.hierarchy`, the
  two flags), F (`self._target_of`), T (`_statements`, `self._class_node`).
- K -> C (`self._defining`, `self._names_a_class`, `self._scope`, `self._table`,
  `self.shape_of`, `self.hierarchy`, the two flags), F (`self._target_of`), T (`_Table`,
  `_statements`, `self._class_body`), O (`self._choose`, `_TYPE_OF`, `_type_at`, `_is_name`,
  `_is_callable_form`, `_is_type_variable`).
- O -> C (`self._defining`, `self._scope`, `self._table`, `self.shape_of`, `self.hierarchy`).
  O reads nothing of K, A, H.
- H -> C (`self._names_a_class`, `self._scope`, `self._table`, `self.shape_of`,
  `self._index`, the two flags), F (`_Provider`, `self._target_of`), T (`_Table`).
- T -> F (`_Source`). F -> nothing.
- No collaborator calls another except K -> O. C calls A, K, H only as the `LibraryNames`
  protocol face (`ModuleIndex(frozenset(), self, ...)` hands the core to `file_facts` and
  `bind_names`, which call back `member`, `call_returns`, `shape_of` while H reads a library
  file): a call loop through one object at run time, no import edge.

**State and scope (per `Libraries` object today, per `Libraries` object after).**
- Core: `_tables` (LRU `OrderedDict`) with its budget `_table_cap`, `_binding`, `_shapes`,
  `hierarchy` (`Hierarchy(self.shape_of)`), `notes` (the scanner reassigns it:
  `libraries.notes = []`, scanner.py lines 211, 286; only `_entry` appends), `_index`, the two
  flags `_inside`, `_recording`.
- F: `_typeshed _commit _site _python _release _stdlib _stubs _installed _declared` (set once),
  memos `_others` (lazy), `_providers`, `_sources`, `_listings`.
- K: memos `_functions`, `_variables`, `_answers`, `_made`. H: memo `_symbols`. A, O, T: none.
  Per-table caches (`Table.scope`, `.classes`, `.versions`) live on the tables in `_tables`.
- Each collaborator is built exactly once, in `Libraries.__init__`, so every memo keeps its
  per-scan scope. No collaborator keeps a copy of a core value.

**The scope flags `_inside` and `_recording` (top risk).** They stay on the one `Libraries`
core. No collaborator keeps a copy; each reads and sets them through the core it holds
(`self._core._inside`, `inside` after the rename). Sites at `508589c7`:
- set to their start values: `__init__` 283 (`_inside = False`), 302 (`_recording = True`);
- read to decide: `member` 356 (`_inside`), `_entry` 1527 (`_recording`), both in the core;
- saved, set and restored (`try`/`finally`), 9 sites: both flags in `variable_type`
  413-419 (A), `_call_returns` 512-527 (K), `metaclass_call` 574-598 (K), `_construct` 639-663
  (K), `_class_declaration` 1305-1313 (H), `_class_bodies` 1376-1382 (H), `_module_symbols`
  1472-1478 (H); `_inside` only in `attribute_type` 439-449 (A) and `shape_of` 684-689 (core).
After the moves: core 1 site + both readers; A 2, K 3, H 3. A copy on a collaborator would
silently change which names resolve and which notes are written; `facts_diff.py` runs on every
step that moves a site (steps 10-12, 14).

**How the collaborators reach the core without a cycle (decided in 8A).** A collaborator needs
the core's methods and must set its flags, so it holds the core. It cannot name the `Libraries`
type: importing `libraries.py`, even under `TYPE_CHECKING`, is a cycle (`libraries.py` imports
every collaborator). `LibraryNames` (imports.py) does not fit: it has `member`, `shape_of`,
`hierarchy`, but not `table`, `scope`, `defining`, `names_a_class`, `index` or the flags, and
widening the scanner's protocol with the core's internals would give it a second job. So a new
leaf module holds a Protocol of exactly what the collaborators read:

```python
class LibraryCore(Protocol):
    """What the library collaborators ask of the one `Libraries` object."""

    inside: bool
    recording: bool
    index: ModuleIndex
    hierarchy: Hierarchy

    def member(self, target: Target, name: str) -> tuple[Target, ...] | None: ...
    def shape_of(self, symbol: str) -> ClassShape | None: ...
    def table(self, module: str) -> Table | None: ...
    def scope(self, table: Table) -> TypeScope: ...
    def defining(self, module: str, name: str, seen: set[tuple[str, str]]) -> tuple[Target, ...]: ...
    def names_a_class(self, symbol: str) -> bool: ...
```

Each member has a reader: `member` (A), `shape_of` (A, K, O, H), `table`, `scope` (A, K, O, H),
`defining` (K, O), `names_a_class` (K, H), `index` (H), `hierarchy` (A, K, O), flags (A, K,
H). Until the rename commit (step 14) the private spellings are written (`_table`, `_inside`,
...); each collaborator step adds the members it reads (step 9 creates the module with O's).
`Libraries` satisfies it structurally (mypy checks every `LibraryX(self, ...)` call).
Rejected: a lower "reader" class holding the core state with `Libraries` as a facade (the flags
would leave `Libraries`, against the task's rule, and every `LibraryNames` method would need a
second delegation layer). Reference cycles: `Libraries` is already in one today
(`ModuleIndex(frozenset(), self)`, `Hierarchy(self.shape_of)`), so collaborators holding it
change nothing about when it is freed.

**Why the library collaborators hold the core, against ruling 6A-core.** Ruling 6A-core
(progress.md, Task 6A) says collaborators hold their own inputs, never the core. Task 8 of the
plan overrides it for these four collaborators (`LibraryOverloads`, `LibraryCalls`,
`LibraryAttributes`, `LibraryHeaders`): "A small `Libraries` core keeps the `_inside` and
`_recording` flags. No collaborator keeps a copy of them; each one reads them through the
core." A flag that 8 sites save, set and restore cannot be handed in as a value, so a
collaborator must hold the object that owns it; and their other reads of the core (`table`,
`scope`, `defining`, `shape_of`) go through the memos on that one object. What 6A-core
protects is kept: no import cycle (they name `LibraryCore`, not `Libraries`), and no new
reference cycle (see above). Everything else they hold is their own input (`files`,
`overloads`). `LibraryFiles` holds nothing of the core. `ProjectTypes` (section 3) is not a
library collaborator and does not hold `ProjectHeaders` itself, but its bound-method inputs
reach it; see section 3 for that choice and its check.

Collaborators take `files` (the `LibraryFiles`) as their own input, not through the core;
`LibraryCalls` also takes the `LibraryOverloads`. `compare_moves.py` rewrites ONE held
attribute per try (`_same`, `for held in (None, *sorted(_held(...)))`: `self.<held>.x(` is
read as `self.x(` for one `<held>` at a time). So a body compares identical only where, against
the commit it is compared with, it reaches at most one new holder and keeps its call shapes.
The per-step expectations are in the Order; against the base of a whole part, the methods
listed under "Not a pure move" differ.

**Proposed modules** (all in `ingress/extract/python/`).

| Path | One sentence | Moves | Est. code |
|---|---|---|---|
| `library_files.py` | `LibraryFiles` finds where a library module's file comes from. | F | 284 |
| `library_tables.py` | Reads the top-level bindings of a library module's tree. | T | 175 |
| `library_core.py` | `LibraryCore` names what the library collaborators ask of the one `Libraries` object. | new Protocol | 22 |
| `library_overloads.py` | `LibraryOverloads` chooses the written overloads a call's arguments fit. | O | 335 |
| `library_calls.py` | `LibraryCalls` gives the type a library call, construction or metaclass call returns. | K | 450 |
| `library_attributes.py` | `LibraryAttributes` reads the type a library variable or class attribute is written to hold. | A | 120 |
| `library_headers.py` | `LibraryHeaders` writes the `type_header` facts of the library types a module refers to. | H | 417 |
| `libraries.py` (kept) | `Libraries` answers the scanner's library questions for one scan environment. | C; the `LibraryNames` methods, `headers`, `identity`, `fingerprint` as one-line delegations | 255 |

Core `Libraries.__init__` builds, in this order, `self._files = LibraryFiles(archives,
typeshed, environment)`, its own state, then `self._overloads = LibraryOverloads(self)`,
`self._calls = LibraryCalls(self, self._files, self._overloads)`, `self._attributes =
LibraryAttributes(self, self._files)`, `self._headers = LibraryHeaders(self, self._files)`.
Outside interface unchanged: `LibraryNames`, `headers`, `identity`, `fingerprint`, `notes`.

**Import graph** (leaf first).
- `library_files` <- imports (`Target`); outside: detector port (`LibraryRoot`),
  `domain.symbols`.
- `library_tables` <- library_files (`Source`); imports (`Target`); version_tests
  (`VersionTests`, `version_test`); typing_rules (`TypeScope`).
- `library_core` <- library_tables (`Table`); imports (`Target`, `ModuleIndex`); typing_rules
  (`TypeScope`); generic_classes (`ClassShape`, `Hierarchy`).
- `library_overloads` <- library_core; imports, typing_rules, `domain.type_solving`; after the
  rename `class_objects` (`TYPE_OF`).
- `library_calls` <- library_core; library_files (`LibraryFiles`); library_tables (`Table`,
  `statements_of`, `class_body`); library_overloads (`LibraryOverloads`, `type_at`, `is_name`,
  `is_callable_form`, `is_type_variable`); class_objects (`TYPE_OF`, after the rename);
  imports, generic_classes, typing_rules.
- `library_attributes` <- library_core; library_files; library_tables (`statements_of`,
  `class_node`); imports, generic_classes (`is_property`), typing_rules.
- `library_headers` <- library_core; library_files (`LibraryFiles`, `Provider`); library_tables
  (`Table`); `calls` (`FileContext`, `CLINIT`), `headers` (`class_header`, `header_body_tree`,
  `single_classes`), `structure` (`file_facts`), imports, typing_rules. None of `calls`,
  `headers`, `structure` (or what they import) imports a `library_*` module or `libraries`.
- `libraries` <- every module above; imports (`Binding`, `ModuleIndex`, `Returned`, `Target`,
  `bind_names`), version_tests (`VersionTests`, `version_tests`), generic_classes
  (`ClassShape`, `Hierarchy`, `class_shape`), typing_rules (`TypeScope`). The core no longer
  imports `calls.py`, `headers.py` or `structure.py`.

**Readers per target module (7-readers).** Every moved name has a reader in its module or is
its entry point. Names that follow their readers, against the draft: `_distinct` stays in the
core (only `_defining` reads it); `_prefix` and `_PACKAGE_MANAGER` go with H (readers
`_class_declaration`, `_class_bodies`, `_module_symbols`); `_TYPE_OF` is read by O
(`_fits_type`) and K (`metaclass_call`). Entry points of `library_tables` read by two or more
modules: `Table` (core, K, H, `library_core`), `statements_of` (core, A, K), `class_body` (core
`_is_class`, K `_function`), `class_node` (core `shape_of`, A `attribute_type`), `bind` (core
`_table`), `TableEntry` (core `_entry`).

---------------------------------------------------------------------------------------------------
## 2. `ingress/extract/python/imports.py` (678 code, 1043 physical)

**Size.** Largest: `_Binder` 712-871 (137), `import_prefix` 487-548 (50), `_Binder._statement`
729-773 (45). Imports 7 + a `TYPE_CHECKING` block of 2.

**Jobs** (lines, code).
- Name model (20): `Kind` 36-38, `Target` 49-59, `Binding` 62-67, `CallableType` 70-78,
  `Returned` 81-89.
- The index a name is looked up in, with its two answer protocols (117): `LibraryNames` 92-163, `ProjectNames` 166-256,
  `_HEADER_QUESTION` 260, `ModuleIndex` 263-318.
- V. Decide which arm of a `sys.version_info` test a read runs (105): `_BLOCKS` 46,
  `VersionTests` 321-333, `version_tests` 336-361, `every_statement` 364-384, `live_arm`
  387-395, `live_statements` 398-408, `version_test` 411-437, `_LAST_MICRO` 441, `_compared`
  444-460, `_names_version_info` 463-471.
- R. Place a file under its import root (75): `module_path` 474-484, `import_prefix` 487-548,
  `_content` 551-556, `_absolute_imports` 559-572.
- Bind a file's names (279): `_TYPE_VARIABLE_FACTORIES` 41, `_CLASS_FACTORIES` 43, `member_of`
  575-610, `star_bases` 613-623, `star_base` 626-628, `imported_modules` 631-651,
  `tested_star_bases` 654-667, `star_exports` 670-694, `bind_names` 697-709, `_Binder` 712-871,
  `_one` 874-875, `_either` 878-891, `_names_in` 894-901, `resolve` 904-927, `_BUILTINS` 948,
  `_BUILTIN_NAMES` 949.
- Say what a bound target is (73): `_TYPING_MODULES` 44, `DESCRIPTORS` 933-943, `CALL_THROUGH`
  947, `_PROPERTY_PARTS` 951, `_BOUND_KINDS` 957, `binds_as` 960-981, `is_descriptor`
  984-1006, `holds_decorated_value` 1009-1017, `calls_through` 1020-1030, `makes_a_class`
  1033-1037, `is_typing` 1040-1043.
No rest.

**Calls between jobs (measured).** Binding -> V (`live_arm`), bound kinds
(`holds_decorated_value`, `is_typing`), model, `ModuleIndex`. V -> `ModuleIndex` (the `index`
annotations of `every_statement`, `live_arm`, `live_statements`, and `index.versions`).
`ModuleIndex` -> V (`VersionTests`, in the string annotation of `versions`). Bound kinds ->
model (`Target` at import time in `_BOUND_KINDS`), `ModuleIndex`. R -> nothing in the file.

**The V <-> `ModuleIndex` knot (decided in 8A).** `_Binder` calls `live_arm`, and `live_arm`'s
parameter is annotated `ModuleIndex`, while `ModuleIndex` names `VersionTests`. With V in its
own module, `version_tests.py` importing `ModuleIndex` (even under `TYPE_CHECKING`) and
`imports.py` importing `VersionTests`, `live_arm` is a cycle. Options measured:
(a) leave the walk (`every_statement`, `live_arm`, `live_statements`, `version_tests`) in
`imports.py` and move only the decision: `imports.py` stays at about 553, over the target,
with no further cut that has no cycle; (b) move the model, both protocols and `ModuleIndex`
below a new module: about 40 importers of `Target`, `Binding`, `ModuleIndex` change, and
`VersionTests` would still have to sit below `ModuleIndex`; (c) **chosen**: `version_tests.py`
annotates `index` with a 3-line Protocol of the one attribute it reads, so it imports nothing
of `imports.py`:

```python
class VersionedIndex(Protocol):
    """What a statement walk reads of an index (`imports.ModuleIndex`)."""

    @property
    def versions(self) -> Callable[[str], VersionTests | None] | None: ...
```

`ModuleIndex` (a frozen dataclass with the field `versions`) satisfies it. Not a pure move:
the `index` annotations of `every_statement`, `live_arm`, `live_statements` change from
`ModuleIndex` to `VersionedIndex`; no body changes. The draft's fallback (`LibraryNames` and
`ProjectNames` to `name_sources.py`) cannot work: `ModuleIndex`'s field annotations are
evaluated when the class is made, so `imports.py` would import `name_sources` at run time, and
the protocols' own annotations need `Target` and `Returned` from `imports.py`.

**Proposed modules.**

| Path | One sentence | Moves | Est. code |
|---|---|---|---|
| `version_tests.py` | Decides which arm of a `sys.version_info` test a library read runs. | V, plus `VersionedIndex` | 113 |
| `import_roots.py` | Places a module's files under their import root. | R | 78 |
| `imports.py` (kept) | Binds each name of one file's scope to the symbol it refers to. | model, index and protocols, binding, bound kinds | 498 |

`imports.py` = 489 code lines of units + 9 import lines (`pathlib` goes with R; one line
`from ...version_tests import VersionTests, live_arm` comes in). 2 under the target: the step
measures, and the bound-kinds job cannot leave (`_BOUND_KINDS` needs `Target` at import time and
`_Binder` needs `holds_decorated_value`, `is_typing`).

**Import graph.** `version_tests`: a leaf. `import_roots`: a leaf. `imports` <- version_tests
(`VersionTests`, `live_arm`). Readers: `_BLOCKS` -> `every_statement`; `_LAST_MICRO`,
`_compared`, `_names_version_info` -> `version_test`; `_content`, `_absolute_imports` ->
`import_prefix`; every other moved name is an entry point.

---------------------------------------------------------------------------------------------------
## 3. `ingress/extract/python/project.py` (578 code, 809 physical)

**Size.** Class `ProjectHeaders` 181-809 (468). Largest methods: `_build` 776-809 (33),
`member` 226-261 (27), `arm_gives` 341-370 (25). Imports 27.

**Jobs** (lines, code).
- M. Read one file's header from its tree (114): `HeaderTypes` 58-64 (new since b2c334ea),
  `ModuleHeader` 67-96, `header_digest` 99-105, `_runs_a_text` 108-118, `_settled` 121-141,
  `_module_statements` 144-151, `_strip` 154-178, method `_build` 776-809.
- Core: follow a name across the module's file headers, each read once (with the star questions, which call
  the core both ways and stay in the one class; 302): `HEADER` 52, `__init__` 188-212, `header`
  216-224, `member` 226-261, `names_a_value` 501-505, `names_a_variable` 507-510, `_bound_to`
  512-527, `canonical` 529-548, `_follow` 550-565, `digest` 698-718; stars `_starred` 263-277,
  `_starred_in` 279-292, `plain_starred` 294-299, `star_holder` 301-319, `star_binds` 321-334,
  `star_arms` 336-339, `arm_gives` 341-370, `star_giver` 372-387, `starred_names` 389-409,
  `_starred_names_of` 411-426, `star_may_rebind` 428-451, `replaceable` 453-474,
  `replaceable_field` 476-482, `replaced_star` 484-499.
- Y. Give the type a header writes for a name, return or field (134): `_ALIAS_DEPTH` 55,
  `shape_of` 567-575, `returns` 577-580, `field` 582-584, `names_an_alias` 586-596, `alias`
  598-606, `binds_class` 608-615, `class_object` 617-629, `variable_class` 631-651,
  `_has_shape` 653-658, `_returned_class` 660-673, `_factory_class` 675-696, `_declared`
  722-733, `_module_of` 735-739, `_typed` 741-764, `_aliased` 766-774.

**Calls between jobs (measured).** Core <-> stars (`member` -> `_starred`; stars -> `header`,
`member`, `names_a_variable`). Y -> core (`header`, `member`, `canonical`, `_files`, `_plain`),
M (`ModuleHeader`); `TYPE_OF` from `class_objects.py`. Nothing in core or stars calls Y. M's
`_build` reads `_files`, `_plain`, `_read`; core calls `_build` from `header` and `digest`.
State: `_files`, `_previous`, `_plain`, `_read`, `_headers`, `_hashes`, `_canonical`,
`_starred_names`, `_by_symbol`, `asked`, all on the core, per `ProjectHeaders` object (one per
scan); Y has none.

**Proposed modules.**

| Path | One sentence | Moves | Est. code |
|---|---|---|---|
| `module_header.py` | Reads one project file's header from its tree. | M; `_build` becomes a function | 134 |
| `project_types.py` | `ProjectTypes` gives the type a project header writes for a name, return or field. | Y | 158 |
| `project.py` (kept) | `ProjectHeaders` follows a name across the module's file headers, each read once. | core, stars; Y's 8 public methods as delegations | 335 |

- `_build(self, module)` becomes `_build(module, path, is_package, plain, read)` in
  `module_header.py` (named `read_header` in step 13); the two calls pass
  `*self._files[module]`, `self._plain`, `self._read`. Not a pure move: `_build`, and its two
  callers `header` and `digest` (the call shape changes).
- `ProjectTypes` must not name `ProjectHeaders` (`project.py` imports `project_types.py`, so
  that is a cycle even under `TYPE_CHECKING`). It takes its inputs:
  `ProjectTypes(header, member, canonical, files, plain)`, built once in
  `ProjectHeaders.__init__` with `self.header`, `self.member`, `self.canonical`, `files`,
  `plain`. It stores them as `self.header`, `self.member`, `self.canonical`, `self._files`,
  `self._plain`, so the 15 moved methods are unchanged and compare identical; only its
  `__init__` is new. No crossing private name, so the draft's `_files`/`_plain` renames go.
- New reference cycle: `ProjectHeaders` -> `ProjectTypes` -> bound methods -> `ProjectHeaders`.
  Today `ProjectHeaders` is in no cycle, so reference counting frees it, and its header memo
  (`_headers`, one `ModuleHeader` per file read), as soon as the scan drops it. After the
  change only the cycle collector frees it, and while a module is analysed the collector's
  thresholds are raised (`_ANALYZE_GC_THRESHOLDS` in api.py: a full collection at most every
  100 middle ones), so the memo may live on well into the resolve stage. The `Libraries` it
  reaches through `plain` waits for the collector already (its own cycle), so the added memory
  is the headers alone. Check: the HA memory gate in part 8D (peak against the last
  group's HA peak); if it grows, `ProjectTypes` takes the core per call instead (its methods get a
  `headers` parameter typed by a Protocol in `module_header.py`), which holds nothing.

**Import graph.** `module_header` <- imports (`Binding`, `ModuleIndex`, `Target`, `bind_names`,
`star_bases`, `star_exports`, `tested_star_bases`), version_tests (`every_statement`),
generic_classes (`ClassShape`), typing_rules (`TypeScope`). `project_types` <- module_header
(`ModuleHeader`), class_objects (`TYPE_OF`), generic_classes, imports, typing_rules.
`project` <- module_header (`HeaderTypes`, `ModuleHeader`, `_build`), project_types. Outside:
`headers.py` imports `HeaderTypes` from `module_header.py`, `scanner.py` imports
`header_digest` from it; `module_header.py` imports neither.

**Readers.** `HEADER` stays in `project.py` (readers `header`, `starred_names`, `canonical`;
the draft moved it with M). `HeaderTypes` -> `_build`'s `read` annotation (and core
`__init__`, `headers.py`); `_ALIAS_DEPTH` -> `_typed`; `_runs_a_text`, `_settled`,
`_module_statements`, `header_digest` -> `_build`.

---------------------------------------------------------------------------------------------------
## 4. `ingress/detect/python.py` (571 code, 828 physical)

**Size.** `PythonDetector` 545-828 (233), `_BuildFiles` 274-448 (134); methods `_module_of`
704-784 (74), `detect` 553-632 (69). Imports 21.

**Jobs** (lines, code).
- W. Walk the repository (59): `_CHECKOUT_MARKER` 92, `_GITIGNORE` 93, `_SKIPPED_FOLDERS`
  102-104, `_OTHER_REPOSITORY_NOTE` 120, `is_skipped_folder` 157-167, `is_other_repository`
  170-174, `_walk` 177-204, `_excluded` 207-222.
- B. Read what one folder's build files declare (190): `_PYPROJECT` 84, `_SETUP_CFG` 85,
  `_SETUP_PY` 86, `_PIPFILE` 87, `_REQUIREMENTS` 106, `_REQUIREMENT_NAME` 111,
  `_POETRY_SETTINGS` 115, `_ENTRY_POINT_NOT_STRING` 121, `_ENTRY_POINT_NOT_A_LINE` 122-124,
  `_Identity` 127-132, `normalize_name` 135-137, `_is_build_file` 150-154,
  `_UnreadableBuildFile` 225-231, `_read_toml` 234-239, `_read_cfg` 242-250,
  `_requirement_name` 253-257, `_cfg_lines` 260-261, `_table` 264-271, `_BuildFiles` 274-448,
  `names_no_import_root` 451-455, `_version_or_none` 458-459.
- E. Find the environment a module's libraries are installed in (84): `_ENVIRONMENT_MARKER` 89,
  `_ENVIRONMENT_NAMES` 98, `poetry_environment_name` 140-147, `_Environment` 462-466,
  `_read_environment` 469-486, `_environment_in` 489-493, `_poetry_cache` 496-503,
  `_poetry_environments` 506-527, `PythonDetector._environment_of` 786-818 (static).
- D. Model the repository's modules (216 + W): `_PACKAGE_MARKER` 88, `_SYS_PATH_CHANGE` 113,
  `_LOOSE_FOLDER_NOTE` 117, `_LIST_ONLY_NOTE` 118, `_UNREADABLE_NOTE` 119, `_sys_path_notes`
  530-542, `PythonDetector` (without `_environment_of`).

**Calls between jobs (measured).** D -> B (`_BuildFiles`, `_PIPFILE`, `_REQUIREMENTS`,
`_UnreadableBuildFile`, `_is_build_file`), E (`_read_environment`, `_environment_of`), W, and
`record_files` (libraries). W -> E (`_ENVIRONMENT_MARKER`, in `is_skipped_folder`). E -> B
(`_BuildFiles`, `_table`, `normalize_name`). B -> nothing. No state outside the objects each
call makes.

**Proposed modules** (in `ingress/detect/`).

| Path | One sentence | Moves | Est. code |
|---|---|---|---|
| `python_build_files.py` | Reads what one folder's Python build files declare. | B | 198 |
| `python_environments.py` | Finds the virtual environment a Python module's libraries are installed in. | E; `_environment_of` becomes a module function | 93 |
| `python.py` (kept) | `PythonDetector` models the Python modules a repository holds. | W, D | 300 |

`_environment_of` loses `@staticmethod` (named `environment_of` in step 15); its one call
(`_module_of`, line 723) drops `PythonDetector.`, so `_module_of` differs too (call shape). `record_files` comes from `library_files.py`
after step 7, so the detector no longer loads the libraries, calls and structure stack.
**Import graph:** `python_build_files` a leaf; `python_environments` <- python_build_files;
`python` <- both, `library_files`. **Readers:** `_is_build_file` is B's entry point (readers
`accepts`, `detect`); `_environment_in` and `_poetry_environments` are read only by
`_environment_of` (no crossing, against the draft).

---------------------------------------------------------------------------------------------------
## Order (one commit per step; the per-commit gates and `test_guard_pins.py` green after each)

Each step moves names, updates their importers (src and tests), the `test_file_size.py` and
`test_function_size.py` entries and the comments and docs that name a moved name with its old
module, in the same commit. Lowest layer first, so a new module imports only modules that exist
already: imports, then project, then detect, then libraries. Per commit: `compare_moves.py
<parent> <step>` (0 missing; differing exactly the "compare:" list of the step), suite, lint,
and `facts_diff.py` on the fixtures (ruling FD3: this group changes the scanner's facts);
**[flags]** marks the steps where `facts_diff.py` is required because a flag site moves or is
renamed. `scripts/guard_check.py` has no anchor in the four files (checked: its paths and
anchors). Ratchet: no step grows a listed file (libraries.py's import block shrinks by 2 in step
1; project.py's stays 10 lines).

**What `compare_moves.py` reports (measured).** It rewrites one held attribute per try, so a
body compares identical only where, against the commit it is compared with, it reaches one new
holder and keeps its call shapes. Measured per method by AST (the holders each body reaches
after the moves) and checked on a toy repository with the real script: a body that gains
`self._files.` in one commit and `self._core.` in a later one compares identical commit by
commit, and differing when the two commits are compared at once. So:
- Per step (`<parent> <step>`, the gate): the "compare:" list of each step below. The
  library methods that reach two holders (`attribute_type`, `_function`,
  `_is_imported_variable`, `_declaration`: `_core` and `_files`; `_call_returns`,
  `metaclass_call`, `_construct`: `_core` and `_overloads`) compare identical in their own
  step, because the second holder is already in the parent's text (written in step 7 or 9
  while the method was still in `Libraries`, each a one-holder change there).
- Across a part (`<part base> <part end>`, for the reviewer): every name of "Not a pure move"
  below differs, those 7 two-holder methods among them.
- Each step's `compare:` list names every differing definition, and the change it differs
  by (a call shape, an annotation, a decorator, a dropped `self`, or an `__init__` that builds
  a collaborator). Anything else differing is a finding.

1. `version_tests.py` (V and `VersionedIndex`). compare: `every_statement`, `live_arm`,
   `live_statements` (the `index` annotation). Importers:
   `guards.py` (`live_arm`), `scope_nodes.py` (`every_statement`), `class_heads.py`
   (`live_statements`), `libraries.py` (`VersionTests`, `version_test`, `version_tests`),
   `module_names.py` (`every_statement`, `live_arm`), `headers.py` (same), `statements.py`
   (`live_arm`), `declared_types.py` (`live_statements`), `project.py` (`every_statement`);
   tests below. Comments: `class_heads.py` 33, `declared_types.py` 112 (`imports.live_statements`),
   `headers.py` 59 (`imports.live_arm`), test_fastapi_conditions.py 112; M03-scanner.md 575, 581
   (`imports.version_test(s)`). [list: imports.py TARGET 678 -> about 574]
2. `import_roots.py` (R). compare: none. Importers `scanner.py` (`import_prefix`, `module_path`),
   `pytest_collection.py` (`module_path`). [list: imports.py TARGET -> removed (about 498)]
3. `module_header.py` (M). compare: `ProjectHeaders._build` (now a function with explicit
   inputs), `ProjectHeaders.header`, `ProjectHeaders.digest` (the call of `_build`). Importers `scanner.py` (`header_digest`),
   `headers.py` (`HeaderTypes`). [list: project.py TARGET 578 -> removed (about 470)]
4. `project_types.py` (Y, `ProjectTypes.__init__`, 8 delegations). compare:
   `ProjectHeaders.__init__` (builds `ProjectTypes`); the 15 moved methods identical.
5. `python_build_files.py` (B). compare: none. Importer `scanner.py` (`names_no_import_root`); comment
   yaml_source.py 1881-1883 (`detect/python.py`'s `normalize_name`). [list: detect/python.py
   TARGET 571 -> removed (about 385)]
6. `python_environments.py` (E). compare: `PythonDetector._environment_of` (no
   `@staticmethod`), `PythonDetector._module_of` (calls `_environment_of(` without
   `PythonDetector.`). Test
   import test_python_detector.py 9 (`poetry_environment_name`).
7. `library_files.py` (F, `LibraryFiles.__init__` from `__init__`'s files lines; the core
   holds `self._files`). compare: `Libraries.__init__`; every method that now reads
   `self._files.` has that one holder and compares identical. Importers `scanner.py`,
   `detect/python.py` (`record_files`).
   [list: libraries.py HARD 1880 -> about 1615]
8. `library_tables.py` (T). compare: `Libraries._class_body`, `Libraries._class_node` (lose
   `self`), and their callers `Libraries.shape_of`, `Libraries._is_class`, `Libraries._function`,
   `Libraries.attribute_type` (`self._class_x(` -> `_class_x(`). [about 1446]
9. `library_core.py` (`LibraryCore` with O's members) and `library_overloads.py` (O,
   `LibraryOverloads(core)`). compare: `Libraries.__init__`; `_call_returns`,
   `metaclass_call`, `_construct` (still in `Libraries`) gain `self._overloads.` only and compare
   identical. [about 1124]
10. `library_calls.py` (K, `LibraryCalls(core, files, overloads)`; `LibraryCore` +=
    `_names_a_class`, `_inside`, `_recording`). compare: `Libraries.__init__`. [flags] Doc: value-reading-scenarios.md 223
    (`libraries.py::_built_class` -> `library_calls.py::_built_class`). [list: HARD -> TARGET
    about 745]
11. `library_attributes.py` (A, `LibraryAttributes(core, files)`; `LibraryCore` += `member`).
    compare: `Libraries.__init__`. [flags] Comment: `generic_classes.py` 52 (`libraries._written_attribute`). [about 645]
12. `library_headers.py` (H, `LibraryHeaders(core, files)`; `LibraryCore` += `_index`).
    compare: `Libraries.__init__`. [flags] Importer `scanner.py` (`referenced_types`, `called_types`); test patch targets
    (below); `test_function_size` key `libraries.py::Libraries._class_bodies` ->
    `library_headers.py::LibraryHeaders._class_bodies` (102); M03-scanner.md 689
    (`Libraries._class_bodies`); the `_Bodies` and `_WholeModule` docstrings name
    `Libraries._class_bodies` / `Libraries._class_declaration` (-> `LibraryHeaders.`).
    [list: libraries.py TARGET -> removed (about 255)]
13. Rename commit, project: `_build` -> `read_header`.
14. Rename commit, libraries (the list below), with test_libraries.py and test_analyze_reuse.py.
    [flags]
15. Rename commit, detect (the list below).
For 13-15 `compare_moves.py` strips the leading `_`, so a bare rename compares identical; a name
that is not bare (`read_header`, `TableEntry`, `statements_of`, `table_of`) shows its old
definition missing and its readers differing. These commits are checked by AST after mapping
each old name to its new one (as in 4C and 7E), and the commit body lists them.
imports.py has no crossing private name, so no rename commit. "About" sizes are estimates; each
step measures with `scripts/code_lines.py` and writes the measured number into the list.

**Parts.**
- **8B** = steps 1-6 (imports, project, detect; small files, 4 of 6 pure). End: facts_diff on
  the 13 Python pins.
- **8C** = steps 7-12 (libraries, about 1,630 code lines moved; three flag steps). If one
  context cannot hold it, stop after step 9 and give 10-12 their own part. End: facts_diff on
  the pins.
- **8D** = steps 13-15, the "As built" section of this map, the line citations into the four
  files (open-issues.md 599 among them), the ratchet lists (measured), the group gates (facts_diff fixtures and 13 pins,
  `field_check.py`, guard pins, HA memory) and PR 8.

## Names that cross modules after the moves (for 13-15)

- **project (1):** `_build` -> `read_header` (a function of `module_header.py` called from
  `project.py`).
- **libraries (28).** Module-level names another module imports: `_Provider` -> `Provider`
  (library_headers), `_Source` -> `Source` (library_tables), `_Entry` -> `TableEntry`*
  (core), `_Table` -> `Table` (core, library_core, library_calls, library_headers), `_bind` ->
  `bind` (core), `_statements` -> `statements_of`* (core, library_attributes, library_calls),
  `_class_body` -> `class_body`, `_class_node` -> `class_node` (core, library_calls /
  library_attributes), `_type_at` -> `type_at`, `_is_name` -> `is_name`, `_is_callable_form` ->
  `is_callable_form`, `_is_type_variable` -> `is_type_variable` (library_calls); `_TYPE_OF`
  (library_calls, library_overloads) -> deleted, both read `class_objects.TYPE_OF`, the same
  value `"builtins/type#"` (one spelling per value; the draft said "leave both", which would
  leave two public `TYPE_OF`). Methods and attributes another module reaches: `Libraries`
  `_table` -> `table`, `_scope` -> `scope`, `_defining` -> `defining`, `_names_a_class` ->
  `names_a_class`, `_index` -> `index`, `_inside` -> `inside`, `_recording` -> `recording`;
  `LibraryFiles` `_source` -> `source`, `_provider` -> `provider`, `_target_of` ->
  `target_of`, `_declared` -> `declared`, `_stdlib` -> `stdlib`, `_python` -> `python`,
  `_release` -> `release`; `LibraryOverloads` `_choose` -> `choose`.
  `*` = not the bare name: `Entry` is `application/boundary/diff.py`'s, and `statements` is
  the module `statements.py` of the same package. No other bare name meets a local, parameter
  or definition in the defining or an importing module (checked over `libraries.py`,
  `scanner.py`, `detect/python.py`). `_is_class` stays private (no collaborator reads it).
- **detect (9):** `_BuildFiles` -> `BuildFiles`, `_UnreadableBuildFile` ->
  `UnreadableBuildFile`, `_is_build_file` -> `is_build_file`, `_PIPFILE` -> `PIPFILE`,
  `_REQUIREMENTS` -> `REQUIREMENTS` (python), `_table` -> `table_of`* (python_environments;
  `table` is a local of `BuildFiles.identity` and `.entry_points`), `_ENVIRONMENT_MARKER` ->
  `ENVIRONMENT_MARKER`, `_read_environment` -> `read_environment`, `_environment_of` ->
  `environment_of` (python).
- Names only tests reach keep their `_`: `Libraries._tables`, `Libraries._version_tests`,
  `LibraryHeaders._class_declaration`, `LibraryHeaders._module_symbols`,
  `LibraryHeaders._symbols`.

## Tests and docs that reach moved code

Tests (all edits are imports, monkeypatch targets or names; no assertion changes):
- tests/ingress/extract/python/test_libraries.py: 722 imports `VersionTests`, `version_test`
  from `imports` -> `version_tests` (step 1); 1191 imports `ModuleIndex`, `version_tests` from
  `imports` -> `version_tests` from `version_tests` (step 1); 976-983 patch
  `libraries.Libraries._class_declaration` and read `libraries.WHOLE_MODULE` -> module
  `library_headers`, class `LibraryHeaders` (step 12); 1155-1165 patch
  `Libraries._module_symbols`, read `self._symbols` -> `LibraryHeaders` (step 12);
  1808, 1819, 1830, 1831, 1833, 1840, 1848-1850 call `._table(` -> `.table(` (step 14);
  `_tables` (1810-1851) and `_version_tests` (1853, 1854) stay.
- tests/api/test_analyze_reuse.py 527-537: patches `libraries.Libraries._table`, reads
  `self._tables` -> `table` (step 14). Collaborators call `self._core.table(...)`, so the patch
  on the class still counts every module read.
- tests/ingress/extract/python/test_structure.py 27: `every_statement` -> `version_tests` (1).
- tests/ingress/test_python_detector.py 9: `poetry_environment_name` -> `python_environments`
  (6); `PythonDetector` stays.
- tests/application/test_fastapi_conditions.py 112 (docstring, `imports.live_arm`) (1).
- tests/architecture/test_file_size.py 19 (libraries.py HARD 1880), 28-30 (imports.py,
  project.py, detect/python.py TARGET); test_function_size.py 47 (`Libraries._class_bodies`).
- No test imports from `project.py` or reaches a `ProjectHeaders` private name; no test reaches
  a private name of `detect/python.py`.

Docs and comments (records stay: docs/superpowers/, docs/research/ except "As built" and line
citations, CHANGELOG.md, scripts/probes/):
- docs/components/M03-scanner.md 575, 581 (`imports.version_test`, `imports.version_tests`;
  step 1), 689 (`Libraries._class_bodies`; step 12). M03 560 (`libraries.py`) and
  M02-detector.md 145 (`detect/python.py`) stay true of the kept files.
- docs/open-issues.md 599 cites imports.py line 296 in backticks (OI-596). It was written at
  6db12a44, where line 296 was `def owns`; `ModuleIndex.owns` is at 304 at `508589c7` (drift
  older than g3b). Steps 1 and 2 move it (304, then 305, then 304), so it is re-pointed once,
  in part 8D, with the other line citations.
- docs/value-reading-scenarios.md 223 (`libraries.py::_built_class`; step 10).
- Comments: `generic_classes.py` 52 (`libraries._written_attribute`; step 11); `class_heads.py`
  33, `declared_types.py` 112, `headers.py` 59 (step 1); `yaml_source.py` 1881-1883 (step 5);
  `libraries.py` 227 and 239 docstrings of `_Bodies`, `_WholeModule` (move in step 12).
  Comments that name a method the core keeps as a delegation stay true and stay
  (`Libraries.attribute_type` in names.py 37, `Libraries.metaclass_call` in written_returns.py
  148, `Libraries.headers` in scanner.py 150, `Libraries.identity` in resources.py 110,
  `ProjectHeaders.class_object` in declared_types.py 33 and test_attribute_reads.py 8).
- `scripts/guard_check.py`: no anchor in the four files.

## Not a pure move

Across a part (`<part base> <part end>`) these definitions differ; per step, see each step's
"compare:" list.
- A method becomes a module function: `_class_body`, `_class_node` (step 8, no `self`),
  `_build` (step 3, explicit inputs), `_environment_of` (step 6, no `@staticmethod`).
- Differs only by the call shape: `ProjectHeaders.header`, `ProjectHeaders.digest` (step 3,
  `_build(`), `PythonDetector._module_of` (step 6, `_environment_of(`), `Libraries.shape_of`,
  `Libraries._is_class` (step 8, `_class_x(`).
- Differs only by `self.<holder>.` on a second holder, or by that and the call shape (part 8C
  as a whole): `attribute_type` (`_core`, `_files`; call shape of `_class_node`), `_function`
  (`_core`, `_files`; call shape of `_class_body`), `_is_imported_variable`, `_declaration`
  (`_core`, `_files`), `_call_returns`, `metaclass_call`, `_construct` (`_core`,
  `_overloads`). With the four above: 11 library definitions, as the 8A review counted.
- `every_statement`, `live_arm`, `live_statements` (step 1): the `index` annotation.
- `__init__` of `Libraries` (steps 7, 9-12) and `ProjectHeaders` (step 4).
- New code: `VersionedIndex` (3 lines), `LibraryCore` (about 15), the `__init__` of each
  collaborator, the core's one-line delegations (`LibraryNames`, `headers`, `identity`,
  `fingerprint`; 8 on `ProjectHeaders`).
- `_TYPE_OF` deleted for `class_objects.TYPE_OF` (step 14).
- Optional later cleanup, not in this refactor: one context manager on the core for the 9
  save-set-restore sites of the flags.

## Map corrections (8A)

Review fix 1 (8A): the `compare_moves.py` expectations per step and per part (one held
attribute per try), the job sentences without "and", the `ProjectTypes` reference-cycle reason
and its HA check, the open-issues.md 599 re-point moved to 8D, ruling 6A-core and why Task 8
overrides it, test_libraries.py 1854, SEXTANT-603.

1. Sizes and lines measured at `508589c7` (draft: b2c334ea): libraries.py 1880 (draft 1882),
   imports.py 678, project.py 578 (draft 579; `HeaderTypes` is new and the headers reader is
   handed in), detect/python.py 571. Per-unit counts are code lines (the draft mixed physical).
2. Cycles under `TYPE_CHECKING`: the draft's collaborators imported `Libraries` and
   `version_tests.py` imported `ModuleIndex` under `TYPE_CHECKING`; both are cycles. Replaced by
   `LibraryCore` (new leaf `library_core.py`) and `VersionedIndex` (in `version_tests.py`).
   `project_types.py` imported `ProjectHeaders` under `TYPE_CHECKING`: replaced by inputs.
3. The draft's `imports.py` fallback (`name_sources.py`) has a run-time cycle; dropped.
4. Flags: 9 save-set-restore sites (7 both flags, 2 `_inside` only: `attribute_type`,
   `shape_of`), not 7; `shape_of` sets `_inside`, it does not decide with it; deciders are
   `member` and `_entry`.
5. Readers (7-readers): `_distinct` stays in the core (draft: T); `_prefix`,
   `_PACKAGE_MANAGER` go with H (draft: F, with a public `symbol_prefix`); `HEADER` stays in
   `project.py` (draft: M); `_is_class` is not in the core's interface (draft: listed).
6. Collaborators take `files` themselves; the draft gave the core an attribute `files`.
7. The landed `calls.py` split: `FileContext` and `CLINIT` are still in `calls.py`,
   `file_facts` in `structure.py`, `TYPE_OF` in `class_objects.py` (`project.py` already
   imports it there); `every_statement`, `live_arm`, `live_statements` are imported by
   `guards`, `scope_nodes`, `class_heads`, `module_names`, `headers`, `statements`,
   `declared_types`, `project` (no longer `calls.py` or `structure.py`). No step waits.
8. Renames move to the end, one commit per file (the draft's in-place step 3c is step 14);
   imports.py has none. Names under ruling 4C: `table_of` (draft `toml_table`), `bind` (draft
   `bind_table`), `TableEntry`, `statements_of`; `_environment_in`, `_files`, `_plain` no
   longer cross; `_TYPE_OF` deduplicated with `class_objects.TYPE_OF`.
9. Order: lowest layer first (imports, project, detect, libraries); the draft had imports last.
10. Not-a-pure-move list completed (`_class_body`, `_class_node`); the M03 line numbers are
    575, 581, 689 (draft 570, 576, 684); added the open-issues.md 599 citation,
    value-reading-scenarios.md 223, the yaml_source.py comment and the test lines above.
11. The draft's backticked citation of libraries.py line 1926 (the `_either` docstring naming
    `imports._either`, which stays) is dropped: after the split it would point past the end of
    `libraries.py` (`test_source_citations`).

## As built (2026-12-14)

- **Modules: 17** (the 4 kept files and the 13 the map names, with the names and jobs it
  gives), 3959 code lines in all (the four files had 3707). Largest: `imports.py` 498; no
  module is over 500 and no file of the group is in `test_file_size.py` (libraries.py HARD
  1880 and the three TARGET entries left as their files fell under 500). Code lines per
  module at the head (`scripts/code_lines.py`):
  - libraries: `library_files` 280, `library_tables` 176, `library_core` 18,
    `library_overloads` 331, `library_calls` 447, `library_attributes` 118,
    `library_headers` 417, `libraries` 249;
  - imports: `version_tests` 112, `import_roots` 78, `imports` 498;
  - project: `module_header` 137, `project_types` 165, `project` 346 (342 before ruff
    re-wrapped the two `read_header` calls in step 13);
  - detect: `python_build_files` 197, `python_environments` 89, `python` 301.
  One function is over 100 code lines, listed in `test_function_size.py` at its size:
  `library_headers.py::LibraryHeaders._class_bodies` 102 (moved whole).
- **Order as run:** 1-6 (8B), 7-12 (8C), 13-15 (8D), as the map orders them; one commit per
  step. Every move step compared as the map's "compare:" list says; no class was taken apart
  inside a job. The scope flags `inside` and `recording` are only on the one `Libraries`
  object; the 9 save-set-restore sites are in the core (`shape_of`), `LibraryAttributes` (2),
  `LibraryCalls` (3) and `LibraryHeaders` (3).
- **Map corrections:**
  - The compare lists name no test file: steps 1 and 12 also list the test functions whose
    only change is an import line or a patch target (8B, 8C).
  - Section comment lines of libraries.py left with nothing under them were dropped in the
    step that emptied them, and the import blocks the moves left short were joined (8C).
  - `compare_moves.py` does not check the one-line delegations of `Libraries`: their old
    definition matches the collaborator's method by its last name, and the delegation is then
    neither differing nor new (8C). mypy, the tests and `facts_diff.py` check them.
  - The open-issues.md 599 citation: the map expected `owns` at 305, then 304 after steps 1
    and 2; it moved to 303, then 302. The citation now reads `imports.py:302` (8D).
  - The crossing names, recomputed by an AST scan at `6c911d0b` (imports and every
    `<object>._name` reach from another module): the map's 1, 28 and 9, no other (8D).
  - Docstrings (8D): the module docstrings of `version_tests.py`, `import_roots.py`,
    `module_header.py`, `project_types.py`, `python_build_files.py` and
    `python_environments.py` are the one-job sentences of the tables above. The libraries.py
    module docstring and the `Libraries` class docstring state the core's job; the design
    notes they held move verbatim to the module that now does each part (`library_files`,
    `library_headers`, `library_overloads`, `library_calls`). `written_returns.py` and
    `frames.py` name `library_calls.py` for the library call returns. A stale comment line
    above `_PROMOTIONS` (moved verbatim in step 9) is dropped.
    Review fix 1 (8D): `detect/python.py` and `project.py` start with their map sentences;
    the Dependencies, Identity and Entry points notes move to `python_build_files.py`, the
    Environment note to `python_environments.py`, the note on what a header holds to
    `module_header.py`; one sentence on overloads moves from `library_calls.py` to
    `library_overloads.py`, the `ast` sentence from `library_files.py` to `libraries.py`.
- **Renames: 38 crossing names: 37 are public after steps 13-15 (4 of them not the bare
  name), 1 is deleted** (ruling 4C-names): project 1; libraries 28, of which 27 renamed and
  `_TYPE_OF` deleted for `class_objects.TYPE_OF` (the same value); detect 9. The four not
  bare: `read_header` (the map names the function by what it reads; `build` is used in no
  touched file); `TableEntry` (`Entry` is used in no module that defines or imports it, but it
  is the name of `boundary/diff.py`'s class); `statements_of` (`statements` is the module
  `statements.py` of the same package); `table_of` (`table` is a local of
  `BuildFiles.identity` and `.entry_points`, in the module that defines it). Names only
  tests reach keep their `_`: `Libraries._tables`, `Libraries._version_tests`,
  `LibraryHeaders._class_declaration`, `LibraryHeaders._module_symbols`,
  `LibraryHeaders._symbols`. A fresh AST scan at the last rename finds 0 private names of a
  g3b module that another `src` module imports or reaches.
