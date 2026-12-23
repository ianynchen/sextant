# Python Celery: tasks, sends and periodic tasks

Date: 2026-12-21. State: APPROVED by the user, 2026-12-21, with D1–D10 ("Approve"). Approach A and the periodic tasks
were picked by the user on 2026-12-21. Part 1 (§5a–§5d) is built, with D8 narrowed to Celery by ruling; part 2 (§5e) is built; part 3 (§5f) is built, a `settings_entries` row naming its `protocol` too (the loader allows none on a schedule catalog); §6 lists the new words, all approved. A builder check (a fresh reader of this document and the code) found that four mechanisms the first draft reused cannot do the job; §5c–§5f now say so and name the new words (D4, D8, D9, D10).

## 1. Why

Celery is the second item of the Python messaging plan (ruled 2026-12-02: Pub/Sub, Celery,
Kafka, SQS, AMQP, Dramatiq/RQ). A Celery task is a function that a worker process runs after
the code sends it to a broker. Today Sextant loses the trace at every send, a task is no
start point of a trace, a direct call of a task has no edge, and a task that runs on a clock
is not shown at all. This design makes each task an inbound row and a start point, makes each
send a hop to the task's function, gives each direct call its edge, and writes each periodic
task into `scheduled_work`.

## 2. Rulings that bind this design

- **Approach A (user, 2026-12-21):** a task is an inbound endpoint, as a Temporal activity is.
  Protocol `celery` (a new member of `Protocol`, approved with A). Path = the task name.
- **Periodic tasks are in this item (user, 2026-12-21):** "Let's do these periodic jobs as
  well" — the code form (`add_periodic_task`) and the settings form (`CELERY_BEAT_SCHEDULE`).
- **A call to an endpoint the module serves is a hop, not an outbound row** (2026-10-25,
  extended to REST 2026-12-07): "A service that calls its inbound endpoints is not an outbound
  call. It's just a call hop that's traceable."
- **Tell the truth, follow the code** (2026-11-02); **one rule, not one parser per method**
  (2026-10-21); **correlate across languages first** (2026-11-23); **one reason vocabulary**
  (2026-11-05); **test code is skipped** (2026-11-09); **a route is a route** (2026-11-24): a
  form not read is a gap with a count, never a non-goal.
- **Deployment decides what it can set** (2026-10-23): existence a deployment can change is
  "not evaluated"; a resolved value stays a fact about the repository.
- **A map or dict as a value source, a lookup by key, is not supported** (2026-11-23,
  `docs/value-reading-scenarios.md`). §5f is a different role (entries of a settings value,
  not a lookup) and is §6's decision D7.

## 3. What was measured

### 3a. Celery's own rules (celery 5.7.0, source read in `examples/py-weblate/.venv`)

- `Celery.task(*args, **opts)` (`celery/app/base.py:645`): with one callable argument it is
  the bare decorator and returns the task; with keywords only it returns a decorator that
  makes the task from the function it is applied to.
