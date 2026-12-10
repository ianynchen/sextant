# Refactor map g3b: Python libraries, imports, project headers, Python detector

Read from `HEAD` (b2c334ea). Code lines by `loc.py`; per-unit counts by the same rule (decorators
included). Estimates for new files = moved code lines + their imports + new glue.

Totals: 4 files, 3,710 code lines now; proposal: 12 new modules; largest new file
`library_calls.py` ~440; every file after the split is at most ~500.

---

## 1. `ingress/extract/python/libraries.py`

### Size
1,882 code lines (2,429 physical). Largest: class `Libraries` 1,494 physical / 1,242 code;
`Libraries._class_bodies` 117; `Libraries.headers` 106; `Libraries._fits_type` 90;
`_built_class` 64; `Libraries._choose` 63; `Libraries.__init__` 60.

### Jobs (every top-level definition and every `Libraries` method)

**J1 Locate library files and their distributions** (122 + 127 = 249 code lines)
- consts `_PACKAGE_MANAGER` 136, `_TYPED_MARKER` 137, `_STUB_METADATA` 138, `_SOURCE_SUFFIXES` 139, `_VERSIONS_LINE` 141
- dataclasses `_Provider` 163-171, `_Source` 175-179
- methods `identity` 316-323, `fingerprint` 326-343, `_source` 1638-1654, `_is_file` 1656-1663, `_names` 1665-1676, `_available` 1678-1689, `_provider` 1691-1729, `_other_distributions` 1731-1744, `_target_of` 1584-1592
- part of `__init__` 254-313: `_typeshed`, `_commit`, `_site`, `_python`, `_release`, `_stdlib`, `_stubs`, `_installed`, `_declared`, `_others`, `_providers`, `_sources`, `_listings`
- functions `_prefix` 1981-1984, `_normalize` 1987-1989, `_site_packages` 1992-1996, `_python_version` 1999-2014, `_RELEASE`/`_LEVELS` 2018-2019, `_python_release` 2022-2048, `_stdlib_versions` 2051-2061, `_version` 2064-2066, `record_files` 2069-2089, `top_level_names` 2092-2111, `_name_and_version` 2114-2126, `_covers` 2129-2130, `_stub_version` 2133-2136

**J2 Bind one library module's top-level names** (171)
- `_Entry` 184, `_Table` 188-209
- `_bind` 1822-1823, `_bound` 1826-1860, `_bindings` 1863-1908, `_listed` 1911-1920, `_either` 1923-1936, `_distinct` 1939-1940, `_alias_name` 1943-1944, `_from_base` 1947-1955, `_statements` 1958-1975
- methods that use no `self` state: `_class_body` 1551-1565, `_class_node` 1567-1582

**J3 Follow a library name to its definition (the core)** (179)
- `_Function` 248 (type alias; moves to J5 with `_functions`)
- methods `__init__` (rest), `_version_tests` 345-352, `member` 356-390, `shape_of` 676-692, `_defining` 1490-1512, `_entry` 1514-1537, `_exports` 1539-1545, `_is_class` 1547-1549, `_names_a_class` 1594-1600, `_scope` 1602-1609, `_table` 1611-1636

**J4 Read the type a library variable or attribute is written to hold** (105)
- methods `variable_type` 392-422, `attribute_type` 424-463
- `_OTHER` 2379, `_UNTYPED_PROPERTY` 2381, `_written_attribute` 2384-2429

**J5 Give the type a library call returns** (409)
- methods `call_returns` 465-491, `_call_returns` 493-534, `defines_coroutine` 536-549, `metaclass_call` 551-604, `construct` 606-622, `_construct` 624-674, `_defining_class` 694-718, `_gives_a_class` 720-731, `_function` 733-750, `_filled` 818-847, `_solve` 849-868, `_as_base` 870-881, `_unimported` 883-892, `_is_imported_variable` 894-905
- `_UNPACKED` 2190, `_INSTANCE` 2195, `_CALL` 2197, `_makes_type_variable` 2200-2207, `_member_name` 2210-2212, `_argument_key` 2215-2219, `_type_key` 2222-2226, `_symbols_of` 2233-2240, `_built_class` 2250-2313, `_callable` 2316-2344

