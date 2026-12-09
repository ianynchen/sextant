# Refactor map g3a: Python body reader (calls.py, structure.py, typing_rules.py + R2 modules)

Read from `HEAD` a8691365. Code lines by `loc.py`; per-unit code lines by the same rule
(decorators included). Estimates for new files = moved code lines + their imports + the
rewired calls.

Totals now: calls.py 2,858 + structure.py 1,108 + typing_rules.py 503 = 4,469 code lines over
target. Proposal: **25 new modules** (18 from calls.py, 6 from structure.py, 1 from
typing_rules.py); calls.py, structure.py, typing_rules.py stay, smaller. Largest new file:
`expressions.py` ~335 (then `declarations.py` ~330). Every file after the split is at most ~335.

Already split at a8691365 and under target, no further split: `narrowing.py` 253,
`frames.py` 81, `merging.py` 78, `class_objects.py` 54.

---

## 1. `ingress/extract/python/calls.py`

### Size
2,858 code lines (3,723 physical). Class `BodyReader` 278-3241: 2,964 physical / 2,356 code.
Largest methods (physical): `_value` 2243-2439 (197; 180 cl), `_statement` 734-905 (172; 158 cl),
`_callee` 1566-1710 (145; 130 cl), `_on_value` 2130-2229 (100; 84 cl), `_branches` 1049-1138
(90; 76 cl). Imports 66-159 (~93 cl).

`BodyReader` is a template-method base: `structure._Writer(BodyReader)` writes the 7 hooks
`_function` 341, `_class` 344, `_assignment` 347, `_method_field` 350, `_full` 353,
`_signature` 356-364, `_symbol` 366-377 (each `raise NotImplementedError`), and builds every
piece of state in its `__init__` (structure.py 238-273). Inheritance here is not framework,
sealed or exception: the brief forbids it, so §1.4 replaces it by composition.

### Jobs (every top-level definition, every `BodyReader` method)

**C0 Shared vocabulary of a body reading** (28 cl)
- `INIT` 161, `CLINIT` 162, `CALL` 164, `ParameterValues` 230-236, `FileContext` 239-251,
  `Callee` 254-275; helper `_target` 3247-3248; consts `_UNPACKED_POSITIONAL` 203, `_STRING` 197.

**C1 Core state of one file's reading** (56 cl)
- 22 state annotations 282-334 (`_context` `facts` `_never_runs` `_methods` `_bodies`
  `_closures` `_lists` `_read_once` `_stars_written` `_arms_written` `_module_types`
  `_rebound` `_module_writes` `consulted` `_local_classes` `_hierarchy` `_narrowing`
  `_own_returns` `_own_fields` `_rereading` `_tests` `_compared`); `_body` 336-337; the 7 hooks.

**C2 Read one function or lambda body as a method of its own** (266 cl)
- `_read_function` 381-417, `_positions` 419-422, `_frame` 424-481, `_import_bindings` 483-487,
  `_closure` 489-521, `_free_names` 523-550, `_hold_captured` 552-557, `_nested_name` 559-564,
  `_bind_nested` 566-569, `_method_known` 571-572, `_return` 574-586, `_lambda` 2618-2648,
  `_parameter_values` 2441-2464, `_annotation_value` 2466-2497
- `_declared_type` 3370-3376, `own_return_type` 3379-3387, `_hinted` 3390-3394 (-> frames.py),
  `_PREFIXES` 205, `_FUNCTION` 198

**C3 List the nodes and names of one function's own scope** (81 cl, pure functions)
- `_held` 3529-3549, `_reads_within` 3552-3567, `_own_nodes` 3570-3585, `_rebound_nonlocal`
  3588-3599, `_assigned` 3615-3633, `_captures` 3602-3612, `_NESTED_SCOPES` 226, `_COMPREHENSIONS` 227

