# Refactor map, group 2: `engines/fluent.py` and `engines/supertype_derived.py`

Research only. Counts are from `loc.py` (file) and the same token rule per top-level
definition. "Code" = code lines; "phys" = physical lines. Line numbers are at HEAD of
`fix/python-written-types` (b2c334ea), 2026-12-09.

---

## A. `application/resolve/engines/fluent.py`

### A1. Size

- **4,070 code lines** (5,998 physical). Imports alone: 231 code lines (from 24 modules).
- No class is over 300 lines (largest: `_DeriveContext` 1406-1530, 125 phys, 44 code; a
  frozen record with no methods).
- Largest functions:

| function | lines | phys | code |
|---|---|---|---|
| `_derive_captured` | 1599-2461 | 863 | **545** |
| `run` | 390-752 | 363 | 258 |
| `_mounts` | 2666-2819 | 154 | 123 |
| `_url_arguments` | 4022-4166 | 145 | 56 |
| `_run_entry_points` | 790-932 | 143 | 107 |
| `_class_rows` | 5290-5420 | 131 | 94 |
| `_row_parameters` | 3236-3355 | 120 | 105 |
| `_walked_handler` | 4557-4668 | 112 | 92 |
| `_class_dispatch` | 4804-4909 | 106 | 103 |
| `_request_flow` | 958-1057 | 100 | 86 |

`_derive_captured` alone is over the 500 target. No pure move can bring the module that
holds it under 500 (see A7).

### A2. Jobs (every top-level definition is in exactly one job)

1. **Run one catalog and write its tables.** `run` 390-752, `_own_candidates` 755-765.
2. **Read and check the engine's own catalog words.** `_DIRECTIONS` 276, `_HANDLER_RETURN`
   4384, `_class_dispatch` 4804-4909, `_response_fallback_of` 4387-4414,
   `_validate_url_channel_exclusivity` 5838-5872, `_validated_direction` 5875-5886,
   `_refuses_unrooted_path` 5889-5899, `_verb_fields` 5902-5920, `_pathless_serves`
   5923-5933, `_path_prefix` 5936-5948, `_validate_route_captures` 5951-5982,
   `_validate_options_capture` 5985-5998.
3. **Name the capture words a chain may carry.** `_ADDRESS_FIELDS` 295, `_OPTIONS` 299,
   `_DESTINATION` 307, `_UNREAD_DESTINATION` 308, `_URL_IS` 314, `_SERVES` 318, `_ORDER`
   321, `_LAST` 322, `_UNREAD_ORDER` 324, `PUBLISHED_PARTS` 337-363, `PATH_TAIL` 368,
   `UNPUBLISHED_PARTS` 369-387.
4. **Hold the records the readers pass to one another.** `_RequestFlow` 936-955,
   `_EntryPoints` 769-787, `_DeriveContext` 1406-1530, `_Kept` 2570-2593, `_Judged`
   2597-2609, `_Candidate` 2613-2626, `_Response` 4355-4362, `_REFUSED_RESPONSE` 4366,
   `_ResponseFallback` 4370-4378, `_ClassDispatch` 4780-4801.
5. **Write the `roots` rows of a `root_kind: entry_point` catalog.** `_run_entry_points`
   790-932, `_entry_paths` 1310-1348, `_made_on_something` 1351-1356, `_own_words`
   1359-1392.
6. **Read where a request's method is tested (design 2026-11-23 §4d).** `_request_flow`
   958-1057, `_wrapper_methods` 1060-1089, `_EVERY_METHOD` 1093, `_reads_below` 1096-1113,
   `_let_through` 1116-1175, `_compared_texts` 1178-1197, `_any_method_doubted` 1200-1243.
7. **Split one chain end into the readings a row is derived from.** `_derive` 1533-1596,
   `_callers_of_url` 5782-5812, `_per_call` 5815-5835.
8. **Derive the rows of one reading.** `_READ_BY` 270, `_SENDS_TO` 274, `_derive_captured`
   1599-2461.
9. **Build the side rows an endpoint row carries.** `_REDACTOR` 290, `_existence`
   2464-2525, `_registered` 2528-2534, `_registered_at` 2980-2982, `_edge` 3113-3140,
   `_metadata_row` 3143-3204, `_host_entries` 3207-3233, `_recipe_roots` 3391-3413.
