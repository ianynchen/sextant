# Python Celery, part 1: tasks, direct calls and sends — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** every Celery task of a Python module is an inbound `celery` row and a root, a direct call of a task has its edge, and every send on a task of the module is a hop to the task's function.

**Architecture:** a `fluent` catalog reads the task decorators (root `task`/`shared_task`, step `__call__`, handler argument 0); a value model makes the decorated name walk to the function; a new catalog word `handler_sends` and a pass beside `dispatch_hops` turn sends into `hops`; `send_task` is a `single_call` outbound row, dropped and turned into a hop where the module serves the name. Two engine rules: a subscripted class is the class (D5), and the self-call drop writes a hop for a path-named protocol (D8).

**Tech Stack:** Python 3.14 (floor 3.12), DuckDB, catalogs in YAML, `uv` for the fixture environment, pytest.

**Spec:** `docs/superpowers/specs/2026-12-21-python-celery-design.md` (§5a–§5d, §6 D1–D5 and D8; approved 2026-12-21). Parts 2 (§5e) and 3 (§5f) get their own plans.

## Global Constraints

- Worktree `/private/tmp/claude-501/-Users-yining-programming-ai-sextant/aa20223c-baf4-4e27-b3f8-a38dc11144ef/scratchpad/wt-celery`, branch `feat/python-celery`, base `origin/main` 951c222e. Never commit `.serena/` or `.superpowers/`. Commit messages end with `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`.
- Commit hook: run commits as `PYTHONPATH=$PWD/src PATH=/Users/yining/programming/ai/sextant/.venv/bin:$PATH git commit ...` (the worktree has no `.venv`; never install into the main checkout's `.venv`).
- Tests: `PYTHONPATH=src /Users/yining/programming/ai/sextant/.venv/bin/pytest -q -p no:cacheprovider --basetemp=/private/tmp/claude-501/-Users-yining-programming-ai-sextant/aa20223c-baf4-4e27-b3f8-a38dc11144ef/scratchpad/pt <files>`; delete the basetemp folder after each task (full literal path, its own `rm -rf` call).
- Celery 5.7.0 is the measured version (`celery/app/base.py:645`, `celery/utils/imports.py:123-142`).
- Protocol value: `celery`. Inbound row method column: `task`. Metadata kind for `queue=`: `task_queue` (Temporal's).
- Default task name: `<module>.<function>`, the module spelled as Python imports it (`bookwyrm/emailing#send_email` → `bookwyrm.emailing.send_email`).
- Send methods: `delay`, `apply_async`, `apply`, `delay_on_commit`, `apply_async_on_commit`. View methods: `s`, `si`, `signature`.
- No framework name in engine source (`tests/architecture/test_source_rules.py::FRAMEWORKS`); protocol names stay out of `storage/`.
- Every new catalog word or value gets an entry in `tests/architecture/vocabulary.yml` `approvals` with `approved_by: user`, `approved_on: 2026-12-21`, `reference: docs/superpowers/specs/2026-12-21-python-celery-design.md §6 D<n>`.
- Ruled: a wrong `resolved` is a lie; unknown only where the code is absent; per-path rows; test code is skipped; no model of a library method's body.

## Review Focus

1. A module that imports a task from another package of the same module (`from app.tasks import send_email`; `send_email.delay()` in a view) — the hop must still reach the function across the import; pinned by Task 5's `test_a_send_on_an_imported_task_is_a_hop`.
2. A send on a value the walk does not follow to a task (a parameter nothing in the module passes, a task from a library) — no hop and no wrong hop; pinned by Task 5's `test_a_send_on_an_unread_receiver_gives_no_hop`.
3. A task registered with `name="x"` and called by `send_task("x")` in the same module — no outbound row, one hop; pinned by Task 6.
4. A module with Celery and no tasks (only `Celery(...)` and `send_task` to another service) — one outbound row, no inbound row, nothing dropped; pinned by Task 6's `test_a_send_task_to_a_name_the_module_does_not_serve_is_outbound`.
5. A task defined inside an `if` at module level (`if settings.X:` then `@shared_task def f`) — the row still comes from the decorator call; pinned by Task 4's `test_a_task_defined_under_a_test_is_a_row`.

---

### Task 1: The Celery fixture and probe

**Files:**
- Create: `fixtures/orders-celery/pyproject.toml`, `fixtures/orders-celery/uv.lock`, `fixtures/orders-celery/README.md`
- Create: `scripts/probes/celery_rules.py`, `scripts/probes/celery_rules.md`
- Modify: `.sextantignore` (add `fixtures/orders-celery/`), `tests/fixture_python.py` (`PRIMED_PYTHON_FIXTURES` + `"orders-celery"`), `tests/conftest.py` (session fixture `orders_celery_env`, the `orders_pubsub_env` form), `scripts/guard_check.py` (the fixture list near `"orders-pubsub"`, line ~12869)

**Interfaces:**
- Produces: fixture `orders_celery_env() -> Path`; probe RULE lines that Tasks 4–6 quote as `by: scripts/probes/celery_rules.md`.

- [ ] **Step 1:** `pyproject.toml` as `orders-pubsub`'s, dependencies `["celery==5.7.0"]`, `[tool.uv] package = false`. Run `uv lock --project fixtures/orders-celery` then `uv sync --frozen --project fixtures/orders-celery`. Expected: `fixtures/orders-celery/.venv/lib/python*/site-packages/celery/__init__.py` exists, `__version__ = '5.7.0'`.
- [ ] **Step 2:** write `scripts/probes/celery_rules.py` (run as `fixtures/orders-celery/.venv/bin/python -I scripts/probes/celery_rules.py`): it imports Celery, builds `Celery("probe")` and prints one `RULE` line per fact, each computed, never typed: (1) bare `@app.task` on a function gives a task whose `.name` is `<module>.<function>`; (2) `@app.task(name="x")` gives `.name == "x"`; (3) `@app.task(queue="q")` gives `.queue == "q"`; (4) `@shared_task` bare and with keywords, the same two names; (5) calling the task object runs the function in process (return value equals the function's); (6) `Task` defines `delay`, `apply_async`, `apply`, `s`, `si`, `signature`, and `celery.contrib.django.task.DjangoTask` defines `delay_on_commit`, `apply_async_on_commit` (check with `hasattr` on the classes); (7) `Celery.send_task` takes the name as parameter 0, `name` (`inspect.signature`); (8) `Celery[object]` is a generic alias whose call constructs a `Celery` (`type(Celery[object]("p")) is Celery`). Save its output in `celery_rules.md` with the command and the version line, as `google_cloud_pubsub_python_rules.md` does.
- [ ] **Step 3:** run it. Expected: 8 `RULE` lines, all true, the `.md` matches the output.
- [ ] **Step 4:** add the fixture to `.sextantignore`, `PRIMED_PYTHON_FIXTURES`, `conftest.py`, and the `guard_check.py` list. Run `PYTHONPATH=src …/pytest -q tests/architecture/test_probe_provenance.py`. Expected: PASS.
- [ ] **Step 5:** commit `test: orders-celery fixture and the Celery rules probe`.

### Task 2: A subscripted class is the class (D5)

**Files:**
- Modify: the value walk's reading of a call's result — `src/sextant/application/resolve/values/returns.py` (the R37 "Calling a class constructs it" branch, line ~150) or `values/stated.py` where a library call's result has no value model; the implementer puts the rule where `bound_receivers` today writes "is what the library call … `__class_getitem__` returns, which no value model states" stops being reached.
- Test: `tests/application/test_receiver_binding.py`

**Interfaces:**
- Produces: a static call `<owner>#__class_getitem__` (the scanner's form for `C[T]`, `ingress/extract/python/protocols.py:31`) answers the class object of `<owner>` (`Answer(kind=LITERAL, value=<owner>, literal_kind=SYMBOL, class_object=True)`), so `C[T](...)` constructs `C` by the existing R37 rule.

- [ ] **Step 1: failing test** `test_a_call_of_a_subscripted_class_constructs_the_class`: module `class Box:\n    def __class_getitem__(cls, item): return cls\n    def put(self): pass\nbox = Box[int]()\nbox.put()`; assert the `put` call site binds to owner `app/main/Box#`, resolution `resolved`. Add `test_a_subscripted_library_class_binds_its_methods` with the Celery fixture (`Celery[object]("p").task` binds to `celery/app/base/Celery#`).
- [ ] **Step 2:** run. Expected: FAIL; the receiver is reported `external` / "which no value model states".
- [ ] **Step 3:** implement the rule. A `__class_getitem__` call with no owner stays as today.
- [ ] **Step 4:** run the two tests and `tests/application/test_receiver_binding.py`, `tests/application/test_values.py`. Expected: PASS.
- [ ] **Step 5:** commit `feat: a subscripted class is the class (D5)` with the `docs/value-reading-scenarios.md` row ("A class subscripted with a type argument, `C[T](...)`" → the class, Java erasure; the test names).

### Task 3: Two fluent words — the qualified default name and root metadata (D2, D3)

**Files:**
- Modify: `src/sextant/application/resolve/shapes/inbound_routes.py` (`validated_word_fallback`, `fallback_word`, `WordFallback`), `src/sextant/application/resolve/engines/fluent/words.py` (`_path_fallback`: accept the word on a route catalog), the fluent root reading in `shapes/chain_entries.py` (root `metadata`), and where fluent rows emit `endpoint_metadata` (`engines/fluent/columns.py` / `row_parts.py`, the `metadata` list `engine.py:157` inserts)
- Test: `tests/application/test_fluent_words.py` (create if absent; otherwise the file that tests `validated_word_fallback`), `tests/architecture/vocabulary.yml`

**Interfaces:**
- Produces: `path_fallback: { name: qualified_construct_name }` — the handler's module with `/` as `.`, a `.`, then its name (`app/tasks#send_email` → `app.tasks.send_email`); accepted on any `fluent` catalog; `lower`/`replace`/`drop_suffixes` still apply only with `name: construct_name`.
- Produces: root key `metadata: [{ keyword: <name>, kind: <kind> }]` — one `endpoint_metadata` row per written keyword, `kind` as given, value the keyword's argument read by the value walk (an unread value: the row with its reason, as other metadata rows are).

- [ ] **Step 1: failing tests:** `test_the_qualified_fallback_joins_module_and_function` (`fallback_word` on `app/tasks#send_email` → `"app.tasks.send_email"`); `test_a_route_catalog_may_name_the_qualified_fallback` (loading a `fluent` catalog with `protocol`/`direction` and `path_fallback: {name: qualified_construct_name}` does not raise); `test_construct_name_is_still_refused_on_a_route_catalog` (the old refusal stays for `construct_name`); `test_a_root_metadata_keyword_becomes_a_metadata_row` (a throwaway catalog in the test, root `metadata: [{keyword: queue, kind: task_queue}]`, program writing `queue="emails"` → one `endpoint_metadata` row `kind=task_queue`, value `emails`).
- [ ] **Step 2:** run. Expected: FAIL (refusal / no row).
- [ ] **Step 3:** implement. The qualified form needs the handler symbol, which the chain row already has; the rest of `path_fallback` reads as today.
- [ ] **Step 4:** add vocabulary approvals: `qualified_construct_name` (catalog value: `name`), `metadata` (catalog key; it takes no string value). Run the tests and `tests/architecture/test_vocabulary_ratchet.py`. Expected: PASS.
- [ ] **Step 5:** commit `feat: fluent qualified default name and root metadata (D2, D3)`.

### Task 4: Tasks are inbound rows; direct calls reach the function (D1, §5a, §5b)

**Files:**
- Create: `src/sextant/catalogs/celery-tasks.yml`, `src/sextant/catalogs/value-models/celery.yml`
- Modify: `src/sextant/domain/closed_sets.py` (`Protocol.CELERY = "celery"`, with the comment block the other members carry), `tests/domain/test_closed_sets.py`, `tests/architecture/test_source_rules.py` (`PROTOCOLS` + `"celery"`), `tests/architecture/vocabulary.yml` (approvals: `celery` protocol member and catalog value; `task` as a method value)
- Test: `tests/application/test_python_celery.py` (create; the `test_python_pubsub.py` form, libraries from `orders_celery_env`)

**Interfaces:**
- Consumes: Task 2 (weblate's app form), Task 3 (`qualified_construct_name`, root `metadata`).
- Produces: inbound rows `protocol=celery`, `method=task`, `path=<task name>`, `handler=<function>`, catalog id `celery-tasks`; root `inbound_endpoint` for each.

Catalog (`celery-tasks.yml`), `style: fluent`, `protocol: celery`, `direction: inbound`, `detect.coordinates: [celery]`, `measured` by the probe:

```yaml
matches:
  path_fallback: { name: qualified_construct_name }
  roots:
    - { owner: celery.app.base.Celery, method: task,
        captures: { http_method: task, url: { keyword: name }, handler: { arg: 0 } },
        metadata: [{ keyword: queue, kind: task_queue }] }
    - { owner: celery, method: shared_task,           # the owner as the facts spell celery's module
        captures: { http_method: task, url: { keyword: name }, handler: { arg: 0 } },
        metadata: [{ keyword: queue, kind: task_queue }] }
  steps:
    - { method: __call__, captures: { handler: arg0 } }
  terminal: [task, shared_task, __call__]   # the last terminal reached wins: bare = the root, factory = __call__
```

If `http_method` refuses a non-verb literal, the method value is set by the word the engine already uses for a literal method (the implementer rules and ledgers it; the value stays `task`).

Value model (`value-models/celery.yml`), the two-use entry (django.yml's `login_required` form): `{ owner: celery.app.base.Celery, method: task, result_calls: arg0, result_returns: arg0, by: scripts/probes/celery_rules.md }` and the same for `shared_task`.

- [ ] **Step 1: failing tests** in `test_python_celery.py`, each a small program, rows as `(direction, path, method, handler, resolution)`:
  - `test_a_factory_task_is_one_inbound_row_named_by_its_module` — `app = Celery("p")\n@app.task(queue="emails")\ndef send_email(x): ...` in `app/tasks.py` → `[("inbound", "app.tasks.send_email", "task", "app/tasks#send_email", "resolved")]`, plus one `endpoint_metadata` row `task_queue` = `emails`.
  - `test_a_bare_task_is_one_inbound_row` — `@app.task` bare → same path.
  - `test_a_named_task_takes_its_name` — `@app.task(name="export-products")` → path `export-products`.
  - `test_a_shared_task_bare_and_with_keywords` — both forms → two rows.
  - `test_a_task_on_a_subscripted_app_is_a_row` — `app = Celery[Task]("p")` (weblate's form) → the row.
  - `test_a_task_defined_under_a_test_is_a_row` (Review Focus 5) — the decorated function inside `if settings.X:` → the row.
  - `test_every_task_is_a_root` — `roots` has `inbound_endpoint` for the handler.
  - `test_a_direct_call_of_a_task_is_an_edge_to_its_function` — `send_email(1)` in `def run()` → `call_edges` from `run` to `app/tasks#send_email`, both forms.
  - `tests/domain/test_closed_sets.py::test_celery_is_a_protocol` — `Protocol.CELERY.value == "celery"`.
- [ ] **Step 2:** run. Expected: FAIL (no rows; `AttributeError` on `Protocol.CELERY`).
- [ ] **Step 3:** add the member, the two catalog files and the vocabulary approvals.
- [ ] **Step 4:** run `tests/application/test_python_celery.py tests/domain/test_closed_sets.py tests/architecture/`. Expected: PASS.
- [ ] **Step 5:** commit `feat: Celery tasks are inbound rows and roots (D1, §5a, §5b)`.

### Task 5: Sends are hops to the task's function (D4, §5c)

**Files:**
- Create: `src/sextant/application/resolve/passes/handler_sends.py`
- Modify: `src/sextant/application/ports/catalogs.py` (read `handler_sends: {methods: [str], views: [str]}` from `matches`, validated: both lists of method names, `methods` non-empty), `src/sextant/application/resolve/passes/pipeline.py` (run after the endpoint rows exist and in the same reset window as `record_rpc_hops`/`record_dispatch_hops`, which share `hops`), `src/sextant/catalogs/celery-tasks.yml` (the block), `tests/architecture/vocabulary.yml` (approvals `handler_sends`, `methods`, `views` as needed)
- Test: `tests/application/test_python_celery.py`, `tests/application/test_handler_sends.py` (the pass alone, a throwaway catalog)

**Interfaces:**
- Consumes: Task 4's rows (`endpoints` with `catalog_id`, `handler`).
- Produces: `record_handler_sends(workspace: Workspace, catalogs: Sequence[Catalog]) -> None` — inserts into `hops` (`caller`, `ordinal`, `protocol`, `path`, `handler`, `evidence`) one row per (send site, path, function): `protocol` the catalog's, `path` the row's path, `handler` the function. A site whose receiver reaches no handler of the catalog's rows writes nothing.

Rule: for each call site named in `methods`, walk its receiver with the reader the receiver binder uses (`PRODUCER_CALLED_OBJECT`, `passes/receiver_paths.py:117`), each path apart (rule 1); a path that reaches a function which is the `handler` of a row of this catalog gives a hop to it. A call named in `views` hands its receiver on: the walk treats the view call's result as its receiver (where a send's receiver is a view call's result, the walk continues into that call's receiver). Cost: one receiver walk per named send site on the resolve's shared value index; no other read (GUIDELINES §8.7).

- [ ] **Step 1: failing tests:**
  - `test_a_delay_on_a_task_is_a_hop_to_its_function` — `send_email.delay(1)` in `def run()` → one `hops` row `(app/main#run, <ordinal>, "celery", "app.tasks.send_email", "app/tasks#send_email")`; no `endpoints` row with `direction="outbound"`.
  - `test_each_send_method_is_a_hop` — `apply_async(args=(1,), queue="q")`, `apply()`, `delay_on_commit(1)`, `apply_async_on_commit()` → four hops.
  - `test_a_send_through_a_signature_is_a_hop` — `send_email.s(1).delay()`, `.si()`, `.signature()` → hops to `send_email`.
  - `test_both_decorator_forms_reach_the_function` — bare and factory tasks, one send each → two hops.
  - `test_a_send_on_an_imported_task_is_a_hop` (Review Focus 1) — task in `app/tasks.py`, send in `app/views.py` after `from app.tasks import send_email`.
  - `test_a_send_on_a_parameter_follows_its_callers` — `def later(t): t.delay()` called with `later(send_email)` → hop to `send_email`.
  - `test_a_send_on_an_unread_receiver_gives_no_hop` (Review Focus 2) — `def later(t): t.delay()` never called in the module → no hop row.
  - `test_handler_sends_refuses_an_empty_method_list` (loader) — `handler_sends: {methods: []}` raises `CatalogError` naming the catalog.
- [ ] **Step 2:** run. Expected: FAIL (no hops; unknown key refused).
- [ ] **Step 3:** implement the loader, the pass, the pipeline place and the catalog block. Docstring: the rule, the cost, the self-call ruling quoted.
- [ ] **Step 4:** run the two test files, `tests/application/test_dispatch_hops*.py`, `tests/architecture/`. Expected: PASS.
- [ ] **Step 5:** commit `feat: a send on a Celery task is a hop to its function (D4)`.

### Task 6: `send_task`, and the hop for a served name (D8, §5d)

**Files:**
- Create: `src/sextant/catalogs/celery-send-task.yml` (`style: single_call`, `protocol: celery`, `direction: outbound`, owner `celery.app.base.Celery`, method `send_task`, `channel_arg: { arg: 0, keyword: name }`, `measured` by the probe)
- Modify: `src/sextant/application/resolve/passes/self_calls.py` (`_PROTOCOLS["celery"] = None`; for a protocol with separator `None`, each dropped row also gives one hop per handler of the served path, at the dropped row's call site — the drop and the hop in one pass so they cannot disagree), docstring updated
- Test: `tests/application/test_python_celery.py`, `tests/application/test_self_calls.py` (the file that tests `self_calls`; create the actor arm if none)

**Interfaces:**
- Consumes: Task 4's inbound rows; `served_handlers(workspace, protocol)`.
- Produces: `hops` rows `(caller, ordinal, protocol, path, handler, evidence)` for dropped self-calls of `actor` and `celery`.

- [ ] **Step 1: failing tests:**
  - `test_a_send_task_to_a_name_the_module_does_not_serve_is_outbound` (Review Focus 4) — `app.send_task("billing.charge")`, no task of that name → `[("outbound", "billing.charge", …, "resolved")]`, no hop.
  - `test_a_send_task_to_a_served_name_is_a_hop` (Review Focus 3) — `@app.task(name="x")` and `app.send_task("x")` → no outbound row; one hop to the task function.
  - `test_an_actor_self_call_now_writes_its_hop` — the existing actor self-call fixture/test shape: the dropped row's call site has a hop to the key's handler. If an actor key row has no handler when `self_calls` runs (`record_key_handlers` names them later, `self_calls.py` docstring), the hop is written with `handler` NULL and the existing later pass fills it; the implementer reads the order and ledgers the ruling.
- [ ] **Step 2:** run. Expected: FAIL.
- [ ] **Step 3:** implement.
- [ ] **Step 4:** run the two files, `tests/application/test_rpc_hops*.py`, the actor tests (`grep -l "actor" tests/application/*.py`). Expected: PASS.
- [ ] **Step 5:** commit `feat: send_task, and a self-call by name is a hop (D8)`.

### Task 7: Real projects, the gates and the documents

**Files:**
- Modify: `scripts/field-expectations/py-bookwyrm.json`, `py-weblate.json` (re-recorded counts, each change read), `docs/COVERAGE.md` (Celery row → shipped part 1 with counts and gaps; the Django row at line ~2657: admin and DRF are built — `django-admin.yml`, `django-rest-framework.yml` — and the method test in a view body is built by #132/#134/#135, so "Not built" names only what is still not built), `docs/coverage/python.md` (Celery row: a protocol now; remove "not a protocol"), `docs/value-reading-scenarios.md` (rows for D2, D3, D4, D8), `docs/open-issues.md` (rows OI-493 and OI-633: "merged in #174" instead of "pending merge"), `CHANGELOG.md`, `docs/superpowers/specs/2026-12-21-python-celery-design.md` (state: part 1 built)

- [ ] **Step 1:** measure the module spelling first (spec §3b): for bookwyrm and weblate, compare each task row's default path with `<module>.<function>` as Celery forms it (the dotted file path below the source root). Expected: equal. If not, STOP and bring it to the user.
- [ ] **Step 2:** run `scripts/field_check.py` for `py-bookwyrm` and `py-weblate` (timebox: expected ~15 min each; kill at 45 min). Expected: bookwyrm 53 task rows, 88 hops (85 `.delay` + 3 `.apply_async`), 3 direct-call edges; weblate 122 task rows, ≥ 108 hops (60 + 42 + 5 + 1 on named tasks, plus signature sends), 22 direct-call edges; no existing row lost; zero wrong `resolved` rows. Every count that differs from these is read and explained in the ledger before the pins are re-recorded.
- [ ] **Step 3:** run the other 17 field pins (`field_check.py` all; timebox 2 h, kill at 4 h). Expected: 19/19 ok after the two re-recordings; any other change read and judged.
- [ ] **Step 4:** cost check (spec §5g): one Home Assistant run before (main) and after (branch), `/usr/bin/time -l`, timebox 30 min each. Expected: no change in wall time or peak memory beyond 5 %.
- [ ] **Step 5:** documents as listed. Run `scripts/check.sh --lint`, the full suite on 3.14 (`scripts/check.sh --tests`), the 3.12 floor in a scratch `uv` venv, and `scripts/check.sh --guards`. Expected: all green.
- [ ] **Step 6:** commit `docs: Celery part 1 — counts, COVERAGE, scenarios`; delete every scratch output (pytest basetemp, field-check copies) by full literal path.

## Principles check

Reference: `docs/value-reading-scenarios.md` ("Find it by role" and the value rows) and the spec's §4 table.

| Shape | Row of the reference | Mechanism |
|---|---|---|
| A decorator over a handler | "A marker on the handler…"; Flask `@app.route`, click `@cli.command` | `fluent` root, `__call__` step, `handler: arg0` |
| A decorator usable bare or with arguments | "A decorator usable bare or with arguments" (R5) | the two-use value-model entry |
| A call on a function value | R29: a `__call__` on a function value runs that function | existing edge rule |
| A send on an endpoint the module serves | the self-call ruling; `self_calls`, `rpc_hops` | D4 pass, D8 |
| `C[T](...)` | R37 (a subscript of a class makes a type; calling a class constructs it) | D5 |

| Rule | How the plan follows it |
|---|---|
| No new concept without the user | only D1–D5 and D8, approved 2026-12-21; each gets a vocabulary approval entry |
| Measured first | Task 1 probe; Task 7 Step 1 stops on a spelling difference |
| Field pins catch what the suite cannot | Task 7 Steps 2–3 |
| Optimize early | Task 5 cost line; Task 7 Step 4 |
| Clean up after every task | each task deletes its basetemp; Task 7 Step 6 |