**J6 Choose the overload the arguments fit** (314)
- methods `_choose` 754-816, `_fits_type` 907-996, `_members` 998-1000, `_fits` 1002-1045, `_fits_form` 1047-1090, `_open_callable` 1092-1099, `_is_any` 1102-1106, `_alias` 1108-1123
- `_TYPE_OF` 154, `_PROMOTIONS` 155-159, `_is_overload` 2142-2147, `_bind_arguments` 2150-2182, `_TYPING` 2185, `_CALLABLE_MODULES` 2186, `_DEPTH` 2188, `_RECEIVER` 2193, `_type_at` 2229-2230, `_any_fits` 2243-2247, `_is_callable_form` 2347-2349, `_is_type_variable` 2352-2361, `_alternatives` 2364-2367, `_is_name` 2370-2371, `_text` 2374-2375

**J7 Write the type headers of the library types a module refers to** (372)
- methods `headers` 1127-1232, `_generics` 1234-1256, `_declaration` 1258-1285, `_class_declaration` 1287-1323, `_in_order` 1326-1347 (static), `_class_bodies` 1349-1465, `_module_symbols` 1467-1486
- `_C3_ROOT` 144, `_TYPE_KINDS` 147-149, `_Declared` 213-224, `_Bodies` 228-237, `_WholeModule` 240-242, `WHOLE_MODULE` 245
- `referenced_types` 1750-1777, `called_types` 1780-1803, `_type_symbols` 1806-1809, `_argument_symbols` 1812-1816

Imports: 82 code lines. Rest that fits no job: none.

### Who calls whom; state per job
- J3 -> J1 (`_source`, `_provider`, `_target_of`, `_python`, `_release`, `_declared`, `_stdlib`), J2 (`_bind`, `_statements`, `_class_body`, `_class_node`, `_distinct`).
- J4 -> J3 (`member`, `_table`, `_scope`, `shape_of`, `hierarchy`), J1 (`_target_of`), J2.
- J5 -> J6 (`_choose`, `_type_at`, `_is_name`, `_is_callable_form`, `_is_type_variable`, `_TYPE_OF`), J3 (`_table`, `_defining`, `_scope`, `shape_of`, `hierarchy`, `_names_a_class`), J1 (`_target_of`), J2.
- J6 -> J3 (`shape_of`, `hierarchy`, `_defining`, `_scope`, `_table`).
- J7 -> J3 (`_table`, `_scope`, `_index`, `_names_a_class`, `shape_of`), J1 (`_target_of`, `_prefix`, `_Provider`), `calls.FileContext`/`CLINIT`, `structure.*`.
- J1 calls nothing outside itself. J3 calls J4/J5/J7 only as the `LibraryNames` protocol face.
- No cycle between jobs except through the core: `ModuleIndex(frozenset(), self, ...)` hands the core
  to `file_facts`/`bind_names`, which call back `member`, `call_returns`, `shape_of` (J3/J5) while J7
  reads a library file. That loop exists today and stays inside one object.

State (`self._x`) by job:
- J1: `_typeshed _commit _site _python _release _stdlib _stubs _installed _declared _others _providers _sources _listings` (memos `_providers _sources _listings _others`).
- J3 (core): `_tables` (LRU, `_table_cap`), `_binding`, `_index`, `_shapes`, `hierarchy`, `notes`, and the two scope flags `_inside`, `_recording`.
- J5: `_functions`, `_answers`, `_made`, `_variables`.
- J7: `_symbols`.
- J4, J6: none of their own.
- `_inside`/`_recording` are saved, set and restored (try/finally) in 7 places across J4, J5, J7
  (`variable_type`, `attribute_type`, `_call_returns`, `metaclass_call`, `_construct`,
  `_class_declaration`, `_class_bodies`, `_module_symbols`); read by J3 `member`, `shape_of`, `_entry`.

### Proposed modules (all in `ingress/extract/python/`)

| Path | One sentence | Moves | Est. code lines |
|---|---|---|---|
| `libraries.py` (core) | `Libraries` answers the scanner's library questions for one scan environment. | J3, the `LibraryNames` methods as one-line delegations, `identity`/`fingerprint` delegations | ~240 |
| `library_files.py` | `LibraryFiles` finds the file and the providing distribution of a library module. | J1 (+ `_target_of`) | ~280 |
| `library_tables.py` | A library module's top-level bindings, read from its tree without following them. | J2 | ~180 |
| `library_overloads.py` | `LibraryOverloads` decides which written overload a call's arguments fit. | J6 | ~330 |
| `library_calls.py` | `LibraryCalls` gives the type a library call, construction or metaclass call returns. | J5 | ~440 |
| `library_attributes.py` | `LibraryAttributes` reads the type a library variable or class attribute is written to hold. | J4 | ~120 |
| `library_headers.py` | `LibraryHeaders` writes the `type_header` facts for the library types a module refers to. | J7 | ~405 |

