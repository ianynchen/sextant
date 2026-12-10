# G1: the value walk (`values.py`, `value_index.py`, `written_types.py`)

Research only. Counts are from `loc.py` (code lines, "cl") and `ast` (physical lines). Line
numbers are at HEAD `b2c334ea` (the three files are not changed in the working tree).

## 1. Size

| file | cl now | largest units (physical lines) |
|---|---|---|
| `application/resolve/values.py` | **5,528** | `_Walk` 5,326 (3,390 cl, 171 methods); `value_index()` 531 (428 cl); `_Walk._binding_writes` 317 (246 cl); `_Walk._produced` 246; `Path` 240; `Flow` 231; `_Walk._joined` 196; `_Walk._entry` 159 |
| `application/resolve/value_index.py` | 421 | `ValueIndex` 495 (227 cl, mostly field declarations); `Kept` 114; `Answer` 97 |
| `application/resolve/written_types.py` | 469 | `_overload` 45; `_declared_classes` 42; `_argument_type` 40 |

Only `values.py` is over the limit. `value_index.py` and `written_types.py` are mapped (§2b, §2c)
but no split is proposed for them.

## 2a. `values.py`: jobs

### Module level (2,138 cl outside `_Walk`)

- **Walk vocabulary** (137 cl): the reasons, position kinds, step kinds, caps and type aliases.
  `NOT_READABLE`..`_SEVERAL` 233-403, `PATH_CAP` 408, `WALK_BUDGET` 419, `DEPTH_CAP` 431,
  `_UNCHANGEABLE` 439-464, `_END_OF_BODY` 467, `Identities`/`Ancestors`/`Counting` 474-484,
  `_ROLE` `_ALL_STRINGS` `_FROM_RECEIVER` `_HOLE` 494-516, `Binding` 520, `Producer` 539,
  `_NAMED_AFTER` `_LAMBDA` 630-631, `_Position` `_Window` `_Event` 2555-2563, `_STATED_KINDS` 2622,
  `_ANEXT` 3085, `_ANY_ARGUMENTS` `_RECIPE_READER` 3109-3112, `_CALLABLES` 1261,
  `_Frames` `_End` `_SetterCall` `_Writes` `_FRAME` `_LAST` `_WHOLE` 8884-8907.
- **Fact-row readers** (~75 cl): read one call, argument or declaration row. `unpacked_may_fill` 607,
  `held_at_end` 619, `defining_body` 634, `argument_reference` 663, `named_type` 1376,
  `called_function` 3088, `_callable` 3099, `_constructs` 8871, `_call_of` 2976, `_slots_of` 2542,
  `_named` 1362, `_is_tuple` 1694.
- **Index building** (~455 cl): build and cache the `ValueIndex` of one resolve.
  `_INDEX_BY_WORKSPACE` 604, `reset_value_index` 686, `cached_value_index` 698, `value_index` 726-1256.
- **Index tables** (~405 cl): fold projected rows into one derived index table each.
  `_descriptor_tables` 1264, `_named_functions` 1367, `_class_receivers` 1388, `bind_by_name` 1425,
  `_stated_hands` 1460, `_Shapes` 1504, `_record_hand_offs` 1520, `_nested_entries` 1584,
  `_changed_lists` 1603, `_record_store` 1677, `_hands_on` 1699, `_captures` 1775.
- **Outside readers** (206 cl + `Tests` 47 + `HandOffs` 26): start a walk for a reader outside the walk.
  `resolve_site` 1808, `_read_together` 1861, `resolve_positions` 1875, `resolve_positions_on_paths`
  1927, `_crosses_out_of` 1975, `producers_of` 1980, `producer_paths` 2359, `decorators_passed`
  2457, `undecorated_maker` 2470, `_stated_decorators` 2494, `Tests` 2898-2966, `HandOffs` 3497-3540.
- **Path model** (~285 cl): the path a read carries, with the coherence rule. `Path` 2081-2320,
  `_ran_before_use` 2323, `_entered` 2520, `_entered_through` 2566, `_gathered_steps` 2579,
  `entered_position` 2590, `read_through_hand_off` 2625, `_combine` 2799, `_passing` 2817,
  `_under` 2824, `_an_arm_of_a_write` 2834, `write_path` 2846, `_path` 2969, `_through_element`
  2982, `_only` 3076, `_unresolved` 3080.
