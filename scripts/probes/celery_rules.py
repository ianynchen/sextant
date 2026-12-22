"""Celery's rules, measured (the Celery task, send and value-model catalogs).

Run as `fixtures/orders-celery/.venv/bin/python -I scripts/probes/celery_rules.py`.
Every rule is an `assert`; the run prints the version, one `RULE:` line per rule, then `OK`.
No broker is used: nothing is sent.
"""

import ast
import inspect
from datetime import timedelta
from importlib.metadata import version
from pathlib import Path

import celery
from celery import Celery, shared_task
from celery.app.task import Task
from celery.schedules import crontab, maybe_schedule

print("celery", version("celery"))


def rule(text: str) -> None:
    print("RULE:", text)


app = Celery("probe")

# A script's own module is `__main__`, which Celery renames after the app; a scanned module is
# imported, so the functions below say they are in one.
__name__ = "app.tasks"


@app.task
def bare(x):
    return x + 1


@app.task(name="export-products", queue="emails")
def named(x):
    return x


@shared_task
def shared_bare():
    return 1


@shared_task(name="shared-x", queue="q")
def shared_named():
    return 2


assert bare.name == f"{__name__}.bare", bare.name
rule("a bare @app.task is named <module>.<function>")
assert named.name == "export-products", named.name
rule("@app.task(name=...) takes that name")
assert named.queue == "emails", named.queue
rule("@app.task(queue=...) sets the task's queue")
app.set_current()
assert shared_bare.name == f"{__name__}.shared_bare", shared_bare.name
assert (shared_named.name, shared_named.queue) == ("shared-x", "q")
rule("@shared_task, bare and with keywords, names the task the same two ways")
assert bare(1) == 2 and shared_bare() == 1
rule("calling the task runs the function in the calling process")
for method in ("delay", "apply_async", "apply", "s", "si", "signature"):
    assert hasattr(Task, method), method
# Read from the source: importing the module needs Django, which this fixture does not pin.
django_task = Path(celery.__file__).parent / "contrib" / "django" / "task.py"
(cls,) = [n for n in ast.parse(django_task.read_text()).body if isinstance(n, ast.ClassDef)]
assert cls.name == "DjangoTask" and [b.id for b in cls.bases] == ["Task"]
assert {"delay_on_commit", "apply_async_on_commit"} <= {
    n.name for n in cls.body if isinstance(n, ast.FunctionDef)
}
rule(
    "celery.app.task.Task has delay, apply_async, apply, s, si, signature; "
    "celery.contrib.django.task.DjangoTask has delay_on_commit, apply_async_on_commit"
)
params = list(inspect.signature(Celery.send_task).parameters)
assert params[1] == "name", params
rule("Celery.send_task takes the task name as parameter 0, `name`")
assert type(Celery[object]("subscripted")) is Celery
rule("Celery[T](...) constructs a Celery")
params = inspect.signature(Celery.add_periodic_task).parameters
assert list(params)[1:3] == ["schedule", "sig"] and "name" in params, list(params)
rule("Celery.add_periodic_task takes `schedule` and `sig` as parameters 0 and 1, and `name`")
assert maybe_schedule(30).run_every == timedelta(seconds=30)
assert type(maybe_schedule(30)) is type(maybe_schedule(timedelta(seconds=30)))
rule("a number as a schedule is an interval in seconds, the same type a timedelta gives")
assert str(crontab()) == "<crontab: * * * * * (m/h/dM/MY/d)>", str(crontab())
rule("each crontab field not given is `*`")
periodic = Celery("beat", broker="memory://", set_as_current=False)
periodic.finalize()
signature = bare.s(1)
periodic.add_periodic_task(30, signature)
assert repr(signature) in periodic.conf.beat_schedule, list(periodic.conf.beat_schedule)
rule("add_periodic_task with no name stores the entry under repr(sig)")
assert signature.set(queue="q") is signature
rule("Signature.set hands the same signature back")
periodic.add_periodic_task(30, bare, args=(1,), name="object")
assert periodic.conf.beat_schedule["object"]["task"] == bare.name
rule("add_periodic_task takes a task itself and stores its name")
print("OK")
