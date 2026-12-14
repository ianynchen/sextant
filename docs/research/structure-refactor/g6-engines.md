# Refactor map, group 6: five resolve engines

Files (all under `src/sextant/application/resolve/engines/`): `config_join.py`, `combinator.py`,
`scheduled_chain.py`, `single_call.py`, `annotation_driven.py`.

Method: every top-level definition was assigned to one job, and a script on the AST measured the
code lines of each group and the edges between groups (`loc.py`'s counting rule: blank lines,
comments and docstrings do not count). Estimates = code moved + the import lines each module
needs (counted by name, ruff wrapping assumed). Every edge list below is the measured one, and
none of the proposed module graphs has a cycle.

**Packaging follows g2 (`fluent`)**: each engine becomes a package `engines/<engine>/` with an
`__init__.py` that keeps the module docstring and re-exports ONLY the public entries callers use
today. Private names are never re-exported (a re-export makes a `monkeypatch` land on the package
and silently miss the code). The package stays inside `application/resolve/engines/`, so no
import contract changes. Private names that cross modules become public in ONE rename commit per
engine, after the moves (g2's rule), so each move commit stays a pure move.

---

## 0. Same job in several engines (shared code only where the code is already the same)

| what | where | identical? | proposal |
|---|---|---|---|
| `resolved_config` as `key -> {env: value}` | `config_join._config_values` 2253, `derived_resource._config` 693, `path_prefix._per_environment` 754 | yes, the same body (path_prefix only names a local) | NEW `application/resolve/agreed_config.py`: "Reads `resolved_config` as one value per key and environment." Holds `config_values`, `agreed` (~16 code). `format.py:61` imports the two PRIVATE config_join names today: point it here. |
| one value every environment agrees on | `config_join._agreed` 2269, `derived_resource._agreed` 705 | yes | the same module. **`path_prefix._agreed` 213 is NOT the same** (it drops `None` before it counts), so it stays. |
| the engine shape: `run(workspace, catalog)`, `_validate_matches(catalog)`, row builders, `gaps` | all five (and 7 other engines) | no: each body reads its own catalog block | no shared module. The same FILE pattern is used in each package instead: `engine.py` (run), `catalog_words.py` (catalog words and load-time refusals), job modules. |
| `_REQUIREMENT_KINDS = ("header","query","cookie","param")` | `combinator` 263, `config_join` 87 | same value | optional; not part of the split (two different catalog blocks; merging is a decision, not a move). |
| `_ANY_PATH = "/**"` | `combinator` 227, `config_join` 90 (`stitch/gateway._WILDCARD` too) | same value | optional, same reason. |
| `_rules_of` | `combinator` 702 vs `shapes/expansion._rules_of` 521 | no (name clash only) | leave. |
| annotation attribute read scalar-or-array | `single_call._attribute` 1796, `annotation_driven._destinations_of` 2456 | no (first value vs list) | leave. |

The shared-module step for `derived_resource` and `path_prefix` touches files outside this group;
the controller decides whether those two copies are replaced in the same commit or later.

---

## A. `config_join.py`

### A1. Size
- **1,630 code lines** (2,828 physical). No class over 30 lines.
- Largest functions (physical/code): `_derive_indexed` 1060-1197 (138/87), `_derive_bindings`
  338-453 (116/45), `_validate_wiring` 2539-2645 (107/93), `gaps` 2005-2102 (98/43),
  `_derive_channels` 1308-1403 (96/38), `_validate_connector` 2648-2738 (91/83).

### A2. Jobs
1. **Dispatch one catalog to its vocabularies** — `writes_only_the_channel_edge` 227-259,
   `derives_rows` 262-300, `run` 303-323, `_binding_source` 326-332, `gaps` 2005-2102;
   constants `_NO_KEY_TEMPLATE` 175-178, `_FED_BY` 224.
2. **Stamp media onto rows other engines minted** — `_stamp_media` 2206-2247 (19 code; stays
   with job 1, see finding).
3. **Shape one binding row** — `_protocol_of` 761-803, `_addressed` 806-827, `_row` 830-871.
4. **Read `resolved_config`** — `_config_values` 2253-2266, `_agreed` 2269-2283 (section 0).
5. **Bind bean methods by name suffix (`bean_name`)** — `_derive_bindings` 338-453, `_Candidate`
   456-467, `_candidates` 470-527, `_declared_names` 530-546, `_implemented_interfaces` 549-560,
   `_unselected` 572-614, `_suppressed_by_cardinality` 617-633, `_selected_entries` 636-696,
   `_rule_bindings` 699-724, `_request_shape` 733-758, `_bean_name_questions` 2105-2190;
   constants `_SELECTION_SEPARATOR` 153, `_COMPOSITION_SEPARATOR` 154, `_UNSELECTED_BINDING` 160,
   `_UNCHOSEN` 161-165, `_UNMAPPED_BINDER` 166-169.
6. **Derive routes declared wholly in configuration (`indexed`)** — `_Predicate` 877-887, `_Item`
   890-902, `_indexed_items` 905-941, `_predicates_of` 944-963, `_shortcut` 966-978, `_fields_of`
   981-1047, `_flattened_order` 1050-1057, `_derive_indexed` 1060-1197, `_Minted` 1200-1210,
   `_mint` 1213-1242, `_indexed_row` 1245-1256, `_indexed_questions` 1259-1289; constants
   `_ANY_PATH` 90, `_ENVIRONMENT_DIVERGENCE` 91.
7. **Find named channels (`annotation_value`, `injected`)** — `_Channel` 1295-1305,
   `_derive_channels` 1308-1403, `_channels` 1406-1480, `_injected_channels` 1483-1533,
   `_parameter_lists` 1536-1550, `channel_index` 1553-1559, `_channel_name` 1562-1599,
   `_annotation_arguments` 2193-2200; constant `_READ_BY` 223.
8. **Wire channels to broker connectors (`wiring`)** — `_Read` 1605-1619, `_ABSENT` 1622, `_Wired`
   1625-1647, `_derive_wired_channels` 1650-1679, `_wired` 1682-1749, `_configured` 1752-1776,
   `_destined` 1779-1819, `_attribute` 1822-1850, `_quoted` 1853-1862, `_disabled` 1865-1872,
   `_attaching` 1875-1884, `_boolean` 1887-1902, `_serves` 1905-1910, `_connector_named`
   1913-1919, `_unchosen` 1922-1935, `_unread_connector` 1938-1942, `_binder_question` 1945-1948,
   `_binder_row` 1951-1963, `_wired_questions` 1966-2002; constants 182-217 (`_SPELLINGS_DISAGREE`,
   `_UNKNOWN_CONNECTOR`, `_ONE_SIDED_CONNECTOR`, `_UNCHOSEN_CONNECTOR`, `_UNREAD_BESIDE`,
   `_EMPTY_DESTINATION`, `_EMPTY_CONNECTOR`, `_UNREAD_CONNECTOR`, `_NO_TABLED_CONNECTOR`,
   `_CONFIGURED_BY`, `_SOLE_IN_THE_SET`).
9. **Name the catalog's key words** — `_parallel` 727-730; constants `_ADDRESS` 71, `_MEDIA` 72,
   `_INDEXED` 80, `_GATHER_LIST` 82, `_GATHER_LIST_TAIL_FLAG` 83, `_GATHERS` 84, `_BINDING` 94,
   `_BEAN_NAME` 105, `_ANNOTATION_VALUE` 106, `_CHANNELS` 113, `_CONTAINER` 119, `_INJECTED` 125,
   `_DIRECTION_BY_TYPE` 126, `_WIRING` 131, `_CONNECTORS` 132, `_ATTRIBUTE` 133, `_SOLE_CONNECTOR`
   136, `_READ_BY_PROTOCOL` 140, `_EXACT` 142, `_IGNORING_CASE` 143, `_CHANNEL_DESTINATION` 158,
   `_BINDER_PROTOCOL` 159, `_NO_AGREED_VALUE` 179, `_UNSELECTED` 566, `_ALL` 567, `_SOLE` 568,
   `_UNSELECTED_VALUES` 569.
10. **Refuse a broken catalog at load** — `_validate_matches` 2289-2306, `_validate_indexed`
    2309-2376, `_closed_string` 2379-2384, `_validate_address` 2387-2469, `_validate_channel_rule`
    2472-2504, `_validate_injected_rule` 2507-2536, `_validate_wiring` 2539-2645,
    `_validate_connector` 2648-2738, `_validate_unselected` 2741-2757, `_validate_suffix_rule`
    2760-2784, `_validate_media` 2787-2813, `_closed` 2816-2828; constants `_SHORTCUT` 81,
    `_REQUIREMENT_KINDS` 87, `_BINDING_SOURCES` 107, `_ATTACH_RULES` 141, `_NAME_MATCHING` 144,
    `_FILLABLE` 146.

Finding: job 2 (`_stamp_media`) is a separate job by the module's own docstring, but at 19 code
lines it stays in `engine.py` beside the `run` that calls it.

### A3. Who calls whom (measured)
- engine(1,2) -> bindings(5), indexed(6), channels(7), wiring(8), catalog_words(10), rows(3),
  agreed_config(4), words(9).
- bindings, indexed, channels, wiring -> rows, agreed_config, words.
- wiring -> channels (`_Channel`, `_channels`).
- catalog_words -> words (`_parallel` and 22 constants).
- No cycle. No class holds state; per-call data is `config = _config_values(workspace)`, read
  once per `run`/`gaps` call and passed as an argument. A split keeps that.

### A4. Proposed modules (package `engines/config_join/`)

| module | job (one sentence) | names | est. code |
|---|---|---|---|
| `__init__.py` | Exposes the engine's entries. | re-exports `run`, `gaps`, `derives_rows`, `writes_only_the_channel_edge`, `channel_index` | ~6 |
| `engine.py` | Runs one catalog's vocabularies in order. | jobs 1, 2 | ~135 |
| `words.py` | Names the catalog's key words. | job 9 | ~30 |
| `catalog_words.py` | Refuses a broken catalog at load. | job 10 | ~480 |
| `rows.py` | Shapes one binding row. | job 3 | ~55 |
| `bindings.py` | Binds bean methods by name suffix. | job 5 | ~260 |
| `indexed.py` | Derives routes declared wholly in configuration. | job 6 | ~270 |
| `channels.py` | Finds the channel names a catalog's rules name. | job 7 | ~195 |
| `wiring.py` | Wires channels to broker connectors. | job 8 | ~340 |

Job 4 goes to `application/resolve/agreed_config.py` (section 0).
Largest: `catalog_words.py` ~480 (451 moved + imports). If `loc.py` measures it over 500 after
the move, take `_validate_wiring` and `_validate_connector` (176 code) to
`wiring_catalog_words.py`, with `_closed`/`_closed_string` moved into `words.py` first so the two
refusal modules do not import each other.

### A5. Import cycles
None in the proposal. Two traps it avoids: (a) the key words sit in `words.py`, not in
`engine.py` or `catalog_words.py`, because every job reads them and `engine.py` imports every
job; (b) `_parallel` is used by `bindings` and by the refusals, so it sits in `words.py`.

### A6. Risks
- **Private names crossing modules: 41** (43 minus `_config_values`, `_agreed`, which become
  `agreed_config.config_values`/`agreed`): 27 word constants, `_Channel`, `_channels`,
  `_channel_name`, `_row`, `_addressed`, `_protocol_of`, `_parallel`, the five `_derive_*`, the
  three `*_questions`, `_validate_matches`. Rename in one commit after the moves.
- **Source code importing private names:** `format.py:61` (`_agreed`, `_config_values`) ->
  `agreed_config`. Prose only: `open_questions.py:58` (`_candidates`), `configured_prefix.py:35`,
  `path_prefix.py:186`, `derived_resource.py:695,707`, `dependencies.py`, `shadow.py:114`.
- **Tests:** `test_config_join.py`, `test_channel_bindings.py` use `config_join.run`, `gaps`,
  `derives_rows`, `channel_index` only — all re-exported. No private test reach-in.
- **`scripts/guard_check.py`: 10 edits** (string paths, lines 7076-7272): `wiring` 6 (4 in
  `_wired`, `_destined`, `_wired_questions`), `bindings` 2 (`_derive_bindings` 428,
  `_unselected` 612), `channels` 1 (`_channels` 1460), `indexed` 1 (`_indexed_items` 931). None
  stays in `engine.py`. `test_guard_pins.py` fails fast on an edit left behind.
- **Docs:** `D02-catalog-schema.md` names `config_join._candidates` (-> `bindings`);
  `D01-graph-schema.md` names `config_join.gaps` (re-exported, still true);
  `docs/COVERAGE.md:2539` cites `config_join.py:528` and `shadow.py:114` cites
  `config_join.py:677-679` — both line citations break (the file becomes a package);
  `docs/open-issues.md` names `config_join._channel_name` (-> `channels`).
- `_field_types` (from `injected_client`) is a per-load builder: import it, never copy it.

### A7. Not a pure move
Nothing needed. Replacing the `derived_resource`/`path_prefix` reader copies with
`agreed_config` (section 0) deletes identical code; it is its own commit.

---

## B. `combinator.py`

### B1. Size
- **1,478 code lines** (2,780 physical; module docstring 180 lines). Largest class
  `_TreeContext` 423-517 (95 physical, a frozen dataclass of tables plus one per-run list).
- Largest functions: **`_validate_matches` 2277-2599 (323/250)**, `_context_of` 552-647
  (96/80), `_routes_of` 931-1014 (84/44), `_chained_constraints` 1609-1679 (71/41).

### B2. Jobs
1. **Turn every rooted tree's routes into rows** — `run` 290-337, `_shared` 2065-2078, `_row_of`
   2095-2116, `_fanned` 2119-2131, `_stash_rows` 2134-2154, `_path_of` 2157-2188, `_emitted`
   2191-2243, `_media_unioned` 2246-2274; constants `_REQUIREMENTS` 268, `_GROUPED_FIELDS`
   273-287.
2. **Hold the records the walk passes around** — `_Route` 340-377, `_Requirement` 380-396,
   `_Continuation` 399-420, `_TreeContext` 423-517, `_Scope` 520-549, `_merged` 1998-2056,
   `_union` 2059-2062, `_appended` 2081-2092; constants `_METHOD` 221, `_PATH` 222,
   `_IDENTITY_POISON` 223, `_ANY_PATH` 227, `_FOLLOW_ALL` 237, `_NO_VERB` 241, `_HELPER_DEPTH`
   246, `_ROUTING_DEPTH` 247.
3. **Decide which rule claims a call and where a chain starts** — `_context_of` 552-647,
   `_linked_bodies` 650-675, `_continuations_of` 678-695, `_by_owner_method` 698-699,
   `_rules_of` 702-706, `_matching_rule` 709-735, `_scope_of` 738-768, `_claimed` 771-790,
   `_extends_a_receiver` 793-817, `_matching_continuation` 820-834, `_is_root_candidate`
   837-879, `_is_statement_verb_or_prefix` 882-898, `_chain_head` 901-906, `_matching_entry`
   909-917, `_matching_body_entry` 920-928, `_falls_to_media` 1017-1027, `_declares_a_route`
   1051-1054, `_is_the_origin` 1442-1448, `_head_on_the_origin` 1487-1504,
   `_chain_head_on_the_origin` 1507-1519, `_receiver_argument_is_the_origin` 1522-1536,
   `_producing_site` 1985-1995; constant `_STATIC` 231.
4. **Walk a call's routes** — `_routes_of` 931-1014, `_carries_a_handler` 1030-1033,
   `_declared_routes` 1088-1121, `_nest_continuation_routes` 1124-1144, `_chained_routes`
   1147-1174, `_subtree_routes` 1177-1184, `_nested_routes` 1187-1239, `_verbs_disagree`
   1242-1248, `_body_routes` 1322-1366, `_walked` 1369-1381, `_helper_routes` 1384-1439,
   `_ask_routing_depth` 1451-1458, `_routing_depth_rows` 1461-1484, `_verb_routes` 1539-1569,
   `_terminal_routes` 1572-1606, `_served` 1682-1693, `_argument_routes` 1900-1914,
   `_handler_of` 1956-1982.
5. **Fold what a call contributes to a route** — `_is_pass_through` 1036-1038,
   `_requirement_constraint` 1041-1048, `_constraints_of` 1057-1085, `_prefix_constraints`
   1251-1279, `_requirement_of` 1282-1308, `_string_literal` 1311-1319, `_chained_constraints`
   1609-1679, `_verb_constraints` 1696-1752, `_verbs_at` 1755-1785, `_getter_value` 1788-1802,
   `_media_constraints` 1805-1843, `_media_value` 1846-1865, `_composed_constraints` 1868-1892,
   `_operand_constraints` 1895-1897, `_argument_constraints` 1917-1946, `_literal_path`
   1949-1953.
6. **Refuse a broken catalog at load** — `_validate_matches` 2277-2599, `_position_inside`
   2602-2610, `_validate_requirement` 2613-2630, `_validate_overloads` 2633-2705,
   `_validate_continuations` 2708-2780; constants `_PROTOCOLS` 257, `_REQUIREMENT_KINDS` 263,
   `_REQUIREMENT_LEVELS` 264.

### B3. Who calls whom (measured)
- engine(1) -> context(3), routes(4), catalog_words(6), model(2).
- routes(4) -> constraints(5), context(3), model(2). **Routes recurse into themselves**
  (`_routes_of` <-> `_chained_routes` <-> `_nested_routes` <-> `_body_routes` <-> `_walked` <->
  `_helper_routes`): this recursion stays inside one module.
- constraints(5) -> context(3), model(2). It never calls routes once the origin tests and
  `_falls_to_media` sit in context (that is why they were moved there: in the file's own
  order they read as part of the route walk, and placed there they made a routes<->constraints
  cycle).
- catalog_words(6) -> context (`_declares_a_route`), model (`_FOLLOW_ALL`, `_NO_VERB`).
- State: none module-level. Per run: `_TreeContext` (built once by `_context_of`, holds the
  per-run list `deep_chains` that `_ask_routing_depth` appends to and `_routing_depth_rows`
  reads). `_Scope` is per method (frozen). Both move as they are; the list keeps its per-run
  scope because only `run` builds a `_TreeContext`.

### B4. Proposed modules (package `engines/combinator/`)

| module | job | names | est. code |
|---|---|---|---|
| `__init__.py` | Exposes the engine's entry. | re-exports `run` | ~4 |
| `engine.py` | Turns every rooted tree's routes into rows. | job 1 | ~160 |
| `model.py` | Holds the records the walk passes around. | job 2 | ~120 |
| `context.py` | Decides which rule claims a call. | job 3 | ~300 |
| `routes.py` | Walks the routes one call declares. | job 4 | ~320 |
| `constraints.py` | Folds what one call contributes to a route. | job 5 | ~275 |
| `catalog_words.py` | Refuses a broken catalog at load. | job 6 | ~385 |

Largest: `catalog_words.py` ~385.

### B5. Import cycles
None after the placement in B3. The only cycle risk was routes <-> constraints, through
`_head_on_the_origin`, `_receiver_argument_is_the_origin`, `_falls_to_media`.

### B6. Risks
- **Private names crossing modules: 38** (all of `model`'s, 13 from `context`, 6 from
  `constraints`, `_routes_of`, `_routing_depth_rows`, `_validate_matches`). One rename commit.
- **Source code importing private names:** `dispatch_registrations.py:92` imports
  `combinator._handler_of` -> `combinator.routes.handler_of` (do NOT re-export it).
- **Tests:** no code reach-in (`combinator._Requirement`, `_routing_depth_rows` appear in prose
  only). `test_combinator_engine.py` uses `run` (re-exported).
- **`scripts/guard_check.py`: 18 edits on `_COMBINATOR`**: `routes` 6, `engine` 4 (`run` 304,
  `_row_of`, `_fanned`, `_emitted`), `context` 4 (`_matching_entry`, `_matching_body_entry`,
  `_head_on_the_origin`, `_receiver_argument_is_the_origin`), `constraints` 3 (`_verbs_at` x2,
  `_chained_constraints`), `model` 1 (`_merged`). One path constant per module.
- **Docs:** `D02` names `combinator._handler_of` (-> `routes`); `docs/COVERAGE.md` names
  `combinator._media_constraints` (-> `constraints`); **`docs/value-reading-scenarios.md:400,402`
  cite `combinator.py:620` and `:618-619`** (inside `_context_of` -> `context.py`). That file is
  read at the start of every session (CLAUDE.md), so fix the citations in the same commit.
  `docs/open-issues.md` names `combinator._fanned` (stays in `engine.py`).

### B7. Not a pure move
- `_validate_matches` is 250 code lines in one function. It fits (`catalog_words.py` ~385), so no
  extraction is needed for the file limit. Cutting it is a function-size question for the user.

---

## C. `scheduled_chain.py`

### C1. Size
- **1,267 code lines** (1,847 physical). Largest class `_Context` 327-350 (24 physical).
- Largest functions: `_entries_of` 438-545 (108/81), `_pairings` 791-886 (96/66), `entries`
  204-282 (79/60), `_refusal` 1036-1112 (77/56), `_validated` 1639-1713 (75/69).

### C2. Jobs
1. **Write the rows of every trigger chain** — `run` 196-201, `entries` 204-282.
2. **Hold the run context and the catalog's typed rules** — `TriggerEntry` 186-193, `_Method`
   285-290, `_Pairing` 293-301, `_KeyBuilder` 304-311, `_JobRules` 314-324, `_Context` 327-350,
   `_Schedule` 392-407; constants 142-183 (`_KINDS`, `_LITERAL_EXPRESSION`, `_DEFAULT_GROUP`,
   `_DEFAULT_SCHEDULE`, `_NAME`, `_GROUP`, `_SCHEDULE`, `_JOB_ROOT`, `_JOB_IDENTITY_STEP`,
   `_FOR_JOB`, `_JOB_KEY`, `_PAIRING`, `_ENTRY_METHOD`, `_SUPERTYPE_DISPATCH`, `_JOB_DETAIL`,
   `_JOB_NAME`, `_JOB_GROUP`, `_JOB_KEY_FIELD`, `_ARG`, `_VALUE`, `_CLASS`, `_ANY_PATH`,
   `_UNREAD_ENDS`, `_RESOLVED`, `_UNRESOLVED`, `_PARTIAL`, `_NARROWED`).
3. **Read the catalog's rules, refused when malformed** — `_walks` 353-389, `_validated`
   1639-1713, `_job_rules` 1716-1758, `_names` 1761-1763, `_slot` 1766-1769, `_list` 1772-1779,
   `_named_type` 1782-1785, `_method` 1788-1806, `_pairing` 1809-1827, `_key_builder` 1830-1847.
4. **Turn one chain end into rows** — `_Found` 410-435, `_entries_of` 438-545, `_refused`
   548-556, `_unread_triggers` 559-633, `_positions` 636-654, `_on_paths` 657-693, `_apart`
   696-757, `_varies_at` 760-768, `_weaker_schedule_word` 777-778, `_row_resolution` 781-788;
   constant `_SCHEDULE_STRENGTH` 774.
5. **Pair a trigger with its job as Quartz decides** — `_pairings` 791-886, `_Bound` 889-908,
   `_Refusal` 911-920, `_stored_by` 927-948, `_bound_of` 951-958, `_first_binder` 961-982,
   `_ran_before` 985-1000, `_for_job_binds` 1003-1033, `_refusal` 1036-1112, `_same_job`
   1115-1135, `_bound_name` 1138-1161, `_call_of` 1164-1166; constants `_ACCEPTED` 923,
   `_UNDECIDED` 924.
6. **Follow the walk from one argument to job chains and job keys** — `_trigger_paths`
   1169-1188, `_built_jobs` 1191-1217, `_injected_jobs` 1220-1256, `_built_keys` 1259-1294,
   `_job_class` 1297-1307, `_handler` 1310-1329, `_site_key` 1332-1333, `_key` 1336-1340, `_keys`
   1343-1350, `_key_at` 1353-1363, `_keys_at` 1366-1384, `_key_of` 1387-1394, `_position`
   1397-1406, `_constant` 1409-1420.
7. **Read the schedule handed to a trigger** — `_schedules` 1423-1483, `_text` 1486-1500,
   `_declared_kind` 1503-1518, `_is_literal_root` 1521-1531, `_literal` 1534-1548, `_expression`
   1551-1571, `_resolution_of` 1574-1577, `_source` 1580-1590, `_reading_calls` 1593-1617,
   `_effective` 1620-1625, `_call_facts` 1628-1636.

### C3. Who calls whom (measured; locals named `run`/`entries` in `_text`, `_list`,
`_unread_triggers` are not calls)
- engine(1) -> catalog_words(3), rows(4), jobs(6) (`_key`), model(2).
- rows(4) -> pairing(5) (`_pairings`, `_bound_name`), jobs(6), schedules(7), model.
- pairing(5) -> jobs(6), model. schedules(7) -> jobs(6), model. jobs(6) -> model.
- catalog_words(3) -> model.
- **Cycles in the file's own order, removed by the proposal:** `_Context`/`TriggerEntry` were
  read by every job and defined beside `entries` (engine <-> every job); `_built_jobs` and
  `_job_class` were read by the refusal and by the pairing (pairing <-> refusal). Putting the
  records in `model.py` and the walk readers in `jobs.py` breaks both.