- **Control-flow order** (~34 cl): which calls of a body run before or after another on every path.
  `_dominators` 2653, `_post_dominators` 2758, `_never_returns` 2774, `_reaches_return` 2785,
  `_on_every_exit` 2792.
- **Rule 9 splits** (~173 cl): split and proof of a path. `several_or_unproven` 2669,
  `counts_split` 2677, `path_splits` 2685, `split_sites` 2693, `inexact` 2699, `_split_count` 2705,
  `_counted` 2716, `_unsure` 2732, `Flow` 3264-3494.
- **Guard truth** (83 cl): what the tests (guards) of a call or write say about a value.
  `_covers` 2861, `_guards` 2875, `_truth` 2880, `_on_itself` 2988, `_decided_on_itself` 3001,
  `_taken` 3030, `_others` 3058, `_narrowed` 3067.
- **Recipes** (~87 cl): the recipe a marker call names, and the bodies it runs. `suffixes_kept`
  3115 (see finding), `recipe_values` 3129, `_recipe_values` 3143, `_read_recipe` 3165,
  `_parameter_type` 3195, `recipe_runs` 3212, `recipe_bodies` 3235.
- **Walk-private helpers** (6 functions): `_used_at` 3246 (core), `_fills` 3256 (template join),
  `_none_kept` 8910 (parameters), `_reads_alike` 8916, `_frame_of` 8929 (object walk).

Findings: `suffixes_kept` (3115) is about `Kept` and `ValueIndex.suffixes`, not recipes. It moves
beside `Kept` in `value_index.py`. `Producer` uses `inexact`, so it goes with the outside readers.

### `_Walk` (3,390 cl): jobs, methods, state

`*` = reads only `self._index` and calls only such methods (33 methods, 497 cl). These become
plain functions of `index`, the same pattern as plan 2026-12-08 (written types).

- **core** (302): `__init__` 3547-3688, `at` 3690, `_resolve` 3695, `_guarded` 3722, `_depth` 3765,
  `_rests` 3769, `_depends` 3776, `_depended` 3782, `_upward` 3787, `_joined_upward` 3798,
  `_compute` 3827, `_of_site` 3857, `_entry` 3896-4054, `_entered_window` 5222, `_window_entered` 5235.
- **elements** (260): `_runs_captured` 4056, `_elements` 4422, `_aggregate`* 4467, `_unpacked` 4496,
  `_enumerated`* 4518, `_tuple_element` 6008, `_joined` 4582-4777, `_named_hole`* 4779.
- **merges** (204): `_merged` 4127, `_chosen_under_tests` 4185-4295, `_typed_candidates` 4297,
  `_branched` 4317, `_root_of`* 4367, `_is_a_call_on`* 4387.
- **windows** (255): `_through` 4796, `_through_parameter` 4853, `_windowed` 4865,
  `_identities_past` 4911, `_window` 4943, `_events` 5030, `_handed_events` 5075, `_handed_to` 5106,
  `_window_at` 5171, `_captured` 5180, `_touched_in` 5196, `_touching` 5206, `_type_of`* 5211,
  `_accessor` 5249, `_construction`* 5304, `_identified_construction` 5356.
- **producers** (242): `_value` 5378, `_produced` 5426-5671, `_constructed_through`* 6024,
  `_through_receiver` 6443, `_all_arguments` 6485, `_along` 6526, `_passed_through` 6562.
- **stated values** (252): `_stated_value` 5673, `_applied_elsewhere` 5743, `_environment_read`
  5766, `_environment_key` 5797, `_stated_on_ancestor` 5842-5973, `_stated_slot` 5975.
- **returns** (324): `_runs_coroutines` 5403, `_awaited` 5409, `_bound_returns` 6037-6152,
  `_self_answers` 6154, `_wrapped`* 6185, `_typed_returns` 6197, `_declared_answers` 6274,
  `_listed`* 6360, `_keeps_type` 6382, `_kept_return` 6397.
- **identity** (110): `_declared_producer` 6610, `_identity_matches` 6632, `_identified` 6686,
  `_identified_class` 6706, `_with_class` 6718, `_identified_yields` 6754, `_preserved_kind` 6768,
  `_preserves_receiver` 6782, `_identified_rule` 6798, `_distinct` 6808.
- **parameters** (171): `_parameter` 6826-6920, `_rest` 6922, `_default` 6951, `_unfilled`* 6971,
  `_filled_by` 6978, `_recipe_paths` 6996, `_recipe_runs` 7032, `_recipe_returns` 7062.
