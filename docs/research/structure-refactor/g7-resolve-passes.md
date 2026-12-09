# G7 map: application/resolve passes

All paths under `src/sextant/application/resolve/`. Code lines (loc.py) now: bean_conditions 1141,
request_requirements 1110, receiver_binding 882, dispatch_registrations 547, path_prefix 538, beans 505.
Estimates of new sizes = physical range x file ratio (about 0.6 to 0.75); treat them as +-15%.
Line ranges are physical lines of the current files. Not measured by running code; the map is from the
definition list, call greps and import greps.

---------------------------------------------------------------------------------------------------
## 1. bean_conditions.py (1141 code, 1661 physical)

**Size.** Largest functions: `_presence_verdicts` 778-1104 (327 lines, 5 nested closures: supertypes,
exists, judge, waits_on, closed_loops, deciders), `active_profiles` 1497-1606 (110), `_routes` 452-629
(178, nested `conditions_on`, `route_conditions_of`), `_rows_for` 663-759 (97). Module docstring 1-142.

**Jobs.**
- A. Run the pass: `record_bean_conditions` 277-332, `_reached_bodies` 333, `_inherited_rows` 345-407,
  `_bean_models` 408, `_models` 419-451; constants and dataclasses 143-276 (`ConditionModel`,
  `ActiveProfiles`, `_Route`, `_Registration`, `_Presence`, verdict constants).
- B. Join a bean or route to its conditions: `_routes` 452-629, `_scanned_name` 630, `_rows_for` 663-759.
- C. Decide whether a conditional bean exists per environment: `_presence_key` 760, `_listed` 764,
  `_MET/_UNMET` 774, `_presence_verdicts` 778-1104.
- D. Build the type-aware index of effective beans: `_effective_index` 1105, `_lambdas_created_by` 1157,
  `_created_from` 1173, `_constructed_by` 1186, `_ancestors` 1197, `_assignable` 1205,
  `_supertypes_of` 1220, `_registered_interfaces` 1232, `_delegates` 1264.
- E. Judge one condition and give its evidence: `_expression` 1277, `_holds` 1305, `property_evidence`
  1339, `_judged` 1376, `redact_condition_evidence` 1419, `deployment_reading` 1444, `_REDACTOR` 194,
  `_QUOTED_SETTING` 201.
- F. Read the active profiles per environment: `_profile_holds` 1462, `active_profiles` 1497-1606,
  `_active_by_environment` 1607, `_profiles_model` 1624, `_config_by_environment` 1632, `_strings` 1656.
No rest.

**Calls between jobs.** A -> B, C, D (via B), E, F. B -> D (`_effective_index`), E. C -> D helpers
(`_assignable`, `_supertypes_of`), E. D -> nothing. E -> F types (`ActiveProfiles`). F -> nothing.
No cycle. State: all pure functions, no class state; the per-run data (`index`, `config`, `written`) is
passed as arguments.

**Proposed modules.**
| path | one-sentence job | moves | est. code |
|---|---|---|---|
| `bean_conditions.py` (stays) | Runs the pass and writes the condition rows. | A, constants, 4 dataclasses | 330 |
| `condition_routes.py` | Joins each bean and route to its conditions. | B | 230 |
| `presence_verdicts.py` | Decides per environment whether each conditional bean exists. | C | 250 |
| `effective_beans.py` | Indexes the beans a type can stand for. | D | 130 |
| `condition_evidence.py` | Judges one condition and words its evidence. | E | 150 |
| `active_profiles.py` | Reads the active profiles per environment. | F | 150 |

Sum about 1240 (dataclasses and constants shared by import count once each). `_presence_verdicts` is one
327-line function with 6 closures; as a pure move it becomes one 250-line module with one big function.
Splitting the function itself (a `_Verdicts` object holding `exists/judge/waits_on/closed_loops/deciders`
over its per-run dicts) is a second step, not a pure move of the function body: the closures share locals,
so turning them into methods changes the code shape, not behaviour. List as follow-up.

**Import cycles.** Shared types (`ConditionModel`, `ActiveProfiles`, `_Route`, `_Registration`,
`_Presence`, verdict constants) are used by B, C, E, F. Put them in the leaf `condition_types.py` (about
90 code lines), imported by all. Then the DAG is: types <- active_profiles, effective_beans <-
condition_evidence <- condition_routes, presence_verdicts <- bean_conditions. No cycle.