**C4 Decide whether the end of a body is reached** (80 cl, pure functions)
- `is_stub_body` 3636-3646, `_falls_through` 3649-3651, `_statement_falls_through` 3654-3677,
  `_breaks` 3680-3701, `_always_raises` 3425-3430, `_leaves_otherwise` 3433-3443,
  `_raises_nothing` 3704-3713, `_only_a_call` 3716-3723

**C5 Put a test's guard on the calls it decides** (126 cl)
- `_runs` 590-603, `_guard` 616-660, `_tested` 662-692, `_fields` 694-709, `_guard_after`
  711-724, `_arm_guards` 726-732; `_entry_point_test` 3409-3422, `_reads` 3446-3459, `_OPPOSITE` 221

**C6 Dispatch one statement** (205 cl)
- `_statements` 605-614, `_statement` 734-905, `_augmented` 907-928; `_deleted` 3507-3515,
  `_as_load` 3518-3526, `_MUTABLE` 225, `_ENTER` 166, `_ASYNC_ENTER` 167, `_DELITEM` 177

**C7 Join the names of the paths a branch, loop or `try` takes** (190 cl)
- `_branches` 1049-1138, `_loop` 1145-1195, `_try` 1197-1249, `_protect` 1251-1259, `_raised` 1261-1278

**C8 Bind the names an import inside a body writes** (93 cl)
- `_import` 930-972, `_starred_variables` 974-1018, `_starred_variable` 1020-1035, `_a_variable` 1037-1047

**C9 Write a value to the name, field or element a target names** (125 cl)
- `_store` 1280-1322, `_field_target` 1324-1334, `_write_field` 1336-1350, `_replaceable`
  1352-1358, `_in_order` 1360-1386, `_added` (method) 1388-1416, `_capture` 1140-1143;
  `_parts` 3255-3270, `_SETITEM` 176

**C10 Write the call site of one call expression** (134 cl)
- `_call` 1449-1492, `_arguments` 1494-1505, `_invoke` 1507-1564, `_decorators` 1420-1424,
  `_apply` 1426-1440, `_decorator` 1442-1445, `_names_a_new_type` 1712-1717;
  `_TYPE_ARGUMENTS` 190-195, `_UNPACKED` 202

**C11 Name the target a call calls** (245 cl)
- `_callee` 1566-1710, `_super` 2121-2128, `_on_value` 2130-2229, `_closed_list_field` 2231-2239;
  `_split` 3328-3333, `_field_of` 3336-3340, `_is_super` 3486-3492

**C12 Give the type a written signature or declaration gives a call or a read** (272 cl)
- `_coroutine` 1809-1820, `_library_returns` 1822-1863, `_constructed` 1865-1900,
  `_metaclass_made` 1902-1932, `_returns_on` 1934-1982, `_declared_result` 1984-2005,
  `_declared_on` 2007-2027, `_declared_field_on` 2029-2034, `_defining_field` 2036-2065,
  `_read_through` 2067-2082, `_is_descriptor` 2084-2095, `_project_shape` 2097-2103,
  `_project_return` 2105-2111, `_project_field` 2113-2119; `_call_gives` 3273-3306,
  `_members` 3251-3252, `_GET` 184

**C13 Answer what a written name or dotted name holds** (220 cl)
- `_is_self` 2764-2776, `_class_receiver` 2778-2785, `_local` 2787-2819, `_targets` 2821-2845,
  `_names_a_namespace` 2847-2856, `_declared` 2858-2889, `_typed` 2891-2899, `_library_class`
  3107-3115, `_module_class` 3117-3125, `_held_class` 3127-3140, `_library_variable`
  3142-3149, `_project_variable` 3151-3165, `_attribute_read` 1719-1772, `_parameter_read`
  1774-1791, `_library_member` 1793-1807; `_is_dotted` 3480-3483, `_reference` 3343-3353,
  `_builtin` 3397-3398, `_is_builtin_class` 3401-3406