- State: none module-level. `_Context` is frozen, built once per `entries` call, holds the
  `ValueIndex` from `cached_value_index` (per-workspace cache in `values.py`) and the
  `jobs_by_key` map set by `replace`. `workspace.once(call_site_index | declared_parameters_of |
  supertypes_of)` keys on the builder function, which lives elsewhere, so the memo scope does
  not change.

### C4. Proposed modules (package `engines/scheduled_chain/`)

| module | job | names | est. code |
|---|---|---|---|
| `__init__.py` | Exposes the engine's entries. | re-exports `run`, `entries` | ~4 |
| `engine.py` | Writes the rows of every trigger chain. | job 1 | ~90 |
| `model.py` | Holds the run context and the catalog's typed rules. | job 2 | ~100 |
| `catalog_words.py` | Reads the catalog's rules, refused when malformed. | job 3 | ~235 |
| `rows.py` | Turns one chain end into rows. | job 4 | ~315 |
| `pairing.py` | Pairs a trigger with its job as Quartz decides. | job 5 | ~265 |
| `jobs.py` | Follows the walk from one argument to job identities. | job 6 | ~195 |
| `schedules.py` | Reads the schedule handed to a trigger. | job 7 | ~175 |

Largest: `rows.py` ~315.

### C5. Import cycles
None (C3). `_Context`'s field annotation `"_Schedule"` is a string; both names are in
`model.py`, so it still resolves.