Core `Libraries` (composition): holds `files: LibraryFiles`, `_calls`, `_overloads` (held by
`_calls`), `_attributes`, `_headers`, each built once in `__init__` with the core passed in.
State kept on the core: `_tables`, `_table_cap`, `_binding`, `index`, `_shapes`, `hierarchy`,
`notes`, `inside`, `recording`. Interface the collaborators use (6 methods + attributes):
`table(module)`, `defining(module, name, seen)`, `scope(table)`, `is_class(module, member)`,
`names_a_class(symbol)`, `shape_of(symbol)`; attributes `hierarchy`, `index`, `files`,
`inside`, `recording`. Outside interface unchanged: the `LibraryNames` protocol plus `headers`,
`identity`, `fingerprint`, `notes`.

Memo scope: every collaborator is built exactly once per `Libraries`, so `_answers`, `_made`,
`_functions`, `_variables` (calls), `_symbols` (headers), `_providers`/`_sources`/`_listings`/
`_others` (files) keep the per-scan scope they have today. `_tables` and its cap stay on the core.

### Import cycles
- Collaborators need the `Libraries` type only for annotations: import it under `TYPE_CHECKING`
  and write `"Libraries"` as a string (Python >= 3.12 evaluates annotations eagerly). `libraries.py`
  imports the collaborators at run time. No run-time cycle.
- `library_tables` imports `Source` from `library_files` (one way). `library_calls` imports
  `library_overloads` and `library_tables`. `library_headers` keeps today's imports of
  `calls.py` (`FileContext`, `CLINIT`) and `structure.py`; neither imports `libraries*`. The core
  no longer imports `calls.py` or `structure.py` at all.

---

## 2. `ingress/extract/python/imports.py`

### Size
678 code lines (1,043 physical). Largest: `_Binder` 160 physical / 137 code; `ProjectNames` 91;
`LibraryNames` 72; `import_prefix` 62; `ModuleIndex` 55.

### Jobs
- **Name model** (20): `Kind` 36-38, `Target` 50-59, `Binding` 63-67, `CallableType` 71-78, `Returned` 82-89.
- **Index and its two answer protocols** (117): `LibraryNames` 92-163, `ProjectNames` 166-256, `_HEADER_QUESTION` 260, `ModuleIndex` 264-318.
- **Decide version tests** (105): `_BLOCKS` 46, `VersionTests` 322-333, `version_tests` 336-361, `every_statement` 364-384, `live_arm` 387-395, `live_statements` 398-408, `version_test` 411-437, `_LAST_MICRO` 441, `_compared` 444-460, `_names_version_info` 463-471.
- **Place a file under its import root** (75): `module_path` 474-484, `import_prefix` 487-548, `_content` 551-556, `_absolute_imports` 559-572.
- **Bind a file's names** (279): `_TYPE_VARIABLE_FACTORIES` 41, `_CLASS_FACTORIES` 43, `member_of` 575-610, `star_bases` 613-623, `star_base` 626-628, `imported_modules` 631-651, `tested_star_bases` 654-667, `star_exports` 670-694, `bind_names` 697-709, `_Binder` 712-871, `_one` 874-875, `_either` 878-891, `_names_in` 894-901, `resolve` 904-927, `_BUILTINS` 948, `_BUILTIN_NAMES` 949.
- **Say what a bound target is (descriptor, call-through, class factory)** (73): `_TYPING_MODULES` 44, `DESCRIPTORS` 933-943, `CALL_THROUGH` 947, `_PROPERTY_PARTS` 951, `_BOUND_KINDS` 957, `binds_as` 960-981, `is_descriptor` 984-1006, `holds_decorated_value` 1009-1017, `calls_through` 1020-1030, `makes_a_class` 1033-1037, `is_typing` 1040-1043.

Imports 7 code lines. Rest: none.

### Who calls whom
- Binding -> version tests (`live_arm`), bound kinds (`holds_decorated_value`, `is_typing`), model, `ModuleIndex`.
- Version tests -> `ModuleIndex` (annotation and `index.versions`). `ModuleIndex` -> `VersionTests` (string annotation only).
- Bound kinds -> model (`Target` at import time in `_BOUND_KINDS`), `ModuleIndex`.
- Import roots -> nothing in the file.

