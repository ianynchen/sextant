# Celery part 3: periodic tasks in settings — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Each entry of `CELERY_BEAT_SCHEDULE` is one `scheduled_work` row with its task, kind and per-environment value.

**Architecture:** The Python scanner keeps the entries of a module-level dict literal (D7). The settings-module pass flattens them into `resolved_config` as a YAML map is. A new pass reads the `scheduled_call` catalog's `settings_entries` (D10) and writes the jobs; the existing `record_resolved_schedules` pass fills each environment's value.

**Tech Stack:** Python, DuckDB workspace, YAML catalogs.

**Spec:** `docs/superpowers/specs/2026-12-21-python-celery-design.md` §5f, §6 D7, D10.

## Decisions for the user (the design does not settle them)

**P1. A new fact argument kind, `map`.** `elements` holds the values; each element's `keyword` is its key. D7 approved the reading, not the spelling.
Looked up: a map literal as a value → "A map or dict as a value source" (a LOOKUP, not supported); JVM: bytecode has no map literal; the nearest is the YAML map (`ingress/read/yaml_config.py`). Rejected: kind `array` with keys, because every list reader would then read a dict as a list.

**P2. A dict entry that is a call is stated as the code writes it.** `resolved_config` gets value `crontab(hour=0, minute=0)`, reason `not_readable`, detail "the value of K is a call, stated as the code writes it". Of saleor's 21 entries, 13 write a call and 8 write a name; without this, `resolved_schedules` has no value for the 13 calls.
Looked up: a schedule as configuration → Spring `scheduling.cron: "0 0 * * *"` (a text in a file; no call there); the partial settings row (text plus `not_readable`, `settings_modules._stated`). It applies to every call in a settings dict, not only schedules.

**Also note:** D7 flattens EVERY upper-case dict setting (`DATABASES`, `LOGGING`, `CACHES`), so each Django project gets new configuration rows. Task 4 counts them.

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

**Stated limit (no test):** `.update(...)`, `.pop(...)` and `del` on the dict are not followed; entries are stated as written.

## Test setup (all tasks)

New file `tests/application/test_python_celery_settings.py`. It needs Celery and Django: libraries from `orders_celery_env` and `orders_django_env`, `locked={"celery": "5.7.0", "django": <the version orders-django locks>}`. Helper `_settings(tmp_path, libraries, settings: str, **more) -> DuckDbWorkspace` writes `settings.py` (which starts with `ROOT_URLCONF = "app.urls"`), `tasks.py` (as `test_python_celery._TASK`, task `app.tasks.send_email`) and an empty `urls.py`.

Run command (worktree W):
`cd W && PYTHONPATH=$PWD/src <main>/.venv/bin/pytest -q -p no:cacheprovider -W ignore --basetemp=../pt tests/application/test_python_celery_settings.py`

---

### Task 1: the scanner keeps a module-level dict's entries

**Files:**
- Modify: `src/sextant/domain/facts.py` (kind `map`), `src/sextant/domain/version.py` (31, history line)
- Modify: `src/sextant/ingress/extract/python/expressions.py` (`_collection`)
- Modify: the D00 argument-grammar table
- Test: the new test file

**Interfaces:**
- Produces: `CallArgument(kind="map", elements=[...])`, element `keyword` = the key, a nested dict is a nested `map`. Written only for a dict literal in a module body whose every key is a written text and that has no `**`. Otherwise as today (`unresolved`). The value's type stays the `dict[K, V]` it is today.

- [ ] **Step 1: Write the failing tests**

```python
def test_a_module_level_dict_keeps_its_entries(tmp_path, libraries):
    ws = _settings(tmp_path, libraries, 'S = {"a": {"b": 1}}\n')
    value = _written(ws, "app/settings#S.")  # the field_write's value, parsed
    assert value["kind"] == "map"
    assert value["elements"][0]["keyword"] == "a"
    assert value["elements"][0]["elements"][0] | {"keyword": "b", "value": 1} == value["elements"][0]["elements"][0]

@pytest.mark.parametrize("body", ['B = {}\nS = {**B, "a": 1}\n', 'K = "k"\nS = {K: 1}\n'])
def test_a_dict_with_an_unwritten_key_is_not_read(tmp_path, libraries, body):
    assert _written(_settings(tmp_path, libraries, body), "app/settings#S.")["kind"] == "unresolved"
```