- **bindings** (381): `_binding` 7079-7204, `_open_filled` 7206, `_through_descriptors`* 7249,
  `_class_body_only`* 7308, `_wrapped_return`* 7325, `_made`* 7358, `_declared_field` 7373,
  `_attribute` 7417, `_own_writes` 7444, `_own_kept`* 7471, `_namespace`* 7610,
  `_bound_functions`* 7647, `_named_type`* 7674, `_from_outside` 7686.
- **class model** (84): `_class_values`* 7498, `_shadowed`* 7523, `_constructor_of`* 7536,
  `_writes_on`* 7546, `_class_and_below`* 7555, `_type_and_below`* 7561, `_built_as`* 7569.
- **decided tests** (130): `_tested` 7750, `_decided` 7774, `_may_decide` 7831, `_ran` 7870,
  `_ran_kept` 7901.
- **binding writes** (323): `_binding_writes` 7926-8242, `_replaced` 8244, `_names_a_list`* 8333.
- **object reads** (351): `_object_site` 8348, `_plain_read`* 8372, `_own_read` 8379,
  `_object_groups` 8413, `read_together` 8433, `_own_object`* 8438, `_own_classes`* 8464, `_runs`*
  8494, `_unseen_object` 8507, `_object_writes` 8538-8694, `_written` 8696, `_receiver_of`* 8718,
  `_objects` 8731, `_objects_walked` 8767, `_frame_in` 8815, `_writes_by`* 8825,
  `_setter_calls_of` 8840, `_setter_calls_read` 8853.

All 171 methods are in one job. No rest.

## 3. Who calls whom

### `_Walk` jobs (calls that leave the job; the target's names are its interface)

| job | calls into | its interface (called from other jobs) |
|---|---|---|
| core | elements, merges, windows, producers, parameters, bindings, objects | `_resolve` `_entry` `_depends` `_depended` `_entered_window` (+ `_of_site` from objects) |
| elements | core, windows | `_runs_captured` `_elements` `_aggregate` `_enumerated` `_tuple_element` `_joined` |
| merges | core, decided, producers | `_merged` |
| windows | core, identity | `_through` `_through_parameter` `_window` `_construction` `_identified_construction` (+ `_handed_events` from `HandOffs`) |
| producers | core, elements, windows, identity, returns, stated, decided | `_value` `_passed_through` `_constructed_through` |
| stated | core, elements | `_stated_value` `_environment_read` |
| returns | core, producers, decided | `_awaited` `_bound_returns` `_declared_answers` `_runs_coroutines` `_self_answers` `_typed_returns` |
| identity | core | `_declared_producer` `_distinct` `_identified` `_identified_rule` `_identified_yields` `_preserved_kind` `_preserves_receiver` `_with_class` |
| parameters | core, bindings, objects | `_parameter` `_recipe_paths` `_recipe_returns` |
| bindings | class model, identity, objects, writes | `_binding` `_from_outside` `_named_type` `_namespace` `_open_filled` `_own_kept` |
| class model | (nothing) | `_built_as` `_class_values` `_type_and_below` `_writes_on` |
| decided | core, objects | `_ran` `_ran_kept` `_tested` (+ `_decided`, `_entry` from `Tests`) |
| writes | core, bindings, class model, decided, identity | `_binding_writes` |
| objects | core, bindings, class model, identity, writes | `_frame_in` `_object_site` `_object_writes` `_own_read` `_unseen_object` `read_together` |

Cycles (method level): every job reaches `core._entry` or `core._resolve`, and the core
dispatches back out (`_compute`, `_entry`). Direct cycles that stay after the move:
bindings ↔ objects (`_attribute` → `_object_writes` → `_from_outside`), bindings ↔ writes
(`_binding` → `_binding_writes` → `_named_type`; this one goes away when `_named_type` is a
function), producers ↔ returns (`_constructed_through`; goes away as a function), merges →
producers → elements → core → merges.

### State per job (`self._x`)