### C6. Risks
- **Private names crossing modules: 54** (all 27 constants and 7 records in `model`, plus
  `_walks`, `_validated`, `_job_rules`, `_entries_of`, `_unread_triggers`, `_pairings`,
  `_bound_name`, `_expression`, `_schedules`, `_source`, 9 from `jobs`). One rename commit.
- **Tests:** `test_scheduled_chain.py` uses `scheduled_chain.entries` only (re-exported); its
  `monkeypatch` targets `values.PATH_CAP`, not this file.
- **`scripts/guard_check.py`: 37 edits** (`_SCHEDULED_CHAIN` 20 + string paths 17) — the most
  in this group: `rows` 14, `pairing` 13, `schedules` 4, `jobs` 4, `model` 2 (both on
  `_UNREAD_ENDS` 178). None stays in `engine.py`. Do them with a path constant per module.
- **Docs:** `D02` mentions the style only; `docs/COVERAGE.md` and
  `docs/java-kotlin-delivery-list.md` name `scheduled_chain.py` (file -> package).

### C7. Not a pure move
Nothing.

---

## D. `single_call.py`

### D1. Size
- **1,201 code lines** (2,428 physical). No class over 20 lines.
- **`run` 298-1212: 915 physical / 405 code lines, ONE function.** Its main loop 508-1204 is
  697 physical lines. Next: `_validate_methods` 1431-1655 (225/157), `_lambda_arguments`
  182-281 (100/44), `_sent_to` 1215-1308 (94/63).