10. **Decide which handler of a chain answers (spec §3b).** `_judge` 2629-2663,
    `_judged_of` 2892-2935, `_field_types` 2938-2947, `_handler_key` 2950-2952,
    `_answering` 2955-2972, `_answering_symbol` 2975-2977.
11. **Order the held-back routes on one verb and path (spec §3b).** `_order_of` 2985-2995,
    `_placed` 2998-3006, `_runs_before` 3009-3019, `_meets` 3022-3032, `_tried_before`
    3035-3054, `_settle` 3057-3098, `_row_key` 3101-3104, `_may_share_router` 3107-3110.
12. **Read the module's mounts and routers (spec §3c).** `_fallback_word` 1395-1402,
    `_mounts` 2666-2819, `_bound_owners` 2822-2828, `_unread_router` 2831-2861,
    `_router_reader` 2864-2889.
13. **Read the `url` capture.** `_CONCAT` 259, `_PARAMETER` 262, `_MERGE` 265,
    `_one_assembled` 3535-3572, `_INEXACT_TEMPLATE` 3580, `_partly_read` 3583-3589,
    `_assembled_text` 3602-3636, `_url_arguments` 4022-4166, `_chooses_under_tests`
    4169-4185, `_stated_texts` 4188-4215, `_url_writes` 4218-4240, `_each_callers_url`
    4243-4264, `_class_paths` 5045-5130, `_class_field_values` 5133-5185.
14. **Compose one address from its parts.** `_OPTION_CAPTURES` 302, `_inexact_but_whole`
    3592-3599, `_expression_destinations` 3639-3659, `_composed_address` 3662-3746,
    `_with_stated_authority` 3749-3798, `_stated_part` 3801-3816, `_part_text` 3819-3824,
    `_part_answer` 3827-3837, `_authority_parts` 3840-3848, `_with_client_defaults`
    3851-3903, `_with_request_options` 3906-3937, `_part_argument` 3940-3945,
    `_against_client_base` 3948-3997, `_client_of` 4000-4019, `_address_of` 4267-4283,
    `_composed_field` 4286-4312.
15. **Read a row's response shape.** `_subtype_of` 3495-3510, `_response_descriptor`
    4331-4351, `_INIT` 4382, `_declared_returns` 4417-4423, `_handler_response` 4426-4475,
    `_constructed` 4478-4491, `_is_none_type` 4494-4497, `_class_named` 4500-4554.
16. **Follow a handler argument to the function it names.** `_handler_paths` 1246-1255,
    `_entry_handlers` 1258-1289, `_called_object` 1292-1307, `_handler_symbol` 4315-4328,
    `_walked_handler` 4557-4668, `_Stack` 4672-4679, `_names_function` 4682-4685,
    `_decorator_stack` 4688-4727, `_handed_back` 4730-4742, `_maker` 4745-4749, `_blocked`
    4752-4776, `_written` 5699-5704, `_bound_methods` 5707-5734.
17. **Read the verbs a chain serves.** `_root_verb` 2537-2548, `_root_method_kind`
    2551-2558, `_verb_of` 2561-2567, `_narrowed_verbs` 5610-5679, `_narrowing_verbs`
    5682-5696, `_unread_verbs` 5737-5740, `_walked_verbs` 5743-5779.
18. **Turn a class handler into one row per method it serves.** `_with_tail` 4912-4918,
    `_class_view` 4921-5005, `_owner_rows` 5008-5042, `_changed_router` 5188-5228,
    `_configured_router` 5231-5246, `_view_class` 5249-5274, `_below` 5277-5287,
    `_class_rows` 5290-5420, `_member_routes` 5423-5493, `_decorated_function` 5496-5510,
    `_decorated_members` 5513-5544, `_narrowed_rows` 5547-5567, `_class_members` 5570-5607.
19. **Read what a handler's parameters demand of a request.** `_row_parameters`
    3236-3355, `_dependency_calls` 3358-3388, `_embeds_one` 3416-3445, `_embedded_body`
    3448-3492.

**Rest that fits no job (finding):** `_declares_a_hop` 3513-3532 has no caller anywhere
(src, tests, scripts). `shapes/chains.py:395` says the gate it served "is gone". It is
dead code (10 code lines).

