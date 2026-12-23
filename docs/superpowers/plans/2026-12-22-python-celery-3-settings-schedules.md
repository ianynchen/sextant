# Celery part 3: periodic tasks in settings — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Each entry of `CELERY_BEAT_SCHEDULE` is one `scheduled_work` row with its task, kind and per-environment value.

**Architecture:** Reuse, not new readers. The Python scanner keeps the entries of a module-level dict as it keeps a list's elements, and writes `S["k"] = v` as it writes `x.append(v)`. The value walk enumerates the entries as list members, for the readers that ask (`Reader.entries`). `settings_modules` names each member a key. A new pass turns the entries a catalog names (`settings_entries`, D10) into jobs with part 2's schedule reader.

**Tech Stack:** Python, DuckDB workspace, YAML catalogs.

**Spec:** `docs/superpowers/specs/2026-12-21-python-celery-design.md` §5f, §6 D7, D10.

## Rulings (user, 2026-12-22)

**P1. A new fact argument kind, `map`: approved.** `elements` holds the values; each element's `keyword` is its key.

**P2 (a call stated as written, as a new configuration rule): withdrawn.** The user: "you should be able to understand this. Two parameters with name and value. We can parse them and record." and "I told you to reuse existing rather than reinvent". Part 2's reader (`scheduled_call/schedules.py`) reads the schedule. Verified by a trial on seven forms: `crontab(...)`, `timedelta(days=1)`, a number and a name for a number are read; an argument from the environment is `<not read>`, `partial`; a project's own class gives no kind and no expression.

**Also note:** D7 flattens EVERY upper-case dict setting (`DATABASES`, `LOGGING`, `CACHES`), so each Django project gets new configuration rows. Task 4 counts them.

## Principles check

Compared with `docs/value-reading-scenarios.md` and the code, shape by shape:

| Shape | Existing mechanism reused | New |
|---|---|---|
| An entry of a settings dict | the list rule `K[0]`: the value walk's `ELEMENT_OF` steps, `settings_modules._keys` | kind `map`; `Reader.entries` |
| `S["k"] = v` | `x.append(v)` as a write of the name (`Stores.added`) | none |
| A star import, a write under a test | the walk's own (`Path.written_under`, `config_existence`) | none |
| A dict changed in a way not stated | `escapes` (`_changed_lists`) | a change inside a held dict counts too |
| `crontab(...)`, `timedelta(...)`, a number | `scheduled_call/schedules.py` (part 2) | none |
| A schedule per environment | `resolved_schedules` (Spring) | `settings_entries` (D10, approved) |

The first draft wrote its own reader of dict entries and its own text of a call; both were removed as duplicates of the rows above.

## Global Constraints

- `CELERY_BEAT_SCHEDULE.<entry>.task`, `….schedule` are the keys; only upper-case root names in a settings module (`key_names: upper_case`); names below the root keep their case.
- The job's expression is `${CELERY_BEAT_SCHEDULE.<entry>.schedule}`, resolution `unresolved`; the name is the entry's key.
- Handler: the handler of the served `celery` row whose path equals the `task` text. A name no row serves: no handler, the name kept.
- Kind: §5e's rule (`crontab`, `interval`; a project's own schedule class: no kind). One kind where every module that writes the entry gives it; else none.
- Fact schema: `FACT_SCHEMA_VERSION` 30 → 31.
- `app.conf.beat_schedule` and database-stored schedules are not read: stated gaps.
- No framework name in resolve code; the setting's name is catalog data.
- One job per module (user, 2026-12-22: "Make sure SRP").
- Test code is not read. Ruff check and format check before a push.

## Review Focus

1. A password written in a settings dict (`DATABASES = {"default": {"PASSWORD": "x"}}`): masked in the bundle and the document. Test in Task 2.
2. A dict with `**base` or a key that is no written text: the whole dict stays one unread row; no entry is claimed. Test in Task 1.
3. An entry written in `base.py` and taken by `prod.py` through a star import: `prod` has the entry's value. Test in Task 2.
4. A dict name used as an ordinary value (`f(MAPPING)`, `MAPPING["a"]`): the same answer as before. Test in Task 1.
5. A large `LOGGING` dict or a big table of constants: time and row count stay small. Measured in Task 4.

**A change the facts do not state (`.update(...)`, `.pop(...)`):** the dict is not read (`escapes`), the rule lists have. Test in Task 2.

## Test setup (all tasks)

New file `tests/application/test_python_celery_settings.py`. It needs Celery and Django: libraries from `orders_celery_env` and `orders_django_env`, `locked={"celery": "5.7.0", "django": <the version orders-django locks>}`. Helper `_settings(tmp_path, libraries, settings: str, **more) -> DuckDbWorkspace` writes `settings.py` (which starts with `ROOT_URLCONF = "app.urls"`), `tasks.py` (as `test_python_celery._TASK`, task `app.tasks.send_email`) and an empty `urls.py`.

