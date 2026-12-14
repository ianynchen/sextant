# G5 split map: `application/resolve/shapes/` (chains, mounts, client_base, arguments, expansion, model_fields)

All paths below are under `src/sextant/application/resolve/shapes/`. "Code" = code lines (loc.py rule).
Estimates = moved code lines + an import block estimate. Line numbers are those of HEAD `b2c334ea`.

## Summary

| File now | Code | Proposed files (est. code) |
|---|---|---|
| chains.py | 2059 | chain_words 70, chain_match 40, chain_capture_rules 265, chain_entries 350, chain_context 75, chain_captures 255, chain_joins 235, chain_forks 125, **chain_walk 425**, chains 375 |
| mounts.py | 1459 | mount_rules 345, mount_places 80, mount_questions 60, router_identity 120, mount_prefixes 215, mount_holds 230, mount_nesting 75, mount_lists 155, mounts 360 |
| client_base.py | 963 | client_base_key 255, url_join 190, client_options 245, client_base 305 |
| arguments.py | 917 | call_urls 135, call_facts 260, field_ladder 125, payload_rooting 220, arguments 215 |
| expansion.py | 771 | shape_rules 75, shape_fields 185, shape_rows 225, expansion 310 |
| model_fields.py | 717 | model_naming 150, model_class_facts 150, model_config 115, model_output 105, model_fields 270 |

31 new modules; 6 files keep their names. Every file ≤ 425 code lines. Every new import graph below is acyclic
(checked with an AST pass over the proposed grouping: no edge goes from a lower module to a higher one).

---

## 1. chains.py

**Size:** 2059 code (3795 physical). Largest: `chain_ends` 281 physical, `_joined_through_values` 143,
`_walk_back` 105, `_ChainContext` 104, `_forked` 93, `_walk` 91.

**Recursive core (measured, Tarjan SCC over the file):** `_walk`, `_fold_or_fork`, `_forked`, `_apply`, `_parts_of`,
`_configured_for`, `_continue`, `_fold_site`, `_fold_bean_captures`, `_bean_chain_capture` call one another
(314 code). They must stay in ONE module; every other function is a leaf below them or a caller above them.

**Jobs** (one line each; names with physical line ranges):
- **Words a chain's captures are spelled in** (65): `_capture_reference` 3791-3795, `_is_verb_list` 3658-3660,
  `_arg_index` 3786-3788, `_reads_an_argument` 3771-3783, `_valid_bean_via` 2407-2415, `_valid_verb_list` 3701-3711,
  `respell_verb` 3694-3698; constants 127-276: `_ARGUMENT_FIELDS`, `_HANDLER_NONE`, `_BEAN_VIA`,
  `_CHANNEL_NAME_FIELDS`, `_POISONED`, `_DIRECTION`, `_COMPOSE`, `_CONTINUE`, `NARROWED_BY`, `HANDLER_THROUGH`,
  `CLASS_PATH`, `_READS_LINK`, `_LINK_SENDER`, `_COLLECTED`, `_EXECUTED_BY`, `_FOLDS`, `_TRAIL`, `_UNPROVEN`,
  `_WIDTH`, `_RULE_9`, `_COLLECTED_PART`, `_ARG_REFERENCE`, `_WHEN_KEYS`, `_UNRESOLVED_ARGUMENT`, `_VERB_LIST_KEYS`,
  `_REFERENCE_KEYS`, `_VERB_CASES`, `VERBS_TO_READ`.
- **Site matching** (33): `_matching_root` 2020-2032, `_same_overload` 2035-2047, `_matching_step` 2231-2251,
  `_site_key` 3371-3373, `_chain_key` 3398-3405.
- **Capture-word checks at load** (247): `_validate_captures` 2306-2393, `_valid_when` 2396-2404,
  `_validated_compose` 2418-2443, `_validated_method_annotation` 2446-2467, `_merged_captures` 2749-2763,
  `_VIA_KEYS` 2746, `_with_narrowing` 2766-2815, `class_field` 2818-2822, `_with_class_path` 2825-2859,
  `HandlerClass` 2862-2870, `_with_handler_through` 2873-2895, `_validate_channel_via_entries` 2898-2945,
  `_channel_via_entries` 2948-2957, `_channel_via_forms` 2960-2973.
- **Entry checks at load (roots, steps, terminals)** (331): `_declared_entries` 589-674, `_with_heirs` 677-682,
  `_resolves_beans` 685-693, `_ROOT_ONLY_WORDS` 710, `_root_entry` 713-789, `_root_method` 792-803,
  `_JoinFilter` 806-823, `_validated_descriptor` 2050-2068, `_validated_repeats` 2071-2100,
  `_validated_collects` 2103-2125, `_validated_receiver_arg` 2128-2143, `_validated_returns_receiver` 2146-2158,
  `_validate_steps` 2254-2291, `_overlapping_owners` 2294-2295, `_distinct_overloads` 2298-2303,
  `_undeclared_steps` 2676-2701, `_validate_poisons` 2704-2740, `_terminal_index` 2976-3044,
  `_validated_continuation` 3047-3074, `_method_names` 3077-3089.