**Other findings (log, do not fix in the move):**
- `_below` (5277, by `Dispatch`) and `_subtype_of` (3495, by a supertypes map) answer
  the same question ("is this type one of these, or below one") from two sources.
- Comments outside the file name fluent functions that do not exist: `fluent._with_authority`
  (`shapes/arguments.py:220`), `fluent._class_path` (`shapes/chains.py:211`),
  `fluent._entry` (`endpoint_attributes.py:284`).

### A3. Who calls whom between the jobs

Numbers are the jobs above. "a -> b" = a calls b.

- 1 -> 2, 3, 4, 5, 6, 7, 10, 11, 12, 13 (`_chooses_under_tests`), 17 (`_root_verb`,
  `_root_method_kind`).
- 7 -> 8, 13 (`_class_paths`), 14 (`_composed_field`, `_with_request_options`).
- 8 -> 3, 4, 6 (`_wrapper_methods`, `_any_method_doubted`), 9, 10, 11 (`_order_of`,
  `_placed`), 13 (`_url_arguments`, `_url_writes`), 14 (`_composed_address`,
  `_expression_destinations`), 15, 16 (`_handler_paths`), 17, 18 (`_class_view`,
  `_with_tail`), 19.
- 5 -> 3, 12 (`_mounts`), 16 (`_entry_handlers`, `_handler_symbol`).
- 12 -> 4 (`_EntryPoints`), 3, 11 (`_order_of`), 16 (`_handed_back`).
- 18 -> 4, 3 (`PATH_TAIL`), 12 (`_bound_owners`), 16 (`_blocked`, `_decorator_stack`),
  17 (`_narrowed_verbs`).
- 6 -> 4, 16 (`_handler_paths`), 18 (`_below`).
- 13 -> 4, 18 (`_below`).  10 -> 4, 16.  17 -> 4, 16.  15 -> 4.  19 -> 4, 15
  (`_subtype_of`).  2 -> 3, 4, 15 (`_declared_returns`).  9 -> 4.  11 -> 4, 3.  14 -> 4, 3.
- **Cycles:** inside the file, only the self-recursion of `_derive` and of
  `_derive_captured` (each calls itself with a narrower reading). Between jobs there is
  one: 5 <-> 12 (`_run_entry_points` calls `_mounts`; `_mounts` reads `_EntryPoints` and
  calls `_fallback_word`). The proposal breaks it (A5).

**The core and its state.** There is no big class. The per-caller core is the frozen
record `_DeriveContext`, built in `run` once per caller (577-629) and narrowed with
`dataclasses.replace` (`path`, `prefixes`, `per_caller`, `root`). Its mutable fields are
per-RUN accumulators that `run` creates once and shares by reference with every
per-caller context:

| state (all `context.X`) | written by | read by |
|---|---|---|
| `rows`, `seen`, `exact`, `metadata`, `bindings`, `candidates` | 8 | 1 (writes), 11 (`_settle`) |
| `refusals`, `unread`, `unread_prefixes`, `not_read` | 8 (via `file_*`) | 1 |
| `registrations` | 9 (`_registered`) | 1 |
| `recipe_roots` | 9 (`_recipe_roots`) | 1 |
| `dependency_calls` (per-run memo) | 19 (`_dependency_calls`) | 19 |
| `facts.referenced` (per-run list) | 8, 15 (`argument_descriptor`) | single_call-shared rule |
| `judged`, `mounts`, `routers`, `request_flow`, `conditions`, `class_dispatch`, `verb_fields`, `client_base`, `response_fallback`, `parameter_rules`, `model_fields`, … | 1 only | 6, 8, 10, 12-19 |
| `values`, `workspace`, `path`, `caller`, `catalog`, `method_symbols` | 1, 7 (`path`) | every reader |

Per-load memos go through `workspace.once(builder)`, keyed by the builder OBJECT
(`ports/workspace.py:46`): `_field_types`, `_bound_owners`, `_declared_returns`,
`_class_members`, `_decorated_members` (plus imported ones). Each must stay ONE
definition, imported where used, or the memo splits in two.

### A4. Proposed modules

`engines/fluent.py` becomes the package `engines/fluent/` (precedent:
`shapes/__init__.py`, `stitch/__init__.py`). The package stays inside
`application/resolve/engines/`, so no import contract moves. Estimates = moved code +
the import lines each module needs (measured by name, ruff wrapping assumed).