**C14 Keep the type every write in the file gives a module-level name** (53 cl)
- `_module_type` 3167-3177, `_module_answer` 3179-3189, `_module_write` 3191-3208,
  `_one_type` 3210-3220, `module_types` 3222-3229, `written_names` 3231-3233, `agrees` 3235-3241

**C15 Read one expression as the argument grammar** (296 cl)
- `_value` 2243-2439, `_concat` 2499-2523, `_format` 2525-2583; `_constant` 3356-3367,
  `_is_text` 3495-3498, `_added` (function) 3501-3504, `_compared_texts` 3462-3477,
  `_ELLIPSIS` 182, `_FORMAT` 199, `_HOLE` 200

**C16 Type the containers a literal or comprehension builds** (139 cl)
- `_literal_type` 2700-2720, `_dict_type` 2722-2746, `_element_type` 2748-2760, `_sum`
  2585-2603, `_is_list` 2605-2616, `_comprehension` 2650-2696; `dict_construction` 3309-3325,
  `_LITERAL_CLASSES` 208-213, `_COMPREHENSION_CLASSES` 214-218, `_NONE` 186

**C17 Write the protocol call a `for`, a subscript or a type form makes** (106 cl)
- `_iterate` 2903-2907, `_step` 2909-2916, `_protocol` 2987-3001, `_subscript` 3003-3050,
  `_type_form` 3052-3071, `_class_getitem` 3073-3080, `_form` 3082-3089, `_names_a_type_form`
  3091-3105; `_ITER` `_NEXT` `_ASYNC_ITER` `_ASYNC_NEXT` 170-173, `_GETITEM` 174,
  `_CLASS_GETITEM` 180, `_SLICE` 185, `_TYPING_MODULES` 187

**C18 Give the type an `await` reads off a value** (50 cl) — the pending await fix's group
- `_awaited_call` 2918-2926, `_await_value` 2928-2949, `_await_type` 2951-2985.
  Its neighbours: `_step` (C17) calls `_await_type`; `_coroutine` (C12) and `Body.coroutines`
  (frames.py) mark a library `async def`; `_value` (C15) dispatches `ast.Await` to it.

Sum of C0-C18 = 2,765 cl + imports 93 = 2,858. Rest that fits no job: none.
Findings: two different `_added` (method 1388 = list append/extend, function 3501 = the terms
of `+`); a second `_assigned` exists in structure.py 949 with another meaning. They land in
different modules (C9/C15, C3/headers), so no clash, but the names mislead.

### Who calls whom between the jobs (method level, from the AST)
- C2 -> C1 (`_body`, hooks `_full _signature _symbol`), C6, C10 `_invoke`, C13, C9, C15, C17 `_type_form`
- C5 -> C13 `_targets`, C15
- C6 -> C5, hooks (`_function _class _assignment _method_field`), C7, C9, C8, C10, C17, C11 `_on_value`, C2 `_return`, C15
- C7 -> C9, C6, C17 `_step`, C15
- C8 -> hook `_symbol`, C9 `_write_field`
- C9 -> C13, C17 `_subscript`, C15
- C10 -> C11, C15, C9 `_added`, C17 `_type_form`, C13, C12
- C11 -> C13, C14, C15, C12 `_declared_field_on`
- C13 -> C10 `_invoke`, C11 `_on_value`, C12, C15, C14
- C15 -> C13, C18, C10, C16, C12, C5 `_guard`, C2 (`_lambda _return`), C9, C17
- C16 -> C15, C14, C17, C9, C13
- C17 -> C10, C15, C18, C11, C13
- C18 -> C10, C11, C13, C12 `_returns_on`
- C12, C14 call no other job (leaves). C3, C4 are pure functions.
- **Cycle:** C2, C5-C11, C13, C15-C18 are one strongly connected knot (an expression may hold a
  lambda, whose body holds statements, which hold expressions). The template-method hooks
  add a second loop: C6 -> `_Writer` hooks -> C2/C6/C9/C15. Both stay runtime loops through
  the core; no module imports another collaborator's class (§1.5).

