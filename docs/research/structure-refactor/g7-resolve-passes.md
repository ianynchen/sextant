# G7 map: application/resolve passes

All paths under `src/sextant/application/resolve/`. "Code" = code lines (`scripts/code_lines.py`).
Line numbers are physical lines of HEAD `23e665b5` (the draft's were of an older commit).

**How this map was made (7A).** The draft was written from the definition list and greps. 7A
replaced it from the call edges: an AST pass over every top-level unit of the six files reads
every name the unit loads (calls and plain reads, module level and nested functions, lambdas,
comprehensions, decorators, default arguments, annotations, string annotations), resolved by
scope (a parameter or local of the same name is not a read). "Calls between jobs" below is that
pass's output. Comments that name a moved name were found in both forms, `module.name` and
`file.py::name` (the second added in fix round 1). Estimates = the moved units' measured code lines + an import block (one line per
`from` statement that fits in 100 columns, else names + 2); treat the import part as +-5.
Only `beans.py` has `from __future__ import annotations`; in the other five an annotation is
evaluated at import, so an annotation-only read is a run-time import edge there.

## Summary

| File now | Code | Proposed files (est. code) |
|---|---|---|
| bean_conditions.py | 1141 | condition_types 44, active_profiles 128, condition_evidence 151, route_facts 132, condition_routes 222, presence_verdicts 305, bean_conditions 247 |
| request_requirements.py | 1110 | parameter_annotations 175, request_reads 202, request_param_calls 242, parameter_rules 269, request_requirements 257 |
| receiver_binding.py | 881 | handed_on_values 258, receiver_ends 53, receiver_paths 312, receiver_binding 283 |
| dispatch_registrations.py | 543 | dispatch_object_keys 82, dispatch_cases 135, dispatch_registrations 334 |
| path_prefix.py | 538 | configured_prefix 72, prefix_installers 247, prefix_questions 146, path_prefix 98 |
| beans.py | 505 | type_lattice 63, bean_injection 208, beans 255 |

20 new modules; the 6 files keep their names. Every module <= 312 code lines; no function is
taken apart (`_presence_verdicts`, 269, moves whole and stays listed in `test_function_size`).
Every proposed import graph is acyclic, with every edge counted as a run-time edge
(TYPE_CHECKING-only edges included): an AST pass over the proposed grouping gives a leaf-first
order for each file, and no edge goes from a lower module to a higher one. At package level, no
one of the six files is in an import cycle today (Tarjan over every import in `src/`, function
level included), and each new module imports a subset of what its file imports, so the split
adds no package-level cycle.

No test monkeypatches a name of the six files (searched: `monkeypatch`, `patch(`, string
targets, module-object attributes). One test reads a moved private name through the module
object: `tests/application/test_values.py` reads `path_prefix._text` (moves to
`prefix_installers`).

---------------------------------------------------------------------------------------------------
## 1. bean_conditions.py (1141 code, 1661 physical)

**Size.** Functions over 60 code lines: `_presence_verdicts` 778-1102 (269), `_routes` 452-627
(146), `_rows_for` 663-757 (89), `active_profiles` 1497-1604 (78). Module docstring 1-120.

**Jobs.**
- A. Run the pass: `record_bean_conditions` 277-330, `_reached_bodies` 333-342, `_inherited_rows`
  345-405, `_bean_models` 408-416, `_rows_for` 663-757, `_config_by_environment` 1632-1653;
  `INHERITED`, `NO_HEIR` 184-185.
- B. List the routes by which each class comes to exist: `_models` 419-449, `_routes` 452-627,
  `_scanned_name` 630-660.
- C. Decide the bean-presence conditions: `_presence_key` 760-761, `_listed` 764-768, `_MET`/`_UNMET`
  774-775, `_presence_verdicts` 778-1102; `PARTIAL`, `ON_MODULE_BEANS`, `_NOT_DECIDED`,
  `_COMPETITOR_OPEN`, `COMPETITORS`, `_NO_CRITERION`, `_TYPE_VARIABLE` 153-168.
- D. Read the facts the route search walks: `_effective_index` 1105-1154, `_lambdas_created_by`
  1157-1170, `_created_from` 1173-1183, `_constructed_by` 1186-1194, `_ancestors` 1197-1202,
  `_assignable` 1205-1217, `_supertypes_of` 1220-1229, `_registered_interfaces` 1232-1261,
  `_delegates` 1264-1274; `_CONSTRUCTOR` 187.
- E. Judge one condition and word its evidence: `_expression` 1277-1302, `_holds` 1305-1336,
  `property_evidence` 1339-1373, `_judged` 1376-1416, `redact_condition_evidence` 1419-1441,
  `deployment_reading` 1444-1459, `_strings` 1656-1661; `_REDACTOR` 194, `_SET_BY_THE_DEPLOYMENT`,
  `_CONFIGURATION_SETS`, `_QUOTED_SETTING` 199-208.
- F. Read the active profiles per environment: `_profile_holds` 1462-1494, `active_profiles`
  1497-1604, `_active_by_environment` 1607-1621, `_profiles_model` 1624-1629; `_COMPOSITION` 171.
- T. The shared vocabulary: `PROFILE` ... `UNRESOLVED` 143-149, `CLASS`, `FACTORY`,
  `CONFIGURATION`, `CONSTRUCTED`, `PROXY` 174-181, `ConditionModel` 211-219, `ActiveProfiles`
  222-231, `_Route` 234-243, `_Registration` 246-265, `_Presence` 268-274.
No rest.

**Calls between jobs (measured).**
- A -> B (`_routes`), C (`_presence_verdicts`, `_presence_key`), D (`_ancestors`, `_constructed_by`,
  `_lambdas_created_by`, `_supertypes_of`), E (`_expression`, `_judged`, `deployment_reading`),
  F (`_active_by_environment`, `_profiles_model`), T.
- B -> D (`_assignable`, `_created_from`, `_delegates`, `_effective_index`,
  `_registered_interfaces`), T. B calls nothing in A, C, E.
- C -> E (`_expression`, `_judged`, `_strings`), F (`_COMPOSITION`), T. C reads no D name.
- E -> F (`_profile_holds`), T.  F -> T.  D -> nothing.  T -> nothing.
No cycle.

**State.** No module-level mutable state that is written. `_REDACTOR = Redactor.from_rules()` is
one module-level object, read by `property_evidence`; it moves with E (still built once, at
import). `_QUOTED_SETTING` (compiled pattern) moves with E. `_COMPOSITION` is a `set`, read
only. No class-level state: the five classes are frozen dataclasses. The per-run data (`index`,
`config`, `written`, `ancestors`, `reached`) is built in `record_bean_conditions` and passed as
arguments; `workspace.once(dispatch_of)` is keyed by `dispatch_of`, a function of another module.
Every scope stays.

**Proposed modules.**
| path | one-sentence job | moves | est. code |
|---|---|---|---|
| `condition_types.py` | Names the vocabulary every condition job shares. | T | 44 |
| `active_profiles.py` | Reads which profiles are active in each environment. | F | 128 |
| `condition_evidence.py` | Judges one condition in one environment with its worded evidence. | E | 151 |
| `route_facts.py` | Reads the module facts that the route search walks over. | D | 132 |
| `condition_routes.py` | Lists every route by which a class comes to exist, with its conditions. | B | 222 |
| `presence_verdicts.py` | Decides per environment whether each bean-presence condition is met. | C | 305 |
| `bean_conditions.py` (kept) | Writes the condition rows of the module's conditional beans. | A | 247 |

**Import graph** (leaf first): condition_types < active_profiles < condition_evidence <
route_facts < condition_routes < presence_verdicts < bean_conditions.
- `condition_types`: nothing in the group.
- `active_profiles` <- condition_types (`ActiveProfiles`, `FAILS`, `HOLDS`, `UNRESOLVED`).
- `condition_evidence` <- active_profiles (`_profile_holds`); condition_types (`ActiveProfiles`,
  `ConditionModel`, `FAILS`, `HOLDS`, `OTHER`, `PROFILE`, `PROPERTY`, `UNRESOLVED`).
- `route_facts`: nothing in the group.
- `condition_routes` <- route_facts (`_assignable`, `_created_from`, `_delegates`,
  `_effective_index`, `_registered_interfaces`); condition_types (`CLASS`, `CONFIGURATION`,
  `CONSTRUCTED`, `ConditionModel`, `FACTORY`, `OTHER`, `PRESENCE`, `PROXY`, `_Registration`,
  `_Route`); outside: `beans.declared_beans`.