### D2. Jobs
1. **Derive one row per matching call site** — `run` 298-1212; constants `_REDACTOR` 96,
   `_CONCAT` 102, `_FIELD` 107, `_UNRESOLVED` 108, `_MERGE` 111.
2. **Read the catalog's rows, refused when malformed** — `_refuse_options_rung` 1317-1330,
   `_validate_client_rows` 1333-1356, `_matching_method` 1359-1428, `_validate_methods`
   1431-1655, `_default_address` 1879-1900, `_address_separator` 1903-1936,
   `_validate_identity` 1976-2043, `_channel_via_entries` 2192-2201, `_channel_via_forms`
   2204-2216, `_validate_record_wrappers` 2219-2250; constants `_DIRECTIONS` 113, `_IDENTITY`
   117, `_IDENTITY_REQUIRED` 123, `_IDENTITY_OPTIONAL` 124, `_IDENTITY_FORMATS` 130,
   `_DEFAULT_ADDRESS` 133, `_DEFAULT_ADDRESS_KEYS` 134, `_ADDRESS_ARG_2` 145, `_LAMBDA_ARG` 149,
   `_LAMBDA_STEPS` 150, `_ADDRESS_PARTS` 156, `_METHOD_CASE` 164, `_METHOD_CASES` 165,
   `_ADDRESS_SEPARATOR` 284, `_DESCRIPTOR` 295.