**Risks.**
- Private names across modules: `_expression`, `_holds`, `_judged`, `_assignable`, `_supertypes_of`,
  `_effective_index`, `_presence_key`, `_listed`, `_strings`, `_config_by_environment`, `_NOT_DECIDED`,
  `_MET`, `_UNMET` -> drop the underscore.
- External importers of public names (must keep working or be re-pointed): `egress/render/document.py:39`,
  `storage/duckdb/workspace.py:9` (`redact_condition_evidence`), `registration_conditions.py:86`,
  `pipeline.py:10`, tests `test_bean_conditions.py:21`, `test_endpoint_conditions.py:15,26`,
  `boundary/test_diff.py:21`, `boundary/test_source.py:26`. Note egress and storage import from
  application: stays valid. Re-point importers to the new home of each public name (no re-export shim).
- Tests import private names: not found by grep for bean_conditions (only the public list was checked
  shallowly; re-run `grep -n "import _"` in the two test files before step 1).
- guard_check anchors: `scripts/guard_check.py` ~3166-3174 (`record_bean_conditions` ... `bean_conditions_insert`
  text) and ~27 matches of the file; anchors on text in job A stay in the file. Anchors on text inside B-F
  must change `path`. Run `scripts/guard_check.py` after each step.
- Docs naming functions: D01, D02, D06, M07 (grep each for function names before move).

**Not a pure move.** None for the moves. Function split of `_presence_verdicts` is a follow-up refactor.

**Order.** (1) `condition_types.py` + `active_profiles.py` (F, leaf). (2) `condition_evidence.py` (E).
(3) `effective_beans.py` (D). (4) `presence_verdicts.py` (C). (5) `condition_routes.py` (B). Each step:
move, fix importers, run suite and guard_check, commit.

---------------------------------------------------------------------------------------------------
## 2. request_requirements.py (1110 code, 1654 physical)

**Size.** Largest: `_request_params` 446-516 (71), `request_param_calls` 600-680, `_from_parameters`
200-260, `read_parameters` 951-1028, `_from_reads` 1344-1404, `_scan` 1418-1498, `_request_read` 1542-1637
(96). Dataclasses: `ParameterRules` 879, `ParameterReading` 938, `Dependant` 1029, `_Read` 1405,
`_Signatures` 168.

**Jobs.**
- A. Run the pass and build rows: `record_request_requirements` 70, `_entry` 88, `_from_stash` 142,
  `_Signatures` 168, `_nullable_spellings` 187, `_from_parameters` 200-260, `_path_variables` 261,
  `_requirement` 402.
- B. Spell a parameter name the way the framework does: `_name` 272, `_respelled` 298, `_fallback` 306,
  `_capitalize` 316, `_hyphenate` 326, `_is_hyphenated_lower_case` 337, `_separate_camel_case` 341,
  `_FALLBACK_SPELLINGS`, `_spelled` 1203.
- C. Read the catalog's request-parameter vocabulary: `_request_params` 446, key sets and constants
  517-598 (`_KINDS`, `METHOD_READ`, `ALL_STRINGS`, `FLAG`, ...), `request_param_calls` 600, `request_param_rows`
  681, `_requirement_of_call` 727, `_references` 755, `_is_field` 760, `_check_marker_keys` 769,
  `_check_unmarked` 818, `unmarked_request_param` 834, `body_field_requirement` 849.
- D. Read dependant and parameter rules: `BOUND` 875, `ParameterRules` 879, `parameter_rules` 892,
  `_check_body_embedding` 908, `ParameterReading` 938, `read_parameters` 951, `Dependant` 1029,
  `read_dependant` 1038, `_call_of` 1085, `_reading` 1090, `parameter_request_row` 1153,
  `model_parameter_row` 1184.
- E. Read the requirement from mapping attributes and body reads: `_literal` 1227,
  `_from_mapping_attributes` 1234, `_expression` 1291, `_request_requirement_attrs` 1317,
  `_NEGOTIATION_HEADERS`, `_from_reads` 1344, `_Read` 1405, `_scan` 1418, `_on_an_unnamed_parameter`
  1499, `method_reads` 1512, `_request_reads` 1522, `_request_read` 1542, `_REQUEST_READS_KEYS` 1638.
