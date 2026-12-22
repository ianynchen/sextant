# Python Celery, part 2: periodic tasks in code — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** every `add_periodic_task(...)` call of a Python module is one `scheduled_work` row with its handler, kind, expression and name, and the handler is a scheduled root.

**Architecture:** a new engine style `scheduled_call` (one call carries the schedule and the handler) with the catalog `celery-beat.yml`. The handler is the function the signature stands for, by the walk `passes/handler_sends.py` already uses, moved to a shared module. The expression is printed by `shapes/chain_text.py`, which learns keyword arguments and a marked hole.

**Tech Stack:** Python 3.14 (floor 3.12), DuckDB, catalogs in YAML, pytest.

**Spec:** `docs/superpowers/specs/2026-12-21-python-celery-design.md` (§5e, §6 D6 and D9; approved 2026-12-21). Part 3 (§5f, settings) gets its own plan.

## Global Constraints

- Worktree `/private/tmp/claude-501/-Users-yining-programming-ai-sextant/aa20223c-baf4-4e27-b3f8-a38dc11144ef/scratchpad/wt-celery2`, branch `feat/celery-periodic`, base `origin/main` d0a6e711. Never commit `.serena/` or `.superpowers/`. Commit messages end with `Co-Authored-By: Claude Code <noreply@anthropic.com>`.
- Commits: `PYTHONPATH=$PWD/src PATH=/Users/yining/programming/ai/sextant/.venv/bin:$PATH git commit ...`; check the exit code. Never install into the main checkout's `.venv`.
- Tests: `PYTHONPATH=src /Users/yining/programming/ai/sextant/.venv/bin/pytest -q -p no:cacheprovider -W ignore --basetemp=../pt <files>`; delete `pt` after each task (full literal path, its own `rm -rf` call).
- The worktree is primed: `src/sextant/extractor-jvm/sextant-extractor.jar` copied, `fixtures/orders-celery/.venv` synced.
- Trigger kinds, exact: `crontab`, `interval`. A written number is an `interval` (seconds).
- Expression verbatim as written, keywords kept: `crontab(hour=3, minute=0)`, `3600`, `timedelta(days=1)`. An argument not read is written `<not read>` and the row is `partial`. Nothing is turned into cron text.
- New words are D6 and D9 only, each with a `tests/architecture/vocabulary.yml` approval `approved_by: user`, `approved_on: 2026-12-21`, `reference: docs/superpowers/specs/2026-12-21-python-celery-design.md §6 D<n>`.
- No framework name in engine source (`tests/architecture/test_source_rules.py`).
- Ruled: a wrong `resolved` is a lie; per-path rows; test code is skipped.

## Review Focus