### State per job (`self._x`; W = writes, R = reads only)
| state | W | R | proposed home |
|---|---|---|---|
| `_context` | `_Writer.__init__` | all | core `context` |
| `facts` | C2 C9 C10 C15 C18, Declarations | `_awaited_call` | core `facts` |
| `_bodies` | C1 `_body` | — | core (`body()`) |
| `_never_runs` | C6, `_Writer.__init__` | `_Writer._assignment` | core `never_runs` |
| `_methods` | C2 `_method_known` | C11 `_callee` | core `methods` |
| `_lists` | C9 `_in_order` | C9 `_added`, C16 `_is_list` | core `lists` |
| `_read_once` | C6 `_augmented` | C15 `_value` | core `read_once` |
| `_compared` | C15 `_value` | C5 `_guard` | core `compared` |
| `_rereading` | C5 `_tested` `_fields` | C13 `_attribute_read` `_parameter_read` | core `rereading` |
| `_local_classes` `_hierarchy` `_own_returns` `_own_fields` | `_Writer.module` / `_method_field` | C12 C13 C18, `Narrowing` | core |
| `_narrowing` | `__init__` | C6, C15 | core `narrowing` |
| `_closures` | C2 `_closure` | C2 `_hold_captured` | C2 only |
| `_tests` | C5 `_tested` | — | C5 only |
| `_stars_written` `_arms_written` | C8 | C8 | C8 only |
| `_module_types` `_rebound` `_module_writes` `consulted` | C14 | C14, `file_facts` via methods | C14 only |

Every piece of state is per reader (one `_Writer` per reading of a file; `file_facts` makes up
to `len(written_names)+2`). Collaborators are built in the core's `__init__`, so each keeps the
exact per-reading scope. No memo is global; `Libraries` stays reached through
`context.index.libraries`, as today.

### Proposed modules (all in `ingress/extract/python/`)

**Core: `body_reader.py`, class `BodyReader`** (~150 cl). *Holds the state of one reading of a file.*
- State: the "core" rows above, as public attributes; one instance of each collaborator
  (`self.bodies`, `self.guards`, `self.statements`, `self.branches`, `self.imports`,
  `self.stores`, `self.calls`, `self.callees`, `self.returns`, `self.names`,
  `self.module_types`, `self.expressions`, `self.containers`, `self.protocols`, `self.awaits`,
  `self.declarations`), each built with `self`; `Narrowing` built from `self.names`.