No rest.

**Calls.** A -> B, C, D, E. D -> B (`_spelled`), C (constants). E -> C. C, B leaf. External:
`engines/fluent.py:44` imports public names (C and D ones); `pipeline.py` imports `record_request_requirements`.
No cycle. State: none (functions, frozen dataclasses).

**Proposed modules.**
| path | job | est. code |
|---|---|---|
| `request_requirements.py` (stays) | Runs the pass and writes the requirement rows. | 270 |
| `parameter_spelling.py` | Spells a parameter name the way the framework does. | 80 |
| `request_param_vocabulary.py` | Reads and checks the catalog's request-parameter vocabulary. | 300 |
| `parameter_rules.py` | Reads parameter rules and dependants into rows. | 230 |
| `request_read_rows.py` | Reads required-ness from mapping attributes and body reads. | 290 |

Sum about 1170. Check: C is the biggest (about 310 with constants); if over 350 split off the
marker checks (769-833, `_check_*`) into `request_param_checks.py` (about 60).

**Import cycles.** None if C is a leaf below D and E. `_name`/`_spelled` in B call nothing back.

**Risks.**
- Private names across modules: `_spelled`, `_requirement`, `_expression`, `_literal`, `_references`,
  `_is_field`, `_request_params`, `_KINDS`, `_READ_KINDS`, `_PARAMETER_KINDS`, `_REQUIREMENTS`,
  `_CALL_*` constants, `_check_*`.
- `tests/application/test_request_requirements.py:40-` imports private `_expression`, `_fallback` (and more
  in the list; list the full set with `grep -n "^    _" ` before step 1). Re-point tests to the new
  module, or rename public. `test_combinator_engine.py:44`, `test_config_join.py:3392`,
  `boundary/test_source.py:29` import the public pass function only.
- guard_check anchors: `scripts/guard_check.py` ~5890, ~5898 point into the file; check which text they find.
- Docs: D02-catalog-schema names functions; grep before move.

**Not a pure move.** None.

**Order.** (1) `parameter_spelling.py` (B, leaf). (2) `request_param_vocabulary.py` (C). (3)
`request_read_rows.py` (E). (4) `parameter_rules.py` (D). Update `engines/fluent.py` imports in step 2 and 4.

---------------------------------------------------------------------------------------------------
## 3. receiver_binding.py (882 code, 1189 physical)

**Size.** Largest: `_paths` 488-616 (129), `_with_new_callers` 343-456 (114), `_reason` 714-786 (73),
`_Uses` 981-1140 (160; methods `followed` 1020-1049, `_kept`, `name_read`, `binds_a_name_read`,
`_names_itself`), `_handed_on_as_values` 861-923, `_write` 457-487.

**Jobs.**
- A. Bind receivers in rounds until settled: `bind_receivers` 145, `bind_until_settled` 160,
  `_every_round_whole` 208, `_returns_arguments` 234, `_beans` 241, `_functions` 254, `_Context` 264,
  `_context` 277, `_walk` 291, `ROUNDS`, constants 86-142, `_Walked` 118.
- B. Walk one site's receiver paths and name the end: `_paths` 488, `_members` 617, `_declared_unions` 650,
  `_union_members` 673, `_constructors` 685, `_class_object_detail` 699, `_reason` 714, `_library_call` 787,
  `_escapes` 797, `_calls_a_library_wrapper` 313, `_wrapped` 327.
- C. Add callers found by the last round and write rows: `_with_new_callers` 343, `_write` 457, `_rows` 809,
  `_tier` 838, `_none_on_a_branch` 850, `_function` 855.
- D. Find values handed on to unread sites: `_handed_on_as_values` 861, `_hand_on` 924, `_binds_a_name`
  941, `_stated` 953, `_unread_sites` 964, `_RETURNED`, `_Read`, `_Uses` 981, `_holds_value` 1141,
  `_is_parameter` 1150, `_holds` 1154, `_entries` 1163, `_nested` 1184.
No rest.