1. A signature held in a name (`sig = cleanup.s()` then `add_periodic_task(60, sig)`) — the handler is still `cleanup`; Task 3 `test_a_signature_held_in_a_name_gives_the_handler`.
2. A task imported from another module — the handler is that function; Task 3 `test_an_imported_task_is_the_handler`.
3. An app of a `Celery` subclass — the row is written; Task 3 `test_a_subclass_app_schedules_as_celery_does`.
4. A signature the walk cannot follow (a parameter nothing passes) — one row with no handler and no root, never a guessed handler; Task 3 `test_an_unread_signature_is_a_row_with_no_handler`.
5. `sender` with no written type (Celery's documentation form, OI-497) — no row and no error; Task 3 `test_an_untyped_sender_gives_no_row`.

---

### Task 1: The probe states Beat's rules

**Files:**
- Modify: `scripts/probes/celery_rules.py`, `scripts/probes/celery_rules.md`

**Interfaces:**
- Produces: RULE lines that Task 3's catalog cites with `by: scripts/probes/celery_rules.md`.

- [ ] **Step 1:** add RULE lines, each computed: (9) `inspect.signature(Celery.add_periodic_task)` has `schedule` as parameter 0, `sig` as 1, and a `name` parameter; (10) `celery.schedules.maybe_schedule(30).run_every == timedelta(seconds=30)` and a `timedelta` gives the same type; (11) `str` of `crontab()` shows each field `*` by default; (12) with no `name`, `add_periodic_task` stores the entry under `repr(sig)` (read the key of `app._pending_periodic_tasks` or `conf.beat_schedule` after configure; whichever 5.7.0 fills).
- [ ] **Step 2:** run `fixtures/orders-celery/.venv/bin/python -I scripts/probes/celery_rules.py`. Expected: 12 `RULE` lines, all true; save them in the `.md`.
- [ ] **Step 3:** commit `test: Celery Beat's rules in the probe`.

### Task 2: `chain_text` prints keywords and can mark a hole

**Files:**
- Modify: `src/sextant/application/resolve/shapes/chain_text.py`
- Test: `tests/application/test_chain_text.py` (the file that tests `chain_text`; create if none)

**Interfaces:**
- Produces: `chain_text(sites, effective, hole: str | None = None) -> str | None`. A written argument with a `keyword` prints `keyword=value`. With `hole=None` the behaviour for an unread argument is unchanged (`None`). With a `hole`, an unread argument (at any depth) is written as the hole text.

- [ ] **Step 1: failing tests**, on hand-built site rows: `test_a_keyword_argument_keeps_its_keyword` → `"crontab(hour=3, minute=0)"`; `test_an_unread_argument_is_the_hole_where_one_is_given` → `"crontab(hour=<not read>, minute=0)"`; `test_an_unread_argument_without_a_hole_gives_no_text` → `None`.
- [ ] **Step 2:** run. Expected: the first two FAIL.
- [ ] **Step 3:** implement. JVM arguments carry no `keyword`, so Quartz text does not change.
- [ ] **Step 4:** run the new tests and `tests/application/test_quartz*.py`. Expected: PASS.
- [ ] **Step 5:** commit `fix: a written call keeps its keyword arguments`.

### Task 3: Style `scheduled_call` and `celery-beat.yml` (D6, D9)

**Files:**
- Create: `src/sextant/application/resolve/engines/scheduled_call/__init__.py`, `engine.py`, `words.py`
- Create: `src/sextant/application/resolve/shapes/sent_functions.py` (`_received` of `passes/handler_sends.py`, moved)
- Create: `src/sextant/catalogs/celery-beat.yml`
- Modify: `passes/handler_sends.py` (import the moved walk), `engines/__init__.py` (`ENGINES`), `application/boundary/vocabulary.py:153-161` (`scheduled_call` → `("schedule",)`), `tests/architecture/test_catalog_word_readers.py` (the words module), `tests/architecture/vocabulary.yml`, `tests/infrastructure/test_declared_catalogs.py` and any other catalog-count or catalog-list test that fails
- Test: `tests/application/test_python_celery.py`

**Interfaces:**
- Consumes: `chain_text(..., hole=)` (Task 2); Task 1's RULE lines.
- Produces: `received_functions(index, site, views, seen) -> Iterator[str]` (bare function descriptors `site`'s receiver stands for, through view calls); `scheduled_work` rows `(handler, trigger, name, expression, expression_source, resolution, "compiler", catalog_id, untied=None, refused=None)` through `scheduled_work_insert`.

Catalog, `style: scheduled_call`, `detect.coordinates: [celery]`, `measured` by the probe:

```yaml
matches:
  views: [s, si, signature]          # the D4 word: another form of the handler
  calls:
    - { owner: celery.app.base.Celery, method: add_periodic_task,
        schedule: { arg: 0, keyword: schedule }, handler: { arg: 1, keyword: sig },
        name: { keyword: name } }
  kinds:
    celery.schedules.crontab: crontab
    celery.schedules.schedule: interval
    datetime.timedelta: interval
  number_kind: interval
```

The engine, per claimed call (owner or an heir of it, as `handler_sends._sends_by_name` claims):
- **Handler:** the signature argument's producing view call, then `received_functions`; the row's `handler` is the method symbol (from `method_symbols`). Two functions → one row each. None → `handler` NULL.
- **Kind and expression**, from the schedule argument by the value walk: a number → `number_kind`, the number as text, `resolved`. A call named in `kinds` → that kind, `chain_text` of the call with `hole="<not read>"`; `partial` where it has a hole, else `resolved`. Another call → trigger NULL, expression NULL, `expression_source` its symbol, `unresolved`. No value and no call (`15 * 60`) → trigger NULL, expression NULL, `partial`.
- **Name:** the `name` argument's text; `""` where the call writes none; NULL where it is written and not read.
- Cost (GUIDELINES §8.7): one walk for each of the handler, schedule and name arguments of each claimed call; no new read of the facts.

- [ ] **Step 1: failing tests**, rows as `(handler, trigger, name, expression, resolution)`, sender written `sender: Celery` unless the test says otherwise:
  - `test_a_number_is_an_interval` → `("app/tasks#cleanup", "interval", "a", "3600", "resolved")`, and a `scheduled` root for the handler.
  - `test_a_module_constant_is_its_value` — `FREQ = 120` → expression `"120"`.
  - `test_a_crontab_is_printed_as_written` → `("…", "crontab", "c", "crontab(hour=3, minute=0)", "resolved")`.
  - `test_a_timedelta_with_no_name` → `("…", "interval", "", "timedelta(days=1)", "resolved")`.
  - `test_keyword_arguments_name_the_slots` — `schedule=60, sig=cleanup.s()`.
  - `test_a_part_not_read_is_marked` — `crontab(hour=hash("x") % 24, minute=0)` → `"crontab(hour=<not read>, minute=0)"`, `partial`.
  - `test_arithmetic_is_not_read` — `15 * 60` → `(handler, None, "e", None, "partial")`.
  - `test_another_schedule_class_keeps_the_handler` — `solar("sunset", 1, 2)` → `(handler, None, name, None, "unresolved")`.
  - the five Review Focus tests.
- [ ] **Step 2:** run. Expected: FAIL (no rows).
- [ ] **Step 3:** move the walk, write the style, the catalog, the approvals (`scheduled_call`, `calls`, `schedule`, `number_kind`, `crontab`, `interval`, and each other word the ratchet names).
- [ ] **Step 4:** run `tests/application/test_python_celery.py tests/application/test_handler_sends.py tests/architecture/ tests/infrastructure/test_declared_catalogs.py tests/application/test_pipeline*.py`. Expected: PASS.
- [ ] **Step 5:** commit `feat: add_periodic_task is scheduled work (D6, D9)`.

### Task 4: Real projects, the gates and the documents

**Files:**
- Modify: `scripts/field-expectations/py-weblate.json`, `docs/COVERAGE.md` (Celery row), `docs/coverage/python.md`, `docs/value-reading-scenarios.md` (a "Find it by role" row: a call that carries a schedule and a handler → style `scheduled_call`; the role of Quartz `scheduleJob`), `CHANGELOG.md`, the spec's state line

- [ ] **Step 1:** `scripts/field_check.py py-weblate` (timebox 15 min, kill at 45). Expected: 46 new `scheduled_work` rows, each with a handler and a name; no other row changes except 46 handlers' `scheduled` roots. Read every row against the source; a count other than 46, or a wrong `resolved`, is explained before the pin is re-recorded.
- [ ] **Step 2:** all field pins (timebox 2 h, kill at 4 h). Expected: 19/19 ok after the one re-recording.
- [ ] **Step 3:** documents. Gaps to state with their counts: a sender with no written type; a database scheduler can change a schedule at run time (weblate); two entries with one name are two rows.
- [ ] **Step 4:** `scripts/check.sh --lint`, `--tests` (3.14), the 3.12 floor in a scratch `uv` venv, `--guards`. Expected: green, except failures that also occur on the base commit (name each).
- [ ] **Step 5:** commit `docs: Celery part 2 — counts, COVERAGE, scenarios`; delete all scratch output by full literal path.

No Home Assistant cost run: the engine does nothing in a module with no claimed call.

## Principles check

Looked up: a call that carries a schedule and a handler → searched `docs/value-reading-scenarios.md` "Find it by role" for a scheduler: no row. JVM role: Quartz `scheduleJob(job, trigger)` (`quartz.yml`), writing `scheduled_work` with its `kinds` and `name`.

| Rule | How the plan follows it |
|---|---|
| No new concept without the user | D6 and D9 only; `views` is D4's word, used by the new style too |
| Reuse before new | the send pass's walk, `chain_text`, `scheduled_work`, the scheduled root |
| Tell the truth | an unread part is marked or NULL; no handler is guessed |
| Measured first | Task 1 probe; Task 4 reads all 46 rows |