Add one test that a call taking the dict (`f(S)`) and `S["a"]` give the same resolved value and reason as on `main` (write the expected rows from a run before the change).

- [ ] **Step 2:** Run. Expected: the first test fails (`unresolved` != `map`).
- [ ] **Step 3:** Implement. Module body = the `<clinit>` of a module, not of a class.
- [ ] **Step 4:** Run the new tests, `tests/ingress`, `tests/application/test_values.py`, `tests/architecture`. Expected: pass, except the vocabulary test if it needs the P1 approval entry; add it with the user's words and date.
- [ ] **Step 5:** Commit `feat: a module-level dict keeps its entries (fact schema 31)`.

### Task 2: a settings module's dict is flattened into `resolved_config`

**Files:**
- Create: `src/sextant/application/resolve/shapes/written_maps.py` (the entries of one written name)
- Create: `src/sextant/application/resolve/passes/settings_maps.py` (their configuration rows)
- Modify: `src/sextant/application/resolve/passes/settings_modules.py` (hands a map name to `settings_maps`)
- Test: the new test file

**Interfaces:**
- Consumes: kind `map` (Task 1).
- Produces:
  `written_entries(index: ValueIndex, symbol: str) -> Iterator[Entry]` with
  `Entry(suffix: str, argument: Mapping, writer: str, site: Mapping | None)`: `suffix` is `.a.b` as the YAML reader joins map keys (a list member `[0]`); `argument` is a leaf; `writer` the module body; `site` the `__setitem__` call that wrote it, else None. It follows: the name's own map writes; `NAME["k"] = v` in the same module; a name taken from another module (`from base import *`); and, for a leaf that is a module constant holding one call, that call's `source`.

- [ ] **Step 1: Write the failing tests** (rows as `(key, value, environment, unresolved_reason)` from `resolved_config`)

```python
_BEAT = '''import datetime
from celery.schedules import crontab
PERIOD = 30
CELERY_BEAT_SCHEDULE = {
    "a": {"task": "app.tasks.send_email", "schedule": crontab(hour=1, minute=0)},
    "b": {"task": "app.tasks.send_email", "schedule": PERIOD},
}
'''
```

- `test_each_leaf_is_a_key`: `("CELERY_BEAT_SCHEDULE.a.task", "app.tasks.send_email", "app.settings", None)`, `(….a.schedule, "crontab(hour=1, minute=0)", …, "not_readable")`, `(….b.schedule, "30", …, None)`; no row with key `CELERY_BEAT_SCHEDULE`.
- `test_an_argument_not_read_is_a_hole`: `timedelta(seconds=int(os.environ["X"]))` → value `timedelta(seconds=<not read>)`, `not_readable`.
- `test_an_item_write_under_a_test_is_not_evaluated`: `if PERIOD:\n    CELERY_BEAT_SCHEDULE["c"] = {...}` → the key `….c.task` exists with a `config_existence` entry whose evidence names `` `PERIOD` ``.
- `test_a_star_import_brings_the_entries`: `base.py` holds `CELERY_BEAT_SCHEDULE`, `settings.py` does `from app.base import *` → rows for environment `app.settings`.
- `test_a_written_secret_is_masked`: `DATABASES = {"default": {"PASSWORD": "hunter2"}}` → the text `hunter2` is in neither the exported bundle nor the module document.

- [ ] **Step 2:** Run. Expected: fail (one row `CELERY_BEAT_SCHEDULE`, `not_readable`).
- [ ] **Step 3:** Implement. A leaf's value is `settings_modules._stated` over the walk, as a name's is; a leaf that is a call result is written by `shapes/chain_text.chain_text([site], {}, hole="<not read>")` with the class's short name, per P2.
- [ ] **Step 4:** Run the new tests, `tests/architecture`, and the settings tests (`grep -rl resolved_config tests/application`). Expected: pass.
- [ ] **Step 5:** Commit `feat: a settings dict is flattened into configuration keys (D7)`.