| state | written by | read by | goes to |
|---|---|---|---|
| `_memo`, `_suffixes`, `_shared` | core | core | core |
| `_computes`, `_cuts` | core (`_guarded`, `_window_entered`); `Tests`, `_read_recipe`, `_objects_walked` from outside | core | core (public `computes`, `cuts`) |
| `_pending`, `_pending_in`, `_open`, `_entered` | core | core | core |
| `_window_levels`, `_windows` | core (`_window_entered`) | core | core |
| `_deps` | `__init__` only (never rebound) | core, windows, parameters, objects | core; collaborators hold the same list |
| `_index` | `__init__` | all | core; each collaborator holds the same object |
| reader options: `_declared_types` `_functions` `_branches` `_identities` `_declared` `_declared_sites` `_along_receivers` `_past_accessors` `_configuring` `_stop_at_parameters_of` `_parameters_apart` `_counting` `_which_object` `_read_sites` | `__init__` only | elements, merges, windows, producers, stated, returns, identity, parameters, bindings, writes | core, as one frozen `WalkOptions` (or plain public attributes) |
| `_flow`, `_touched` | `__init__`; `_touched` is a `Kept` memo | windows | `Windows` |
| `_holes` | elements (`_joined`) | elements | `Elements` |
| `_base`, `_reads`, `_asking`, `_setter_calls`, `_own_reads`, `_together`, `_groups` | objects (`_base` also by `_objects_walked` on the nested walk) | objects; `_base` also by core `_upward` | `Objects` |

## 2b. `value_index.py` (421 cl): jobs, no split

- Answer model: `LITERAL`..`SYMBOL`, `_INIT` 17-47, `object_of` 50, `_GUARDS` 60, `_YIELDS`..`_YIELDS_KINDS` 77-80, `Answer` 84, `ParameterValues` 184.
- Kept memo: `Kept` 194-307 (`__init__`, `get`, `release`).
- The index: `ValueIndex` 311-805 (`stated_of`, `argument_slots`, `argument_slot`, `parameter_of`, `__post_init__`).
- Slot matching: `UNFILLED` 809, `_UNPACKED_*` 812-813, `parameter_slots` 816, `UNPACKED_SLOT` 865, `UNPACKED_DETAIL` 868, `argument_slot` 871, `_reference_parts` 910, `call_slots` 920.
- Path steps: `_Step` 935, `_Trail` 949, `_Reached` 952.

Finding: five jobs in one file, but under 500 cl. Proposed change: only `suffixes_kept` comes in
(beside `Kept`), so the file is ~430 cl.

## 2c. `written_types.py` (469 cl): jobs, no split

- Declaration rows: `implementations` 58, `_abstract` 67, `written_parameter_types` 75, `_parameter_entries` 101, `_writes_no_class` 109, `_stubs_union` 115.
- Generic substitution: `_class_parameters` 137, `_generic_bases` 150, `_substituted` 167, `_parsed` 193 (`lru_cache`, process-wide, existing), `_solved` 404, `_as_base` 437, `_mapped` 459, `_mapping` 586.
- Argument fit: `_fits` 199, `_agreed` 218, `_same_type` 239, `_argument_type` 249.
- Declared classes: `declared_classes_of` 291, `_declared_classes` 305, `bound_owner` 349, `_narrower` 359, `_admits_no_none` 390.
- Overloads, await, descriptors: `_overload` 488, `_one_class` 535, `_awaitable` 565, `_descriptor_of` 621, `_plain_attribute` 640.
- Constants `_UNION` `_ANY` `_NONE` `_SELF` `_OPEN` `_GET` 46-55, `_AWAIT` `_BUILTINS` 187-189.

Under 500 cl, no split. 17 of its private names are imported by `values.py` (§6).

## 4. Proposed modules

New package `src/sextant/application/resolve/value_walk/` (beside `engines/` and `shapes/`).
Flat alternative: the same files as `resolve/walk_*.py`. cl estimates include ~20-40 import lines.

### The core and its collaborators (from `_Walk`)

**Core: `value_walk/core.py`, class `_Walk`** (~360 cl). *Works out each position of one walk once, inside the walk's limits.*
- State: `_index`, `_deps`, `options` (frozen), `_memo`, `_suffixes`, `_shared`, `computes`,
  `cuts`, `_pending`, `_pending_in`, `_open`, `_entered`, `_window_levels`, `_windows`, plus one
  instance of each collaborator.
- Interface for collaborators (6 methods): `resolve(position, trail, frames)` (memo + guard),
  `entry(argument, method, origin, trail, frames)` (the one value entry, dispatch on the entry's
  kind), `of_site(site, slot, trail, frames)`, `depends(read)`, `depended(site)`,
  `entered_window(callee, parameter)` (window memo + guard).