- **Walk records** (53): `ChainEnd` 279-303, `_ChainContext` 826-930, `_method_symbols` 696-702 (the
  `Workspace.once` fold the context's `method_symbols` field holds).
- **Capture folding (forward and before the root)** (227): `_fold` 1989-1998, `_accumulate` 2001-2005,
  `_appended` 2008-2017, `_step_captures` 3408-3462, `_fold_lambda_captures` 3465-3508, `_captures_of_body` 3511-3548,
  `_step_collects` 3551-3586, `_held_values` 3589-3612, `_resolve_captures` 3615-3655, `_listed_verbs` 3663-3691,
  `_captured_at` 3714-3741, `_own_method` 3744-3768, `_method_annotation_capture` 2470-2483,
  `_prefix_captures` 933-1019, `_configured_before` 1022-1043, `_root_captures` 1046-1064.
- **Executing and continuing joins** (215): `_hold_executing_call` 1857-1873, `_continuations` 1876-1898,
  `_reaches_terminal` 1917-1925, `_declared_use` 1541-1556, `_has_execute_join` 3092-3112, `_end_consumers` 3115-3122,
  `_executing_calls` 3125-3143, `_executed_unread` 3146-3158, `_handed_before_use` 3161-3187,
  `_joined_through_values` 3190-3332, `_read_in` 3335-3363, `_joins` 3366-3368, `_consumers` 3376-3395.
- **Rule 9 (fold or fork) leaves** (106): `_Outcomes` 1489, `_handed` 1492-1527, `_in_order` 1530-1538,
  `_gathered_site` 1559-1567, `_acts` 1570-1577, `_read_through` 1624-1652, `_unread` 1655-1658,
  `_unsure` 1773-1778, `_counts` 1781-1807, `_without_rule_9` 1810-1812, `_configures` 2161-2169.
- **Forward walk (the recursive core plus the bean hop)** (389): `_mark_reached` 1261-1266, `_walk` 1269-1359,
  `_sends` 1362-1408, `_fold_or_fork` 1411-1484, `_apply` 1580-1621, `_forked` 1661-1753, `_parts_of` 1756-1770,
  `_configured_for` 1815-1854, `_continue` 1901-1914, `_fold_site` 1928-1986, `_fold_bean_captures` 2486-2523,
  `_BEAN_REASONS` 2530, `_unresolved_bean` 2533-2537, `_bean_reference` 2540-2574, `_bean_chain_capture` 2577-2625,
  `_literal_of` 2628-2673.
- **Run entry: one catalog over one module** (321): `chain_ends` 306-586, `_RootlessWalk` 1067-1078,
  `_rootless_walk` 1081-1138, `_walk_back` 1141-1245, `_UNREAD_WALKS` 1251, `_site_at` 1254-1258,
  `configuring_calls` 2172-2195, `_void_calls` 2198-2207, `_receiver_of` 2210-2228.

No rest: every top-level name has a job.

**Who calls whom** (arrow = imports from; layers low to high):
`chain_words` ← `chain_match` (none) ← `chain_capture_rules` (words) ← `chain_entries` (words, capture_rules)
← `chain_context` (entries: `_JoinFilter`) ← `chain_captures` (words, match, context) / `chain_joins` (words, match,
entries, context) ← `chain_forks` (words, match, context, captures, joins) ← `chain_walk` (all below) ← `chains`
(all). In the file today, every job is in one cycle through `_walk`; after the split the only cycle is inside
`chain_walk.py`, where it is mutual recursion, not an import.

**Proposed modules:**

| Path | Job (one sentence) | Moves | Est. |
|---|---|---|---|
| `chain_words.py` | Names the words a chain's captures are spelled in. | words job | 70 |
| `chain_match.py` | Matches a call site to a declared root or step. | site matching | 40 |
| `chain_capture_rules.py` | Checks the capture words of one root or step at load. | capture-word checks | 265 |
| `chain_entries.py` | Turns a catalog's roots, steps and terminals into checked walk entries at load. | entry checks | 350 |
| `chain_context.py` | Defines the records one chain walk carries. | `ChainEnd`, `_ChainContext`, `_method_symbols` | 75 |
| `chain_captures.py` | Folds the captures each reached site adds to a chain. | capture folding | 255 |
| `chain_joins.py` | Finds the calls that execute or continue a chain's built value. | joins | 235 |
| `chain_forks.py` | Decides whether a hand-off folds into the chain or forks it (rule 9). | rule 9 leaves | 125 |
| `chain_walk.py` | Walks a chain forward from one site to its ends. | forward walk | 425 |
| `chains.py` (kept) | Yields each executable chain's end for one catalog over one module. | run entry | 375 |

`chains.py` keeps the module docstring; each new file gets the paragraph of it that concerns its job.

**Import cycles:** none, as above. The one rule: the 10-function recursive core goes to `chain_walk.py` whole.
Splitting it (for example rule 9's `_forked`/`_apply` away from `_walk`) would make an import cycle.

**Risks:**
- Private names that cross modules after the split: every name on an arrow above (about 60). Proposed public
  spelling: drop the leading underscore (`_ChainContext` → `ChainContext`, `_matching_step` → `matching_step`,
  `_POISONED` → `POISONED`, ...). Do it as its own step AFTER the move (see Order), because guard anchors quote some
  of these names.
- Already-crossing private names (today, from `engines/fluent.py`): `_ARG_REFERENCE`, `_COLLECTED`, `_COMPOSE`,
  `_DIRECTION`, `_EXECUTED_BY`, `_LINK_SENDER`, `_READS_LINK`, `_UNRESOLVED_ARGUMENT`, `_captured_at`,
  `_declared_entries`, `_listed_verbs`, `_matching_root`, `_method_symbols`, `_resolve_captures`, `_resolves_beans`,
  `_site_key`, `_valid_verb_list`; also `_method_symbols` from `dispatch_registrations.py`. Importer edits:
  `engines/fluent.py` (31 names), `engines/scheduled_chain.py` (`ChainEnd`, `configuring_calls`, `chain_ends`),
  `dispatch_registrations.py`, `shapes/made_by.py` (`chain_ends` only, unchanged).
- Tests that import private names: `test_call_engines.py` (`_resolve_captures`; and `monkeypatch` of
  `chains_module._rootless_walk` and `chains_module._walk_back`, L7507-7508), `test_pass_through.py`
  (`_method_symbols`), `test_published_parts_are_complete.py` (`_declared_entries`, `_undeclared_steps`).
  The two monkeypatches keep working ONLY because `chain_ends`, `_rootless_walk` and `_walk_back` stay together in
  `chains.py`. Do not move them apart.
- `tests/architecture/test_chain_walk_module.py` reads `chains.py` alone (no `engines/` import, no endpoint words).
  After the split it checks one tenth of the walk. Extend it to every `chain_*.py` in the step that adds them.
- `scripts/guard_check.py`: 50 anchors (`path=_CHAINS`). New homes: `chains.py` 13 (`chain_ends` 6, `_walk_back` 3,
  `_UNREAD_WALKS` 2, `_rootless_walk` 2), `chain_walk.py` 17 (`_walk` 4, `_forked` 5, `_sends` 3, `_fold_or_fork` 2,
  `_apply` 2, `_parts_of` 1), `chain_joins.py` 8, `chain_forks.py` 4, `chain_captures.py` 4, `chain_match.py` 2,
  `chain_entries.py` 1, `chain_words.py` 1. No anchor text changes in a pure move; only `path`.
- Docs: `docs/components/D02-catalog-schema.md` names `shapes/chains.py`, `shapes/chains.chain_ends`, `ChainEnd`,
  `_same_overload` (5323, 7430, 3483). `chain_ends` stays; `ChainEnd` and `_same_overload` are unqualified there.

**Not a pure move:** nothing. (Extending `test_chain_walk_module.py` is a test change with no behaviour change.)

---

## 2. mounts.py

**Size:** 1459 code (2009 physical). Largest: class `MountReader` 1054 physical / 835 code; `_list_tree` 151,
`_rule` 111, `of_route` 78, `_served` 69.

**Jobs (module level):**
- **Catalog mount and hold rules** (321): `RECEIVER_PATH` 127, `CHAIN_RESULT` 131, `RESULT` 134, `_REFUSES` 140,
  `_HOLD_REFUSES` 149, `MountRule` 166-229, `HoldRule` 232-255, `MountRules` 258-271, `mount_rules_of` 375-422,
  `with_heirs` 425-443, `_hold` 446-498, `_dependencies_arg` 501-509, `_rule` 512-622, `_expression` 625-633,
  `_router_named` 636-651, `_replaces_own` 699-707.
- **Prefix values** (53): `UNREAD_PROGRAM` 137, `_UNREAD_END` 151, `_OBJECT_KEY` 156, `_STRENGTH` 158,
  `MountPath` 274-303, `Mount` 306-317, `UnreadPrefix` 320-330, `Router` 338, `Place` 339, `ANY_ROUTER` 341,
  `Prefix` 344-369, `ROOT` 372, `weaker` 1856-1858.
- **Open-question rows of unread prefixes** (51): `MOUNT_PREFIX` 154, `file_unread_prefix` 1871-1899,
  `unread_prefix_rows` 1902-1926.
- **Router identity** (107): `mounts_a_router` 654-676, `_named_module` 679-696, `router_producers` 710-745,
  `_is_a` 748-763, `programs_of` 1822-1853, `_router` 1975-1980, `same_router` 1983-1988, `_identity` 1991-2000.
- **Prefix text helpers** (40): `_read_as` 1861-1868, `_prefix_refusal` 1929-1941, `_joined_text` 1944-1962,
  `_text_of` 1965-1972, `_stated` 2003-2009.

**`MountReader` methods by job, with the state each reads or writes:**

| Job | Methods (physical lines, code) | State |
|---|---|---|
| Interface | `of_route` 816-893 (57), `refusals` 1047-1072 (22), `held_refusals` 1074-1096 (20), `dependencies_of` 1098-1129 (24), `outermost` 1737-1740, `program` 1742-1747, `joined` 1749-1754, `routers_of` 1786-1790 | `_declared`, `_rules` |
| Where a router is served | `_served` 1351-1419 (55), `_placed` 1421-1461 (36, no `self` use), `_unmounted` 1463-1483, `_callers` 1485-1496, `_parents` 1498-1515, `_mounted` 1756-1784, `_mount_at` 1145-1155 | `_index`, `_mounts`; memo `_called_by` |
| Producers of a router | `_routers_of` 1792-1797, `_producers_of` 1799-1819 | `_configuring`, `_declared`, `_index`, `_made`; memo `_producers` |
| Prefix of one mount | `_prefixes` 1517-1558, `_hosted` 1560-1590, `_hole` 1592-1594, `_hole_at` 1596-1613 (no `self` use), `_prefixes_of` 1615-1625, `_prefix_of` 1627-1647, `_refusal` 1649-1675, body of `refusals` | `_workspace`, `_index`, `_rules`, `_refuses_unrooted`; memos `_read`, `_refused` |
| Held prefix (`router_holds`) | `_holds` 1170-1208, `_held_at` 1210-1260, `_body_sites` 1262-1269, `_held_read` 1271-1321, `_holding` 1323-1349, `_held_dependencies` 1131-1143, `_hold_rule` 1157-1168, body of `held_refusals` | `_workspace`, `_index`, `_rules`, `_dispatch`, `_owners`; memos `_held`, `_sites_by_caller` |
| Nesting | `_behind` 1677-1718, `_outermost` 1720-1735, bodies of `outermost`, `program`, `joined` | `_rules`, `_programs` |
| List tree | `_list_tree` 895-1045 (127) | `_declared`, `_index`, `_mounts`, `_rules`; memo `_tree` |
| Construction | `__init__` 769-814 (36) | writes all |

Calls between jobs: Interface → served, producers, list tree, holds, prefix; served → list tree, holds, prefix,
nesting, producers, `_hole_at`; list tree → nesting (`_behind`), prefix (`_prefixes`), `_hole_at`;
holds → `_hole_at`; prefix → `_hole_at`; nesting → none. No job calls back into the interface or into "served".

**Proposed modules:**

| Path | Job | Moves | Est. |
|---|---|---|---|
| `mount_rules.py` | Reads a catalog's mount words into checked rules. | rules job | 345 |
| `mount_places.py` | Defines the prefix values a mount reading yields. | values job + `hole_at` (was `_hole_at`) | 80 |
| `mount_questions.py` | Writes the open-question rows of unread prefixes. | rows job | 60 |
| `router_identity.py` | Identifies the router object a call makes, takes or names. | identity job | 120 |
| `mount_prefixes.py` | Reads the prefix one mount gives on one path. | class `MountPrefixes` (prefix job, `refusals`) + text helpers | 215 |
| `mount_holds.py` | Reads the prefix a router's construction holds. | class `RouterHolds` (held job, `held_refusals`) | 230 |
| `mount_nesting.py` | Composes a mounted prefix behind its parent's. | class `Nesting` (`behind`, `outermost`, `program`, `joined`) | 75 |
| `mount_lists.py` | Reads top-down where each registration made on nothing is served. | class `ListTree` (`_list_tree`) | 155 |
| `mounts.py` (kept) | Answers where each route is served, for one resolve. | `MountReader` core | 360 |

**`MountReader` core:** keeps `_workspace`, `_index`, `_rules`, `_declared`, `_mounts`, `_configuring`, `_made`,
memos `_producers` and `_called_by`, and the four collaborators, all built in `__init__` from the same arguments
(signature unchanged). Interface stays the 8 methods above; `refusals`, `held_refusals`, `outermost`, `program`,
`joined` become one-line delegations. Collaborators hold their own inputs (never the core), so there is no
back-reference: `ListTree` gets `MountPrefixes` and `Nesting`; `RouterHolds`, `MountPrefixes`, `Nesting` get plain
inputs. Each memo stays per reader: one collaborator per `MountReader`, made in its `__init__`. Collaborators keep the
attribute names `_workspace`, `_index`, `_rules` (a guard anchor quotes `self._workspace`, `self._index`).

**Import cycles:** `_replaces_own` sits in the identity job today but only `_rule` uses it; it moves to
`mount_rules.py`, or rules ↔ router_identity would be a cycle. Graph after: rules ← places ← (questions,
router_identity) ← prefixes ← (holds, nesting) ← lists ← mounts.

**Risks:**
- Crossing private names: `_identity`, `_is_a`, `_named_module`, `_router`, `_OBJECT_KEY`, `_UNREAD_END`,
  `_prefix_refusal`, `_read_as`, `_joined_text`, `_text_of`, `_stated`, `_hole_at`. Proposed: drop the underscore.
- Importers: `engines/fluent.py` (20 names), `engines/single_call.py` and `shapes/made_by.py` (`weaker` →
  `mount_places`), `tests/application/test_mounts.py` (`mount_rules_of`, `router_producers`). No test imports a
  private name or patches this module.
- Guard anchors (17, `path=_MOUNTS`): `mounts.py` 5 (`_served` 2, `_parents`, `_unmounted`, `_mounted`),
  `mount_prefixes.py` 6 (`_prefixes`, `_prefix_of` 2, `refusals` 2, `_refusal`), `router_identity.py` 5
  (`router_producers` 2, `_identity`, `same_router`, `_router`), `mount_nesting.py` 1 (`_behind`). Five anchors quote
  `self._...` (`self._workspace`, `self._index`, `self._refusal` ×2, `self._unmounted`, `self._hole`); all stay valid
  if the collaborators keep those attribute and method names.
- Docs: D02 2969 names `MountReader._placed` (stays in core).

**Not a pure move:** the `MountReader` split. Method bodies change call targets (`self._prefixes(...)` →
`self._prefix_reads.prefixes(...)`); `_hole_at` and `_placed` use no `self` and become a module function and a
core method; `__init__` builds the collaborators. No row and no memo scope changes.

**Finding (logged, not fixed):** two different `weaker` functions: `mounts.weaker` (4 words) and
`model_fields.weaker` (3 words, an unknown word ranks as `partial`). The comment at `model_fields.py` 73 says it
copies the rule because `mounts` could not be imported there; after this split `mount_places.py` could be. A merge
changes behaviour for unknown words, so it is not part of this work.

---

## 3. client_base.py

**Size:** 963 code (1507 physical). Largest: class `_Ladder` 242, class `_Options` 224, `client_base` 65,
`_replace_last_segment` 60, `_Options.defaults_of` 59, `_validated_options` 58. No class over 300: they move whole.

**Jobs:**
- **The `client_base` key at load** (238): `client_base_of` 148-161, `_validated` 164-217, `_argument_rung` 220-242,
  `_ladder_join` 245-252, `_validated_options` 255-312, `request_url_of` 315-346, `_is_port` 349-350,
  `_may_set_entry` 353-378, `_call` 381-395, `_index` 398-402, `_matches` 762-769; constants 89-145
  (`_KEYS`, `_BASE_ARG`, `_BLOCK_ONLY_KEYS`, `_OPTIONS_KEYS`, `_OPTIONS_RUNG_KEYS`, `_OPTIONS_SETTER_KEYS`, `_PARTS`,
  `_CONFIGURES`, `_CONFIGURES_KEYS`, `_UNSET`, `CLIENT_IS_RECEIVER`, `_DEFAULT_PORTS`, `_REQUEST_KEYS`, `_RUNG_KEYS`,
  `_ARGUMENT_RUNG_KEYS`, `_SETTER_KEYS`, `_MAY_SET_KEYS`, `_FROM_RECEIVER`, `_PARENTS`, `_RETIRED`), `_READ_AT` 407.
- **The base through a ladder** (276): `_Answers` 414, `_BUILT` 415, `client_base` 418-482, `_Ladder` 485-726,
  `_NOT_ON_A_VALUE` 731, `_hands_to_supplied_code` 734-749, `_hands_receiver` 752-759, `_same_name` 772-773,
  `_listed` 776-790, `against_client_base` 1144-1194.
- **Options-object parts** (228): `Parts` 804, `PUBLISHED_PARTS` 810, `_READERS` 814, `PathParts` 819-831,
  `client_defaults` 834-857, `options_parts` 860-882, `_UNKNOWN` 886, `_Read` 889-900, `_options_reader` 903-915,
  `_Options` 918-1141.
- **The join rules** (184): `REPLACE_LAST_SEGMENT` 74, `FILL_AUTHORITY` 79, `APPEND_TO_BASE` 84, `_JOINS` 85,
  `_LADDER_JOINS` 87, `_has_host` 793-797, `join_url` 1197-1226, `_with_request_scheme` 1229-1281,
  `_path_onto` 1284-1301, `_marks_query_or_fragment` 1304-1307, `_replace_last_segment` 1310-1369,
  `_append_to_base` 1372-1392, `_without_dot_segments` 1395-1413, `_scheme_of` 1416-1433,
  `_encoded_segments` 1436-1443, `_request_segments` 1446-1462, `_concatenate_path` 1465-1477, `_join_path` 1480-1487,
  `_parameters` 1490-1497, `_merged_parameters` 1500-1507.

**Who calls whom:** base → key (`_BASE_ARG`, `_DEFAULT_PORTS`, `_FROM_RECEIVER`, `_READ_AT`, `_matches`), base → join
(`join_url`, `_has_host`, `_marks_query_or_fragment`); options → key (`_CONFIGURES`, `_PARTS`, `_UNSET`,
`_READ_AT`, `_matches`); key → join (`FILL_AUTHORITY`, `_JOINS`, `_LADDER_JOINS`). Join calls nothing.

**Proposed modules:**

| Path | Job | Est. |
|---|---|---|
| `url_join.py` | Joins a relative address onto a base by a library's measured rule. | 190 |
| `client_base_key.py` | Reads and checks a catalog's `client_base` key at load. | 255 |
| `client_options.py` | Reads the parts an options object sets on each path. | 245 |
| `client_base.py` (kept) | Answers a relative address against the base its client holds. | 305 |

Module-level memos `_BUILT` (with `_Ladder`) and `_READERS` (with `_Options`) move with their reader, same
`WeakKeyDictionary` per workspace: scope unchanged.

**Import cycles:** today `_has_host` (base) is used by the join and `_matches`/`_READ_AT` (base) by options. Moving
`_has_host` to `url_join.py` and `_matches`, `_READ_AT` to `client_base_key.py` removes both back-edges.
Graph: url_join ← client_base_key ← (client_options, client_base).

**Risks:**
- Crossing private names: `_BASE_ARG`, `_DEFAULT_PORTS`, `_FROM_RECEIVER`, `_READ_AT`, `_matches`, `_CONFIGURES`,
  `_PARTS`, `_UNSET`, `_JOINS`, `_LADDER_JOINS`, `_has_host`, `_marks_query_or_fragment`. Proposed: drop the
  underscore.
- Importers: `engines/fluent.py` (`CLIENT_IS_RECEIVER`, `FILL_AUTHORITY`, `against_client_base`, `client_base_of`,
  `client_defaults`, `options_parts`), `engines/single_call.py` (`CLIENT_IS_RECEIVER`, `against_client_base`,
  `client_base_of`, `request_url_of`).
- Tests: `test_client_base.py` (module import; `monkeypatch` of `module._Ladder._read_construction` L1136, stays
  valid: `_Ladder` stays in `client_base.py`; also imports `join_url`, `REPLACE_LAST_SEGMENT`, `FILL_AUTHORITY`,
  `client_base_of`), `test_ktor_ws_sse_clients.py`, `test_python_outbound.py` (`join_url`, join words),
  `test_vertx_webclient_catalog.py` (`client_base_of`), `tests/architecture/test_published_parts_are_complete.py`
  (`client_base.PUBLISHED_PARTS` → `client_options`).
- Guard anchors (24, `path=_CLIENT_BASE`): `client_base.py` 9 (`_Ladder`), `client_options.py` 8 (`_Options`),
  `url_join.py` 5, `client_base_key.py` 2. `_Ladder`/`_Options` move whole: anchors that quote `self.` stay valid.
- Docs: D02 890 and 2121 name `shapes/client_base.client_base_of` (→ `client_base_key`); D02 3042 names
  "`shapes/client_base.py`'s rules" (→ `url_join.py`).

**Not a pure move:** nothing.

---

## 4. arguments.py

**Size:** 917 code (2183 physical). Largest: `url_of` 97, `linked_channels` 83, `_reference_of` 83,
`authority_of` 72, `query_entries` 64, `_walked_with` 62.

**Jobs:**
- **URL parts of a captured address** (125): `_ABSOLUTE_URL` 74, `split_url` 85-94, `url_of` 97-193, `_HOLE` 200,
  `_CONCAT` 203, `_AUTHORITY` 207, `_UNREADABLE_HOST` 218, `UNREADABLE_HOST` 222, `HOLE` 225, `QUERY_KIND` 243,
  `query_entries` 246-309, `authority_of` 312-383, `with_authority` 386-421, `_HOLES` 430, `_holes` 433-435,
  `_without_holes` 438-442, `url_of_answer` 445-495.
- **Call and field facts, per load** (238): `parameter_index` 498-514, `_PARAMETER_KIND` 519, `CarrierRules` 791-803,
  `CallFacts` 806-842, `FieldSources` 845-859, `FieldFacts` 862-899, `_ANNOTATION_VALUE_ARG` 907,
  `FieldDeclarations` 910-921, `field_declarations` 924-973, `field_facts` 976-1019, `sites_of` 1022-1035,
  `parameters_of` 1038-1044, `declared_parameters_of` 1047-1066, `_field_sources` 1069-1094,
  `CallSiteIndex` 1474-1494, `call_site_index` 1497-1499, `_BOUND_INDEX` 1505, `bound_call_site_index` 1510-1530,
  `_indexed` 1533-1542, `declared_call_sites` 1545-1569, `supertypes_of` 1572-1583, `_linked_constructor` 1946-1991.
- **Field ladder** (114): `address_argument` 1097-1117, `field_expression` 1120-1169, `_parameter_expression` 1172-1195,
  `_constructor_expression` 1198-1232, `_properties_field_expression` 1235-1243,
  `_properties_getter_expression` 1246-1276, `_bound_property` 1279-1304, `_without_getter_prefix` 1307-1317,
  `_placeholder` 1320-1325.
- **Payload rooting** (205): `argument_descriptor` 1586-1628, `_reference_of` 1631-1713, `_serialized_model` 1716-1752,
  `TYPE_FORM` 1757, `_CLASS_GETITEM` 1761, `_GETITEM` 1762, `type_form_reference` 1765-1803, `_type_ends` 1806-1828,
  `_form_reference` 1831-1862, `_terminal_reference` 1865-1872, `_LITERAL_WIRE_TYPES` 1881, `_ARRAY_SUFFIX` 1893,
  `_literal_reference` 1896-1910, `_bare_reference` 1913-1943.
- **One argument's value (channel, address, string)** (189): `__all__` 67, `_arg_at` 522-543,
  `_capture_resolved` 546-600, `_UNREAD_KINDS` 623, `channel_of` 626-648, `channel_of_answer` 651-687,
  `_array_elements` 690-715, `_expanded_arguments` 718-731, `channels_of` 734-757, `peer_of` 760-788,
  `linked_channels` 1328-1410, `valid_via_arity` 1413-1420, `_read_channels` 1423-1434,
  `_all_string_channels` 1437-1471, `_CAPTURED_AT` 1998, `_Reads` 2001-2016, `_address_read` 2019-2043,
  `_walked_channels` 2046-2104, `_walked_with` 2107-2168, `_string_value` 2171-2183.

**Who calls whom:** arguments → facts (`CallFacts`, `FieldFacts`, `_linked_constructor`), arguments → ladder
(`address_argument`); ladder → facts; payload → facts. URLs call nothing here.

**Proposed modules:**

| Path | Job | Est. |
|---|---|---|
| `call_urls.py` | Splits a captured URL into the row's peer, path and query. | 135 |
| `call_facts.py` | Builds the per-load views of call and field facts the engines read. | 260 |
| `field_ladder.py` | Climbs a field read to the configuration expression behind it. | 125 |
| `payload_rooting.py` | Roots one call argument at its payload descriptor. | 220 |
| `arguments.py` (kept, keeps `__all__` re-export of `carries_expression`) | Reads one call-site argument's value. | 215 |

`_BOUND_INDEX` (per-workspace `WeakKeyDictionary`) moves with `bound_call_site_index`: scope unchanged.

**Import cycles:** today args ↔ payload (`_linked_constructor` one way, `parameter_index`/`_PARAMETER_KIND` the
other). Both move to `call_facts.py` (they read a caller's own sites and the D00 §5 parameter kind), so the graph is
call_facts ← (field_ladder, payload_rooting) ← arguments; call_urls stands alone. `arguments.py` also imports
`_Rules` from `expansion` today; after §5 it imports it from `shape_rules`.

**Risks:**
- Already-crossing private names (pre-existing): `_arg_at` (8 importers), `_CAPTURED_AT`, `_address_read`,
  `_string_value`, `_walked_channels`, `_walked_with`, `_capture_resolved`, `_HOLE`, `_UNREADABLE_HOST` (also
  `egress/render/document.py`), `_holes`, `_bare_reference`, `_linked_constructor`, `_array_elements`,
  `_expanded_arguments`, `_all_string_channels`. Proposed: drop the underscore when they move; leave the ones that
  stay in `arguments.py` for the rename step.
- Importer edits: 16 src files import from `arguments` (`engines/fluent.py`, `engines/single_call.py`,
  `engines/scheduled_chain.py`, `engines/combinator.py`, `engines/interface_implementation.py`,
  `dispatch_registrations.py`, `dispatch_hops.py`, `request_requirements.py`, `capabilities.py`,
  `shapes/chains.py`, `shapes/client_base.py`, `shapes/parse_binding.py`, `shapes/made_by.py`,
  `shapes/inbound_routes.py`, `stitch/links.py`, `egress/render/document.py`).
- Tests that bind to the module attribute: `test_call_engines.py` L14739 and `test_fluent_registrations.py` L3936
  `monkeypatch.setattr(arguments, "authority_of", ...)`; `test_call_engines.py` L1448 `arguments._HOLE`;
  `test_pipeline.py` L4569 `(arguments, "field_declarations")` in `_FOLDS_ONCE_PER_RESOLVE`. After the move these
  must name `call_urls` and `call_facts`, or the patch lands on a name nobody calls.
- Guard anchors (17, `path=_ARGUMENTS`): `call_urls.py` 9 (`url_of` 3, `url_of_answer` 2, `split_url`,
  `query_entries`, `authority_of`, `with_authority`), `arguments.py` 4 (`channel_of_answer` 3, `_array_elements`),
  `call_facts.py` 3 (`declared_call_sites` 2, `parameters_of`), `field_ladder.py` 1 (`_constructor_expression`).
- Docs: D02 2489 names `arguments.type_form_reference` (→ `payload_rooting`). M03 98-99 names
  `shapes/arguments.py::_expanded_arguments`, `_all_string_channels`, `channels_of`: these stay.

**Not a pure move:** nothing.

---

## 5. expansion.py

**Size:** 771 code (1440 physical). Largest: `derive_shapes` 197, `_Fields` 126, `_Accessors` 124, `_rows_of` 108,
`_described` 75.

**Jobs:**
- **Shape-model rules** (68): `_Rules` 378-421, `_rules_of` 521-579, `_SCOPE_MEANINGS` 585.
- **Fields of a type** (175): `_Fields` 588-714, `_declared_fields` 717-751, `_json_object` 754-764,
  `_property_name` 767-797, `_Accessors` 800-924, `_closure_of` 927-950, `_declared_shapes` 953-976,
  `_enum_symbols` 979-987.
- **Rows of a shape** (216): `_rows_of` 990-1097, `_output_row` 1100-1137, `_declared_rows_of` 1140-1176,
  `_declared_item_of` 1179-1196, `_declared_referenced` 1199-1213, `_wire_name` 1216-1228, `_separated` 1231-1232,
  `_STRATEGIES` 1237, `_COLLECTIONS` 1245, `_described` 1248-1322, `parameterised_id` 1325-1341, `_item_of` 1417-1431.
- **Expansion driver (with generics and the model-fields view)** (288): `ExpandedShapes` 33-40,
  `derive_shapes` 43-239, `_reached` 242-252, `_without_excluded` 255-316, `_model_names` 319-333,
  `ModelFields` 336-369, `model_fields` 372-375, `_origin_tiers` 424-434, `_type_parameters` 437-457,
  `_substitution` 460-470, `_bound` 473-492, `_substituted` 495-518, `bindings_of` 1344-1369,
  `_holds_an_undescribed_object` 1372-1401, `_describes_no_object` 1404-1414, `_content_hash` 1434-1440.

**Who calls whom:** driver → rules, fields, rows; rows → rules (`_Rules`). Fields and rules call nothing here.

**Proposed modules:**

| Path | Job | Est. |
|---|---|---|
| `shape_rules.py` | Reads a catalog's shape-model rules into one value. | 75 |
| `shape_fields.py` | Lists the fields a type declares, from facts or accessors. | 185 |
| `shape_rows.py` | Writes one shape's field rows with their item descriptors. | 225 |
| `expansion.py` (kept) | Expands each root type into its shape rows. | 310 |

**Import cycles:** `_Rules` must leave `expansion.py`, because `shape_rows.py` needs it and `expansion.py` imports
`shape_rows.py`. Bonus: `nullability.py`'s `TYPE_CHECKING` import of `expansion._Rules` (a cycle hidden today) can
point at `shape_rules`.

**Risks:**
- Crossing private names, importer edits: `_rules_of` (`engines/annotation_driven.py`, `engines/config_join.py`,
  `engines/fluent.py`, `engines/single_call.py`, `shapes/contracts.py`, `shapes/parse_binding.py`; test
  `test_shapes.py`), `_Rules` (`shapes/arguments.py`, `shapes/contracts.py`, `shapes/nullability.py`),
  `_enum_symbols` (same 6 src files), `_closure_of` (`terminals.py`), `_described` (`shapes/contracts.py`),
  `parameterised_id` (`test_generic_shapes.py`). Proposed public names: `ShapeRules`, `rules_of`, `enum_symbols`,
  `closure_of`, `described`.
- `test_pipeline.py` L4572 patches `(expansion, "_origin_tiers")`: stays valid (`_origin_tiers` stays beside
  `derive_shapes`).
- Guard anchors: none. Docs: D02/M04 name `derive_shapes`, `model_fields` unqualified; they stay.

**Not a pure move:** nothing.

---

## 6. model_fields.py

**Size:** 717 code (990 physical). Largest: class `ModelNames` 539 physical / 442 code; `_reading` 84,
`naming_of` 70, `Naming` 43.

**Jobs (module level):**
- **Naming rules from the catalog** (142): `_RESOLVED` 65, `_PARTIAL` 66, `_UNRESOLVED` 67, `_STRENGTH` 69,
  `weaker` 72-75, `_pascal` 78-81, `_camel` 84-88, `_HUMPS_UNDERSCORE` 91, `_humps_camelize` 94-103,
  `STRATEGIES` 108, `Naming` 115-158, `_call` 161-163, `_function` 166-169, `naming_of` 172-241,
  `_defaults` 244-253, `FieldName` 256-271.
- **Class and call facts** (102): `_CLASS_BODY` 59, `_UNREAD` 61 (an `object()` sentinel, compared with `is`),
  `_NO_VALUE` 839, `_VALUE_NOT_READ` 840, `_class_bodies` 843-853, `LibraryBody` 856-862, `library_bodies` 865-873,
  `_class_keywords` 876-882, `_json` 885-887, `_class_methods` 890-904, `_class_body_writes` 907-921,
  `_closure` 924-934, `_call_of` 937-940, `_argument` 943-951, `_literal` 954-961, `_first` 964-978,
  `_merged` 981-983, `_named` 986-990.
- **Reader words** (18): `_VALUE_READER` 46 … `_OUTPUT_OPEN_READER` 50, `_CALL_OF_VALUE` 53, `_NONE_WRITTEN` 55,
  `_WRITTEN` 56, `_NOT_READ_DEFAULT` 57, `NO_DEFAULT` 63, `_NONE` 276, `_UNKNOWN` 277, `_NOT_READ` 278,
  `_Config` 281-292.

**`ModelNames` methods by job:**

| Job | Methods (physical lines, code) | State |
|---|---|---|
| Interface | `is_private` 316-319, `of` 321-358 (34), `opened` 700-707, `output_field` 709-744 (32), `output_opens` 746-765 (16) | `naming` |
| Field names | `_reading` 360-443 (75), `_required` 445-483 (34), `_annotated` 485-500, `_metadata` 502-528, `_paths` 530-562, `_writes_none` 564-571 | `naming`, `index`; memo `_values` |
| Fact folds, once per pass | `_class_bodies` 573-577, `_library` 579-584, `_keywords` 586-590, `_class_body_writes` 592-596, `_members` 767-775, `_parents` 831-834 | `workspace`; memos `_bodies`, `_headers`, `_keyword_args`, `_writes`, `_methods`, `_ancestry` |
| Configuration (R2) | `_generator` 598-606, `_config` 608-643, `_own_config` 645-670, `_config_call` 672-698, body of `opened` | `naming`, `index`; memo `_configs` |
| Output-only fields | body of `output_field`, body of `output_opens`, `_decorated_names` 777-781, `_decorated` 783-801, `_decorator_site` 803-829 | `naming`, `index`; memo `_decorations` |

Calls: names → facts, configuration (`of` → `_generator`); configuration → facts; output → facts, configuration.

**Proposed modules:**

| Path | Job | Moves | Est. |
|---|---|---|---|
| `model_naming.py` | Reads a shape model's naming rules from the catalog. | naming job | 150 |
| `model_class_facts.py` | Reads a model's class and call facts once per pass. | class `ClassFacts` (fact-fold methods + their 6 memos) + facts job | 150 |
| `model_config.py` | Merges a model's configuration over its bases (R2). | class `ModelConfig` + `_Config` | 115 |
| `model_output.py` | Reads the fields a model writes on output only. | class `OutputNames` | 105 |
| `model_fields.py` (kept) | Names each field of a model as its serialiser does. | `ModelNames` core + reader words | 270 |

**`ModelNames` core:** stays a dataclass built as `ModelNames(workspace, naming, index)` (the call in
`expansion.py` 333 is unchanged); `__post_init__` builds one `ClassFacts`, one `ModelConfig` (holds `naming`,
`index`, facts) and one `OutputNames` (holds `naming`, `index`, facts, config). It keeps memo `_values`; the
interface is the 5 methods above (`opened`, `output_field`, `output_opens` delegate). Collaborators never hold the
core. Every memo keeps its scope: one per `ModelNames`, which is one per expansion pass.

**Import cycles:** none: model_naming, model_class_facts ← model_config ← model_output ← model_fields.

**Risks:**
- Crossing private names: the facts job and `_PARTIAL`, `_RESOLVED`, `_UNRESOLVED`, `_UNREAD`, `_NONE`, `_UNKNOWN`,
  `_NOT_READ`, `_Config`, the reader words. Proposed: drop the underscore. `_UNREAD` must stay one object, imported,
  never redefined.
- Importers: `shapes/expansion.py` (`FieldName`, `ModelNames`, `Naming`, `library_bodies`, `naming_of`, `weaker`),
  `request_requirements.py` (`FieldName`), `scripts/probes/humps_camelize.py` (`STRATEGIES` → `model_naming`).
- Tests: none import from this module. Guard anchors: none. Docs: M03 684 names `libraries._class_bodies` (another
  module).

**Not a pure move:** the `ModelNames` split (method bodies call `self._facts.parents()` and so on;
`__post_init__` added). No behaviour change.

---

## Order (one commit per step; the gate, `scripts/guard_check.py` and `test_guard_pins.py` green after each)

Each step moves names, updates their importers, the guard `path` values and the docs that name the old file, in
the same commit. Lowest layers first, so a later step never edits a module that an earlier step will move again.

1. `model_fields`: add `model_naming.py`, `model_class_facts.py` (pure move).
2. `model_fields`: split `ModelNames` into core + `ClassFacts` + `ModelConfig` + `OutputNames`.
3. `expansion`: add `shape_rules.py` (point `nullability.py`, `arguments.py` and the 6 engines at it).
4. `expansion`: add `shape_fields.py`, `shape_rows.py`.
5. `arguments`: add `call_urls.py` (move the two `authority_of` patches and the `_HOLE` test with it).
6. `arguments`: add `call_facts.py` (move the `field_declarations` entry in `test_pipeline.py`).
7. `arguments`: add `field_ladder.py`, `payload_rooting.py`.
8. `client_base`: add `url_join.py`.
9. `client_base`: add `client_base_key.py`, `client_options.py`.
10. `mounts`: add `mount_rules.py`, `mount_places.py`, `mount_questions.py`, `router_identity.py`; text helpers to
    `mount_prefixes.py` (module functions only, pure move).
11. `mounts`: split `MountReader` into core + `MountPrefixes`, `RouterHolds`, `Nesting`, `ListTree`.
12. `chains`: add `chain_words.py`, `chain_match.py`, `chain_context.py`.
13. `chains`: add `chain_capture_rules.py`, `chain_entries.py`.
14. `chains`: add `chain_captures.py`, `chain_joins.py`, `chain_forks.py`.
15. `chains`: add `chain_walk.py`; extend `test_chain_walk_module.py` to every `chain_*.py`.
16. (Optional, separate) public names for the private names that now cross modules; update guard anchors that
    quote a renamed name in the same commit.

Steps 2 and 11 are the only ones that edit method bodies. Run `field_check.py` on the pinned corpora after 2, 11
and 15 as a cheap check that no row moved.

## As built (2026-12-13)

- **Modules: 37** (the 6 kept files and the 31 the map names, with the names and jobs it
  gives), 7428 code lines in all. Largest: `chain_walk.py` 455; no module is over 500 and no
  file of the six is in `test_file_size.py`. Code lines per module:
  - model_fields: `model_fields` 265, `model_naming` 148, `model_class_facts` 148,
    `model_config` 123, `model_output` 128;
  - expansion: `expansion` 309, `shape_rules` 74, `shape_fields` 184, `shape_rows` 229;
  - arguments: `arguments` 213, `call_urls` 134, `call_facts` 253, `field_ladder` 125,
    `payload_rooting` 222;
  - client_base: `client_base` 316, `client_base_key` 244, `url_join` 187,
    `client_options` 260;
  - mounts: `mounts` 343, `mount_rules` 339, `mount_places` 75, `mount_questions` 55,
    `router_identity` 124, `mount_prefixes` 216, `mount_holds` 234, `mount_nesting` 73,
    `mount_lists` 163;
  - chains: `chains` 398, `chain_words` 70, `chain_match` 37, `chain_capture_rules` 269,
    `chain_entries` 346, `chain_context` 59, `chain_captures` 257, `chain_joins` 237,
    `chain_forks` 116, `chain_walk` 455.
- **Order as run** (ruling 6-order): 1-4, 5, 8, 9, 10-11, 12-15, 6-7, 16. Step 6 adds import
  lines to `chains.py` and `client_base.py`, which were in the ratchet lists then, and an
  entry is never raised; after steps 8-15 neither is listed. Step 9's two modules are one
  commit (both edit the same import block of `client_base.py`).
- **`ModelNames` as built:** the collaborators take their own inputs, never the core (no
  cycle, also at TYPE_CHECKING): `ClassFacts(workspace)`, `ModelConfig(naming, index,
  facts)`, `OutputNames(naming, index, facts, config)`; the core builds the three. The reader
  words go with their readers: `_CONFIG_READER`, `_NONE` (now `NONE`), `_UNKNOWN`,
  `_NOT_READ` (now `NOT_READ`), `_Config`
  to `model_config.py`; `_OUTPUT_FIELD_READER`, `_OUTPUT_OPEN_READER`, `_CALL_OF_VALUE` to
  `model_output.py`. `model_naming.weaker` stays its own function: the import would make no
  cycle, but the rules differ (`mount_places.weaker` ranks four words, `narrowed` among them,
  and raises on any other; here only three rank and any other ranks as partial, so
  `weaker("narrowed", "partial")` is `narrowed` here and `partial` there).
- **`MountReader` as built:** the same rule. `MountPrefixes(workspace, index, rules,
  refuses_unrooted)`, `RouterHolds(workspace, index, rules, dispatch, owners)`,
  `Nesting(rules, programs)`, `ListTree(index, rules, declared, mounts, prefix_reads,
  nesting)`, held as `_prefix_reads`, `_router_holds`, `_nesting`, `_lists`. The core keeps no
  `_workspace` (it reads none after the split). `_hole_at` is `mount_places.hole_at`;
  `_placed` is a module function of `mounts.py`, not a core method (it reads no `self`).
  `_UNREAD_END` is in `mount_prefixes.py`, its only reader, not in `mount_places.py`.
- **Map corrections:**
  - `chain_context.py` came in step 13, not 12: `_ChainContext` (now `ChainContext`) has a
    field typed `_JoinFilter` (now `JoinFilter`), which is in `chain_entries.py`; in step 12
    it would make an import cycle.
  - `_method_symbols` (now `method_symbols_of`) stays in `chains.py`, not `chain_context.py`:
    its one walk reader `chain_ends` is there, and `dispatch_registrations.py` imports it on
    one line with `chain_ends` (the move would have raised that file's entry).
  - The function-level cycle the map says goes away with step 7 is still there, moved:
    `payload_rooting` -> `contracts` -> `parse_binding` -> `payload_rooting` (imports inside
    functions). It is in the scope of the coupling follow-up (SEXTANT-603).
  - More code, docs and catalog comments named moved and renamed names than the Risks lists
    say; each commit body lists them.
- **Renames: 145 crossing names, 143 renamed in step 16 (12 of them not bare) and 2 in fix
  round 1** (ruling 4C-names: the bare name is a local, parameter or definition in the
  defining or an importing module): model_fields 15 (4:
  `argument_of`, `written_closure_of` (`closure_of` is `shape_fields`' other walk),
  `first_of`, `literal_of`); expansion 10 (1: `wire_descriptor_of`, as
  `written_types.descriptor_of` exists); arguments 17 (`_HOLE` and `_UNREADABLE_HOST` had
  public aliases `HOLE` and `UNREADABLE_HOST` in `call_urls.py`: their importers took them,
  then the fix round renamed the two constants to those names and deleted the aliases, so
  each has one spelling); client_base 12 (1: `matches_call`);
  mounts 10 (1: `router_of`); chains 81 (5: `fold_captures`, `spells_bean_via`,
  `hand_offs_of`, `chain_key_of`, `method_symbols_of`). Names only tests reach keep their
  `_`: `client_base._Ladder`, `chains._rootless_walk`, `chains._walk_back`.