3. **Read the arguments a call writes** — `_lambda_arguments` 182-281, `_wrappers_of`
   2046-2096, `_conforms` 2099-2128, `_written_slot` 2131-2143, `_producer_conforms` 2146-2189,
   `_record_arguments` 2253-2321, `_verb_from_answer` 2353-2365, `_cased` 2368-2370, `_verb_of`
   2373-2394, `_first_written_reference` 2397-2403, `_first_written` 2406-2408, `_body_of`
   2411-2428.
4. **Decide where a matched call sends its payload** — `_channel_declared` 168-179, `_sent_to`
   1215-1308, `_given` 1311-1314, `_IdentityFacts` 1658-1674, `_identity_facts` 1677-1690,
   `_argument_type_identity` 1693-1778, `_composed` 1781-1793, `_attribute` 1796-1805,
   `_declaring_type` 1808-1812, `_configured_addresses` 1815-1876, `_paired_destination`
   1939-1973, `_inexact_but_whole` 2324-2333, `_is_narrowed` 2336-2338, `_narrowed_if`
   2341-2350; constant `_REQUEST_URL` 159.

### D3. Who calls whom (measured)
- engine(1) -> catalog_words(2), arguments(3), destination(4) (34 names in all).
- arguments(3), destination(4) -> catalog_words(2) (word constants only).
- No helper calls `run`; no cycle.
- State inside `run` (per run, all locals): ~30 hoisted tables read by the loop (`owners`,
  `methods`, `client_base`, `identity_facts`, `configured_addresses`, `default_address`,
  `address_separator`, `record_wrapper_args`, `carrier_rules`, `field_sources`, `bound_owner`,
  `unowned_paths`, `branched_paths`, the call-site index views); accumulators `rows`,
  `metadata`, `seen`; and the **lazy memo `values`** (the `ValueIndex`, built on the first
  `channel_via` or client-base row that needs it and assigned in two loop segments, 776/893
  and 1031). A pure move leaves all of it inside `run`.