- Kept private: `at` (public entry, unchanged), `_guarded`, `_depth`, `_rests`, `_upward`,
  `_joined_upward`, `_compute`, `_window_entered`; `_used_at` moves in as a module function.
- `__init__` keeps its exact signature (tests and readers build `_Walk` by keyword). It builds
  `options` and the collaborators, each handed `self`.

**How mutual recursion goes through the core, without inheritance.** The core holds one
collaborator of each kind (`self.elements`, `self.windows`, ...), built in `__init__` with the core
passed in; each collaborator holds the core as `self._walk`, and also `self._index` and
`self._deps` (the same objects, never rebound). A collaborator that needs another position calls
`self._walk.resolve(...)` or `self._walk.entry(...)`; that is the only way to the memo, the
budget, the cycle guard and the depth count, as today (`_resolve`, `_guarded`,
`_entered_window`). A collaborator that needs another job calls it through the core's attribute
(`self._walk.returns.bound_returns(...)`), a plain call with no memo, as today's direct
`self._bound_returns(...)` is. `_compute` dispatches out by position kind; `entry` dispatches out
by entry kind. No module imports another collaborator's class, so the recursion has no import
cycle (§5). Every collaborator is per walk, so its state keeps its exact scope; a nested walk
(`_objects_walked`, `_read_recipe`, `producer_paths`) is a new `_Walk` with new collaborators, as
today.

| module | class | one-sentence job | moves in | est. cl |
|---|---|---|---|---|
| `value_walk/elements.py` | `Elements` | Reads the parts of a compound argument entry. | elements job; `_aggregate` `_enumerated` `_named_hole` as functions; `_fills` | ~290 |
| `value_walk/merges.py` | `Merges` | Picks the candidates of a merge or a branch that hold on a path. | merges job; `_root_of` `_is_a_call_on` as functions | ~230 |
| `value_walk/windows.py` | `Windows` | Follows a value through the bodies it is handed to. | windows job; `_type_of` `_construction` as functions; state `_flow`, `_touched` | ~285 |
| `value_walk/producers.py` | `Producers` | Reads the call that produced a value id. | producers job; `_constructed_through` as a function | ~275 |
| `value_walk/stated.py` | `StatedValues` | Reads the value a catalog states for a call. | stated job | ~280 |
| `value_walk/returns.py` | `Returns` | Reads what a called body returns. | returns job; `_wrapped` `_listed` as functions | ~355 |
| `value_walk/identity.py` | `CallIdentity` | Matches a call against the identities the reader stops at. | identity job | ~130 |
| `value_walk/parameters.py` | `Parameters` | Crosses from a parameter to what its callers pass. | parameters job; `_unfilled`, `_none_kept` as functions | ~200 |
| `value_walk/bindings.py` | `Bindings` | Reads a name or attribute binding. | bindings job less the class-model functions; `_through_descriptors` `_wrapped_return` `_made` as functions | ~335 |
| `value_walk/class_reads.py` | (functions) | Reads the class model the index holds. | class-model job; `_namespace` `_bound_functions` `_own_kept` `_named_type` `_class_body_only` `_own_object` `_own_classes` `_runs` | ~235 |
| `value_walk/decided.py` | `Decided` | Decides whether a test or a run order holds on a path. | decided job | ~150 |
| `value_walk/writes.py` | `BindingWrites` | Reads the writes of one binding. | writes job; `_names_a_list` as a function | ~350 |
| `value_walk/objects.py` | `Objects` | Reads a field through the object it is read on. | objects job less class reads; `_receiver_of` `_writes_by` `_plain_read` as functions; `_reads_alike`, `_frame_of`; state `base` `reads` `_asking` `_setter_calls` `_own_reads` `_together` `_groups` | ~345 |

