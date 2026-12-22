# Celery rules

Measured by `celery_rules.py`, run as
`fixtures/orders-celery/.venv/bin/python -I scripts/probes/celery_rules.py`.
Every rule below is an `assert` in the script. No broker is used.

**Version scope.** celery 5.7.0, pinned in the fixture's `uv.lock`. Every verdict holds for this
version and no other.

## Output of the run

```
celery 5.7.0
RULE: a bare @app.task is named <module>.<function>
RULE: @app.task(name=...) takes that name
RULE: @app.task(queue=...) sets the task's queue
RULE: @shared_task, bare and with keywords, names the task the same two ways
RULE: calling the task runs the function in the calling process
RULE: celery.app.task.Task has delay, apply_async, apply, s, si, signature; celery.contrib.django.task.DjangoTask has delay_on_commit, apply_async_on_commit
RULE: Celery.send_task takes the task name as parameter 0, `name`
RULE: Celery[T](...) constructs a Celery
RULE: Celery.add_periodic_task takes `schedule` and `sig` as parameters 0 and 1, and `name`
RULE: a number as a schedule is an interval in seconds, the same type a timedelta gives
RULE: each crontab field not given is `*`
RULE: add_periodic_task with no name stores the entry under repr(sig)
RULE: Signature.set hands the same signature back
RULE: add_periodic_task takes a task itself and stores its name
OK
```

## Observations

| Check | 5.7.0 |
|---|---|
| Assertions in `scripts/probes/celery_rules.py` | all pass; the run prints `OK` |
| `RULE:` lines printed | 14 |

The `5.7.0` column is the version the process under test printed on its first line
(`importlib.metadata.version`, run inside `fixtures/orders-celery/.venv`), not the version the
fixture's `pyproject.toml` asked for.