- `presence_verdicts` <- active_profiles (`_COMPOSITION`); condition_evidence (`_expression`,
  `_judged`, `_strings`); condition_types (`ActiveProfiles`, `ConditionModel`, `FACTORY`, `FAILS`,
  `HOLDS`, `PRESENCE`, `PROFILE`, `UNRESOLVED`, `_Presence`, `_Registration`).
- `bean_conditions` <- active_profiles (`_active_by_environment`, `_profiles_model`);
  condition_evidence (`_expression`, `_judged`, `deployment_reading`); condition_routes
  (`_routes`); route_facts (`_ancestors`, `_constructed_by`, `_lambdas_created_by`,
  `_supertypes_of`); presence_verdicts (`_presence_key`, `_presence_verdicts`); condition_types
  (`ActiveProfiles`, `CLASS`, `CONSTRUCTED`, `FACTORY`, `HOLDS`, `PRESENCE`, `PROXY`, `UNRESOLVED`,
  `_Presence`, `_Route`).

**Risks.**
- Crossing private names (22): `_Presence`, `_Registration`, `_Route`, `_COMPOSITION`,
  `_active_by_environment`, `_ancestors`, `_assignable`, `_constructed_by`, `_created_from`,
  `_delegates`, `_effective_index`, `_expression`, `_judged`, `_lambdas_created_by`,
  `_presence_key`, `_presence_verdicts`, `_profile_holds`, `_profiles_model`,
  `_registered_interfaces`, `_routes`, `_strings`, `_supertypes_of`. The bare name is bound in
  the file for four, which need another name: `_ancestors` (local `ancestors`), `_expression`
  (`expression`), `_judged` (`judged`), `_routes` (`routes`). Names only tests reach keep their
  `_`: `_holds`, `_models`.
- Importers outside the file, by new home:
  - `condition_types`: `PRESENCE` (src/sextant/egress/render/document.py); `ConditionModel`,
    `FAILS`, `HOLDS`, `PROFILE`, `PROPERTY`, `UNRESOLVED` (tests/application/test_bean_conditions.py,
    tests/application/test_endpoint_conditions.py); `ActiveProfiles` (test_bean_conditions);
    `OTHER` (test_endpoint_conditions).
  - `active_profiles`: `active_profiles`, `_profile_holds` (test_bean_conditions).
  - `condition_evidence`: `redact_condition_evidence` (egress/render/document.py,
    storage/duckdb/workspace.py, test_bean_conditions); `property_evidence`
    (resolve/registration_conditions.py); `deployment_reading`, `_judged` (test_bean_conditions);
    `_holds` (both tests); `_expression` (test_endpoint_conditions).
  - `condition_routes`: `_models` (test_bean_conditions).
  - `presence_verdicts`: `COMPETITORS` (egress/render/document.py).
  - stay: `record_bean_conditions` (pipeline.py, boundary/test_diff.py, boundary/test_source.py,
    both tests), `INHERITED`, `NO_HEIR` (document.py).
- `egress/render/document.py` is HARD-listed at 2233 with no slack. Its import of these names is
  7 code lines today; with the Order below it is 7 after step 10, 3 after step 12, 4 after step
  15. It never grows. `storage/duckdb/workspace.py` (HARD 1715): one line stays one line.
- Guard edits (23, all anchors occur once), by module: bean_conditions 3
  (`the-PASS-writes-a-row...`, `a-DECLARED-placeholder-nobody-filled...`,
  `beans.an-INHERITED-body-takes-the-OR...`); active_profiles 5 (`a-NEGATED-profile...` x2,
  `a-COMPOSED-profile-expression...`, `beans.ACTIVE-PROFILES...`, `beans.a-PROFILE-GROUP...`);
  condition_evidence 6 (`an-ABSENT-key...`, `a-DEPLOYMENT-set-condition...`,
  `the-RESERVED-default-profile...`, `a-QUOTED-configured-value...`,
  `a-reading-keeps-BOTH...`, `a-QUOTED-value-is-masked...at-every-exit`); condition_routes 5
  (`conditions.an-UNEVALUATED-condition...` in `_models`, `beans.a-FACTORY-conditions...`,
  `beans.a-LAMBDA-a-factory-creates...`, `beans.a-FACTORY-methods-own-body...`,
  `beans.an-INTERFACE-the-framework-implements...`); route_facts 1
  (`beans.a-COMPOSED-stereotype...`); presence_verdicts 3 (`beans.MISSING-BEAN...`,
  `beans.a-SAME-CLASS-route...`, `beans.every-presence-verdict-is-PARTIAL`). Re-point with
  `scripts/repoint_guards.py`. Five anchors quote a name the rename commit changes
  (`_COMPOSITION`, `_assignable`, `_created_from`, `_Route`, `_registered_interfaces`): that
  commit edits them.
- Docs and comments that name a moved name with its module: none for this file (the one
  qualified mention, `beans.declared_beans` in this file's docstring, does not move).
- `docs/research/structure-refactor/g4-outer-layers.md` cites `bean_conditions.py` at line 423 in
  the citation form `tests/architecture/test_source_citations.py` reads. The step that makes the
  file shorter than 423 lines edits that citation (cite the symbol).

**Not a pure move.** None.

**Corrections (7A).**
1. `_models` moves with B, not A: `_routes` is its only reader, and with `_models` in
   `bean_conditions.py` the draft had `condition_routes` -> `bean_conditions` -> `condition_routes`,
   a cycle.
2. `_rows_for` stays in A (draft: B). It writes the rows and reads E and C; in B it made B read
   C and E, which is not B's job.
3. C reads no D name; the draft's "C -> D helpers (`_assignable`, `_supertypes_of`)" is wrong.
   `record_bean_conditions` reads `_ancestors`, `_constructed_by`, `_lambdas_created_by` and
   `_supertypes_of` directly.
4. D's job is reading facts for the route search (hierarchy, constructions, lambdas, composed
   annotations), not "indexing the beans a type can stand for": renamed `effective_beans.py` ->
   `route_facts.py`.
5. `_config_by_environment` stays in A (draft: F), its only reader; F is profiles only.
   `_strings` goes to E (draft: F): its readers are `_expression` (E) and `_listed` (C).
6. The constants go to their readers, not all to the leaf: `_REDACTOR`,
   `_SET_BY_THE_DEPLOYMENT`, `_CONFIGURATION_SETS`, `_QUOTED_SETTING` with E; the C-only words
   with C; `_COMPOSITION` with F; `_CONSTRUCTOR` with D; `INHERITED`, `NO_HEIR` stay in A.