| module | job (one sentence) | names (job no. from A2) | est. code |
|---|---|---|---|
| `__init__.py` | Exposes the engine's entry and its published capture set. | re-exports `run`, `PUBLISHED_PARTS`, `UNPUBLISHED_PARTS`; keeps the file docstring | ~6 |
| `engine.py` | Runs one fluent catalog over the module and writes its tables. | job 1 | ~350 |
| `catalog_words.py` | Reads and checks the engine's own catalog words. | job 2 | ~265 |
| `parts.py` | Names the capture words a fluent chain may carry. | job 3 | ~50 |
| `context.py` | Holds the records the readers pass to one another. | job 4 | ~120 |
| `entry_points.py` | Writes the `roots` rows of an `entry_point` catalog. | job 5 (without `_EntryPoints`, `_fallback_word`) | ~210 |
| `request_flow.py` | Reads where the code a request runs through tests its method. | job 6 | ~240 |
| `fan_out.py` | Splits one chain end into the readings a row is derived from. | job 7 | ~100 |
| `rows.py` | Derives the endpoint rows of one reading of a chain. | job 8 | **~645** (see A7) |
| `side_rows.py` | Builds the metadata, edge and existence rows beside an endpoint row. | job 9 | ~155 |
| `answering.py` | Decides which handler of one chain answers. | job 10 | ~115 |
| `route_order.py` | Orders the held-back routes that share a verb and a path. | job 11 | ~90 |
| `routers.py` | Reads which mounts serve each router of the module. | job 12 (+ `_fallback_word`) | ~210 |
| `urls.py` | Reads the `url` capture as the addresses it may be. | job 13 | ~325 |
| `addresses.py` | Composes one peer and path from the parts a chain states. | job 14 | ~280 |
| `responses.py` | Reads the response shape of a row. | job 15 | ~160 |
| `handlers.py` | Follows a handler argument back to the function it names. | job 16 | ~270 |
| `verbs.py` | Reads the verbs a chain serves. | job 17 | ~140 |
| `class_views.py` | Turns a class handler into one row per method it serves. | job 18 | ~450 |
| `parameters.py` | Reads what a handler's parameters demand of a request. | job 19 | ~230 |

Sum ~4,410 code lines (+340 for repeated import lines). Largest after the pure move:
`rows.py` ~645; next `class_views.py` ~450. After step 8b (A7/A8): largest is
`class_views.py` ~450, `rows.py` ~520 (8b) or ~430 (8b + 8c).

Single-user constants move with their one user and stay private (`_READ_BY`, `_SENDS_TO`
to `rows`; `_CONCAT`, `_PARAMETER`, `_MERGE`, `_INEXACT_TEMPLATE` to `urls`;
`_OPTION_CAPTURES` to `addresses`; `_INIT` to `responses`; `_DIRECTIONS`,
`_HANDLER_RETURN` to `catalog_words`; `_EVERY_METHOD` to `request_flow`; `_REDACTOR` to
`side_rows`). `parts.py` keeps only the words two or more modules read.

**Core and collaborators (composition).** The core stays `_DeriveContext` (rename
`DeriveContext`): one frozen record per caller, the only holder of the per-run
accumulators and memo (`seen`, `exact`, `dependency_calls`, `candidates`, …). `run`
builds it exactly as today, so every scope stays exact. Its interface is its fields;
the readers are free functions that take it (no methods, no inheritance, no mixin). The
write interface is small and stays where it is: `rows.derive_captured` (rows, seen,
exact, metadata, bindings, candidates, the four question maps), `side_rows.registered`
and `side_rows.recipe_roots` (registrations, recipe_roots), `parameters`'
`_dependency_calls` (its memo). Every other module only reads it.

### A5. Import cycles

The proposed module graph is acyclic (checked by script over every name each module
uses). Layers, inner first:

`parts`, `context` -> `handlers` -> `verbs`, `answering`, `route_order`, `responses`,
`addresses`, `side_rows` -> `routers` -> `entry_points`, `class_views` -> `urls`,
`request_flow`, `parameters`, `catalog_words` -> `rows` -> `fan_out` -> `engine` ->
`__init__`.