### D4. Proposed modules (package `engines/single_call/`)

| module | job | names | est. code |
|---|---|---|---|
| `__init__.py` | Exposes the engine's entry. | re-exports `run` | ~4 |
| `engine.py` | Derives one row per matching call site. | job 1 | ~490 |
| `catalog_words.py` | Reads the catalog's rows, refused when malformed. | job 2 | ~340 |
| `arguments.py` | Reads the arguments a call writes. | job 3 | ~210 |
| `destination.py` | Decides where a matched call sends its payload. | job 4 | ~225 |

Largest: `engine.py` ~490 (405 for `run` + ~84 import lines: it imports 34 sibling names and
~40 outside names). That is at the 500 target. D7 brings it to ~250.

### D5. Import cycles
None. The word constants live in `catalog_words.py`, which imports no sibling.

### D6. Risks
- **Private names crossing modules: 34** (7 word constants, 27 functions). One rename commit.
- **`monkeypatch` in `test_call_engines.py` — must be retargeted, or the patch misses:**
  - 360-366: `client_base_of`, `_refuse_options_rung`, `_validate_client_rows`, `_sent_to`,
    `_inexact_but_whole` on `sc_engine` (the module). `run` looks all five up in its own
    namespace, so the target becomes `single_call.engine` (each name is bound there by its
    `from ... import`). After the rename commit, use the new public names.
  - 11284: `_IDENTITY_FORMATS` — read by `_validate_identity`, so the target becomes
    `single_call.catalog_words`. If left on the package, the patch does nothing and the
    catalog is refused at load: the test fails loudly, not silently.
- **Direct test reach-ins:** `test_call_engines.py:14800-14842` (`sc_engine._inexact_but_whole`,
  `sc_engine._sent_to` -> `destination`; `sc_engine.CLIENT_IS_RECEIVER` is a re-import from
  `shapes/client_base.py`: name it from there); `test_python_pubsub.py:578`
  (`_written_slot` -> `arguments`); `tests/architecture/test_type_conformance_is_decidable.py:229`
  (`_conforms` -> `arguments`); `scripts/probes/cp34_producer_record_ctors/sweep.py` names
  `_record_arguments` (prose).
- **Source prose:** `shapes/chains.py:604,2038,2901` name `single_call._validate_methods` /
  `_matching_method`.
- **`scripts/guard_check.py`: 14 edits** (`_SINGLE_CALL` 13 + one string path 3156):
  `engine` 5 (all inside `run`: 478, 496, 512, 920, 1187), `destination` 4 (`_sent_to` x3,
  `_narrowed_if`), `catalog_words` 3, `arguments` 2 (`_lambda_arguments`).
- **Docs:** `docs/performance.md` names `single_call.run` (re-exported, still true);
  `docs/suggestions.md` names the file.

### D7. Not a pure move (recommended, needs approval)
- **Cut `run` into a per-run core.** `_SingleCallRun` keeps the per-run state: the hoisted
  tables, the lazy `values` memo, and `rows`/`metadata`/`seen`. Interface (6 methods):
  `__init__(workspace, catalog)` (the refusals and hoisting now at 311-507), `value_index()`
  (the lazy memo, one place instead of three assignments), `matched(position)` (509-540 + the
  argument reads 541-680, returning a frozen `_Matched` record of the ~10 locals the later
  segments read), `destinations(matched)` (681-982, the four address forms),
  `mint(matched, destinations)` (983-1204), `flush()` (1206-1212). The four forms of
  `destinations` can be collaborator functions in `destination.py` that take the core.
  Result: `engine.py` ~250, `destination.py` ~450.
- Behaviour-preserving, but an extraction, not a move: re-indents the loop, so **all 5 guard
  anchors inside `run` must be rewritten**, and the AST compare cannot check it. Check it with
  the suite, `guard_check.py`, and `field_check.py` (field pins).

---

## E. `annotation_driven.py`

### E1. Size
- **1,113 code lines** (2,581 physical). Largest class `_DirectionFlip` 1312-1333.
- Largest functions: `params_for` 303-534 (232/74), `_validate_naming` 1559-1786 (228/123),
  `_synthetic_annotations` 2122-2252 (131/41), `_unresolvable_framework_questions` 630-737
  (108/63). Lines 760-860 are one comment block (the `_PATH_FALLBACKS` rationale); it moves
  with `_PATH_FALLBACKS`.

### E2. Jobs
1. **Derive annotation-driven rows through `derive_endpoints.sql`** — `run` 35-44, `stage`
   47-72, `insert` 75-95, `_derives` 296-300, `params_for` 303-534, `_class_level` 910-935,
   `_declared_on` 1204-1220; constants `_CLASS_LEVEL` 904, `_PREFIX` 905, `_SIBLING` 906,
   `_CLASS_LEVEL_VALUES` 907, `_DECLARED_ON` 1201.
2. **Derive a listener's reply rows** — `_derive_replies` 2369-2453, `_destinations_of`
   2456-2469, `_reply_row` 2472-2513 (called only by `insert`; kept with job 1).
3. **Read dispatch registrations** — `registrations` 105-193, `_named_classes` 196-212,
   `_annotation_names` 215-229, `generic_parameter` 232-243, `_parameter_key` 246-258,
   `_annotated_parameter` 261-268, `_erased_type` 271-275, `_payload_type` 278-293; constant
   `_PAYLOAD_TYPE` 102.
4. **Ask the corroboration questions** — `gaps` 565-627, `_unresolvable_framework_questions`
   630-737, `_corroboration` 740-759; constants `_HANDLER_PROTOCOL` 542,
   `_UNRESOLVABLE_FRAMEWORK` 543-547, `_CORROBORATES` 548, `_CLASS_ANNOTATIONS` 549,
   `_UNCORROBORATED` 556-562.
5. **Evaluate `resolves.direction`** — `_locally_implemented` 1231-1254, `_superinterfaces`
   1257-1267, `_with_superinterfaces` 1270-1283, `_DirectionFlip` 1312-1333, `_direction_flip`
   1336-1348, `_direction_rule` 1351-1389, `_resolved_direction` 1392-1410,
   `_condition_annotations` 1413-1441, `_served_owners` 1444-1535, `_methods_by_bare_type`
   1538-1556; constants `_IMPLEMENTS_NOTHING` 1228, `_RESOLVES` 1291, `_DIRECTION_CONDITIONS`
   1307, `_WHEN, _THEN` 1309.