Core reads `self.objects.base` in `_upward` (the one read of a collaborator's state by the core).
`_frame_in` becomes `Objects.frame_in` (called by parameters and decided).

### Module-level code of `values.py`

| module | one-sentence job | moves in | est. cl |
|---|---|---|---|
| `value_walk/terms.py` | Names the walk's vocabulary. | the constants and aliases of §2a, `Binding` | ~150 |
| `value_walk/rows.py` | Reads one fact row into the names the walk uses. | fact-row readers | ~100 |
| `value_walk/paths.py` | Models the path a read carries. | path model | ~310 |
| `value_walk/control_flow.py` | Orders the calls of one body on every path. | control-flow order | ~45 |
| `value_walk/splits.py` | Decides rule 9's split and proof on a path. | rule 9 splits incl. `Flow` | ~195 |
| `value_walk/guards.py` | Says what a call's guards make of a value. | guard truth | ~100 |
| `value_walk/index_build.py` | Builds the `ValueIndex` of one resolve. | index building | ~490 |
| `value_walk/index_tables.py` | Folds projected rows into derived index tables. | index tables | ~420 |
| `value_walk/recipes.py` | Reads the recipe a marker call names. | recipes less `suffixes_kept` | ~110 |
| `resolve/value_index.py` (existing) | (unchanged) | `suffixes_kept` | ~430 |
| `resolve/values.py` (stays) | Starts a value walk for a reader outside the walk. | outside readers, `Producer`, `Tests`, `HandOffs`, the module docstring | ~340 + re-exports until the last step |

Totals: 24 modules (23 new + `values.py`); largest `index_build.py` ~490 cl (`value_index()`
alone is 428 cl); largest walk module `core.py` ~360 cl. Nothing over 500.

## 5. Import cycles

- Collaborator modules import `_Walk` only under `TYPE_CHECKING` (annotation). Precedent:
  `shapes/nullability.py`. `core.py` imports every collaborator class. No collaborator imports
  another collaborator's class.
- Shared index-only functions are imported module to module in one direction only:
  `class_reads` ← bindings, writes, objects; `windows._construction` ← producers;
  `producers._constructed_through` ← returns; `elements._enumerated` ← producers. This is a DAG
  (leaves → elements, windows → producers → returns).
- Leaves form a DAG: `terms` ← `rows`, `control_flow` ← `paths` ← `splits`, `guards`,
  `index_tables` ← `index_build`. Today `path` ↔ `rule9` is a cycle inside one file
  (`_ran_before_use` uses `_dominators`; `Flow` uses `_combine`); `control_flow.py` breaks it.
- Three walk starts are reached from inside the walk and must import the core at run time, which
  imports them back: `Objects._objects_walked` (`_Walk(...)`), `Objects._unseen_object`
  (`producer_paths`, in `values.py`), `Parameters._recipe_paths` (`_recipe_values`, in `recipes.py`).
  Proposal: function-local imports at those three call sites, as `_recipe_paths` already does
  for `parameter_markers` (values.py:7005, "Imported here: ... reads every value through this
  module's walk"). The architecture test reads function-local imports (`_imported(function)`), so it
  still sees the starts.
- `parameter_markers.py` imports `EXTERNAL, Path, Producer, held_at_end, producer_paths` from
  `values` at top: it is repointed to `terms`, `paths`, `rows`, `values`. No new cycle.
- Import-linter contracts are not touched (everything stays in `application.resolve`).

## 6. Risks

1. **The read-recording check can go blind (top risk).** `tests/architecture/test_nested_walks_pass_their_reads.py`
   finds walk code as `("values", "_Walk.*")` only, over a fixed `_MODULES` list, and matches
   `self._deps`, `self._index`, `self._depends((READ_X, ...))` by name. After the split, collaborator
   methods are outside its start set: `test_every_read_of_the_call_index_in_a_walk_is_recorded`
   and `test_every_walk_started_inside_a_walk_is_handed_its_stack` would pass without checking
   them. Mitigation: step 0 generalises the test (every class in the walk modules, `depends`/`depended`
   as well as `_depends`, all `value_walk` modules) and proves it still finds a planted miss.
2. **Guard anchors.** `scripts/guard_check.py` names `values.py` as an edit path 114 times (99 edits
   parsed with their `find` text; 2 more name `value_index.py`), 41 of the 99 with `self.` text (`self._along_receivers`, `self._declared_producer(`,
   `self._resolve(` ...). Each moved line needs its anchor's `path` and, where the receiver
   changes, its `find` text changed. `test_every_guard_anchor_still_occurs_where_the_registry_says`
   catches a missing anchor, not a moved one that still matches elsewhere. Keeping
   `self._index` in each collaborator leaves 12 anchors' text unchanged.
3. **Tests that reach inside `_Walk`.** `test_walk_cost.py:313,355` assigns `walk._window = ...` on
   the instance: after the move the core calls `self.windows.window`, so the patch must move
   to `walk.windows.window`. Also: `walk._compute`, `_computes`, `_entered_window`, `_memo`,
   `_suffixes`, `_windows`, `_resolve` (`test_walk_cost`, `test_walk_provisional`),
   `values._Walk._guarded` monkeypatch, `values._Walk(...)` in `test_values.py:6797`. `_compute`
   and `_guarded` stay on the core, so those patches keep working.
4. **Private names crossing modules.** In the source: ~50 `_UPPER` constants and 7 aliases from
   `terms`; `_only` `_unresolved` `_combine` `_path` `_entered` `_entered_through`
   `_gathered_steps` `_passing` `_under` `_an_arm_of_a_write` `_through_element` `_unsure`
   `_covers` `_guards` `_truth` `_on_itself` `_decided_on_itself` `_taken` `_others` `_narrowed`
   `_callable` `_constructs` `_call_of` `_slots_of` `_named` `_is_tuple` `_recipe_values`; the
   collaborator interfaces of §3 and the core's 6 methods; `_cuts`/`_computes` (written by
   `_read_recipe`, `Tests`, `_objects_walked`); `_base`/`_reads` on the nested walk; already
   today, 17 `written_types` and 10 `value_index` private names. Proposal: drop the underscore
   (one clash: `_recipe_values` vs `recipe_values`; name it `recipe_values_for`). Done as its own
   last commit, so the move commits stay pure moves.
5. **Tests and scripts importing private names:** `values._REASONS` (5 tests + `reason_guard.py`),
   `values._HOLE`, `values._SLOT`, `values._PARAMETER`, `values._Walk`, `values._read_together`
   (architecture test), `values._slots_of` (`scripts/measure_value_walk.py`), `values.product`.
   `scripts/measure_value_walk.py` subclasses `_Walk` and calls `super().__init__(index)` without
   the required `deps`: already broken, not made worse.
6. **Docs naming moved functions:** `docs/components/M04-resolver.md` (11), `D02-catalog-schema.md`
   (23), `D00-fact-schema.md` (2) name `values._Walk._x` / `values.x`; ~35 comments in
   `value_index.py` and comments in `parameter_markers.py`, `receiver_binding.py`, `dispatch.py`,
   `path_prefix.py`, `domain/facts.py:807` name `_Walk._x`.
7. **Re-exports during the move.** ~60 files import from `values` (and use `values.X`). Ruff's
   default `F401` flags a bare re-export: each kept name needs `import X as X` until step 6.
8. **Cost per call.** One more attribute hop (`self._walk.x.y`) on hot paths. Low, but
   "optimize early" applies: time one field corpus before and after the core step.

## 7. Not a pure move

- None needed. Notes:
  - Methods marked `*` become functions of `index`: a signature change, the same body.
  - `WalkOptions` (frozen dataclass) is a new name. The alternative with no new name: public
    option attributes on the core.
  - Breaking up `value_index()` (531 lines) or `_binding_writes` (317 lines) into smaller
    functions is not a move. Out of scope here; both fit their modules as they are.
  - Fixing `scripts/measure_value_walk.py` (missing `deps`) is a behaviour change of a script.

## 8. Order (one commit each; suite and `guard_check` anchors green after each)

0. Generalise `test_nested_walks_pass_their_reads.py` (walk classes in all walk modules,
   `depends`/`depended`, module list from the package). Green on today's code.
1. Leaves out of `values.py`, `values.py` re-exports: (a) `terms`, `rows`; (b) `control_flow`,
   `paths`, `splits`; (c) `guards`; (d) `index_tables`, `index_build`; (e) `recipes`, and
   `suffixes_kept` to `value_index.py`. Anchor paths updated per commit.
2. The 33 index-only methods become functions (`class_reads.py` and functions inside
   `values.py` that later move with their job). Same as plan 2026-12-08.
3. Collaborators out of `_Walk`, one per commit, leaves first: identity, decided, windows,
   elements, merges, stated, returns, producers, parameters, writes, bindings, objects. Each
   commit: new module, `_Walk.__init__` builds it, call sites and guard anchors and the
   architecture test list updated.
4. `_Walk` (now ~360 cl) to `value_walk/core.py`; `values.py` keeps the outside readers.
5. Timing check on one pinned corpus (`field_check.py`) against step 0.
6. Repoint importers in `src/`, `tests/`, `scripts/`, docs; drop the re-exports; public names
   for the names of §6.4.