**Calls.** A -> B (`_walk` -> `_paths`/`_wrapped`), C (`_write`, `_with_new_callers`), D (`_context`
calls `_handed_on_as_values`, `_stated`, `_unread_sites`). B -> `_Walked`, `_Context`, `_Found` (types in A).
C -> `_Walked`. D -> nothing in A/B/C. No cycle once types are split out.
State: `_Context` (frozen per round) carries the handed-on set; `_Walked` per site. No module state
other than `_log`. Per-round scope must stay: `_context` is built once per round (lines 155, 217).

**Proposed modules.**
| path | job | est. code |
|---|---|---|
| `receiver_binding.py` (stays) | Runs the binding rounds until nothing changes. | 170 |
| `receiver_types.py` | Holds the result types a walk of one site returns. | 60 (`_Walked`, `_Found`, `_Union`, `_Context`) |
| `receiver_paths.py` | Walks one site's receiver paths and names where each ends. | 300 |
| `receiver_rows.py` | Adds new callers and writes the binding rows. | 190 |
| `handed_on_values.py` | Finds values handed on to sites the reader did not read. | 240 |

Sum about 960 (types counted in A before).

**Import cycles.** The types go to `receiver_types.py` (leaf). `_Context` is built in A but used in B; B imports
only the type. D is imported by A only. Avoid B importing A.

**Risks.**
- Private names across modules: `_Walked`, `_Context`, `_Found`, `_walk`, `_paths`, `_wrapped`, `_write`,
  `_with_new_callers`, `_handed_on_as_values`, `_stated`, `_unread_sites`, `ROUNDS` -> make public or
  keep in the leaf.
- Tests: `test_receiver_binding.py:21` and `test_fastapi_depends.py:28` import `bind_until_settled`
  (public). No private imports found by grep. `pipeline.py:27` imports `bind_until_settled`.
- guard_check anchors: none found (grep for `receiver_binding` has no hit).
- Docs: M04-resolver.md, D01-graph-schema.md name functions.

**Not a pure move.** None.

**Order.** (1) `receiver_types.py` + `handed_on_values.py` (D has no calls into A/B/C). (2) `receiver_rows.py`
(C). (3) `receiver_paths.py` (B).

---------------------------------------------------------------------------------------------------
## 4. dispatch_registrations.py (547 code, 913 physical)

**Size.** Largest: `certain_cases` 257-355 (99, closures `below`, `unrelated_class`, `keyless`, `may_take`),
`ObjectKeys` 627-768 (142; methods `__init__`, `of`, `_ends`, `_viewed`, `_checked_arguments`),
`_implementation_rows` 479-539, `_receive_rows` 540-586, `_function_handler` 587-626.

**Jobs.**
- A. Run the pass and write registration rows: `record_dispatch_registrations` 136, `dispatch_mechanism`
  175, `_reads_annotations` 189, `_rows_of` 417, `_standalone_rows` 450, `_implementation_rows` 479,
  `_receive_rows` 540, `_function_handler` 587, `_case` 813, `_unread_case` 845, `_site_of` 859,
  `_registration_of` 871, `_check_steps` 890, `_handler_symbols` 791, `_match_of` 801.
- B. Answer which handlers a dispatch reaches: `reachable_handlers` 200, `reached_by` 237,
  `certain_cases` 257, `served_cases` 356, `_ancestry` 396, `_matches` 409.
- C. Resolve the key of the object a registration is made on: `ObjectKeys` 627-768, `_Declarations` 769,
  `_declarations` 787.
No rest.

**Calls.** A -> C (`ObjectKeys` in `_rows_of` et al.). B is called from `dispatch_hops.py:94`; B does not
call A or C. No cycle. State: `ObjectKeys` per (workspace, catalog) instance, holds the derived maps;
keep it constructed once per catalog in A.

**Proposed modules.**
| path | job | est. code |
|---|---|---|
| `dispatch_registrations.py` (stays) | Records the registration rows. | 330 |
| `dispatch_cases.py` | Answers which handlers a dispatch reaches. | 120 |
| `dispatch_object_keys.py` | Resolves the key of the object a registration is made on. | 100 |