6. **Read the catalog's `mapping` and `metadata_from` blocks, refused when malformed** —
   `_mapping_annotation` 938-972, `_entry_fallback` 975-980, `_sibling_sources` 983-1043,
   `_type_media_sources` 1046-1069, `_validate_naming` 1559-1786, `metadata_from` 1789-1811,
   `_validate_metadata_from` 1814-1860, `_metadata_entry` 1869-1907, `_validate_unless`
   1919-1941, `_validate_entry_fallback` 1944-1961, `_validate_fallback_prefix_attr` 1964-2025,
   `_validate_fallback_scope_separator` 2028-2075, `_validate_container` 2078-2094,
   `_unless_attribute` 2097-2099, `_unless_equals` 2102-2119; constants `_SCOPED_FALLBACK` 860,
   `_FALLBACK_SCOPE_SEPARATOR` 861, `_PATH_FALLBACKS` 863-871, `_PREFIXED_FALLBACK` 884,
   `_FALLBACK_PREFIX_ATTR` 885, `_SIBLING_KEYS` 1077, `_CONTAINER` 1089, `_QUALIFIER_FORMATS`
   1099, `_NAMESPACE_DEFAULTS` 1124, `_MEMBER_RULES` 1158, `_INHERIT_SIBLINGS` 1178,
   `_INHERIT_UNOVERRIDDEN` 1187, `_UNLESS_KEYS` 1193, `_ANNOTATION_ARGS` 1866,
   `_METADATA_FROM_KEYS` 1916.
7. **Compose the annotation uses a catalog matched** — `_synthetic_annotations` 2122-2252,
   `_inherited_sibling_fqns` 2255-2274, `_containers` 2277-2291, `_annotation_rows` 2294-2306,
   `_type_hierarchy` 2309-2317, `_implementation_rows` 2320-2326, `_superclass_rows` 2329-2344,
   `_method_declaration_rows` 2347-2366, `effective_annotation_uses` 2516-2581.

### E3. Who calls whom (measured)
- engine(1,2) -> catalog_words(6), direction(5), corroboration(4), effective_uses(7).
- registrations(3) -> effective_uses(7) (`effective_annotation_uses`).
- effective_uses(7) -> catalog_words(6) (`_mapping_annotation`, `_CONTAINER`).
- catalog_words(6) -> direction(5) (`_direction_rule`, read by `_validate_metadata_from`).
- **Cycles in the file's own order, removed by the proposal:** `_mapping_annotation` and
  `_sibling_sources` sat between `params_for` and the refusals, and both `params_for` and the
  refusals and `_synthetic_annotations` read them (params <-> refusals, params <-> synthetic).
  They go to `catalog_words.py`, with the key words.
- State: none module-level; `stage` builds its tables once per batch, and
  `effective_annotation_uses` recomputes per catalog on purpose (its docstring, 2533).

### E4. Proposed modules (package `engines/annotation_driven/`)

| module | job | names | est. code |
|---|---|---|---|
| `__init__.py` | Exposes the engine's entries. | re-exports `run`, `stage`, `insert`, `gaps`, `registrations`, `generic_parameter`, `metadata_from`, `effective_annotation_uses` (public today, used by 7 outside modules) | ~10 |
| `engine.py` | Derives annotation-driven rows. | jobs 1, 2 | ~205 |
| `catalog_words.py` | Reads the catalog's annotation blocks, refused when malformed. | job 6 | ~370 |
| `registrations.py` | Reads dispatch registrations. | job 3 | ~135 |
| `corroboration.py` | Asks the corroboration questions. | job 4 | ~140 |
| `direction.py` | Evaluates `resolves.direction`. | job 5 | ~175 |
| `effective_uses.py` | Composes the annotation uses a catalog matched. | job 7 | ~150 |

Largest: `catalog_words.py` ~370.

### E5. Import cycles
None (E3). Outside: `annotation_driven` imports `beans`, `effective_annotations`,
`dependencies`; none of those imports `annotation_driven` (checked: `bean_injection.py:50`,
`effective_annotations.py`, `conditions.py:6` name it in prose only).

### E6. Risks
- **Private names crossing modules: 14** (`_CONTAINER`, `_FALLBACK_PREFIX_ATTR`,
  `_FALLBACK_SCOPE_SEPARATOR`, `_NAMESPACE_DEFAULTS`, `_PATH_FALLBACKS`, `_corroboration`,
  `_direction_flip`, `_direction_rule`, `_locally_implemented`, `_mapping_annotation`,
  `_sibling_sources`, `_synthetic_annotations`, `_type_media_sources`, `_validate_naming`).
- **Callers by module attribute** (work through the re-exports; retarget later if the
  controller prefers no re-exports): `endpoints.py` (`run`, `stage`, `insert`),
  `dispatch_registrations.py:146,289` (`registrations`, `generic_parameter`),
  `service_identity.py:62` (`gaps`), `endpoint_attributes.py:59`
  (`effective_annotation_uses`, `metadata_from`), `routing_conflicts.py:60`,
  `request_requirements.py:34` (`effective_annotation_uses`).
- **Tests:** `test_effective_annotations.py:23` imports `_inherited_sibling_fqns` ->
  `effective_uses`. Others use public names (`test_beans.py`, `test_endpoints.py`,
  `test_supertype_derived.py`, `test_pipeline.py`).
- **`scripts/guard_check.py`: 13 edits on `_ANNOTATION_DRIVEN`**: `registrations` 11,
  `engine` 1 (`params_for` 344), `direction` 1 (`_served_owners` 1513).
- **Docs:** `D02` names `annotation_driven.py::_validate_naming` (2x, -> `catalog_words`),
  `_inherited_sibling_fqns` (-> `effective_uses`), `annotation_driven.generic_parameter`,
  `annotation_driven.registrations` (still true through the re-export);
  `docs/open-issues.md` names `annotation_driven._method_declaration_rows`.

### E7. Not a pure move
Nothing. (`params_for` 232 physical and `_validate_naming` 228 physical are large functions,
but both fit their modules.)

---

## F. Summary and order