- The one job cycle (5 <-> 12) is broken by moving `_EntryPoints` to `context.py` and
  `_fallback_word` (its only caller is `_mounts`) to `routers.py`.
- `_DeriveContext`'s string annotations name `_Kept`, `_Judged`, `_Candidate`,
  `_ClassDispatch`, `_ResponseFallback`, `_RequestFlow`; all six move into `context.py`
  with it, so `context.py` imports no fluent module.
- `_below` is read by `urls`, `request_flow` and `class_views`; it stays in
  `class_views.py`, which imports neither of the other two.
- No submodule imports from `__init__.py`. `shapes/chains.py` still imports nothing from
  `engines/` (`tests/architecture/test_chain_walk_module.py`).

### A6. Risks

- **Private names that cross modules: 83.** By target module: `context` 10, `catalog_words`
  10, `parts` 9, `handlers` 8, `side_rows` 7, `verbs` 6, `responses` 5, `addresses` 4,
  `urls` 4, `routers` 4, `answering` 3, `class_views` 3, `request_flow` 3, `route_order` 3,
  `entry_points` 1, `fan_out` 1, `parameters` 1, `rows` 1. Proposal: drop the leading `_`
  on exactly these 83 names (`_DeriveContext` -> `DeriveContext`, `_url_arguments` ->
  `url_arguments`, …). Names used in one module keep their `_`. Do it as ONE rename commit
  after the moves (A8 step 9), not inside the moves, so each move commit stays a pure
  move. Guard texts that name a renamed symbol change in that commit
  (`_Judged(None, ANSWERS)` in `fluent.a-chain-whose-every-handler-passes-on-is-no-row`;
  `_address_of`, `_composed_address` in two others).
- **Tests that reach private names through `fluent.`** (all must name the new module):
  - `test_fluent_registrations.py` 3800-3925: `_composed_address`, `_against_client_base`,
    `_assembled_text`, `_partly_read`, `_one_assembled`, `_each_callers_url`,
    `_inexact_but_whole` -> `addresses` / `urls`.
  - **`test_fluent_registrations.py:3847, 3913`: `monkeypatch.setattr(fluent, "_client_of",
    …)`.** Must target `fluent.addresses`, where `_against_client_base` looks the name up.
    Do NOT re-export private names from `__init__.py`: a re-export would make this patch
    land on the package and silently not reach the code.
  - `test_values.py:3765`: `fluent._assembled_text` -> `urls`.
  - `test_pass_through.py:33`: `from ...engines.fluent import _judged_of` -> `answering`.
  - `test_django_rest_framework.py:310`, `test_django_admin.py::test_a_changed_by_that_is_not_well_formed_is_refused`:
    `fluent._class_dispatch` -> `catalog_words`; `fluent.HANDLER_THROUGH` is a
    re-import from `shapes/chains.py`, so name it from there.
  - `tests/architecture/test_published_parts_are_complete.py:19` works through the
    `__init__` re-export; `fluent.run` callers (`endpoints._ENGINES`,
    `test_fluent_registrations.py:183`, `test_call_engines` helpers) work through it too.
- **`scripts/guard_check.py`: 70 edits on `_FLUENT` (69 guards; each anchor is found
  once today).** By target module: `rows` 26 (all in `_derive_captured`), `addresses` 17,
  `route_order` 7, `urls` 5, `answering` 4, `engine` 3 (`run` 429, 651, 661),
  `catalog_words` 3, `context` 2 (`_Kept`), `routers` 1 (`_mounts` 2748), `verbs` 1
  (`_verb_of`), `fan_out` 1 (`_derive` 1589).
  Each move commit points the moved edits' `path=` at the new file (one constant per
  module, e.g. `_FLUENT_ROWS`). `test_guard_pins.py::test_every_guard_anchor_still_occurs_
  where_the_registry_says` fails fast on any edit left behind. Checked: every name a
  guard's `replace` text brings in (`_Judged`, `ANSWERS`, `_address_of`,
  `_composed_address`, `verb`, `text`, `captures`) is in scope in the planned target
  module, so no disabled guard turns into a `NameError` that fails a test for the wrong
  reason.
- **Docs in `docs/components/`:** `D02-catalog-schema.md:2960` (`fluent._changed_router`
  -> `class_views`), `:3137` (`fluent._composed_address` -> `addresses`). About 15 code
  comments in other modules name `engines/fluent.py` or `fluent._x`; they are prose and can
  follow in the same commits.