### Task 3: `settings_entries` writes the jobs

**Files:**
- Modify: `src/sextant/application/resolve/engines/scheduled_call/words.py`
- Create: `src/sextant/application/resolve/passes/settings_schedules.py`; add its `PASS` to `passes/pipeline.py`
- Modify: `src/sextant/catalogs/celery-beat.yml`:

```yaml
protocol: celery
matches:
  settings_entries:
    - { key: CELERY_BEAT_SCHEDULE, handler_name: task, schedule: schedule }
```

- Modify: `tests/architecture` word lists; `scripts/guard_check.py`
- Test: the new test file

**Interfaces:**
- Consumes: `written_entries` (Task 2); `engines/scheduled_call/schedules.schedules_of(index, site, slot, words, reader)` with the synthetic site `{"caller": writer, "ordinal": -1, "arguments": [leaf]}`.
- Produces: `ScheduledCallWords.settings_entries: tuple[SettingsEntries, ...]`, `SettingsEntries(key: str, handler_name: str, schedule: str)`; a row with other keys, or a catalog with `settings_entries` and no `protocol`, is a `CatalogError`.
- The pass runs after `derive_endpoints` (the served rows) and before `record_resolved_schedules`. It reads served rows as `passes/handler_sends.py` does.

- [ ] **Step 1: Write the failing tests** (rows as `(handler, trigger, name, expression, resolution)` from `scheduled_work`; env rows as `(name, environment, value)` from `resolved_schedules`)

- `test_each_entry_is_a_job` (with `_BEAT`): `("app/tasks#send_email", "crontab", "a", "${CELERY_BEAT_SCHEDULE.a.schedule}", "unresolved")` and `(…, "interval", "b", "${CELERY_BEAT_SCHEDULE.b.schedule}", "unresolved")`.
- `test_each_environment_has_its_value`: `("a", "app.settings", "crontab(hour=1, minute=0)")`, `("b", "app.settings", "30")`.
- `test_a_task_name_no_row_serves_keeps_the_name`: `"task": "other.thing"` → handler None, name kept.
- `test_a_schedule_of_the_projects_own_class_has_no_kind`: `"schedule": Mine(60)` → trigger None, value `Mine(60)`.
- `test_one_entry_in_two_modules_is_one_job`: two settings modules write entry `a`, one with `crontab`, one with `30` → one row, trigger None; two env rows.
- words: `test_a_settings_entry_needs_its_three_keys` → `CatalogError`.

- [ ] **Step 2:** Run. Expected: fail (no `scheduled_work` rows).
- [ ] **Step 3:** Implement. Any module that writes the named setting gives entries; the row is one per `(handler, name, expression)`.
- [ ] **Step 4:** Run the new tests, `tests/architecture`, `tests/application/test_python_celery.py`, the scheduled-work render tests, and `python scripts/guard_check.py <the new guard>`. Expected: pass, guard killed.
- [ ] **Step 5:** Commit `feat: CELERY_BEAT_SCHEDULE entries are scheduled work (D10)`.

### Task 4: measure on real projects, pins, docs

**Files:**
- Create: `scripts/field-expectations/py-saleor.json` (and its `.uv.lock` if saleor's lock needs one)
- Modify: `docs/COVERAGE.md` (Celery row; the Django row still says "not merged"), `docs/coverage/python.md`, `docs/value-reading-scenarios.md`, `CHANGELOG.md`, the spec's State line

- [ ] **Step 1:** Run saleor. Expected: 21 jobs. Read every row against `saleor/settings.py`; record kind and handler counts.
- [ ] **Step 2:** Run all field pins with the worktree code. Expected: no lost row. Count new `resolved_config` rows per Django project and the change in time; read every changed count. Report both to the user.
- [ ] **Step 3:** Full suite on 3.14 and 3.12 (`uv sync --extra dev` for the 3.12 environment), guard check, ruff.
- [ ] **Step 4:** Write the docs with the measured numbers. Commit `docs: Celery part 3 — COVERAGE, scenarios, CHANGELOG`.