7. "Splitting `_presence_verdicts` is a follow-up": not in this plan. The plan takes apart only
   functions over 300 code lines; it is 269 (the draft's 327 was physical lines).
8. Sizes measured (draft: physical x ratio). The draft's DAG ("effective_beans <-
   condition_evidence") had an edge that does not exist.

---------------------------------------------------------------------------------------------------
## 2. request_requirements.py (1110 code, 1654 physical)

**Size.** Functions over 60 code lines: `_request_read` 1542-1628 (87), `request_param_calls`
600-678 (65), `_scan` 1418-1496 (61).

**Jobs.**
- A. Write the requirement rows of the three mechanisms (the module docstring's "three
  mechanisms, one writer"): `_REDACTOR` 67, `record_request_requirements` 70-85, `_entry` 88-139,
  `_from_stash` 142-165, `_Signatures` 168-184, `_nullable_spellings` 187-197, `_from_parameters`
  200-258, `_path_variables` 261-269, `_PATH_VARIABLES` 536-539, `_from_mapping_attributes`
  1234-1288, `_expression` 1291-1314, `_request_requirement_attrs` 1317-1335,
  `_NEGOTIATION_HEADERS` 1341, `_from_reads` 1344-1401.
- B. Read what a handler's `request_params` annotations require of each parameter (§5b): `_name`
  272-295, `_respelled` 298-303, `_fallback` 306-313, `_capitalize` 316-323, `_hyphenate` 326-334,
  `_is_hyphenated_lower_case` 337-338, `_separate_camel_case` 341-399, `_requirement` 402-443,
  `_request_params` 446-502; `_REQUEST_PARAMS_KEYS` 517-531, `_FALLBACK_SPELLINGS` 534, `_KINDS`
  542, `_REQUIREMENTS` 553, `_CALL_STYLES` 558.
- C. Read the catalog's request-parameter CALL vocabulary (fluent): `request_param_calls`
  600-678, `request_param_rows` 681-724, `_requirement_of_call` 727-752, `_references` 755-757,
  `_is_field` 760-766, `_check_marker_keys` 769-815, `_check_unmarked` 818-831,
  `unmarked_request_param` 834-846, `body_field_requirement` 849-870, `_literal` 1227-1231;
  `_REQUEST_PARAM_CALL_KEYS` 562-577, `_UNMARKED_KEYS` 580, `_PARAMETER_DEFAULT` 583,
  `ALL_STRINGS` 585, `_CALL_KINDS`, `_PARAMETER_KINDS` 590-591, `_MARKER_KEYS` 593, `FLAG` 594,
  `_CALL_REQUIREMENTS` 597, `_LITERAL_KINDS` 1224.
- D. Read a function's parameters by the catalog's parameter rules (fluent): `BOUND` 875,
  `ParameterRules` 878-889, `parameter_rules` 892-905, `_check_body_embedding` 908-934,
  `ParameterReading` 937-948, `read_parameters` 951-1025, `Dependant` 1028-1035, `read_dependant`
  1038-1082, `_call_of` 1085-1087, `_reading` 1090-1150, `parameter_request_row` 1153-1181,
  `model_parameter_row` 1184-1200, `_spelled` 1203-1220.
- E. Read a catalog's `request_reads` entries and scan a handler body (§5d): `_READ_KINDS` 545,
  `METHOD_READ` 550, `_Read` 1404-1415, `_scan` 1418-1496, `_on_an_unnamed_parameter` 1499-1509,
  `method_reads` 1512-1519, `_request_reads` 1522-1539, `_request_read` 1542-1628,
  `_REQUEST_READS_KEYS` 1638-1651, `_READ_REQUIREMENTS` 1654.
No rest.

**Calls between jobs (measured).**
- A -> B (`_name`, `_request_params`, `_requirement`, `_KINDS`), E (`_scan`, `_request_reads`,
  `METHOD_READ`, `_Read`).
- E -> B (`_KINDS`, through `_READ_KINDS = _KINDS | {"form"}`).
- D -> C (`request_param_calls`, `unmarked_request_param`, `_check_marker_keys`, `_references`,
  `_literal`, `_requirement_of_call`, `_PARAMETER_DEFAULT`, `_LITERAL_KINDS`).
- B, C -> nothing. A and the pair C, D are not connected: C and D serve `engines/fluent/` only.
No cycle.

**State.** `_Signatures` is a per-run memo (`_parsed`, handler -> parsed signature), built once
in `record_request_requirements` and passed down; it stays in A with its builder. `_REDACTOR`
(module level) stays in A. The rest are frozen dataclasses and constants (`_PATH_VARIABLES`
compiled patterns, frozensets). Every scope stays.

**Proposed modules.**
| path | one-sentence job | moves | est. code |
|---|---|---|---|
| `parameter_annotations.py` | Reads what a handler's `request_params` annotations require of each parameter. | B | 175 |
| `request_reads.py` | Reads the requirements a handler body's own reads state. | E | 202 |
| `request_param_calls.py` | Reads the catalog's request-parameter call vocabulary. | C | 242 |
| `parameter_rules.py` | Reads a function's parameters by the catalog's parameter rules. | D | 269 |
| `request_requirements.py` (kept) | Writes each mechanism's requirement rows, each value masked at the origin. | A | 257 |

**Import graph** (leaf first): parameter_annotations < request_reads < request_requirements;
request_param_calls < parameter_rules (a second, separate chain).
- `request_reads` <- parameter_annotations (`_KINDS`).
- `request_requirements` <- parameter_annotations (`_KINDS`, `_name`, `_request_params`,
  `_requirement`); request_reads (`METHOD_READ`, `_Read`, `_request_reads`, `_scan`).
- `parameter_rules` <- request_param_calls (`_LITERAL_KINDS`, `_PARAMETER_DEFAULT`,
  `_check_marker_keys`, `_literal`, `_references`, `_requirement_of_call`,
  `request_param_calls`, `unmarked_request_param`).

**Risks.**
- **The masking rule decides A.** `tests/architecture/test_source_rules.py`
  (`test_every_origin_writing_endpoint_metadata_holds_a_redactor`) requires the module that calls
  `endpoint_metadata_insert` to build a redactor (`.from_rules`). So `_REDACTOR`, `_entry` and the
  insert stay in one module, and every function that calls `_entry` (`_from_stash`,
  `_from_parameters`, `_from_mapping_attributes`, `_from_reads`) stays there too: a module below
  that imports `_entry` from it would be a cycle. Only the helpers those functions call move.
- Crossing private names (13): `_KINDS`, `_LITERAL_KINDS`, `_PARAMETER_DEFAULT`, `_Read`,
  `_check_marker_keys`, `_literal`, `_name`, `_references`, `_request_params`, `_request_reads`,
  `_requirement`, `_requirement_of_call`, `_scan`. Bare name bound in the file (needs another
  name): `_literal`, `_name`, `_references`, `_requirement`. Names only tests reach keep their `_`:
  `_fallback`, `_expression`.
- Importers outside the file, by new home:
  - `parameter_annotations`: `_fallback` (tests/application/test_request_requirements.py).
  - `request_reads`: `method_reads` (engines/fluent/request_flow.py, test_request_requirements).
  - `request_param_calls`: `request_param_calls`, `request_param_rows`
    (engines/fluent/entry_points.py); `body_field_requirement` (engines/fluent/parameters.py).
  - `parameter_rules`: `ParameterReading`, `read_dependant`, `read_parameters`
    (engines/fluent/parameters.py); `ParameterRules` (engines/fluent/context.py,
    engines/fluent/parameters.py); `parameter_rules` (engines/fluent/engine.py).
  - stay: `record_request_requirements` (pipeline.py, boundary/test_source.py,
    test_combinator_engine.py, test_config_join.py, test_request_requirements.py), `_expression`
    (test_request_requirements).
- Guard edits: 2, both in `_from_stash` (`endpoints.a-stashed-requirement-is-joined-by-ROW-ID`):
  they stay.
- Comments naming a moved name with its module: `request_requirements.read_parameters`
  (engines/fluent/parameters.py, shapes/contracts.py, shapes/inbound_routes.py),
  `request_requirements.read_dependant` (engines/fluent/parameters.py),
  `request_requirements.method_reads` (docs/components/D02-catalog-schema.md). The mentions of
  `request_requirements._entry` and `._from_stash` stay true. In the `file.py::name` form:
  scripts/probes/cp25_binder_rules.md line 83 cites `request_requirements.py::_separate_camel_case`
  (moves to `parameter_annotations`); `scripts/probes/` is a record of a probe run, so it stays as
  written. docs/components/D02-catalog-schema.md line 6949 cites
  `resolve/request_requirements.py::record_request_requirements`, which stays.

**Not a pure move.** None.

**Corrections (7A).**
1. The draft's A (driver only) cannot hold: the masking rule above keeps `_entry`, `_REDACTOR`
   and the four `_from_*` mechanism functions with the insert. The §5c parser (`_expression`,
   `_request_requirement_attrs`, `_NEGOTIATION_HEADERS`, 30 code lines) stays with them.
2. The draft's E -> C edge and C -> E edge made a cycle: `_literal` and `_LITERAL_KINDS` were in
   E but are read by C (`request_param_rows`, `_requirement_of_call`) and D. They go to C.
3. `_spelled` is not the §5b fallback spelling: it is the N3 marker `spelling` and its only readers
   are `parameter_request_row` and `model_parameter_row`. It goes to D, not to a spelling module.
   The §5b spelling helpers (`_name` ... `_separate_camel_case`) go with `_request_params` to B;
   no separate `parameter_spelling.py`.
4. The draft's E (mapping attributes and body reads) had two jobs; the body reads (§5d) are
   `request_reads.py`, the mapping attributes stay in A (correction 1).
5. `_KINDS` is read by three mechanisms; it goes to B (the §5b kind set, which `_READ_KINDS`
   extends), not to C. `_path_variables` stays in A (draft: A, kept).
6. Draft names `request_param_vocabulary.py`, `request_read_rows.py` and `parameter_spelling.py`
   are replaced by `request_param_calls.py`, `request_reads.py` and `parameter_annotations.py`.
7. Test imports of private names are `_expression` and `_fallback` only (draft: "and more").

---------------------------------------------------------------------------------------------------
## 3. receiver_binding.py (881 code, 1188 physical)

**Size.** Functions over 60 code lines: `_paths` 487-613 (108), `_with_new_callers` 342-453
(106), `_reason` 713-783 (66). Class `_Uses` 980-1137 (128).

**Jobs.**
- A. Run the binding rounds until one binds nothing new: `_log` 85, `ROUNDS` 89,
  `bind_receivers` 144-156, `bind_until_settled` 159-204, `_every_round_whole` 207-230,
  `_returns_arguments` 233-237, `_beans` 240-250, `_functions` 253-259, `_context` 276-287,
  `_walk` 290-309, `_with_new_callers` 342-453, `_write` 456-484.
- B. Walk one site's receiver paths: `_VIRTUAL`, `_CALL` 90-91, `_PROTOCOL` 95, `_RECEIVER_READER`
  98, `_JOIN` 101, `_Union` 113, `_Context` 262-273, `_calls_a_library_wrapper` 312-323,
  `_wrapped` 326-339, `_paths` 487-613, `_members` 616-646, `_declared_unions` 649-669,
  `_union_members` 672-681, `_constructors` 684-695, `_class_object_detail` 698-710, `_reason`
  713-783, `_library_call` 786-793, `_escapes` 796-805.
- C. Grade a site's path ends into its rows: `_NONE_ON_A_BRANCH` 104, `_Found` 107-110, `_Walked`
  116-137, `_FUNCTION_MARK` 141, `_rows` 808-834, `_tier` 837-846, `_none_on_a_branch` 849-851.
- D. Find the functions the module hands on as values: `_function` 854-857,
  `_handed_on_as_values` 860-920, `_hand_on` 923-937, `_binds_a_name` 940-949, `_stated` 952-960,
  `_unread_sites` 963-970, `_RETURNED` 974, `_Read` 977, `_Uses` 980-1137, `_holds_value`
  1140-1146, `_is_parameter` 1149-1150, `_holds` 1153-1159, `_entries` 1162-1180, `_nested`
  1183-1188.
No rest.

**Calls between jobs (measured).**
- A -> B (`_Context`, `_VIRTUAL`, `_calls_a_library_wrapper`, `_declared_unions`, `_paths`,
  `_wrapped`), C (`_Walked`, `_FUNCTION_MARK`, `_rows`, `_tier`), D (`_handed_on_as_values`,
  `_stated`, `_unread_sites`).
- B -> C (`_Walked`, `_Found`, `_NONE_ON_A_BRANCH`), D (`_function`).
- C -> nothing. D -> nothing.
No cycle.

**State.** `_log = logging.getLogger(__name__)`: its name is the module's, so it stays in
`receiver_binding.py` with its two readers (`bind_until_settled`, `_every_round_whole`); moved,
the log records would carry another logger name. `_Context` is built once per run by `_context`
(in `bind_until_settled` and `bind_receivers`; once per round in `_every_round_whole`): the
builder stays in A, so the scope stays. `_Uses` holds per-instance state (`_stored` and the
reads), built once per `_handed_on_as_values` call; it moves with its builder. `_Walked`,
`_Context` are frozen. No class-level state. The `walked`, `index` and `changed` of a run are
locals of `bind_until_settled`.

**Proposed modules.**
| path | one-sentence job | moves | est. code |
|---|---|---|---|
| `handed_on_values.py` | Finds the functions the module hands on as values. | D | 258 |
| `receiver_ends.py` | Grades one site's walked path ends into its `bound_receivers` rows. | C | 53 |
| `receiver_paths.py` | Walks one site's receiver back to the type at each path's end. | B | 312 |
| `receiver_binding.py` (kept) | Runs the binding rounds until one binds no new owner. | A | 283 |

**Import graph** (leaf first): handed_on_values < receiver_ends < receiver_paths <
receiver_binding.
- `receiver_paths` <- handed_on_values (`_function`); receiver_ends (`_Found`,
  `_NONE_ON_A_BRANCH`, `_Walked`).
- `receiver_binding` <- handed_on_values (`_handed_on_as_values`, `_stated`, `_unread_sites`);
  receiver_ends (`_FUNCTION_MARK`, `_Walked`, `_rows`, `_tier`); receiver_paths (`_Context`,
  `_VIRTUAL`, `_calls_a_library_wrapper`, `_declared_unions`, `_paths`, `_wrapped`).

**Risks.**
- Crossing private names (16): `_Context`, `_FUNCTION_MARK`, `_Found`, `_NONE_ON_A_BRANCH`,
  `_VIRTUAL`, `_Walked`, `_calls_a_library_wrapper`, `_declared_unions`, `_function`,
  `_handed_on_as_values`, `_paths`, `_rows`, `_stated`, `_tier`, `_unread_sites`, `_wrapped`.
  Bare name bound in the file (needs another name): `_function`, `_rows`, `_stated`.
- Importers outside the file: none for a moved name (`bind_until_settled` stays: pipeline.py,
  test_receiver_binding.py, test_fastapi_depends.py).
- `tests/architecture/test_call_edges_drawn_last.py` counts 2 calls of `record_call_edges` in
  `receiver_binding.py`: both are in `bind_until_settled` and `_every_round_whole`, which stay.
- Guard edits: none.
- Comments naming a moved name with its module: `receiver_binding._tier` (call_edges.py),
  `receiver_binding._walk` (stays; tests/architecture/test_nested_walks_pass_their_reads.py),
  `receiver_binding._Uses` (docs/open-issues.md OI-592), `receiver_binding._with_new_callers`
  (stays; values/terms.py).

**Not a pure move.** None.

**Corrections (7A).**
1. `_function` goes to D (draft: C). Its readers are `_paths`, `_reason` (B) and
   `_handed_on_as_values` (D), never C; it spells a method in the key `_Context.handed_on` holds.
2. `_with_new_callers` stays in A (draft: C with `_write`). It changes the index between rounds,
   a step of the rounds; C "adds callers and writes rows" had two jobs.
3. `_write` stays in A (draft: C): it reads `ROUNDS`, and with `ROUNDS` in A a C holding `_write`
   would import A while A imports C, a cycle.
4. No `receiver_types.py`: `_Walked`, `_Found` and `_FUNCTION_MARK` go to C with the functions
   that grade them (`receiver_ends.py`); `_Context` and `_Union` go to B, the walk that reads them.
5. `_VIRTUAL` is read by `_walk` (A) and `_constructors` (B): it goes to B, and A imports it.
6. `_log` must not move (logger name). The draft listed it as "no state other than `_log`" but did
   not place it.
7. Docs naming functions: the draft's M04/D01 do not name a moved name; the list above does.

---------------------------------------------------------------------------------------------------
## 4. dispatch_registrations.py (543 code, 909 physical)

**Size.** No function over 60 code lines. Largest: `ObjectKeys` 623-762 (73), `certain_cases`
253-349 (60).

**Jobs.**
- A. Record the registration rows: `_CASE` 106, `_CONSTANT_KINDS` 111, `_ANNOTATION_STYLE` 114,
  `_ENCLOSING` 116, `_INSTANCE`, `_CONSTANT` 126-127, `_LAMBDA` 129,
  `record_dispatch_registrations` 132-168, `dispatch_mechanism` 171-182, `_reads_annotations`
  185-193, `_rows_of` 413-443, `_standalone_rows` 446-472, `_implementation_rows` 475-533,
  `_receive_rows` 536-580, `_function_handler` 583-620, `_handler_symbols` 787-794, `_match_of`
  797-806, `_case` 809-838, `_unread_case` 841-852, `_site_of` 855-864, `_registration_of`
  867-883, `_check_steps` 886-909, `_Declarations` 765-780, `_declarations` 783-784.
- B. Answer which handlers a dispatch reaches: `_FIRST` 108, `reachable_handlers` 196-230,
  `reached_by` 233-250, `certain_cases` 253-349, `served_cases` 352-389, `_ancestry` 392-402,
  `_matches` 405-410.
- C. Resolve the key of the object a registration is made on: `_CONSTRUCTOR` 118, `_REFERENCE` 121,
  `_RECEIVER_OBJECT` 123, `ObjectKeys` 623-762.
No rest.

**Calls between jobs (measured).** A -> C (`ObjectKeys`, `_RECEIVER_OBJECT`).
B -> nothing in the file. C -> nothing outside C. No cycle.

**State.** `ObjectKeys(workspace, catalog)` holds `_index` and the memo `_made`; it is built once
per `_receive_rows` call (per catalog) in A, which keeps building it. `_Declarations` is built
through `workspace.once(_declarations)`, keyed by the function `_declarations`; both stay in A
with their two readers (`_implementation_rows`, `_function_handler`), so the per-load scope
stays. `workspace.once(_handler_symbols)` stays in A. No module-level mutable state.

**Proposed modules.**
| path | one-sentence job | moves | est. code |
|---|---|---|---|
| `dispatch_object_keys.py` | Resolves the key of the object a registration is made on. | C | 82 |
| `dispatch_cases.py` | Answers which handlers a dispatch reaches. | B | 135 |
| `dispatch_registrations.py` (kept) | Records the registration rows. | A | 334 |

**Import graph** (leaf first): dispatch_object_keys < dispatch_registrations; dispatch_cases
imports nothing in the group.
- `dispatch_registrations` <- dispatch_object_keys (`ObjectKeys`, `_RECEIVER_OBJECT`).

**Risks.**
- Crossing private names (1): `_RECEIVER_OBJECT`. No bare-name clash.
- Importers outside the file, by new home:
  - `dispatch_cases`: `certain_cases`, `reached_by`, `served_cases` (dispatch_hops.py);
    `reachable_handlers`, `reached_by`, `served_cases` (tests/application/test_dispatch_registrations.py).
  - `dispatch_object_keys`: `ObjectKeys` (dispatch_hops.py).
  - stay: `record_dispatch_registrations` (pipeline.py, test_annotation_registrations.py,
    test_dispatch_objects.py, test_dispatch_registrations.py), `dispatch_mechanism`
    (dispatch_hops.py, test_dispatch_hops.py).
- Guard edits: 37, all anchors once. dispatch_object_keys 7 (all in `ObjectKeys`:
  `a-NULL-CHECK-hands-back...`, `a-NULL-CHECK-over-an-UNREAD-object...`,
  `a-LIBRARY-call-that-makes-the-object...`, `the-object-walk-lets-calls-ON-the-object-PAST`,
  `a-CYCLE-adds-no-object`, `a-NULL-CHECK-met-again...`, `a-VIEW-hands-back...`); dispatch_cases
  14 (`the-FIRST-unpredicated-match-wins`, `a-PREDICATED-case-never-shadows`,
  `match-ALL-takes-every...` in `reachable_handlers`; `the-SUPERTYPE-closure-is-walked` in
  `_ancestry`; `a-PREDICATE-only-case...`, `a-VALUE-case-matches-by-IDENTITY` in `_matches`;
  `a-key-reaches-the-cases-of-its-SUBTYPES`, `a-key-reaches-a-VALUE-case...` in `served_cases`;
  `each-row-is-asked-under-its-OWN-match` in `reached_by`; the five `dispatch-hops.*` in
  `certain_cases`); the other 16 stay. They use the `_DISPATCH_REGISTRATIONS` path constant:
  `scripts/repoint_guards.py` writes the new path as a string.
- Comments naming a moved name with its module: `dispatch_registrations.reachable_handlers`
  (docs/components/D01-graph-schema.md, storage/duckdb/schema.sql),
  `dispatch_registrations.served_cases` (D02, dispatch_hops.py x2),
  `dispatch_registrations.certain_cases` (D02, dispatch_hops.py), `dispatch_registrations.reached_by`
  and `dispatch_registrations.ObjectKeys` (dispatch_hops.py). `._receive_rows`,
  `._function_handler`, `.dispatch_mechanism` stay true.

**Not a pure move.** None.

**Corrections (7A).**
1. `_FIRST` is B's alone (`reachable_handlers`, `certain_cases`); the shared constants of A and C
   are `_RECEIVER_OBJECT` only. `_CONSTRUCTOR` and `_REFERENCE` are C's alone; `_CASE`,
   `_INSTANCE`, `_CONSTANT` are A's alone (draft: "shared by A and C").
2. `_handler_symbols`, `_match_of`, `_case`, `_unread_case`, `_site_of`, `_registration_of`,
   `_check_steps` are A (draft listed them in A, kept); line ranges of HEAD.
3. Guard count: 37 edits, 14 to `dispatch_cases`, 7 to `dispatch_object_keys` (the draft did not
   count them).
4. (7B fix round 1.) `_Declarations` and `_declarations` are A, not C: nothing in C reads them;
   their only readers are `_implementation_rows` and `_function_handler`. 7B step 3 moved them to
   `dispatch_object_keys.py`; the fix round moved them back. Sizes are the built ones.

---------------------------------------------------------------------------------------------------
## 5. path_prefix.py (538 code, 963 physical)

**Size.** Functions over 60 code lines: `_ask_prefix_not_measured` 855-943 (76),
`apply_path_prefixes` 72-187 (70).

**Jobs** (the file's own sections).
- A. Apply the prefixes to the inbound rows: `_MATCH_COLUMNS` 57, `apply_path_prefixes` 72-187,
  `_per_environment` 753-762.
- B. §2, the prefix a module configures, and the version gate: `_composed` 195-210, `_agreed`
  213-228, `_version_admits` 231-253, `_in_range` 256-283, `_numeric` 286-300,
  `_framework_versions` 946-963.
- C. §4, the prefixes a module installs per controller package, and the Ant match over a package
  name: `_LAMBDA` 61, `_PARAMETER_KIND`, `_CLASS_KIND`, `_PREFIX`, `_PATTERN` 64-67,
  `_ANY_SEGMENTS` 69, `_Installed` 308-319, `_installed_prefixes` 322-407, `_installer_sites`
  410-443, `_origins` 446-477, `_from_value` 480-493, `_from_parameter` 496-507,
  `_receiver_origins` 510-519, `_paired` 522-556, `_text` 559-568, `_declares` 571-582,
  `_matches_a_package` 585-610, `_required_annotation` 613-640, `_produced_by` 643-654,
  `_for_handler` 657-684, `_annotated_types` 687-702, `_ant_matches` 725-727, `_segments_match`
  730-739, `_segment_matches` 742-750.
- D. Ask the open questions when the stack or the prefix is not measured: `_web_stack` 765-785,
  `_ask_web_stack` 788-852, `_ask_prefix_not_measured` 855-943.
No rest.

**Calls between jobs (measured).**
- A -> B (`_composed`, `_framework_versions`, `_version_admits`), C (`_Installed`,
  `_annotated_types`, `_for_handler`, `_installed_prefixes`), D (`_web_stack`, `_ask_web_stack`,
  `_ask_prefix_not_measured`).
- D -> B (`_agreed`, `_version_admits`).
- Inside C: `_for_handler` -> `_ant_matches`; `_matches_a_package` -> `_declares`,
  `_produced_by` (not `_ant_matches`).
- B -> nothing. C -> nothing outside C.
No cycle.

**State.** None: `_Installed` is frozen; `workspace.once(dispatch_of)` is keyed by a function of
another module.

**Proposed modules.**
| path | one-sentence job | moves | est. code |
|---|---|---|---|
| `configured_prefix.py` | Reads the prefix a module configures, gated by the framework version. | B | 72 |
| `prefix_installers.py` | Reads the prefixes a module installs per controller package. | C | 247 |
| `prefix_questions.py` | Records the open questions a prefix the analysis cannot measure raises. | D | 146 |
| `path_prefix.py` (kept) | Applies each row's prefix to the module's inbound rows. | A | 98 |

The Ant matcher (`_ant_matches`, `_segments_match`, `_segment_matches`, 15 code lines) stays
inside `prefix_installers.py`: its one reader is `_for_handler`. It could be its own module
(`package_patterns.py`) if the reviewer reads it as a second job.

**Import graph** (leaf first): configured_prefix < prefix_installers < prefix_questions <
path_prefix.
- `prefix_questions` <- configured_prefix (`_agreed`, `_version_admits`).
- `path_prefix` <- configured_prefix (`_composed`, `_framework_versions`, `_version_admits`);
  prefix_installers (`_Installed`, `_annotated_types`, `_for_handler`, `_installed_prefixes`);
  prefix_questions (`_ask_prefix_not_measured`, `_ask_web_stack`, `_web_stack`).

**Risks.**
- Crossing private names (11): `_Installed`, `_agreed`, `_annotated_types`,
  `_ask_prefix_not_measured`, `_ask_web_stack`, `_composed`, `_for_handler`,
  `_framework_versions`, `_installed_prefixes`, `_version_admits`, `_web_stack`. No bare-name
  clash. Test-only private names keep their `_`: `_in_range`, `_ant_matches`,
  `_matches_a_package`, `_text`.
- Importers outside the file, by new home:
  - `configured_prefix`: `_agreed`, `_composed`, `_in_range`, `_version_admits`
    (tests/application/test_path_prefix.py).
  - `prefix_installers`: `_Installed`, `_ant_matches`, `_for_handler`, `_matches_a_package`
    (test_path_prefix.py); `_text` read as `path_prefix._text` (tests/application/test_values.py,
    two lines): the import line and those two references change.
  - stay: `apply_path_prefixes` (pipeline.py, test_path_prefix.py, test_request_requirements.py).
- Guard edits: 11, anchors once. prefix_installers 8 (`a-NARROWED-prefix-is-refused` in `_text`,
  `a-prefix-pairs-with-the-pattern...` and `an-UNRESOLVED-prefix-is-refused` in `_paired`,
  `a-pattern-segment-matches-a-WHOLE-segment`, `a-package-predicate-is-what-identifies...`,
  `an-entry-belongs-to-the-map-the-installer-RECEIVES`,
  `a-prefix-reaches-only-the-classes-the-predicate-ADMITS`,
  `a-SUBCLASS-of-the-mapping-installs-prefixes-too`); configured_prefix 1
  (`a-version-outside-the-measured-range-takes-no-prefix`); path_prefix 2 (stay). They use the
  `_PATH_PREFIX` path constant.
- Comments naming a moved name with its module: `path_prefix._ask_web_stack`,
  `path_prefix._ask_prefix_not_measured` (tests/egress/test_render_format.py docstrings); in the
  `file.py::name` form, `resolve/path_prefix.py::_ask_web_stack` and
  `resolve/path_prefix.py::_ask_prefix_not_measured` (src/sextant/egress/render/document.py
  comments, lines 1526 and 1533): both move to `prefix_questions`, so the step edits them. A
  comment line is no code line, so HARD-listed `document.py` does not grow.

**Not a pure move.** None.

**Corrections (7A).**
1. `_agreed` goes to B (draft: A). `_ask_web_stack` and `_ask_prefix_not_measured` (D) read it;
   in A it made D -> A while A -> D, a cycle.
2. B does not call C: `_matches_a_package` does not read `_ant_matches` (draft said it does). The
   Ant matcher's one reader is `_for_handler`, so it goes with C, and `_for_handler` and
   `_annotated_types` (both §4 readers) go to C, not A.
3. The draft's C ("versions and paths") had two jobs; the version gate goes with §2 (B), whose
   readers are A and D; `_framework_versions` goes with it.
4. Draft name `prefix_matching.py` dropped; `configured_prefix.py` added.

---------------------------------------------------------------------------------------------------
## 6. beans.py (505 code, 834 physical)

**Size.** No function over 60 code lines. Largest: `_ExactKey` 625-746 (90), `BeanTable` 276-377
(67), `_Injected` 576-622 (43), `TypeLattice` 158-218 (39), `_Fold` 485-525 (38).

**Jobs.**
- A. The result types and words of a lookup: `BeanRef` 57-68, `Unresolved` 71-77, `ProvidedBy`
  80-85, `Ambiguous` 88-94, `NotProvided` 97-102, `Injection` 105, `NAMES_RECIPE` 109,
  `PARAMETER_TYPE` 112, `RecipeCalls` 115-125, `recipe_calls` 128-142, `NO_RECIPE` 147,
  `UNREAD_TYPE` 149.
- B. Answer is-a questions over the type graph: `ASSIGNABLE`, `NOT_ASSIGNABLE`, `UNREAD` 153-155
  (the lattice's three verdicts), `TypeLattice` 158-218, `type_lattice` 221-225, `_lattice`
  228-240.
- C. Look up the bean for an injection point: `erased_type_of` 243-247, `Parameter` 250-261,
  `DeclaredBeans` 264-273, `BeanTable` 276-377, `injected_bean` 380-406, `known_channels` 409-422,
  `bean_table` 425-446, `declared_beans` 449-461, `qualifier_of` 464-478, `_Fold` 485-525,
  `meta_annotated_types` 560-571, `_first_string` 808-820, `_string` 823-827, `_strings` 830-834.
- D. Choose the recipe for every parameter the container fills: `injected_parameters` 528-557,
  `_Injected` 576-622, `_ExactKey` 625-746, `_Ladder` 749-773, `_parameters` 776-777, `_type_key`
  780-795, `_member` 798-800, `_modifier` 803-805.
No rest.

**Calls between jobs (measured).**
- B -> nothing outside B: `TypeLattice` reads its three verdicts, `_lattice` reads `TypeLattice`,
  `type_lattice` reads `_lattice`.
- C -> A, B (`BeanTable` reads `ASSIGNABLE`, `UNREAD`, `TypeLattice`; `bean_table` reads
  `type_lattice`).
- D -> A (`Ambiguous`, `BeanRef`, `Injection`, `NAMES_RECIPE`, `NO_RECIPE`, `NotProvided`,
  `ProvidedBy`, `UNREAD_TYPE`), B (`UNREAD`, `type_lattice`), C (`BeanTable`, `declared_beans`,
  `injected_bean`, `meta_annotated_types`).
- A -> nothing. Nothing reads D.
No cycle. `erased_type_of` is C's (its readers are `injected_bean` and
`engines/annotation_driven/registrations.py`), not B's.

**The recipe code and the import cycle (the plan's check).** The draft's split (`_ExactKey`,
`_Ladder` and the small readers to `bean_recipes.py`, `_Injected` and `injected_parameters` kept
in `beans.py`) is a run-time cycle, measured: `beans._Injected.__call__` constructs `_ExactKey`
and `_Ladder` (beans -> bean_recipes), and `_Ladder.__init__`/`__call__` call `declared_beans`,
`injected_bean`, `type_lattice` and construct `BeanTable`, and `_ExactKey` calls
`meta_annotated_types` and `type_lattice` (bean_recipes -> beans). The cycle is in calls, not in
annotations, so `from __future__ import annotations` and TYPE_CHECKING do not break it; moving
the types (A) to a `bean_types.py` leaf does not break it either. Grouping breaks it: `_Injected`
and `injected_parameters` (the only callers of `_ExactKey` and `_Ladder`) move with them. Then
`bean_injection.py` imports `beans.py` and `beans.py` imports nothing of it.

**The type lattice (fix round 1).** B moved out alone would be a cycle: it reads the verdicts
`ASSIGNABLE`, `NOT_ASSIGNABLE`, `UNREAD`, and C (in `beans.py`) reads B. The three verdicts are
B's own words (what `TypeLattice.assignable` answers), so they move with B into one leaf,
`type_lattice.py`, which reads nothing of the file. `beans.py` and `bean_injection.py` then import
it; neither is imported by it.

**State.** All three memos go through `Workspace.once`, keyed by the callable: `type_lattice` ->
`once(_lattice)` (moves with `type_lattice` to `type_lattice.py`: the key is the function
object, one object wherever it lives, so it stays ONE memo per load, and every reader still
reaches it through `type_lattice`); `declared_beans` -> `once(_Fold(...))` (a frozen dataclass,
keyed by class and fields; stays); `injected_parameters` -> `once(_Injected(...))` (moves with
its class to `bean_injection.py`: the same class object, so the key and the per-load scope
stay). `_ExactKey` and `_Ladder` hold per-instance state built inside one `_Injected.__call__`;
they move with it. `TypeLattice` (moves) and `BeanTable` (stays) hold per-instance state. No
module-level mutable state.

**Proposed modules.**
| path | one-sentence job | moves | est. code |
|---|---|---|---|
| `type_lattice.py` | Answers is-a questions over the module's type graph. | B | 63 |
| `bean_injection.py` | Chooses the recipe for every parameter the container fills. | D | 208 |
| `beans.py` (kept) | Looks up the bean for an injection point. | A, C | 255 |

A stays with C: the result types are what a lookup answers (`injected_bean` returns
`BeanRef | Unresolved`, the `Injection` union is the recipe answer D builds from them).

**Import graph** (leaf first): type_lattice < beans < bean_injection.
- `type_lattice`: nothing in the group (outside: `dependencies`, `dispatch`).
- `beans` <- type_lattice (`ASSIGNABLE`, `TypeLattice`, `UNREAD`, `type_lattice`).
- `bean_injection` <- type_lattice (`UNREAD`, `type_lattice`); beans (`Ambiguous`, `BeanRef`,
  `BeanTable`, `Injection`, `NAMES_RECIPE`, `NO_RECIPE`, `NotProvided`, `ProvidedBy`,
  `UNREAD_TYPE`, `declared_beans`, `injected_bean`, `meta_annotated_types`); keeps
  `from __future__ import annotations` (`Injection` is read in annotations only), as does
  `type_lattice.py`.

**Risks.**
- Crossing private names: none (every crossing name is public).
- Importers outside the file, by new home:
  - `type_lattice`: `UNREAD` (src/sextant/application/resolve/shapes/chain_walk.py: its one
    `beans` import line becomes two; 455 -> 456 code lines, not listed).
  - `bean_injection`: `injected_parameters` (values/index_build.py,
    tests/application/test_beans.py).
  - stay: all others (shapes/chain_walk.py, shapes/chain_context.py, shapes/chains.py,
    engines/scheduled_chain/model.py, jobs.py, engine.py, engines/annotation_driven/registrations.py,
    values/parameters.py, values/recipes.py, values/index_build.py (`recipe_calls`),
    value_index.py, bean_conditions.py, test_beans.py).
- Guard edits: 15, anchors once. bean_injection 9 (`a-QUALIFIED-recipe-never-fills...`,
  `a-QUALIFIER-s-ATTRIBUTES...`, `a-MULTIBINDING-recipe-never-fills-T`,
  `a-COMPANION-recipe-and-its-STATIC-FORWARDER...`, `an-UNREAD-annotation-may-be-a-QUALIFIER` in
  `_ExactKey`; `TYPE-ARGUMENTS-are-part-of-the-key` in `_type_key`;
  `an-INJECT-constructor-s-parameters...`, `a-GENERIC-Spring-slot-has-NO-entry`,
  `a-CONFIGURED-slot-has-NO-entry` in `_Injected`); type_lattice 3
  (`a-bean-of-UNREAD-hierarchy-is-kept-by-the-QUALIFIER-only`,
  `an-UNREAD-type-on-a-RESOLVED-classpath-is-the-PLATFORM-s` in `TypeLattice`;
  `only-the-MODULE-and-its-SIBLINGS-are-never-extended-by-a-dependency` in `_lattice`); beans 3
  stay (`the-NAME-rung-reads-only-the-TYPE-s-candidates`, `the-TYPE-rung-counts-SUBTYPES` in
  `BeanTable`; `annotation-registrations.ONLY-a-QUALIFIER-makes-an-observer-KEYLESS` in
  `meta_annotated_types`). They use the `_BEANS` path constant.
- **A guard's replacement names a name that leaves `beans.py`.** `beans.the-TYPE-rung-counts-SUBTYPES`
  stays in `BeanTable` but its `replace` text writes `NOT_ASSIGNABLE`, which `BeanTable` does not
  read, so after the move `beans.py` does not import it. The disabled copy would then raise
  `NameError` when the branch runs, and the guard check would count that failure as the test
  noticing the guard. The type-lattice step edits that `replace` so the disabled copy imports the
  name itself (a first line `from sextant.application.resolve.type_lattice import NOT_ASSIGNABLE`
  at the same indent): the disabled code then computes what it computes today. Checked for every
  guard of the six files: this is the only `replace` that names a name its new module would not
  have.
- Comments naming a moved name with its module: `beans.injected_parameters` (value_index.py);
  `beans.TypeLattice` (docs/components/D02-catalog-schema.md line 524,
  tests/application/test_beans.py line 151 docstring). In the `file.py::name` form:
  docs/open-issues.md line 2119 cites `src/sextant/application/resolve/beans.py::declared_beans`,
  which stays.
- `docs/research/structure-refactor/g6-engines.md` cites `beans.py` at line 548 in the citation
  form `test_source_citations.py` reads; after the moves `beans.py` may end before it. The step
  that makes it shorter edits that citation if so.

**Not a pure move.** None. (The guard `replace` edit above is in `scripts/guard_check.py`, not in
moved code.)

**Corrections (7A).**
1. The draft's split is a cycle in calls (above); `injected_parameters` and `_Injected` move with
   the recipe code. No `bean_types.py`.
2. The new module's job is "choose the recipe for every container-filled parameter", named
   `bean_injection.py` (draft: `bean_recipes.py`, "picks the one recipe among candidates").
3. `NO_RECIPE` and `UNREAD_TYPE` stay in `beans.py` with the other result words (only D reads
   them in `src/`; `test_beans.py` imports them from `beans`), so no test import changes for them.
4. The draft's "11 importers" list mixed files that import names which do not move; the re-points
   are `injected_parameters` (2 files) and `UNREAD` (1 file).
5. (Fix round 1.) B (the type lattice) is its own job: it moves with its three verdict words to
   the leaf `type_lattice.py`; `erased_type_of` stays with C.

---------------------------------------------------------------------------------------------------
## Order (one commit per step; the per-commit gates, `scripts/guard_check.py` and `test_guard_pins.py` green after each)

Each step moves names, updates their importers (src and tests), the guard `path` values
(`scripts/repoint_guards.py`), the `test_file_size.py` and `test_function_size.py` entries and the
comments and docs that name a moved name with its old module, in the same commit. Lowest layers
first, so a later step never edits a module that an earlier step moved: a new module imports
only modules that exist already. The six files do not import one another's moving names
(`bean_conditions` imports `beans.declared_beans`, which stays), so the file order is free; it
goes from the smallest file to the largest.

Ratchet marks: **[shrinks]** the listed file loses more code lines than its new import lines add;
**[list]** the step changes an entry (band move or removal). No step grows a listed file: the
moves each take out more than they add, and the only listed importers (`egress/render/document.py`
HARD 2233, `storage/duckdb/workspace.py` HARD 1715) are measured in section 1.

1. `beans`: add `type_lattice.py` (B, with `ASSIGNABLE`, `NOT_ASSIGNABLE`, `UNREAD`); point
   `shapes/chain_walk.py`'s `UNREAD` at it; edit the `replace` of
   `beans.the-TYPE-rung-counts-SUBTYPES` (section 6). [shrinks; list: `beans.py` TARGET 505 ->
   removed (about 450)] Check the g6 map's `beans.py` line-548 citation.
2. `beans`: add `bean_injection.py` (D).
3. `dispatch_registrations`: add `dispatch_object_keys.py` (C). [shrinks; list:
   `dispatch_registrations.py` TARGET 543 -> removed (about 455)]
4. `dispatch_registrations`: add `dispatch_cases.py` (B); point `dispatch_hops.py` at it.
5. `path_prefix`: add `configured_prefix.py` (B). [shrinks; list: `path_prefix.py` TARGET 538 ->
   removed (about 470)]
6. `path_prefix`: add `prefix_installers.py` (C); `test_values.py` reads `_text` there.
7. `path_prefix`: add `prefix_questions.py` (D).
8. `receiver_binding`: add `handed_on_values.py` (D) and `receiver_ends.py` (C), both leaves.
   [shrinks; list: HARD 882 -> TARGET about 590]
9. `receiver_binding`: add `receiver_paths.py` (B). [shrinks; list: TARGET -> removed (about
   283); `test_function_size` key `receiver_binding.py::_paths` -> `receiver_paths.py::_paths`]
10. `bean_conditions`: add `condition_types.py` (T). [shrinks, about 1120; document.py import
   7 -> 7]
11. `bean_conditions`: add `active_profiles.py` (F). [shrinks, about 1000]
12. `bean_conditions`: add `condition_evidence.py` (E). [shrinks, about 870; document.py import
    7 -> 3]
13. `bean_conditions`: add `route_facts.py` (D). [shrinks; list: HARD 1141 -> TARGET about 750]
14. `bean_conditions`: add `condition_routes.py` (B). [shrinks, about 560;
    `test_function_size` key `bean_conditions.py::_routes` -> `condition_routes.py::_routes`]
15. `bean_conditions`: add `presence_verdicts.py` (C). [shrinks; list: TARGET -> removed (about
    247); `test_function_size` key `::_presence_verdicts` -> `presence_verdicts.py::_presence_verdicts`
    (269, kept); document.py import 3 -> 4] Check the g4 map's `bean_conditions.py` line-423
    citation.
16. `request_requirements`: add `parameter_annotations.py` (B). [shrinks, about 945]
17. `request_requirements`: add `request_reads.py` (E). [shrinks; list: HARD 1110 -> TARGET about
    750]
18. `request_requirements`: add `request_param_calls.py` (C). [shrinks, about 525]
19. `request_requirements`: add `parameter_rules.py` (D). [shrinks; list: TARGET -> removed (about
    257)]
20-24. One rename commit per original file with crossing names (five; beans has none): the crossing names lose the leading
    `_`, with the importers, guard anchors and comments that quote them (ruling 4C-names: where
    the bare name is a local, parameter or definition in the defining or an importing module,
    another name).

"About" sizes are estimates; each step measures with `scripts/code_lines.py` and writes the
measured number into the list.

**Names that cross modules after the moves (for 20-24).**
- bean_conditions (22): `_Presence`, `_Registration`, `_Route`, `_COMPOSITION`,
  `_active_by_environment`, `_ancestors`*, `_assignable`, `_constructed_by`, `_created_from`,
  `_delegates`, `_effective_index`, `_expression`*, `_judged`*, `_lambdas_created_by`,
  `_presence_key`, `_presence_verdicts`, `_profile_holds`, `_profiles_model`,
  `_registered_interfaces`, `_routes`*, `_strings`, `_supertypes_of`. Guard anchors quoting one:
  `_COMPOSITION`, `_assignable`, `_created_from`, `_Route`, `_registered_interfaces` (5 guards).
  `test_function_size` keys: `presence_verdicts.py::presence_verdicts`, and the new name of
  `_routes`.
- request_requirements (13): `_KINDS`, `_LITERAL_KINDS`, `_PARAMETER_DEFAULT`, `_Read`,
  `_check_marker_keys`, `_literal`*, `_name`*, `_references`*, `_request_params`,
  `_request_reads`, `_requirement`*, `_requirement_of_call`, `_scan`.
- receiver_binding (16): `_Context`, `_FUNCTION_MARK`, `_Found`, `_NONE_ON_A_BRANCH`, `_VIRTUAL`,
  `_Walked`, `_calls_a_library_wrapper`, `_declared_unions`, `_function`*,
  `_handed_on_as_values`, `_paths`, `_rows`*, `_stated`*, `_tier`, `_unread_sites`, `_wrapped`.
  `test_function_size` key: `receiver_paths.py::paths`.
- dispatch_registrations (1): `_RECEIVER_OBJECT`.
- path_prefix (11): `_Installed`, `_agreed`, `_annotated_types`, `_ask_prefix_not_measured`,
  `_ask_web_stack`, `_composed`, `_for_handler`, `_framework_versions`, `_installed_prefixes`,
  `_version_admits`, `_web_stack`.
- beans: none.

`*` = the bare name is bound in the file (a local or parameter), so the rename needs another
name. 63 names in all. Names only tests reach keep their `_` (`_holds`, `_models`, `_fallback`,
`_expression` of request_requirements, `_in_range`, `_ant_matches`, `_matches_a_package`,
`_text`).

## As built (2026-12-14)

- **Modules: 26** (the 6 kept files and the 20 the map names, with the names and jobs it
  gives), 4941 code lines in all. Largest: `dispatch_registrations.py` 334; no module is over
  500 and no file of the six is in `test_file_size.py`. Code lines per module (after the
  renames; ruff re-wrapped a few lines the longer names made too long or the shorter ones let
  fit):
  - beans: `type_lattice` 63, `bean_injection` 208, `beans` 260;
  - dispatch_registrations: `dispatch_object_keys` 82, `dispatch_cases` 135,
    `dispatch_registrations` 334;
  - path_prefix: `configured_prefix` 72, `prefix_installers` 247, `prefix_questions` 146,
    `path_prefix` 98;
  - receiver_binding: `handed_on_values` 258, `receiver_ends` 53, `receiver_paths` 312,
    `receiver_binding` 285;
  - bean_conditions: `condition_types` 44, `active_profiles` 128, `condition_evidence` 153,
    `route_facts` 132, `condition_routes` 222, `presence_verdicts` 309, `bean_conditions` 253;
  - request_requirements: `parameter_annotations` 175, `request_reads` 202,
    `request_param_calls` 243, `parameter_rules` 270, `request_requirements` 257.
  Functions over 100 code lines, all listed in `test_function_size.py` at their size:
  `presence_verdicts.presence_verdicts` 269 (moved whole), `condition_routes.class_routes_of`
  146, `receiver_paths.paths` 108, `receiver_binding._with_new_callers` 106.
- **Order as run** (ruling T7-split): 1-7; the 7B fix round (`_Declarations` and
  `_declarations` back to `dispatch_registrations.py`, below); 8 as two commits
  (`handed_on_values.py`, then `receiver_ends.py`), 9; 16-19; 10-15; 20-24 (one rename commit
  per file: dispatch_registrations, path_prefix, receiver_binding, bean_conditions,
  request_requirements). Every step was a pure move; no class was split.
- **Map corrections:**
  - 7A replaced the draft from the call edges (33 corrections; 5 cycles of the draft's
    grouping removed). In its review round the type lattice (`TypeLattice` and the verdict
    words `ASSIGNABLE`, `NOT_ASSIGNABLE`, `UNREAD`) left `beans.py` for the leaf module
    `type_lattice.py` (a new step 1), so that `beans.py` keeps one job.
  - `_Declarations` and `_declarations` stay in `dispatch_registrations.py`, not
    `dispatch_object_keys.py`: nothing in `dispatch_object_keys.py` reads them (7B fix round;
    section 4 and the summary are corrected in place: `dispatch_object_keys` 82).
  - Texts the map did not list, fixed in their step: the two `file.py::name` mentions in
    `document.py` (7A; the same form in `scripts/probes/cp25_binder_rules.md` is a record,
    kept), `call_edges.py`'s `receiver_paths.wrapped` (written over two lines), D02's "in
    `request_requirements.py`" (the `_hyphenate` mirror), the comment over
    `_REQUEST_PARAM_CALL_KEYS` (reworded: it read its subject off a constant that moved
    elsewhere), the section banners of `path_prefix.py` (moved with their sections), and one
    guard anchor that also occurs in `shapes/made_by.py` (re-pointed by hand).
  - Line citations into the g7 files that pointed at other code (most moved with g7; three
    of the g6 map's numbers were off before it), now at the code they name (old line numbers written
    without backticks, so that no citation check reads them as claims): the g4 map's
    bean_conditions.py line 423, now `condition_routes.py:41` (7D); in 7E the g4 map's
    beans.py line 130, now `beans.py:128`; the g6 map's path_prefix.py lines 217 and 755, now
    `configured_prefix.py:35` and `path_prefix.py:186`, dispatch_registrations.py line 91, now
    `dispatch_registrations.py:92`, lines 159 and 519, now `dispatch_registrations.py:146,289`,
    and request_requirements.py line 39, now `request_requirements.py:34`; and
    value-reading-scenarios' test_bean_conditions.py line 2828, now
    `test_bean_conditions.py:2827`, and test_dispatch_registrations.py line 187, now
    `test_dispatch_registrations.py:183`.
  - The `*` list above marks 11 names; at the rename (f60f9700) 10 met an identifier of the
    same name: `_literal` (now `literal`) no longer does, so it lost only its `_`.
- **Renames: 63 crossing names, all renamed in steps 20-24 (10 of them not bare)** (ruling
  4C-names: the bare name is a local, parameter or definition in the defining or an
  importing module; a name another module already gives another object was not taken):
  dispatch_registrations 1; path_prefix 11; receiver_binding 16 (3: `function_of`,
  `stated_calls_of`, `site_rows_of`, as `shape_rows.rows_of` exists); bean_conditions 22 (4:
  `condition_expression_of`, as `schedules.expression_of` exists, `verdict_of`,
  `class_routes_of`, as `combinator.routes.routes_of` exists, `ancestors_of`);
  request_requirements 13 (3: `name_of`, `requirement_of`, `references_of`); beans none. No
  module had a public alias of a private name. Names only tests reach keep their `_`:
  `condition_evidence._holds`, `condition_routes._models`, `parameter_annotations._fallback`,
  `request_requirements._expression`, `configured_prefix._in_range`,
  `prefix_installers._ant_matches`, `prefix_installers._matches_a_package`,
  `prefix_installers._text`. A fresh AST scan at the last rename finds 0 private names a g7
  module defines that another `src` module imports.