- `__init__(context, rebound, module_types)`: the signature `_Writer` has today.
- Interface (8): `value(node, scope)`, `invoke(callee, arguments, scope)`, `store(target, value, scope)`,
  `statements(body, scope)`, `on_value(...)`, `targets(node, scope)`, `typed(node, value, scope)`,
  `body(caller)`. Each is the highest-fan-in method of its job, delegating in one line.
  Every other cross-job call goes `self._reader.<collaborator>.<method>(...)` (g1's pattern).
- `full(descriptor)` moves here from `_Writer._full` (it reads only `context`).

**`calls.py` keeps C0** (~45 cl). *Names the terms every part of the body reader shares.*
Keeps `INIT CLINIT CALL ParameterValues FileContext Callee`; gains `target` (was `_target`),
`UNPACKED_POSITIONAL`, `STRING`. Its importers (scanner.py, libraries.py, test_libraries.py)
do not change. Module docstring moves to `body_reader.py`.

| path | class | one sentence | moves in | est. cl |
|---|---|---|---|---|
| `function_bodies.py` | `FunctionBodies` | Reads one function or lambda body as a method of its own. | C2 (`_hinted` -> frames.py `hinted`) | ~300 |
| `scope_nodes.py` | (functions) | Lists the nodes and names of one function's own scope. | C3 | ~85 |
| `reachability.py` | (functions) | Decides whether the end of a body is reached. | C4 | ~85 |
| `guards.py` | `Guards` | Puts a test's guard on the calls it decides. | C5; state `tests` | ~145 |
| `statements.py` | `Statements` | Dispatches one statement to the job that reads it. | C6 | ~240 |
| `branches.py` | `Branches` | Joins the names of the paths a branch, a loop or a `try` takes. | C7 | ~210 |
| `body_imports.py` | `BodyImports` | Binds the names an import inside a body writes. | C8; state `stars_written` `arms_written` | ~110 |
| `stores.py` | `Stores` | Writes a value to the target a store names. | C9 | ~150 |
| `call_sites.py` | `CallSites` | Writes the call site of one call expression. | C10 | ~165 |
| `callees.py` | `Callees` | Names the target a call calls. | C11 | ~280 |
| `written_returns.py` | `WrittenReturns` | Gives the type a written signature or declaration gives a call or a read. | C12; `_members` -> `members` | ~300 |
| `names.py` | `Names` | Answers what a written name or dotted name holds. | C13 | ~250 |
| `module_types.py` | `ModuleTypes` | Keeps the type every write in the file gives a module-level name. | C14; state `module_types` `rebound` `module_writes` `consulted` | ~65 |
| `expressions.py` | `Expressions` | Reads one expression as D00 §5's argument grammar. | C15 | ~335 |
| `containers.py` | `Containers` | Types the containers a literal or comprehension builds. | C16 | ~160 |
| `protocols.py` | `Protocols` | Writes the protocol call a `for`, a subscript or a type form makes. | C17 | ~125 |
| `awaits.py` | `Awaits` | Gives the type an `await` reads off a value. | C18 | ~65 |

`file_facts` reads `reader.module_types.agrees(...)`, `.module_types()`, `.written_names()`,
`reader.facts`, `reader.declarations.not_read`.

### Import cycles
- A collaborator module imports the core only under `if TYPE_CHECKING:` (precedent:
  `imports.py` 27). At run time only `body_reader.py` imports the collaborator classes.
- Collaborator modules import one another's **module functions** only, all one way:
  `names` <- `callees`, `guards`, `expressions`, `body_imports`, `function_bodies`;
  `written_returns` (`members`) <- `names`, `awaits`; `containers` (`LITERAL_CLASSES`) <- `stores`,
  `expressions`; `scope_nodes`, `reachability` <- `function_bodies`, `branches`, `statements`,
  `guards`; `calls` (C0) <- all. `written_returns`, `scope_nodes`, `reachability`, `calls`
  import none of them. No cycle.
- Why the core leaves calls.py: if `BodyReader` stayed in calls.py, calls.py would import the
  collaborators and they would import `Callee`/`INIT` from calls.py: a run-time cycle.
  The other way (vocabulary out, core stays) changes 4 importers instead of 1.

### Risks
- **Private names that cross modules** (propose public names): core state (14 attributes ->
  drop the `_`); collaborator methods called from another job (drop the `_`, e.g.
  `Names.targets`, `CallSites.invoke`, `Stores.write_field`); functions `_target`
  `_UNPACKED_POSITIONAL` `_STRING` `_LITERAL_CLASSES` `_is_dotted` `_reference` `_split`
  `_builtin` `_is_builtin_class` `_members` `_hinted` `_declared_type` `_own_nodes` `_assigned`
  `_falls_through` `_always_raises` `_COMPREHENSIONS`. Already crossing since R2 (a8691365):
  `frames._SELF`, `frames._part`, `narrowing._kept`, `narrowing._narrowed` (calls.py 111-140,
  narrowing.py 11) -> `RECEIVER`, `part`, `kept`, `narrowed`.
- **Tests on private names:** none into calls.py. `test_libraries.py` 1220 imports
  `calls.FileContext` (kept).
- **guard_check anchors:** none (`scripts/guard_check.py` has no path into `ingress/extract/python/`).
- **Docs:** `docs/components/M03-scanner.md` 406 names `calls.py` as the body reader -> also
  name `body_reader.py`.
- **Not AST-checkable:** each collaborator step rewrites `self._m(` to
  `self._reader.<job>.m(` in many places. mypy strict catches a wrong attribute; a wrong but
  existing target (two jobs with the same method name) it does not. Gate per step: suite +
  pins + a facts diff (scan the test fixtures and the field corpora before and after; facts
  byte-identical).

## 2. `ingress/extract/python/structure.py`

### Size
1,108 code lines (1,395 physical). Class `_Writer(BodyReader)` 237-749: 513 physical / 435 cl.
Largest: `_Writer._class` 333-428 (96; 84 cl), `declared_types` 1141-1230 (90; 77 cl),
`_Writer._assignment` 432-520 (89; 73 cl), `_kept_statements` 958-1038 (81; 80 cl).

### Jobs
**S1 Read one file's facts until its module-level types settle** (27 cl):
`FileFacts` 99-107, `file_facts` 110-144.

**S2 List the module-level names a statement binds outside a plain write** (55 cl):
`_rebound_names` 177-209, `_module_level` 212-234, `_names` 1388-1395.

**S3 Write the symbol facts of a module's classes and names** (`_Writer` part, 294 cl + 17):
`__init__` 238-273, `_full` 275-276, `module` 280-301, `_generic_parameters` 303-309,
`_shape_or_none` 311-319, `_clinit` 321-331, `_class` 333-428, `_assignment` 432-520,
`_method_field` 522-557, `_symbol` 725-749; `_ModuleClasses` 1246-1258, `_parts_stored` 1377-1385.

**S4 Write the symbol fact of a function** (`_Writer` part, 142 cl + 12):
`_function` 561-631, `_decorated_name` 633-663, `_signature` 665-723; `_wire_signature` 1276-1289.

**S5 Read a class statement's written head** (92 cl): `class_shapes` 147-174, `_type_parameters`
1261-1273, `_parents` 1292-1341, `_class_kind` 1344-1359, `_unsubscripted` 1362-1363,
`_NOT_READABLE` 93, `_EXTERNAL` 94, `_ENUM_BASES` 96.

**S6 Cut a module to the header a library or project type needs** (253 cl): `header_types`
752-782, `single_classes` 785-810, `_scope_statements` 813-832, `class_header` 835-852,
`header_body_tree` 855-892, `_class_names_used` 895-911, `_class_kept` 914-929, `_names_used`
932-946, `_assigned` 949-955, `_kept_statements` 958-1038, `_without_function_bodies` 1041-1065.

**S7 Read the types a module's functions declare** (144 cl + 9): `factory_calls` 1068-1108,
`_called_function` 1111-1138, `declared_types` 1141-1230, `_receiver_name` 1233-1243,
`_is_setter` 1366-1374, `_SETTER_SUFFIX` 88.

Imports 63 cl. Rest: none.

### Who calls whom
- S1 -> S2 `_rebound_names`, S3 (`module`), C14 (`agrees module_types written_names`).
- S3 -> S5 (`class_shapes _parents _class_kind _type_parameters`), S7 `declared_types`, S2 `_names`,
  calls.py C2 C6 C9 C10 C14 C15 C17 and core state.
- S4 -> S7 `_is_setter`, S5 `_type_parameters`, C2 (`_read_function _closure _nested_name
  _bind_nested _method_known _parameter_values`), C10 (`_decorators _apply`), C14 `_module_write`.
- S6 -> S5 (`class_shapes _parents _class_kind`), S7 (`factory_calls declared_types`), S2 `_names`.
- S7 -> S2 (`_rebound_names _module_level _names`).
- External: scanner.py imports `file_facts header_types`; libraries.py imports `class_header
  file_facts header_body_tree single_classes`; test_libraries.py imports `file_facts declared_types`.
- Cycle: only the template-method loop with calls.py (C6 -> hooks -> calls.py), removed by
  composition.

### Proposed modules
| path | class | one sentence | moves in | est. cl |
|---|---|---|---|---|
| `structure.py` (kept) | — | Reads one file's facts until its module-level types settle. | S1 | ~40 |
| `module_names.py` | — | Lists the module-level names a statement binds outside a plain write. | S2 (`rebound_names`, `module_level`, `names_of`) | ~60 |
| `declarations.py` | `Declarations` (was `_Writer`) | Writes the symbol facts of a module's classes and names. | S3; state `not_read` `dead_fields` `method_fields` | ~330 |
| `function_declarations.py` | `FunctionDeclarations` | Writes the symbol fact of a function. | S4 | ~180 |
| `class_heads.py` | — | Reads a class statement's written head. | S5 | ~105 |
| `headers.py` | — | Cuts a module to the header a library or project type needs. | S6 | ~280 |
| `declared_types.py` | — | Reads the types a module's functions declare. | S7 | ~175 |

**Composition in place of `_Writer(BodyReader)`.** `Declarations` holds the core as
`self._reader`; the core builds it (`self.declarations = Declarations(self)`), and
`Declarations` builds `FunctionDeclarations(reader)`. `Statements` calls
`reader.declarations.class_(...)`, `.assignment(...)`, `.method_field(...)`,
`reader.declarations.functions.function(...)`; `_symbol`/`_signature` become
`Declarations.symbol`/`FunctionDeclarations.signature`. `file_facts` builds
`BodyReader(context, rebound, known)` and calls `reader.declarations.module(tree, last_line)`.
The core's state that `_Writer.__init__` sets moves to `BodyReader.__init__`.

### Import cycles
- `declared_types` -> `module_names` (not -> structure.py): `structure.py` -> `body_reader` ->
  `declarations` -> `declared_types` would close a cycle if S2 stayed in structure.py. That is
  the reason S2 is its own module.
- `function_declarations` -> `declared_types` (`is_setter`, `SETTER_SUFFIX`), `class_heads`.
  `headers` -> `class_heads`, `declared_types`, `module_names`. None of them imports
  `declarations` or `structure`. No cycle.

### Risks
- Private names crossing: `_names` `_rebound_names` `_module_level` `_parents` `_class_kind`
  `_type_parameters` `_is_setter` `_SETTER_SUFFIX` -> public. `_NOT_READABLE`/`_EXTERNAL` keep
  their names in `class_heads.py`.
- Tests: `test_structure.py` 520 reads `structure._NOT_READABLE`, `structure._EXTERNAL` ->
  `class_heads`. `test_structure.py` 708 `monkeypatch.setattr(structure._Writer, "agrees", ...)`
  -> `module_types.ModuleTypes`. `test_libraries.py` 1198 imports `structure.declared_types` ->
  `declared_types`.
- Source importers to change: scanner.py 34 (`header_types` -> headers), libraries.py 111-116
  (`class_header header_body_tree single_classes` -> headers). Coordinate with g3b: its J7 step
  moves the same import into a new libraries module; whichever step runs second edits it.
- guard_check: none. Docs: M03 684 names `file_facts` (stays in structure.py).

## 3. `ingress/extract/python/typing_rules.py`

### Size
503 code lines (698 physical), 3 over target, under the hard limit. Largest: `class_shape`
484-529 (46), `_named` 331-376 (46), `Hierarchy` 634-680 (47).

### Jobs
**T1 Read a written type expression as a `TypeRef`** (306 cl incl. imports 13): constants 47-120,
`TypeScope` 123-159, `type_parameter_name` 162, `type_ref` 168, `written_type` 173,
`wire_projected` 185, `_is_type_parameter` 213, `is_class_variable` 225, `is_not_required` 251,
`type_symbol` 278, `_known` 287, `_class_object_of` 291, `_read` 300, `_named` 331,
`_subscript` 379, `_alternatives` 415, `union_of` 421, `_union` 426.

**T2 Model a generic class's shape and lookup order** (184 cl, section "generic classes" 450-698):
`ClassShape` 453, `PROPERTIES` 473, `is_property` 476, `class_shape` 484, `is_class_object` 532,
`class_members` 559, `_variables` 572, `_is_variable` 581, `substitute` 585,
`parameter_mapping` 618, `Hierarchy` 634, `_c3` 683.

T2 -> T1 (`type_ref`, `TypeScope`, `type_parameter_name`, `_known`, `_union`, `NONE`, `UNION`,
`TUPLE`, `OBJECT`). T1 never calls T2. Finding: `class_members` has no caller outside T2
(`class_shape` only).

### Proposed (optional; the file is 3 lines over target)
| path | one sentence | moves in | est. cl |
|---|---|---|---|
| `typing_rules.py` (kept) | Reads a written type expression as a type reference. | T1 | ~320 |
| `generic_classes.py` | Models a generic class's shape and lookup order. | T2 | ~200 |

One-way import (generic_classes -> typing_rules); `_known`, `_union` become public. Importers of
`ClassShape`/`Hierarchy`/`class_shape`/`substitute`/`parameter_mapping`/`is_property`/
`is_class_object` change: imports.py (TYPE_CHECKING), project.py, libraries.py, structure-derived
modules, narrowing.py, and the calls-derived modules. `_WIRE_TYPES` must stay in
typing_rules.py: `test_known_types_mirror_the_projection.py` 175 imports it and the shipped
`catalogs/shape-models/pydantic.yml` cites `by: .../typing_rules.py`; D02 6557 names it.

## 4. Not a pure move
- **`_Writer(BodyReader)` -> composition** (§2). No behaviour change is intended, but the
  rewire is not an AST-identical move: the AST compare cannot check it. Suite + pins + facts
  diff check it.
- **Each collaborator step** rewrites `self._m(...)` calls (same remark).
- `_rereading` is a class-level default today (`calls.py` 330); in the core it becomes an
  instance attribute set in `__init__`. Same values on every path.
- Oversized functions stay whole: `_value` 180 cl, `_statement` 158, `_callee` 130, `_on_value`
  84, `_class` 84, `_kept_statements` 80, `declared_types` 77. All fit their new files; they
  are the user's function-size question (raised by g2), not part of this move.
- Nothing in this group needs a behaviour change.

## 5. Order (one commit each; suite + pins + facts diff green after each)
0. Land the pending await fix first (C18 + `_value`'s `ast.Await` arm + `_step`). If it lands
   after step 5, it lands in `awaits.py`.
1. Pure function moves, AST-checkable: `scope_nodes.py` (C3), `reachability.py` (C4),
   `_hinted` -> `frames.hinted`; rename the R2 private crossers (`_SELF _part _kept _narrowed`).
2. `typing_rules.py` -> `generic_classes.py` (optional, independent).
3. structure.py module functions: `module_names.py`, `class_heads.py`, `declared_types.py`,
   `headers.py` (+ scanner.py, libraries.py, two tests). Pure moves.
4. Move class `BodyReader` from calls.py to `body_reader.py` (C0 stays). Pure move.
5. Composition: `_Writer` -> `Declarations` + `FunctionDeclarations`; core takes the state and
   `__init__`; hooks become calls on `reader.declarations`; retarget the `agrees` monkeypatch.
   The single largest risk step.
6. Extract collaborators leaves first, one commit each: `module_types`, `written_returns`,
   `awaits`, `protocols`, `containers`, `guards`, `body_imports`, `stores`, `branches`,
   `function_bodies`, `call_sites`, `callees`, `names`, `statements`, `expressions` (last: the
   core's `value` then delegates to it). M03 doc line in the last commit.

Top risk: steps 5-6 rewire a ~2,400-line class whose 13 jobs form one call cycle; an AST compare
cannot check it, so a wrong rewire or shared state left on the wrong object (`rereading`,
`compared`, `never_runs`, `read_once`) can change facts on rare paths with a green suite. A
facts-diff over fixtures and field corpora on every step is the gate.