Run command (worktree W):
`cd W && PYTHONPATH=$PWD/src <main>/.venv/bin/pytest -q -p no:cacheprovider -W ignore --basetemp=../pt tests/application/test_python_celery_settings.py`

---

### Task 1: the scanner keeps a module-level dict's entries

**Files:** `domain/facts.py`, `domain/version.py` (31), `ingress/extract/python/expressions.py` (`_collection`), `ingress/extract/python/stores.py` (`in_order`, and the item write beside `added`), D00 table. Test: the new test file.

**Produces:** `CallArgument(kind="map", elements=[...])`, element `keyword` = key, nested dicts nested; only in a module body, every key a written text, no `**`; the last of two equal keys is kept. `S["k"] = v` on a module-level name that holds a map is the field write `{**S, "k": v}` under the write's guards: the name's own entries are the element `{kind: field, symbol: S, keyword: "**"}`, replaced in straight-line code by the entries held at that line.

- [ ] Tests first: entries and nesting kept; `**B` and a name as key stay `unresolved`; an item write in straight-line code gives one merged map; an item write under a test keeps its `guards`; a dict inside a function is as before.
- [ ] Implement; run the new tests, `tests/ingress`, `tests/application/test_values.py`, `tests/architecture`. Commit.

### Task 2: the walk enumerates entries; a settings dict is one key per leaf

**Files:** `values/walking.py` (`Reader.entries: bool = False`), `values/core.py`, `values/elements.py`, `values/writes.py`, `values/paths.py` (`members()` gives the key text for an entry), `passes/settings_modules.py` (`_keys`, existence per key).

**Produces:** with `entries`, a `map` answers one path per entry; without it, `not_readable` as before. Keys: `K.a.b`, and `K.a[0]` for a list inside.

- [ ] Tests first: one row per leaf and none for the name; a star import; an entry written under a test has a `config_existence` entry and the others none; `.update(...)` leaves the name unread; `f(MAPPING)` as before; a password in `DATABASES` is masked in the bundle and the document.
- [ ] Implement; run the new tests, the settings tests, `tests/architecture`. Commit.

### Task 3: `settings_entries` writes the jobs

**Files:** `engines/scheduled_call/words.py`, `engines/scheduled_call/schedules.py` (the reading of one producer is a function both callers use), `shapes/settings_sources.py` (which modules are settings and what each holds, moved out of `settings_modules.py`), create `passes/settings_schedules.py`, `passes/pipeline.py`, `catalogs/celery-beat.yml`, word lists, `scripts/guard_check.py`.

**Produces:** `SettingsEntries(key, protocol, handler_name, schedule)`. The pass runs after `record_resolved_schedules` (which empties `resolved_schedules`) and inserts one `scheduled_work` row per entry (expression `${KEY.<entry>.schedule}`, `unresolved`) and one `resolved_schedules` row per environment with the text part 2's reader gives; an environment without the entry is `external`.

- [ ] Tests first: each entry is a job with its handler, kind and name; each environment has its value; a task name no row serves keeps the job with no handler; an own schedule class has no kind and no value; one entry in two modules with two kinds is one job with no kind; a settings row without its four keys is a `CatalogError`.
- [ ] Implement; run the new tests, `tests/architecture`, the Celery and scheduled-work tests, the new guard. Commit.

### Task 4: measure on real projects, pins, docs

**Files:**
- Create: `scripts/field-expectations/py-saleor.json` (and its `.uv.lock` if saleor's lock needs one)
- Modify: `docs/COVERAGE.md` (Celery row; the Django row still says "not merged"), `docs/coverage/python.md`, `docs/value-reading-scenarios.md`, `CHANGELOG.md`, the spec's State line

- [ ] **Step 1:** Run saleor. Expected: 21 jobs, 20 in the dict and one stored under a test (6 `crontab`, 5 whole `timedelta`, 4 `timedelta` from the environment, 6 of its own class). Read every row against `saleor/settings.py`; record kind and handler counts.
- [ ] **Step 2:** Run all field pins with the worktree code. Expected: no lost row. Count new `resolved_config` rows per Django project and the change in time; read every changed count. Report both to the user.
- [ ] **Step 3:** Full suite on 3.14 and 3.12 (`uv sync --extra dev` for the 3.12 environment), guard check, ruff.
- [ ] **Step 4:** Write the docs with the measured numbers. Commit `docs: Celery part 3 — COVERAGE, scenarios, CHANGELOG`.