### Proposed modules
| Path | One sentence | Moves | Est. |
|---|---|---|---|
| `imports.py` | Binds each name of one file's scope to the symbol it refers to. | model, index + protocols, binding, bound kinds | ~500 |
| `version_tests.py` | Decides which arm of a `sys.version_info` test a library read runs. | version-test job | ~110 |
| `import_roots.py` | Places a module's files under their import root. | import-root job | ~80 |

`imports.py` lands at ~500, on the target. Fallback if the real count is over: move `LibraryNames`
and `ProjectNames` (83 lines) to `name_sources.py`, imported by `imports.py` under `TYPE_CHECKING`
(the `ModuleIndex` fields then use string annotations). Moving "bound kinds" out is not possible
without a cycle: `_BOUND_KINDS` needs `Target` at import time and `_Binder` needs `holds_decorated_value`.

### Import cycles
`version_tests.py` imports `ModuleIndex` under `TYPE_CHECKING` only (`live_arm`'s and
`live_statements`' `index: ModuleIndex` become `"ModuleIndex"`); `imports.py` imports
`VersionTests`, `live_arm` at run time. `import_roots.py` is a leaf.

---

## 3. `ingress/extract/python/project.py`

### Size
579 code lines (808 physical). Largest: class `ProjectHeaders` 638 physical / 477 code;
`ProjectHeaders.member` 36; `_build` 34; `__init__` 34; `arm_gives` 30.

### Jobs (every top-level definition and every `ProjectHeaders` method)
- **Read one file's header** (108): `HEADER` 51, `ModuleHeader` 58-86, `header_digest` 89-95, `_runs_a_text` 98-108, `_settled` 111-131, `_module_statements` 134-141, `_strip` 144-168, method `_build` 775-808.
- **Hold the headers and follow names across them (core)** (131): `__init__` 178-211, `header` 215-223, `digest` 697-717, `member` 225-260, `canonical` 528-547, `_follow` 549-564, `names_a_value` 500-504, `names_a_variable` 506-509, `_bound_to` 511-526.
- **Answer star-import questions** (179): `_starred` 262-276, `_starred_in` 278-291, `plain_starred` 293-298, `star_holder` 300-318, `star_binds` 320-333, `star_arms` 335-338, `arm_gives` 340-369, `star_giver` 371-386, `starred_names` 388-408, `_starred_names_of` 410-425, `star_may_rebind` 427-450, `replaceable` 452-473, `replaceable_field` 475-481, `replaced_star` 483-498.
- **Give the type a header writes for a name** (134): `_ALIAS_DEPTH` 54, `shape_of` 566-574, `returns` 576-579, `field` 581-583, `names_an_alias` 585-595, `alias` 597-605, `binds_class` 607-614, `class_object` 616-628, `variable_class` 630-650, `_has_shape` 652-657, `_returned_class` 659-672, `_factory_class` 674-695, `_declared` 721-732, `_module_of` 734-738, `_typed` 740-763, `_aliased` 765-773.

Imports 26. Rest: none.

### Who calls whom; state
- Core <-> stars: `member` calls `_starred`; stars call `header`, `member`, `names_a_variable`. Mutual recursion: keep them in one class.
- Types -> core (`header`, `member`, `canonical`), one way. Nothing in core or stars calls types.
- State: `_files`, `_previous`, `_plain`, `_read`, `_headers`, `_hashes`, `asked` (core); `_canonical` (core, `canonical`); `_starred_names`, `_by_symbol` (stars). Types read `_files`, `_plain` only.

### Proposed modules
| Path | One sentence | Moves | Est. |
|---|---|---|---|
| `project.py` | `ProjectHeaders` holds the module's file headers and follows a name across them. | core + stars, type methods as delegations | ~350 |
| `module_header.py` | Reads one project file's header from its tree. | header job; `_build` becomes `read_header(path, module, is_package, plain, read)` | ~120 |
| `project_types.py` | `ProjectTypes` gives the type a project header writes for a name, return or field. | types job | ~150 |

`ProjectHeaders` falls to ~430 physical lines. It keeps the whole `ProjectNames` protocol; the 8
type methods delegate to `ProjectTypes(self)`, built once in `__init__`. Core interface used by
`ProjectTypes`: `header`, `member`, `canonical`, attributes `files`, `plain`.
Splitting stars out too is possible (~190 lines) but needs calls both ways; not proposed.

### Import cycles
`project_types.py` imports `ProjectHeaders` under `TYPE_CHECKING` only. `module_header.py`
imports from `imports.py` (and `version_tests.py` after section 2) and `typing_rules.py`; nothing
imports it except `project.py` and `scanner.py` (`header_digest`).

---

## 4. `ingress/detect/python.py`

### Size
571 code lines (828 physical). Largest: `PythonDetector` 284 physical / 233 code; `_BuildFiles`
175; `PythonDetector.detect` 80; `PythonDetector._module_of` 80.

### Jobs
- **Walk the repository** (59): `_CHECKOUT_MARKER` 92, `_GITIGNORE` 93, `_SKIPPED_FOLDERS` 102-104, `_OTHER_REPOSITORY_NOTE` 120, `is_skipped_folder` 157-167, `is_other_repository` 170-174, `_walk` 177-204, `_excluded` 207-222, `_is_build_file` 150-154.
- **Read one folder's build files** (185): `_PYPROJECT` 84, `_SETUP_CFG` 85, `_SETUP_PY` 86, `_PIPFILE` 87, `_REQUIREMENTS` 106, `_REQUIREMENT_NAME` 111, `_POETRY_SETTINGS` 115, `_ENTRY_POINT_NOT_STRING` 121, `_ENTRY_POINT_NOT_A_LINE` 122-124, `_Identity` 127-132, `normalize_name` 135-137, `_UnreadableBuildFile` 225-231, `_read_toml` 234-239, `_read_cfg` 242-250, `_requirement_name` 253-257, `_cfg_lines` 260-261, `_table` 264-271, `_BuildFiles` 274-448, `names_no_import_root` 451-455, `_version_or_none` 458-459.
- **Find a module's environment** (85): `_ENVIRONMENT_MARKER` 89, `_ENVIRONMENT_NAMES` 98, `poetry_environment_name` 140-147, `_Environment` 462-466, `_read_environment` 469-486, `_environment_in` 489-493, `_poetry_cache` 496-503, `_poetry_environments` 506-527, `PythonDetector._environment_of` 786-818.
- **Model the repository's modules** (220): `_PACKAGE_MARKER` 88, `_SYS_PATH_CHANGE` 113, `_LOOSE_FOLDER_NOTE` 117, `_LIST_ONLY_NOTE` 118, `_UNREADABLE_NOTE` 119, `_sys_path_notes` 530-542, `PythonDetector` 545-828 (`accepts`, `detect`, `_owns_code`, `_nearest`, `_inside_a_package`, `_workspaces`, `_library_roots`, `_module_of`, `_loose_folder_notes`).

Imports 21. Rest: none.

### Who calls whom
Detector -> walk, build files, environments. Environments -> build files (`_BuildFiles`, `_table`,
`normalize_name`). Walk -> `_ENVIRONMENT_MARKER` (environments). Build files -> nothing. No cycle.

### Proposed modules (in `ingress/detect/`)
| Path | One sentence | Moves | Est. |
|---|---|---|---|
| `python.py` | `PythonDetector` models the Python modules a repository holds. | walk + detector + `_library_roots` | ~300 |
| `python_build_files.py` | Reads what one folder's Python build files declare. | build-files job (+ `_is_build_file`) | ~195 |
| `python_environments.py` | Finds the virtual environment a Python module's libraries are installed in. | environment job; `_environment_of` becomes a module function | ~95 |

Also: `record_files` is imported from `library_files.py` after section 1, so the detector no longer
loads the whole libraries/calls/structure stack.

---

## 5. Risks

**Private names that cross modules (proposed public names)**
- libraries: `_Provider`->`Provider`, `_Source`->`Source`, `_prefix`->`symbol_prefix`, `_Table`->`Table`, `_Entry`->`Entry`, `_bind`->`bind_table`, `_statements`->`statements`, `_distinct`->`distinct`, `_class_body`->`class_body`, `_class_node`->`class_node`; core `_table`->`table`, `_defining`->`defining`, `_scope`->`scope`, `_is_class`->`is_class`, `_names_a_class`->`names_a_class`, `_index`->`index`, `_inside`->`inside`, `_recording`->`recording`; files `_source`->`source`, `_provider`->`provider`, `_target_of`->`target_of`, `_declared`/`_stdlib`/`_python`/`_release` -> read-only attributes of the same names without `_`; overloads `_choose`->`choose`, `_type_at`->`type_at`, `_is_name`->`is_name`, `_is_callable_form`->`is_callable_form`, `_is_type_variable`->`is_type_variable`, `_TYPE_OF`->`TYPE_OF`.
- project: `_build` -> `module_header.read_header`; `_files`, `_plain` -> `files`, `plain`.
- detect: `_BuildFiles`->`BuildFiles`, `_UnreadableBuildFile`->`UnreadableBuildFile`, `_is_build_file`->`is_build_file`, `_PIPFILE`->`PIPFILE`, `_REQUIREMENTS`->`REQUIREMENTS`, `_table`->`toml_table`, `_ENVIRONMENT_MARKER`->`ENVIRONMENT_MARKER`, `_environment_in`->`environment_in`, `_read_environment`->`read_environment`, `PythonDetector._environment_of`->`environment_of`.

**The scope flags (top risk).** `_inside` and `_recording` decide whether a name may lead into any
installed distribution and whether a "not installed" note is written. Four collaborators set them.
They must stay on the one core object and be set through it (`core.inside`); a copy on a
collaborator would silently change which names resolve and which notes appear (rows change, the
suite may not see it: run `field_check.py`).

**Tests that reach private names**
- `tests/ingress/extract/python/test_libraries.py`: 1785-1819 call `libraries._table` and read `libraries._tables` (rename to `table`; `_tables` stays); 975-983 patch `Libraries._class_declaration` and use `libraries.WHOLE_MODULE` (move to `library_headers.LibraryHeaders`); 1135-1142 patch `Libraries._module_symbols` and read `self._symbols` (move to `LibraryHeaders`).
- `tests/api/test_analyze_reuse.py:527-537` patches `Libraries._table`, reads `self._tables`.
- `tests/ingress/test_python_detector.py:9` imports `poetry_environment_name` from `detect.python` (moves to `python_environments`).
- `tests/ingress/extract/python/test_libraries.py` imports `VersionTests`, `version_test(s)` from `imports` (moves to `version_tests`); `test_structure.py` imports `every_statement`.
- Other importers to update: `scanner.py` (`record_files`, `import_prefix`, `module_path`, `names_no_import_root`, `header_digest`), `pytest_collection.py` (`module_path`), `structure.py` and `calls.py` (`every_statement`, `live_arm`, `live_statements`).

**`scripts/guard_check.py`:** no anchor points into any of the four files (checked the path
constants and edits).

**Docs that name functions:** `docs/components/M03-scanner.md:684` `Libraries._class_bodies`
(-> `LibraryHeaders._class_bodies`), `:570`/`:576` `imports.version_test(s)` (-> `version_tests.`);
`M03:555` names `libraries.py`, `M03:256` `project.py`, `M02-detector.md:145` `detect/python.py`
(still true for the cores). Code comments: `generic_classes.py` (`PROPERTIES`) names `libraries._written_attribute`;
`libraries.py:1926` names `imports._either`.

**Other agent's work.** `library_headers.py` imports `calls.FileContext`, `calls.CLINIT`;
`project_types.py` imports `calls.TYPE_OF`; the `version_tests` move edits imports in `calls.py`.
Do these steps after the `calls.py` split lands, against its new module names.

## 6. Not a pure move
- None required for the limits.
- Small shape changes that keep behaviour (listed so review sees them): `ProjectHeaders._build`
  becomes a function with explicit parameters; `PythonDetector._environment_of` (static) becomes a
  module function; `live_arm`/`live_statements` annotations become strings.
- Optional later cleanup, not in this refactor: one context manager on the core for the 7 copies of
  the `inside`/`recording` save-set-restore. `libraries._TYPE_OF` duplicates `calls.TYPE_OF`
  ("builtins/type#"); leave both.

## 7. Order (one commit per step, suite green after each)
1. detect: `python_build_files.py`; then `python_environments.py`. Independent of the other agent.
2. project: `module_header.py`; then `project_types.py` (after the `calls.py` split, for `TYPE_OF`).
3. libraries (after the `calls.py` split):
   a. `library_files.py` (+ `record_files` importers in `scanner.py`, `detect/python.py`);
   b. `library_tables.py`;
   c. rename the core's interface to public names in place (`table`, `defining`, `scope`, `is_class`, `names_a_class`, `index`, `inside`, `recording`), with the two test files;
   d. `library_overloads.py`; e. `library_calls.py`; f. `library_attributes.py`;
   g. `library_headers.py` (+ test patch targets, M03 doc line).
   Run `scripts/field_check.py` after 3c and 3g.
4. imports: `import_roots.py`; then `version_tests.py` (edits `calls.py` imports: last).
5. `loc.py` on the four paths: every file at most 500, else the `imports.py` fallback above.