- `shared_task` (`celery/app/__init__.py`) has the same two uses.
- The task name: the `name=` option where written, else `gen_task_name(app, fun.__name__,
  fun.__module__)` = `<module>.<function>` (`celery/utils/imports.py:123-142`; `__main__` is
  replaced by the app's main name, a case a scanned module does not have).
- Sends: `Task.delay(*a, **k)` and `Task.apply_async(args, kwargs, **options)` (`queue=`
  among the options); `Task.s`, `si`, `signature` give a `Signature` of the task, which has
  `delay` and `apply_async` too; `Celery.send_task(name, ...)` sends by name.
  `DjangoTask.delay_on_commit` and `apply_async_on_commit` (`celery/contrib/django/task.py`)
  send when the database transaction commits.
- A direct call `task(...)` runs the function in the calling process (`Task.__call__`).
- Beat: `Celery.add_periodic_task(schedule, sig, name=..., ...)` stores
  `{'task': sig.name, 'schedule': schedule}` (`celery/app/base.py:1210-1212`); a number or a
  `timedelta` is an interval in seconds (`celery/schedules.py:703-714`); `crontab(minute,
  hour, day_of_week, day_of_month, month_of_year)` defaults each field to `*`.

### 3b. Real projects (production code; tests excluded; exact AST counts)

| project | tasks | sends on a task of the project | other |
|---|---|---|---|
| bookwyrm | 53 `@app.task(queue=...)` (8 with `base=`) | 85 `.delay`, 3 `.apply_async` | 1 `.delay` on a parameter, inside `transaction.on_commit(lambda: ...)`; 3 direct calls; periodic tasks are database rows (`django_celery_beat`) |
| weblate | 122 `@app.task(...)` or bare (5 `bind=True`) | 60 `.delay`, 42 `.delay_on_commit`, 5 `.apply_async`, 1 `.apply_async_on_commit`, 46 `.s` | 22 direct calls; 46 `add_periodic_task` calls (all with a text `name=`) |
| saleor | 88 `@app.task` (26 `queue=`, 3 with a text `name=`) | 106 `.delay`, 8 `.apply_async`, 1 `.apply`, 1 `.s` | 1 `group(...).apply_async()`; 21 `CELERY_BEAT_SCHEDULE` entries |
| zentral | 26 `@shared_task` (25 bare) | 22 `.apply_async` | — |

Totals: 289 tasks; 333 sends, each on a task of the same project; no `send_task` call
(GitHub code search finds about 16,000 files with `send_task(` and celery). No other pinned
Python project uses Celery.

The task name joins (§5d, §5f) need the module text in the facts to equal Celery's
`fun.__module__` (the import path). The plan measures this on the four projects first; if a
project's spelling differs (a `src/` layout), it stops for the user.

Schedule forms: weblate 19 `crontab(hour=, minute=)`, 4 with `day_of_week=`, 2
`crontab(minute=)`, 1 with `day_of_month=`, 1 `crontab` from `hash(settings.SITE_DOMAIN)`,
15 integer seconds, 3 module constants (an `int` write), 1 `15 * 60`. saleor 6 `crontab`, 5
`timedelta(...)`, 2 `timedelta(seconds=<from the environment>)`, 1 name from the
environment, 6 instances of the project's own schedule classes, 1 entry written under
`if OBSERVABILITY_ACTIVE`.

### 3c. The facts today (read-only queries of the saved workspaces)

- `@app.task(queue=EMAIL) def send_email` is two call sites in `bookwyrm/emailing#<clinit>`:
  ordinal 0 `task` (receiver field `bookwyrm/tasks#app.`, owner bound to
  `celery/app/base/Celery#`), ordinal 1 `__call__` with argument 0 the function
  `bookwyrm/emailing#send_email`. The module field `send_email` is written from ordinal 1's
  result. A bare `@app.task` is one call, `task(fn)`.
- `send_email.delay(...)` has `receiver_field: bookwyrm/emailing#send_email.`; the receiver
  is unbound, reason `external` (85 sites). Direct calls are `__call__` on the same field,
  with no edge.
- weblate builds its app as `Celery[OriginTask]("weblate", task_cls=...)`, a call of
  `__class_getitem__` and then `__call__`, so none of its 122 task decorators binds.
- weblate's `add_periodic_task` binds to `celery/app/base/Celery#` because every handler
  writes `sender: Celery`. Argument 0 `3600` is an `int` literal; a `crontab(...)` is the
  result of a `celery/schedules#crontab` call with literal keyword arguments.
- A module-level dict (`CELERY_BEAT_SCHEDULE = {...}`) is a `field_write` with value
  `unresolved` and no elements.
- Roots today: only `inbound_endpoint http`. No hop, no `scheduled_work` row.

## 4. The Java and Kotlin roles (§8.9)

| Celery shape | Role on the JVM | Mechanism reused |
|---|---|---|
| `@app.task` over a function | `@ActivityMethod` on a Temporal activity: a named unit a worker runs | inbound row, `task_queue` metadata (`temporal-activity.yml`) |
| A decorator call whose result is applied to the function | `@app.route` in Flask, `@cli.command` in click | `fluent` root, `__call__` step, `handler: arg0` (`flask.yml`, `click.yml`) |
| `task.delay(...)` on a task of the module | a gRPC stub call to a service the module serves; a `BlockingQueue.put` on a queue the module takes from | a hop into `hops`; §6 D4 |
| `app.send_task("name")` | an actor message to a key | `single_call` outbound row; §6 D8 where the module serves the name |
| `t.s()` handed on | a read-only view of a channel (`dispatch_views`) | §6 D4 `views` (the same idea, without a JVM descriptor) |
| `add_periodic_task(schedule, sig, name=)` | Quartz `scheduleJob(job, trigger)` with a trigger name | `scheduled_work`, Quartz's `kinds` and `name`; §6 D9 |
| `CELERY_BEAT_SCHEDULE` in a settings module | a Spring map property read per profile; `@Scheduled(cron = "${k}")` | settings modules → `resolved_config`; `resolved_schedules`; §6 D7, D10 |
| `Celery[OriginTask](...)` | `new Celery<OriginTask>()`: the type is `Celery` (erasure) | §6 D5 |

## 5. Design

### 5a. A task is an inbound row and a root (catalog `celery-tasks.yml`, style `fluent`)

- `protocol: celery`, `direction: inbound`. Roots: `celery.app.base.Celery.task` and
  `celery.shared_task` (owner as the facts spell the module). The factory form is the root,
  then the `__call__` step with `handler: arg0`. The bare form is the root alone with
  `handler: { arg: 0 }` and the root in `terminal`, as `flask.yml`'s `add_url_rule`.
- Path: the `name` keyword where the call writes it; else the module-qualified function name
  (§6 D2). `bookwyrm.emailing.send_email`.
- Method column: `task` (Temporal writes its kind, `activity`, there).
- `queue=` → one `endpoint_metadata` row of kind `task_queue`, Temporal's kind (§6 D3).
  `CELERY_TASK_ROUTES` (a settings value a deployment can override) is not read: a gap with
  its count (weblate 1 dict).
- The row is a root `inbound_endpoint`, as every inbound row is.
- weblate's app binds after §6 D5.

### 5b. The decorated name and direct calls (value model `value-models/celery.yml`)

The existing two-use entry on `Celery.task` and `shared_task` (the `login_required` form,
ruling R5/A1 2026-11-25): written argument 0, the bare form; not written, the factory form,
`result_returns: arg0`. A direct call `send_email(data)` is then an edge to the function by
the existing rule R29 ("A `__call__` on a function value runs that function"). Measured
target: the 3 bookwyrm and 22 weblate direct calls get their edge.

Rejected: stating that the decorated name is a new `celery.app.task.Task`
(`returns_new`). It gives `.delay` an owner, but a direct call then reaches
`Task.__call__`, whose run of the function is set at run time (`type(...)` in
`_task_from_fun`), so the edge to the function is lost. The function is what runs, so the
name walks to the function.

### 5c. A send is a hop to the task's function (words in `celery-tasks.yml`)

The object-keyed dispatch (`dispatch: {key: object}`) cannot do this (builder check): its key
is the call that made an object, never a function; its receive `handler` is `enclosing` or a
JVM `lambda_arg`; its sends need a JVM `value_arg`. So the rule is stated on the task catalog
itself, beside the rows it serves (§6 D4):

```yaml
handler_sends:
  methods: [delay, apply_async, apply, delay_on_commit, apply_async_on_commit]
  views: [s, si, signature]
```

- A call of one of `methods` whose receiver the value walk follows (functions followed, the
  reader `PRODUCER_CALLED_OBJECT` the receiver binder already uses,
  `passes/receiver_paths.py:117`) to a function that is the handler of a row of this
  catalog is a hop to that function, keyed at the send's call site, protocol `celery`.
- A call of one of `views` hands back what its receiver stands for: `cleanup.s().delay()`
  and a signature handed to `add_periodic_task` reach `cleanup`.
- Both decorator forms must reach the function: the factory form through `result_returns`
  (§5b), the bare form through the `result_calls` call. The plan proves both with a fixture.
- A receiver the walk does not follow to such a function: no hop, the call stays as it is
  today. A receiver on two paths to two tasks: one hop per path (rule 1, the path is the
  unit). Never a hop to every task.
- A send on a parameter (`task_callback.delay()`) is followed to its callers by the existing
  walk.
- `group(...)`, `chain(...)`, `chord(...)`: not read; a gap with its count (saleor 1).
- `.apply()` runs the task in the calling process; it is still a hop to the function.
- Written by a pass beside `dispatch_hops` into `hops` (the table's writers reset it once).

### 5d. `send_task` (catalog `celery-send-task.yml`, style `single_call`)

`Celery.send_task(name, ...)`: `protocol: celery`, `direction: outbound`, `channel_arg:
{arg: 0, keyword: name}`.

No rule today writes a hop for an outbound row that names a served path: `self_calls` only
drops the row, and `rpc_hops` works only for gRPC stub classes (builder check). Adding
`celery` to `self_calls._PROTOCOLS` alone would drop the row and stop the trace. So §6 D8:
for a protocol in `_PROTOCOLS` with no separator (`actor`, `celery`), an outbound row whose
path a row of the module serves is dropped AND gives one hop per handler of that path, at
the row's call site. This is the self-call ruling built for a path, not a new concept; the
REST extension (OI-601) can use it later. No pinned project has a `send_task`; a fixture
proves both arms (served name → hop; other name → outbound row).

### 5e. Periodic tasks in code (style `scheduled_call`, `celery-beat.yml`)

`scheduled_chain` cannot read `add_periodic_task` (builder check): it requires a JVM job
class, `job_root`, `for_job`, `pairing` with a descriptor, and a trigger built by a builder
chain (`engines/scheduled_chain/words.py:195-235`). The call is one registration call with
its schedule and its handler as arguments, the `registration_call` form COVERAGE names for
the non-JVM schedulers (APScheduler `add_job`, tokio-cron-scheduler `Job::new`). So §6 D9, a
small `scheduled_call` style writing `scheduled_work`:

```yaml
style: scheduled_call
matches:
  calls:
    - { owner: celery.app.base.Celery, method: add_periodic_task,
        schedule: { arg: 0, keyword: schedule }, handler: { arg: 1, keyword: sig },
        name: { keyword: name } }
  kinds:                      # by the call that made the schedule argument, as Quartz's `kinds`
    celery.schedules.crontab: crontab
    celery.schedules.schedule: interval
    datetime.timedelta: interval
  number_kind: interval       # a written number (Celery: seconds)
```

- Handler: the function argument 1 stands for, by §5c's walk (the signature is a view).
- Kind: `crontab` or `interval` (§6 D6). `solar` and a project's own schedule class: no
  kind, expression `unresolved` (`not_readable`); the handler stays.
- Expression: verbatim as written, keywords kept: `crontab(hour=3, minute=0)`, `3600`,
  `timedelta(days=1)`. A module constant is its read value (`HEARTBEAT_FREQUENCY` → `120`);
  `hash(settings.SITE_DOMAIN) % 24` is `partial`, its hole named. Printed by the
  `chain_text` rule, fixed to print keywords (today it drops them and would print a call
  nobody wrote).
- Name: the `name` keyword (the column Quartz fills with the trigger name). Two entries with
  one name: beat keeps the last; both rows are written (a stated limit, as Quartz's
  duplicate key).
- `sender` with no written type (Celery's documentation form) binds to nothing today
  (OI-497); not changed here. With `CELERY_BEAT_SCHEDULER` set to the database scheduler
  (weblate), an admin can change the schedule at run time: a stated limit.

### 5f. Periodic tasks in settings (`CELERY_BEAT_SCHEDULE`)

`config_join` `indexed` cannot do this (builder check): it writes endpoint rows, reads list
positions `[N]` only, and writes no row where environments differ. So:

- §6 D7: the scanner reads a dict literal written to a module-level name, and a settings
  module's dict is flattened into `resolved_config` as a YAML map is, one key per leaf:
  `CELERY_BEAT_SCHEDULE.delete-empty-allocations.task`, `….schedule`. This changes the
  fact schema (`FACT_SCHEMA_VERSION` bump: every module is read again once).
- §6 D10: the `scheduled_call` style takes a second source form, entries of a setting:

```yaml
  settings_entries:
    - { key: CELERY_BEAT_SCHEDULE, protocol: celery, handler_name: task, schedule: schedule }
```

  One `scheduled_work` row per entry name. Handler: the handler of the served `celery` row
  whose path equals the `task` text (name identity, as Quartz pairs `forJob(name)`); a name
  no row serves: no handler, the name kept. The schedule is the Spring configured-schedule
  form (2026-10-23 design): the row's expression is `${CELERY_BEAT_SCHEDULE.<entry>.schedule}`,
  `unresolved`, and `resolved_schedules` holds one row per environment with that
  environment's value, kind by §5e's rule. An entry not every environment writes, or one
  written under a test (saleor's `if OBSERVABILITY_ACTIVE`), has its existence "not
  evaluated" by the existing settings-under-a-test rule.
- `app.conf.beat_schedule = {...}`: a gap with its count (0 in the four). Periodic tasks
  stored as database rows (bookwyrm's `PeriodicTask.objects...`): a stated gap.

### 5g. Cost (GUIDELINES §8.7)

- §5a: one fluent chain per decorator call (289 + library tasks); the engine already walks
  every call site.
- §5c: one receiver walk per send (333), on the shared value index, with the reader the
  binder already uses.
- §5e: 46 pairings; §5f: one settings read per settings module.
- Measure Home Assistant (no Celery) before and after: no change in time or memory beyond
  noise is the gate.

### 5h. Delivery

Three pull requests, in order:
1. §5a–§5d (tasks, direct calls, sends, `send_task`) + the COVERAGE Django-row text fix + the
   two "pending merge" rows of `docs/open-issues.md` (OI-493, OI-633).
2. §5e (code schedules).
3. §5f (settings schedules).

## 6. New words and rules (approved by the user, 2026-12-21)

| # | What | Looked up | Why no existing word fits |
|---|---|---|---|
| D1 | `Protocol.CELERY = "celery"` | searched "celery", "temporal", "worker": no row; Temporal's `temporal` | approved with approach A |
| D2 | `path_fallback: { name: qualified_construct_name }`, allowed on a route catalog: `<module>.<function>` | "A marker on the handler…" → `path_fallback` (click); annotation `declaring_type_qualified_name` | `path_fallback` only respells the bare name and is refused on a route catalog (`engines/fluent/words.py:279-286`) |
| D3 | a `fluent` root reads a keyword into `endpoint_metadata` (`metadata: [{ keyword: queue, kind: task_queue }]`) | Temporal `metadata_from` | `metadata_from` is annotation-only; `collects` is step-only and positional |
| D4 | `handler_sends: {methods, views}` on an inbound catalog: a call of a method on a value the walk follows to a handler of the catalog's rows is a hop to it | "Dispatcher keyed by object (a queue)" → `dispatch: {key: object}` | that key is the call that made an object, never a function; its words need JVM descriptors (`ingress/catalogs/dispatch_blocks.py:119-151`) |
| D5 | `C[T](...)` constructs `C` (a subscripted class is the class) | searched "subscript", "generic", "class_getitem": no row; Java erasure | weblate's app is built so; without it 122 tasks give no row |
| D6 | trigger kinds `crontab` and `interval` (seconds), expression verbatim | Spring `cron`/`fixedRate`, Quartz `cron`/`simple`/`calendarInterval` | `cron` text is Spring's 6-field form; `fixedRate` is milliseconds |
| D7 | the scanner reads a module-level dict literal; a settings module's dict is flattened into `resolved_config` as a YAML map is | "A map or dict as a value source" (ruled not supported: a LOOKUP); list rule `K[0]` | entries of a settings value are not a lookup; the YAML reader already flattens maps to `a.b` (`ingress/read/yaml_config.py:42`) |
| D8 | for `actor` and `celery`, an outbound row naming a path the module serves is dropped and gives one hop per handler of that path | the self-call ruling; `self_calls._PROTOCOLS`, `rpc_hops` | the drop exists; the hop by path exists only for gRPC stub classes |
| D9 | style `scheduled_call`: one call carries the schedule and the handler (`calls`, `kinds`, `number_kind`) | Spring `@Scheduled` (`scheduled_work`), Quartz `scheduled_chain`; COVERAGE `registration_call` | `scheduled_chain` needs a JVM job class and a builder chain |
| D10 | `scheduled_call` `settings_entries`: schedule entries of a setting, handler by task name | Spring configured schedules (`resolved_schedules`); Quartz `forJob(name)` name identity | no engine reads entries of a setting into `scheduled_work` |

## 7. Goals, non-goals

- Goal: in the four projects, one inbound `celery` row and root per task (289), one hop per
  send whose task is read (333), one edge per direct call, one `scheduled_work` row per
  periodic entry (46 + 21); zero wrong `resolved` rows.
- Gaps with counts (COVERAGE): canvas `group`/`chain`/`chord` (1), `CELERY_TASK_ROUTES` (1),
  database-stored schedules (bookwyrm), a project's own schedule class (6), `sender` with no
  type, `app.conf.beat_schedule`.
- Not in this item: Kombu (AMQP item); a worker's `-Q` queue list (a deployment's).

## 8. Done when

- A probe (`scripts/probes/celery_rules.md`) records §3a from Celery's source, and the
  catalogs quote its RULE lines.
- Field pins for bookwyrm and weblate (and saleor, zentral if a workspace is made) show §7's
  counts; the 19 existing pins lose no row; every changed count is read and judged true.
- `scripts/check.sh` green on 3.14 and the 3.12 floor; the vocabulary test passes with D1–D7
  approval entries and no others.
- COVERAGE Celery row and `docs/coverage/python.md` (remove "not a protocol"),
  `docs/value-reading-scenarios.md` rows for D2–D7, CHANGELOG.

## Principles check

Reference: `docs/value-reading-scenarios.md` ("Find it by role" and the value rows) and the
Java catalogs named in §4.

| Rule | How the design follows it |
|---|---|
| Follow the call, tell the truth | the hop goes to the function that runs; a direct call reaches the function, not `Task.__call__`; unread schedules stay unresolved with a reason |
| A self-call is a hop | §5c, §5d |
| Correlate across languages first | §4: each shape names its JVM role and the mechanism reused |
| Generalize before special-casing | D4, D5, D8, D9 are general rules (any registered handler; any subscripted class; any named protocol; any one-call scheduler, APScheduler next); D2, D3 are general catalog words |
| One rule, not one parser per method | `crontab` is printed as written, never turned into cron text |
| No new concept without the user | §6 |
| Measured first | §3 |
| Optimize early | §5g |