- **`workspace.once` builders** (`_field_types`, `_bound_owners`, `_declared_returns`,
  `_class_members`, `_decorated_members`): one definition each, imported. `_bound_owners`
  is read by `routers` and `class_views`; `_declared_returns` by `responses` and
  `catalog_words`. A copy instead of an import would build each twice per load.
- No module-level mutable state. `_REDACTOR` (built once at import) and the frozensets
  move as they are.

### A7. Not a pure move

- **`_derive_captured` is 545 code lines in one function.** A pure move gives `rows.py`
  ~645 code lines: under the 800 hard limit (reason: one function, and splitting it is
  not a move), over the 500 target. To reach the target it must be cut, which changes no
  behaviour but is an extraction, not a move:
  - **8b — the chain's columns (no re-indent).** Lines 1719-1970 (verbs, narrowing, doubt,
    path kind, destinations, response, handler, link, media, the refusal, the prefixes;
    ~135 code) become `columns.py::read_columns(end, captures, context, direction,
    answering, last_handler, reads_link) -> ChainColumns | None` (None = refused, the
    refusal already filed). It sits at the same 4-space depth, so its 6 guard anchors keep
    their text and only change `path=`. It reassigns `end` (inexact) and `verbs`/`verbless`
    (narrowed): the record returns all three. Result: `rows.py` ~520, `columns.py` ~230.
  - **8c — the served path (re-indents).** Loop lines 1996-2031 (unrooted refusal,
    canonicalisation) and 2046-2104 (query split, tail, mount join, `empty_path` refusal,
    unread prefix, `path_prefix`) become two functions returning `None` where the loop
    now `continue`s; the `serving` and `answering is None` checks (2034-2039) stay in the
    loop between them, in today's order. 8 guard anchors (2004, 2007, 2009, 2015, 2020,
    2046, 2076, 2079) lose 4 spaces and must be rewritten. Result: `rows.py` ~430.
- Deleting `_declares_a_hop` (dead) is a deletion, not a move: own commit, or log it.

### A8. Order (one commit each; `ruff`, `lint-imports`, the type check and `pytest` pass after each)

1. `git mv engines/fluent.py engines/fluent/engine.py`; add `__init__.py` (docstring +
   re-exports). Point `_FLUENT` at `engine.py`; retarget the test reach-ins and the
   `monkeypatch` to `fluent.engine`.
2. Leaves: `parts.py`, `context.py` (moves `_EntryPoints` too).
3. `handlers.py`, then `verbs.py`, `answering.py`.
4. `route_order.py`, `routers.py` (+ `_fallback_word`), `entry_points.py`.
5. `responses.py`, `parameters.py`, `side_rows.py`.
6. `addresses.py` (retarget the `monkeypatch` here), `urls.py`.
7. `class_views.py`, `request_flow.py`, `catalog_words.py`.
8. `rows.py`, `fan_out.py`; `engine.py` keeps `run` and `_own_candidates`.
   8b, 8c: the extractions of A7 (only with approval).
9. Rename the 83 cross-module names to public names (one commit; guards and tests follow).
10. Optional: delete `_declares_a_hop`; fix the three stale comment names.

Each step also runs `scripts/guard_check.py` for the guards it moved (the anchor test
covers presence; the harness covers that each named test still fails when disabled).

### A9. As built (2026-12-10)

- The package has 24 modules with `__init__.py`, not 20. Task 4B added `columns.py`
  (8b), `served_paths.py` (8c), `row_parts.py` and `identities.py` (the rest of
  `_derive_captured`).
- 8c's served path went to `served_paths.py`, not into `rows.py`: with it, `rows.py`
  would have been 547 code lines, over the 500 target, and the ratchet does not let a
  file come back over 500.
- Step 9 renamed 94 names (fluent 88, supertype_derived 6). 17 of them take another
  public name (for example `_mounts` -> `mounts_of`), because the bare name is a local
  in a module that imports them (task 4C report).

---

## B. `application/resolve/engines/supertype_derived.py`

### B1. Size