Only just over 500 now, so one split suffices to reach about 440: move B or C (C is the larger value,
and C is tied to `_Declarations`). B is public and imported by `dispatch_hops.py`; moving B makes
`dispatch_hops` import `dispatch_cases` (cleaner). Recommend moving both; if the user wants fewer files,
move C only.

**Import cycles.** None (B and C are leaves).

**Risks.** Private names: `_ancestry`, `_matches` (B internal), `_CASE`, `_FIRST`, `_CONSTRUCTOR`, `_REFERENCE`,
`_RECEIVER_OBJECT`, `_INSTANCE`, `_CONSTANT` shared by A and C. Tests: `test_dispatch_registrations.py:19`,
`test_dispatch_hops.py:24`, `test_dispatch_objects.py:24`, `test_annotation_registrations.py:19`; no private
imports found. guard_check: `_DISPATCH_REGISTRATIONS` constant at line 151, anchors ~7523-7532 (the
`dispatch_registrations_insert` text stays in A). Other anchors using `_DISPATCH_REGISTRATIONS` and text in B or C
need a new path: grep the constant's uses. Docs: D01, D02, D06.

**Not a pure move.** None.

**Order.** (1) `dispatch_object_keys.py`. (2) `dispatch_cases.py`.

---------------------------------------------------------------------------------------------------
## 5. path_prefix.py (538 code, 964 physical)

**Size.** Largest: `apply_path_prefixes` 72-194 (123), `_installed_prefixes` 323-410 (88),
`_ask_web_stack` 789-855, `_ask_prefix_not_measured` 856-946, `_installer_sites` 411-446.

**Jobs.**
- A. Apply the prefix to endpoint rows: `apply_path_prefixes` 72, `_composed` 195, `_agreed` 213,
  `_for_handler` 658, `_annotated_types` 688, `_per_environment` 754, constants 57-70.
- B. Find where a prefix is installed: `_Installed` 310, `_installed_prefixes` 323, `_installer_sites` 411,
  `_origins` 447, `_from_value` 481, `_from_parameter` 497, `_receiver_origins` 511, `_paired` 523,
  `_text` 560, `_declares` 572, `_matches_a_package` 586, `_required_annotation` 614, `_produced_by` 644.
- C. Check the framework version and match paths: `_version_admits` 232, `_in_range` 257, `_numeric` 287,
  `_framework_versions` 947, `_ant_matches` 726, `_segments_match` 731, `_segment_matches` 743.
- D. Ask the questions when the web stack or prefix is not measured: `_web_stack` 766, `_ask_web_stack` 789,
  `_ask_prefix_not_measured` 856.
No rest.

**Calls.** A -> B, C, D. B -> C (`_matches_a_package` uses `_ant_matches`). D -> nothing. No cycle.

**Proposed modules.**
| path | job | est. code |
|---|---|---|
| `path_prefix.py` (stays) | Applies the installed prefix to endpoint rows. | 200 |
| `prefix_installers.py` | Finds where a prefix is installed. | 190 |
| `prefix_matching.py` | Matches versions and package patterns. | 70 |
| `prefix_questions.py` | Asks the open question when the prefix is not measured. | 80 |

Sum about 540. If the user wants fewer files: only D + C out (stays about 390).

**Import cycles.** None (C leaf, B imports C, A imports all).

**Risks.** Tests import private names: `test_path_prefix.py:16-` imports `_agreed`, `_ant_matches`, `_composed`,
`_for_handler`, `_in_range`, `_matches_a_package`, `_version_admits` (others may follow); also
`tests/application/test_values.py:31` imports module `path_prefix` itself (check what attribute it uses, may
monkeypatch). Make the moved names public (`ant_matches`, `in_range`, `version_admits`, `matches_a_package`) and
re-point the test imports. `test_request_requirements.py:39` imports `apply_path_prefixes` (public).
guard_check: `_PATH_PREFIX` constant at line 181, anchors ~3124-3130, ~4218, ~4237; the "version outside the
measured range" anchor (4218) will point to C. Docs: D02 only.

**Not a pure move.** None.

**Order.** (1) `prefix_matching.py` (C). (2) `prefix_questions.py` (D). (3) `prefix_installers.py` (B).

---------------------------------------------------------------------------------------------------
## 6. beans.py (505 code, 834 physical)