**Proposed modules: 37** (config_join 9, combinator 7, scheduled_chain 8, single_call 5,
annotation_driven 7, incl. 5 `__init__.py`; plus `resolve/agreed_config.py`).
Largest: `single_call/engine.py` ~490 code lines after pure moves (~250 after D7);
`config_join/catalog_words.py` ~480 is next. Every other module is under 400.

Totals: 181 private names cross modules (renamed in one commit per engine); 92 guard edits
change path (82 leave their file's facade; 10 stay in `engine.py`).

**Order** (one commit per step; `ruff`, `lint-imports`, the type check, `pytest`,
`guard_check.py` for the moved guards, and the AST compare pass after each; `field_check.py`
at the end of each engine):
0. `resolve/agreed_config.py`: move `_config_values`, `_agreed` out of `config_join`; point
   `format.py` at it. (Optional separate commit: replace the identical copies in
   `derived_resource` and the reader in `path_prefix`.)
1. `annotation_driven` (fewest crossing names): `git mv` to `annotation_driven/engine.py` +
   `__init__.py`; point `_ANNOTATION_DRIVEN` and the test reach-in at it. Then leaves first:
   `direction.py`, `catalog_words.py`, `effective_uses.py`, `registrations.py`,
   `corroboration.py`. Then the rename commit.
2. `single_call`: `git mv` + `__init__`; retarget the 6 `monkeypatch` targets and 3 reach-ins
   to `single_call.engine`. Then `catalog_words.py` (retarget `_IDENTITY_FORMATS` here),
   `arguments.py`, `destination.py`. Rename commit. D7 only with approval, as its own commit.
3. `combinator`: `git mv` + `__init__`; `model.py`, `context.py`, `constraints.py`,
   `routes.py` (retarget `dispatch_registrations` to `routes`), `catalog_words.py`. Fix the
   `value-reading-scenarios.md` citations here. Rename commit.
4. `config_join`: `git mv` + `__init__`; `words.py`, `rows.py`, `catalog_words.py`,
   `bindings.py`, `indexed.py`, `channels.py`, `wiring.py`. Fix the `COVERAGE.md:2539` and
   `shadow.py:114` citations. Rename commit.
5. `scheduled_chain` (most guard edits, 37): `git mv` + `__init__`; `model.py`,
   `catalog_words.py`, `jobs.py`, `schedules.py`, `pairing.py`, `rows.py`. Rename commit.

Not checked: the import-line estimates are counted, not formatted by ruff (error about ±10
lines per module); `docs/superpowers/` records were not searched (history, per
`test_source_citations.py`).

---

## G. As built (2026-12-11)

- **Modules: 39, not 37** (with the five `__init__.py`, and `resolve/agreed_config.py`).
  `single_call` has 6 modules and `__init__.py`, not 4: D7 added `tables.py` and
  `context.py` (below). The other engines have the modules of A4, B4, C4 and E4, with the
  names and jobs the map gives:
  - `annotation_driven/`: `engine.py`, `catalog_words.py`, `direction.py`,
    `effective_uses.py`, `corroboration.py`, `registrations.py`;
  - `single_call/`: `engine.py`, `tables.py`, `context.py`, `catalog_words.py`,
    `arguments.py`, `destination.py`;
  - `combinator/`: `engine.py`, `model.py`, `context.py`, `constraints.py`, `routes.py`,
    `catalog_words.py`;
  - `config_join/`: `engine.py`, `words.py`, `rows.py`, `catalog_words.py`, `bindings.py`,
    `indexed.py`, `channels.py`, `wiring.py`;
  - `scheduled_chain/`: `engine.py`, `model.py`, `catalog_words.py`, `jobs.py`,
    `schedules.py`, `pairing.py`, `rows.py`.
  Largest module: `config_join/catalog_words.py` 478 code lines; no module is over 500 and
  no file of the five packages is in `test_file_size.py`.
- **`resolve/agreed_config.py`** holds `config_values` and `agreed_value_of`, not
  `agreed`: `agreed` is a local in the functions that call it (`config_join.wiring._attribute`,
  `derived_resource._base_path`). `config_join`, `derived_resource` and
  `format.py` import them; `derived_resource`'s two copies are deleted (proved identical
  first). `path_prefix.py` keeps its own `_per_environment` and `_agreed`: its `_agreed`
  drops `None` before it counts (section 0).
- **D7 (`single_call.run`) as built**, with these deviations from D7's text:
  - the refusals and the hoisting are their own module `tables.py` (`start_run`, which
    returns the core): in `engine.py` they would put it at 526 code lines, over the 500 it
    had left;
  - the steps (`_matched`, `destinations_of` and its four forms, `_mint`, `_write_rows`)
    are functions that take the core `context.SingleCallRun`, not its methods: the core is
    in `context.py`, which `destination.py` imports, so methods that call `destination`
    would make an import cycle; `flush()` is the last lines of `run`;
  - a second record, `context.Destinations` (the four address forms return one value),
    beside the `Matched` record D7 names.
  `run` is 10 code lines; no function D7 wrote is over 100.
- **Renames: 180 names, 15 under another name** (ruling 4C-names: the bare name is a local,
  parameter or definition in the defining or an importing module):
  - step 0: 2 (`agreed_value_of`);
  - `annotation_driven`: 14, none;
  - `single_call`: 29 (34 before D7), 4: `address_separator_of`, `default_address_of`,
    `configured_addresses_of`, `identity_facts_of`;
  - `combinator`: 39, 1: `merged_route`;
  - `config_join`: 41, 1: `binding_row`;
  - `scheduled_chain`: 55 (C6 counted 54: it counted `TriggerEntry`, public already, and
    9 from `jobs`, where 11 cross, and missed `_Refusal`), 8: `handler_of`,
    `job_class_of`, `captured_key`, `captured_keys` (`key_of` is `_key_of`'s new name),
    `position_of`, `pairings_of`, `expression_of`, `source_of`.
  Functions with their module's name: `annotation_driven.registrations.registrations`,
  `config_join.channels.channels`, `scheduled_chain.schedules.schedules`; no `monkeypatch`
  passes through them.
- **Guards:** `scheduled_chain`'s 37 Edits name a path constant per module
  (`_SCHEDULED_CHAIN_MODEL`, `_JOBS`, `_SCHEDULES`, `_PAIRING`, `_ROWS`), as C6 says; the
  other engines' moved Edits name their module as a string, as `repoint_guards.py` writes
  them.