- **564 code lines** (985 physical; the module docstring is 111 lines and does not count).
- No class over 300 lines. Largest functions: `_matches` 355-499 (145 phys, 105 code),
  `_bound` 502-558 (57/44), `_validate_matches` 897-949 (53/51), `_correlated` 737-781
  (45/28).

### B2. Jobs

1. **Write the rows and the gaps of one catalog.** `run` 241-284, `gaps` 287-321,
   `_reason` 324-352, `_row` 875-894, `_UNREADABLE` 163-168, `_AMBIGUOUS` 177-181,
   `_UNCORRELATED` 189-194, `_CONTENDED` 200-205.
2. **Check the catalog's words.** `_REQUIRED_MATCHES` 143, `_REQUIRED_MARKER` 144,
   `_MEMBERS` 145, `_OPTIONAL_TYPES` 147, `_BINDING_METHOD` 151, `_DELEGATING_BEAN` 152,
   `CLIENT_KEYS` 155, `_validate_matches` 897-949, `validate_client_keys` 952-966,
   `_validate_call` 969-985.
3. **Match each implementer to the generated base it serves.** `_ClassMatch` 209-238,
   `_matches` 355-499, `_bound` 502-558, `_matched` 561-585, `_Identities` 589-611,
   `_served` 614-625, `_delegating_beans` 628-657, `_superclass_of` 660-665,
   `_handler_pool` 668-683, `_delegate_form_applies` 686-706, `_extends` 709-718,
   `_reaches` 721-734, `_correlated` 737-781, `_methods_by_class` 784-810, `_parents`
   813-829, `_inherited_names` 832-857, `_decapitalized` 860-872.

No rest.

### B3. Who calls whom

1 -> 2 (`_validate_matches`), 3 (`_matches`, `_ClassMatch`, `_decapitalized`).
3 -> 2 (`_BINDING_METHOD`). 2 -> nothing. No cycle. No class with state; `_matches` is
re-walked by `run` and by `gaps` (by design: one runs before the ledger reset, one
after). No memo; `cached_value_index` keeps its own scope.

Outside callers: `endpoints._ENGINES` (`supertype_derived.run`), `service_identity.py:60`
(`supertype_derived.gaps`), `rpc_hops.py:47` (`CLIENT_KEYS`, `validate_client_keys`),
`injected_client.py:79` (`_served`, a private name already crossing modules).

### B4. Proposed modules (package `engines/supertype_derived/`)

| module | job | names | est. code |
|---|---|---|---|
| `__init__.py` | Exposes the engine's entries. | re-exports `run`, `gaps`, `CLIENT_KEYS`, `validate_client_keys`; keeps the docstring | ~6 |
| `engine.py` | Writes the rows and gaps of one catalog. | job 1 | ~125 |
| `catalog_words.py` | Checks the catalog's words. | job 2 | ~85 |
| `matching.py` | Matches each implementer to the generated base it serves. | job 3 | ~375 |

Largest: `matching.py` ~375.

### B5. Import cycles

`catalog_words` <- `matching` <- `engine` <- `__init__`. None.

### B6. Risks

- Private names crossing: `_validate_matches`, `_matches`, `_ClassMatch`, `_decapitalized`,
  `_BINDING_METHOD`, and `_served` (already imported by `injected_client.py:79`). Propose
  `validate_matches`, `matches`, `ClassMatch`, `decapitalized`, `BINDING_METHOD`, `served`.
- Tests import no private name of this file. `rpc_hops.py` works through the
  re-exports (or names `catalog_words` directly).
- `guard_check.py`: 9 edits, all into `matching.py` (`_matches` 409, 466, 478;
  `_Identities` 609; `_delegate_form_applies` 701, 703; `_handler_pool` 682;
  `_inherited_names` 856; `_bound` 556). They spell the path as a literal string, not a
  constant: 9 path edits.
- Docs: `D02-catalog-schema.md:4912` names `supertype_derived.validate_client_keys`
  (still true through the re-export); `docs/COVERAGE.md:3501` and
  `docs/open-issues.md:1064` name the file path.

### B7. Not a pure move

Nothing.

### B8. Order

1. `git mv` to `engines/supertype_derived/engine.py`, add `__init__.py`; retarget the 9
   guard paths.
2. `catalog_words.py`, then `matching.py` (retarget the guards and
   `injected_client.py:79`).
3. Rename the 6 crossing names (with the fluent rename commit, or alone).