**Size.** Largest: `_ExactKey` 625-748 (124), `_Ladder` 749-775, `BeanTable` 276-379 (104), `TypeLattice` 158-220,
`_Fold` 486-527, `_Injected` 577-624, `injected_bean` 380-408.

**Jobs.**
- A. Name the result types: `BeanRef`, `Unresolved`, `ProvidedBy`, `Ambiguous`, `NotProvided`, `Injection`,
  `RecipeCalls`, `recipe_calls`, constants 109-155 (lines 58-157).
- B. Answer is-a questions over the type graph: `TypeLattice` 158, `type_lattice` 221, `_lattice` 228,
  `erased_type_of` 243.
- C. Look up the bean for an injection point: `Parameter` 251, `DeclaredBeans` 265, `BeanTable` 276,
  `injected_bean` 380, `known_channels` 409, `bean_table` 425, `declared_beans` 449, `qualifier_of` 464,
  `_Fold` 486, `injected_parameters` 528, `meta_annotated_types` 560, `_Injected` 577.
- D. Pick the one recipe among candidates: `_ExactKey` 625, `_Ladder` 749.
- E. Small readers: `_parameters` 776, `_type_key` 780, `_member` 798, `_modifier` 803, `_first_string` 808,
  `_string` 823, `_strings` 830.
No rest.

**Calls.** C -> A, B, D. D -> A, B, E. E leaf. No cycle. State: `_Fold`, `_Injected`, `_lattice` are
per-workspace memos (callable classes); they must keep their scope and their current memo key; move them
with C without changing their construction.

**Proposed modules.** Over target by 5 lines only. Smallest split:
| path | job | est. code |
|---|---|---|
| `beans.py` (stays) | Looks up the bean for an injection point. | 360 |
| `bean_recipes.py` | Picks the one recipe among candidate beans. | 120 (D, plus E helpers it uses) |

Importers of A-C stay on `beans.py` (11 importers listed: `shapes/chains.py`, `engines/scheduled_chain.py`,
`engines/annotation_driven.py`, `values.py:141`, `value_index.py:13`, `bean_conditions.py:129`, tests). Only D
needs a new home; `_Ladder` is used by `_Fold`/C so `beans.py` imports `bean_recipes.py`, which must not import
`beans.py`: put `BeanRef`-style types D uses in the leaf `bean_types.py` only if D needs them (it uses `RecipeCalls`,
check; otherwise import from beans would be a cycle).

**Risks.** The cycle in the line above is the main risk: D uses `RecipeCalls`/`Parameter` from beans.py while
C uses D. Fix: move A (types, about 90 code) to `bean_types.py` and import it from both. Tests: `test_beans.py:26`
imports public names; no private imports found. guard_check: `_BEANS` constant line 146 with about 45 anchors;
grep which text lies in D (about 624-775) and repoint with a `_BEAN_RECIPES` constant. Docs: D01, D02, D06, M06,
M07.

**Not a pure move.** None. If A moves, every importer of `BeanRef`, `Injection` etc. is re-pointed (many).
To avoid the wide re-point, keep A in `beans.py` and pass the needed types to D by argument only if D needs
no more than `RecipeCalls`. Decide after reading D's imports (not read in depth here).

**Order.** (1) read D imports; (2) `bean_recipes.py` (with `bean_types.py` only if a cycle forces it).

---------------------------------------------------------------------------------------------------
## Summary

Proposed new modules: 24 (bean_conditions 6 incl. `condition_types.py` and itself's 5 new; request_requirements 4 new;
receiver_binding 4 new; dispatch 2; path_prefix 3; beans 1 or 2). Largest estimated: `bean_conditions.py` core or
`request_param_vocabulary.py` at about 300 to 330 code lines; none above 350 after the split (the
`presence_verdicts.py` function body is 327 physical, one function, flagged for a later non-move split).
Top risk: the many private names that tests import (`test_path_prefix.py`, `test_request_requirements.py`)
and the `guard_check.py` anchors (`_BEANS` about 45, `bean_conditions` about 27, `_PATH_PREFIX`,
`_DISPATCH_REGISTRATIONS`), which need re-pointing; and a possible beans.py <-> bean_recipes.py cycle.
