"""Python Celery (`catalogs/celery-tasks.yml`, `celery-send-task.yml`).

Each test writes a small program and runs the real pipeline with the shipped catalogs
(`test_fastapi_routes._resolved`), against the celery that `fixtures/orders-celery` locks.
Celery's own rules are measured in `scripts/probes/celery_rules.md`.
"""

import pytest
from test_fastapi_routes import _bare, _resolved

from fixture_python import FIXTURES
from sextant.application.ports.detector import LibraryRoot

_LOCKED_CELERY = {"celery": "5.7.0"}


@pytest.fixture(scope="module")
def libraries(orders_celery_env) -> tuple[LibraryRoot, ...]:
    (site,) = (FIXTURES / "orders-celery" / ".venv" / "lib").glob("python*/site-packages")
    return tuple(LibraryRoot(name, version, site) for name, version in _LOCKED_CELERY.items())


def _program(tmp_path, libraries, body: str | dict[str, str]):
    files = {"main.py": body} if isinstance(body, str) else body
    return _resolved(tmp_path, libraries, files, locked=_LOCKED_CELERY)


def _edges(workspace) -> set[tuple[str, str]]:
    return {
        (str(_bare(row["caller"])).split("(")[0], str(_bare(row["callee"])).split("(")[0])
        for row in workspace.query("call_edges")
    }


# --- D5: a subscripted class is the class -------------------------------------------------


def test_a_call_of_a_subscripted_class_constructs_the_class(tmp_path, libraries):
    workspace = _program(
        tmp_path,
        libraries,
        "class Box:\n    def __class_getitem__(cls, item): return cls\n"
        "    def put(self): pass\n"
        "def run():\n    box = Box[int]()\n    box.put()\n",
    )
    assert ("app/main#run", "app/main/Box#put") in _edges(workspace)


def test_a_subscripted_library_class_binds_its_methods(tmp_path, libraries):
    workspace = _program(
        tmp_path,
        libraries,
        "from celery import Celery\n"
        "def helper(x): pass\n"
        "def run():\n    Celery[object]('p').task(helper)\n",
    )
    (bound,) = (
        row
        for row in workspace.query("bound_receivers")
        if "app/main#run" in row["caller"] and row["owner"] is not None
    )
    assert (bound["owner"], bound["resolution"]) == ("celery/app/base/Celery#", "resolved")


# --- D3: a root's keyword written beside the row --------------------------------------------

_ROOT_METADATA = """\
id: throwaway-tasks
style: fluent
protocol: temporal
direction: inbound
detect: { coordinates: [celery] }
measured: [{ artifact: celery, versions: ["5.7.0"], identity: reported, by: scripts/probes/celery_rules.md }]
matches:
  path_fallback: { name: qualified_construct_name }
  roots:
    - { owner: app.main.App, method: task,
        captures: { http_method: task, url: { keyword: name }, handler: arg0 },
        metadata_from: [{ keyword: queue, kind: task_queue }] }
  steps:
    - { method: __call__, captures: { handler: arg0 } }
  terminal: [task, __call__]
"""


def test_a_root_metadata_keyword_becomes_a_metadata_row(tmp_path, libraries):
    catalogs = tmp_path / "catalogs"
    catalogs.mkdir()
    (catalogs / "throwaway-tasks.yml").write_text(_ROOT_METADATA, encoding="utf-8")
    workspace = _resolved(
        tmp_path,
        libraries,
        {
            "main.py": "class App:\n    def task(self, **options): pass\n"
            "EMAILS = 'emails'\napp = App()\n"
            "@app.task(queue=EMAILS)\ndef send_email(x): pass\n"
        },
        catalogs=catalogs,
        locked=_LOCKED_CELERY,
    )
    assert [(r["path"], r["resolution"]) for r in workspace.query("endpoints")] == [
        ("app.main.send_email", "resolved")
    ]
    assert [(r["kind"], r["name"], r["value"]) for r in workspace.query("endpoint_metadata")] == [
        ("task_queue", "queue", "emails")
    ]


# --- D1: tasks are inbound rows and roots; a direct call reaches the function -----------------


def _rows(workspace) -> list[tuple[str, str | None, str | None, str, str]]:
    return sorted(
        (
            row["direction"],
            row["path"],
            row["method"],
            str(_bare(row["handler"] or row["caller"])).split("(")[0],
            row["resolution"],
        )
        for row in workspace.query("endpoints")
        if row["protocol"] == "celery"
    )


def _task_row(path: str, handler: str = "app/tasks#send_email"):
    return ("inbound", path, "task", handler, "resolved")


_APP = "from celery import Celery, Task, shared_task\napp = Celery('p')\n"
_BARE = "@app.task\ndef send_email(x): pass\n"
_FACTORY = "@app.task(queue='emails')\ndef send_email(x): pass\n"


def test_a_factory_task_is_one_inbound_row_named_by_its_module(tmp_path, libraries):
    workspace = _program(tmp_path, libraries, {"tasks.py": _APP + _FACTORY})
    assert _rows(workspace) == [_task_row("app.tasks.send_email")]
    assert [(r["kind"], r["value"]) for r in workspace.query("endpoint_metadata")] == [
        ("task_queue", "emails")
    ]


def test_a_bare_task_is_one_inbound_row(tmp_path, libraries):
    workspace = _program(tmp_path, libraries, {"tasks.py": _APP + _BARE})
    assert _rows(workspace) == [_task_row("app.tasks.send_email")]


def test_a_named_task_takes_its_name(tmp_path, libraries):
    workspace = _program(
        tmp_path,
        libraries,
        {"tasks.py": _APP + "@app.task(name='export-products')\ndef send_email(x): pass\n"},
    )
    assert _rows(workspace) == [_task_row("export-products")]


def test_a_shared_task_bare_and_with_keywords(tmp_path, libraries):
    workspace = _program(
        tmp_path,
        libraries,
        {
            "tasks.py": _APP + "@shared_task\ndef one(): pass\n"
            "@shared_task(queue='q')\ndef two(): pass\n"
        },
    )
    assert _rows(workspace) == [
        _task_row("app.tasks.one", "app/tasks#one"),
        _task_row("app.tasks.two", "app/tasks#two"),
    ]


@pytest.mark.parametrize("task", ["@app.task", "@app.task(queue='q')", "@shared_task"])
def test_a_task_over_a_context_manager_decorator_names_its_function(tmp_path, libraries, task):
    """saleor `saleor/core/db/connection.py`: `with allow_writer():` and `@allow_writer()`."""
    workspace = _program(
        tmp_path,
        libraries,
        {
            "tasks.py": _APP + "from contextlib import contextmanager\n"
            "@contextmanager\ndef allow_writer():\n    yield\n"
            f"{task}\n@allow_writer()\ndef send_email(x): pass\n"
        },
    )
    assert _rows(workspace) == [_task_row("app.tasks.send_email")]


@pytest.mark.parametrize(
    "manager",
    [
        "from contextlib import contextmanager\n@contextmanager\ndef allow_writer():\n    yield\n",
        (
            "from contextlib import ContextDecorator\nclass allow_writer(ContextDecorator):\n"
            "    def __enter__(self): pass\n    def __exit__(self, *error): pass\n"
        ),
    ],
    ids=["generator", "class"],
)
def test_a_function_under_a_context_manager_of_another_file_is_reached(
    tmp_path, libraries, manager
):
    workspace = _program(
        tmp_path,
        libraries,
        {
            "db.py": manager,
            "tasks.py": _APP + "from app.db import allow_writer\n"
            "@app.task\n@allow_writer()\ndef send_email(x): pass\n"
            "@allow_writer()\ndef store(x): pass\n"
            "def run():\n    store(1)\n",
        },
    )
    assert _rows(workspace) == [_task_row("app.tasks.send_email")]
    assert ("app/tasks#run", "app/tasks#store") in _edges(workspace)


def test_a_task_on_a_subscripted_app_is_a_row(tmp_path, libraries):
    workspace = _program(
        tmp_path,
        libraries,
        {
            "tasks.py": "from celery import Celery, Task\napp = Celery[Task]('p')\n" + _FACTORY,
        },
    )
    assert _rows(workspace) == [_task_row("app.tasks.send_email")]


def test_a_task_defined_under_a_test_is_a_row(tmp_path, libraries):
    workspace = _program(
        tmp_path,
        libraries,
        {
            "tasks.py": "import os\n" + _APP + "if os.environ.get('X'):\n"
            "    @shared_task\n    def send_email(x): pass\n"
        },
    )
    assert [row[1] for row in _rows(workspace)] == ["app.tasks.send_email"]


def test_every_task_is_a_root(tmp_path, libraries):
    workspace = _program(tmp_path, libraries, {"tasks.py": _APP + _FACTORY})
    assert [
        str(_bare(row["handler"])).split("(")[0]
        for row in workspace.query("roots")
        if row["root_kind"] == "inbound_endpoint"
    ] == ["app/tasks#send_email"]


@pytest.mark.parametrize(
    "task",
    [_BARE, _FACTORY, "@shared_task\ndef send_email(x): pass\n"],
    ids=["bare", "factory", "shared"],
)
def test_a_direct_call_of_a_task_is_an_edge_to_its_function(tmp_path, libraries, task):
    workspace = _program(
        tmp_path, libraries, {"tasks.py": _APP + task + "def run():\n    send_email(1)\n"}
    )
    assert ("app/tasks#run", "app/tasks#send_email") in _edges(workspace)


@pytest.mark.declines("celery-tasks")
@pytest.mark.pins("fluent.root-owner-is-the-declared-type")
def test_a_task_decorator_of_the_modules_own_is_no_task(tmp_path, libraries):
    workspace = _program(
        tmp_path,
        libraries,
        {
            "tasks.py": "class Jobs:\n    def task(self, fn): return fn\n"
            "app = Jobs()\n@app.task\ndef send_email(x): pass\n"
        },
    )
    assert _rows(workspace) == []


# --- D4: a send on a task is a hop to its function -------------------------------------------

_TASK = _APP + _FACTORY


def _hops(workspace) -> list[tuple[str, str, str, str]]:
    return sorted(
        (
            str(_bare(row["caller"])).split("(")[0],
            row["protocol"],
            row["path"],
            str(_bare(row["handler"])).split("(")[0],
        )
        for row in workspace.query("hops")
    )


def _hop(caller: str = "app/tasks#run", name: str = "send_email"):
    return (caller, "celery", f"app.tasks.{name}", f"app/tasks#{name}")


def _send(tmp_path, libraries, body: str, task: str = _TASK):
    return _program(tmp_path, libraries, {"tasks.py": task + body})


def test_a_delay_on_a_task_is_a_hop_to_its_function(tmp_path, libraries):
    workspace = _send(tmp_path, libraries, "def run():\n    send_email.delay(1)\n")
    assert _hops(workspace) == [_hop()]
    assert [row[0] for row in _rows(workspace)] == ["inbound"]


@pytest.mark.parametrize(
    "send",
    [
        "send_email.apply_async(args=(1,), queue='q')",
        "send_email.apply()",
        "send_email.delay_on_commit(1)",
        "send_email.apply_async_on_commit()",
        "send_email.s(1).delay()",
        "send_email.si(1).apply_async()",
        "send_email.signature((1,)).delay()",
    ],
)
def test_each_send_form_is_a_hop(tmp_path, libraries, send):
    assert _hops(_send(tmp_path, libraries, f"def run():\n    {send}\n")) == [_hop()]


@pytest.mark.parametrize("task", [_BARE, "@shared_task\ndef send_email(x): pass\n"])
def test_each_decorator_form_reaches_the_function(tmp_path, libraries, task):
    workspace = _send(tmp_path, libraries, "def run():\n    send_email.delay(1)\n", _APP + task)
    assert _hops(workspace) == [_hop()]


def test_a_send_on_an_imported_task_is_a_hop(tmp_path, libraries):
    workspace = _program(
        tmp_path,
        libraries,
        {
            "tasks.py": _TASK,
            "views.py": "from app.tasks import send_email\ndef view():\n    send_email.delay(1)\n",
        },
    )
    assert _hops(workspace) == [
        ("app/views#view", "celery", "app.tasks.send_email", "app/tasks#send_email")
    ]


def test_a_send_on_a_parameter_follows_its_callers(tmp_path, libraries):
    workspace = _send(
        tmp_path, libraries, "def later(t):\n    t.delay()\ndef run():\n    later(send_email)\n"
    )
    assert _hops(workspace) == [_hop("app/tasks#later")]


def test_a_send_on_an_unread_receiver_gives_no_hop(tmp_path, libraries):
    assert _hops(_send(tmp_path, libraries, "def later(t):\n    t.delay()\n")) == []


@pytest.mark.declines("celery-tasks")
@pytest.mark.pins("handler-sends.the-receiver-is-a-task")
def test_a_delay_on_a_function_that_is_no_task_gives_no_hop(tmp_path, libraries):
    body = "def plain(): pass\ndef later(t):\n    t.delay()\ndef run():\n    later(plain)\n"
    assert _hops(_send(tmp_path, libraries, body)) == []


def test_a_signature_held_in_a_name_is_a_hop(tmp_path, libraries):
    body = "def run():\n    sig = send_email.s(1)\n    sig.delay()\n"
    assert _hops(_send(tmp_path, libraries, body)) == [_hop()]


# --- §5d: send_task ----------------------------------------------------------------------


def test_a_send_task_to_a_name_the_module_does_not_serve_is_outbound(tmp_path, libraries):
    workspace = _program(
        tmp_path,
        libraries,
        {"tasks.py": _APP + "def run():\n    app.send_task('billing.charge')\n"},
    )
    assert _rows(workspace) == [("outbound", "billing.charge", None, "app/tasks#run", "resolved")]
    assert _hops(workspace) == []


@pytest.mark.declines("celery-send-task")
@pytest.mark.pins("single_call.call-site-owner")
def test_a_send_task_on_the_modules_own_class_derives_nothing(tmp_path, libraries):
    body = (
        "class Bus:\n    def send_task(self, name): pass\n"
        "def run():\n    Bus().send_task('billing.charge')\n"
    )
    assert _rows(_program(tmp_path, libraries, {"tasks.py": body})) == []


@pytest.mark.parametrize("decorator", ["@app.task", "@app.task(queue='q')"], ids=["bare", "args"])
def test_a_task_on_an_imported_app_takes_sends_and_direct_calls(tmp_path, libraries, decorator):
    # The app object is another module's: the facts name no owner at the decorator call, and
    # the owner the binding settled is what the value model is read by.
    workspace = _program(
        tmp_path,
        libraries,
        {
            "tasks.py": _APP,
            "emails.py": f"from app.tasks import app\n{decorator}\ndef send_email(x): pass\n"
            "def run():\n    send_email.delay(1)\ndef now():\n    send_email(1)\n",
        },
    )
    assert _hops(workspace) == [
        ("app/emails#run", "celery", "app.emails.send_email", "app/emails#send_email")
    ]
    assert ("app/emails#now", "app/emails#send_email") in _edges(workspace)


@pytest.mark.parametrize(
    "send",
    [
        "app.send_task('app.tasks.send_email')",
        "app.send_task(name='app.tasks.send_email')",
        "app.send_task(NAME)",
    ],
    ids=["position", "keyword", "constant"],
)
def test_a_send_task_to_a_task_the_module_serves_is_a_hop_and_no_outbound_row(
    tmp_path, libraries, send
):
    workspace = _send(
        tmp_path,
        libraries,
        f"def run():\n    {send}\n",
        _TASK + "NAME = 'app.tasks.send_email'\n",
    )
    assert _hops(workspace) == [_hop()]
    assert [row[0] for row in _rows(workspace)] == ["inbound"]


_SUBCLASS = "from celery import Celery\nclass App(Celery):\n    pass\napp = App('p')\n"


@pytest.mark.parametrize("imported", [False, True], ids=["same-module", "imported"])
def test_an_app_of_a_celery_subclass_takes_sends_and_direct_calls(tmp_path, libraries, imported):
    body = (
        _FACTORY + "def run():\n    send_email.delay(1)\n"
        "def by_name():\n    app.send_task('app.emails.send_email')\n"
        "def now():\n    send_email(1)\n"
    )
    head = "from app.tasks import app\n" if imported else _SUBCLASS
    workspace = _program(tmp_path, libraries, {"tasks.py": _SUBCLASS, "emails.py": head + body})
    hop = ("celery", "app.emails.send_email", "app/emails#send_email")
    assert _hops(workspace) == [("app/emails#by_name", *hop), ("app/emails#run", *hop)]
    assert [row[0] for row in _rows(workspace)] == ["inbound"]
    assert ("app/emails#now", "app/emails#send_email") in _edges(workspace)


def test_a_task_defined_in_a_function_is_named_by_its_own_name(tmp_path, libraries):
    # Celery forms the name from `__module__` and `__name__`, never the enclosing function.
    body = "def make():\n    @shared_task\n    def inner(): pass\n"
    workspace = _program(tmp_path, libraries, {"tasks.py": _APP + body})
    assert [row[1] for row in _rows(workspace)] == ["app.tasks.inner"]


# --- D6, D9: periodic tasks in code -----------------------------------------------------------

_BEAT = """\
from datetime import timedelta
from celery import Celery
from celery.schedules import crontab, solar
app = Celery("p")
FREQ = 120
@app.task
def cleanup(a=None): pass
@app.task
def report(): pass
@app.on_after_configure.connect
def setup(sender: Celery, **kwargs):
    {call}
"""
_CLEANUP = "app/tasks#cleanup"


def _scheduled(workspace) -> list[tuple]:
    return sorted(
        (
            (
                None if row["handler"] is None else _bare(row["handler"]).split("(")[0],
                row["trigger"],
                row["name"],
                row["expression"],
                row["resolution"],
            )
            for row in workspace.query("scheduled_work")
        ),
        key=repr,
    )


def _beat(tmp_path, libraries, call: str) -> list[tuple]:
    return _scheduled(_program(tmp_path, libraries, {"tasks.py": _BEAT.format(call=call)}))


@pytest.mark.parametrize(
    ("call", "row"),
    [
        (
            'sender.add_periodic_task(3600, cleanup.s(), name="a")',
            (_CLEANUP, "interval", "a", "3600", "resolved"),
        ),
        (
            'sender.add_periodic_task(FREQ, cleanup.s(1), name="b")',
            (_CLEANUP, "interval", "b", "120", "resolved"),
        ),
        (
            'sender.add_periodic_task(crontab(hour=3, minute=0), cleanup.s(), name="c")',
            (_CLEANUP, "crontab", "c", "crontab(hour=3, minute=0)", "resolved"),
        ),
        (
            "sender.add_periodic_task(timedelta(days=1), cleanup.si())",
            (_CLEANUP, "interval", "", "timedelta(days=1)", "resolved"),
        ),
        (
            'sender.add_periodic_task(schedule=60, sig=cleanup.s(), name="k")',
            (_CLEANUP, "interval", "k", "60", "resolved"),
        ),
        (
            'sender.add_periodic_task(crontab(hour=hash("x") % 24, minute=0), cleanup.s(), name="h")',
            (_CLEANUP, "crontab", "h", "crontab(hour=<not read>, minute=0)", "partial"),
        ),
        (
            'sender.add_periodic_task(15 * 60, cleanup.s(), name="e")',
            (_CLEANUP, None, "e", None, "partial"),
        ),
        (
            'sender.add_periodic_task(solar("sunset", 1, 2), cleanup.s(), name="s")',
            (_CLEANUP, None, "s", None, "unresolved"),
        ),
        (
            'sender.add_periodic_task(60, cleanup, args=(1,), name="t")',
            (_CLEANUP, "interval", "t", "60", "resolved"),
        ),
        (
            'sender.add_periodic_task(60, cleanup.s().set(queue="q"), name="q")',
            (_CLEANUP, "interval", "q", "60", "resolved"),
        ),
        (
            'sender.add_periodic_task(crontab(hour=FREQ), cleanup.s(), name="m")',
            (_CLEANUP, "crontab", "m", "crontab(hour=120)", "resolved"),
        ),
        (
            'sender.add_periodic_task(10.0, cleanup.s(), name="f")',
            (_CLEANUP, "interval", "f", "10.0", "resolved"),
        ),
        (
            'sender.add_periodic_task(timedelta(hours=1.5), cleanup.s(), name="t15")',
            (_CLEANUP, "interval", "t15", "timedelta(hours=1.5)", "resolved"),
        ),
        (
            "sig = cleanup.s()\n    sender.add_periodic_task(60, sig)",
            (_CLEANUP, "interval", "", "60", "resolved"),
        ),
    ],
)
def test_a_periodic_task_is_scheduled_work(tmp_path, libraries, call, row):
    assert _beat(tmp_path, libraries, call) == [row]


def test_a_periodic_task_is_a_scheduled_root(tmp_path, libraries):
    workspace = _program(
        tmp_path,
        libraries,
        {"tasks.py": _BEAT.format(call="sender.add_periodic_task(60, cleanup.s())")},
    )
    assert any(
        row["root_kind"] == "scheduled" and _CLEANUP in row["handler"]
        for row in workspace.query("roots")
    )


def test_a_helper_pairs_each_schedule_with_its_own_task(tmp_path, libraries):
    body = (
        _BEAT.format(call="every(sender, 60, cleanup.s())\n    every(sender, 90, report.s())")
        + "def every(sender: Celery, seconds, sig):\n    sender.add_periodic_task(seconds, sig)\n"
    )
    assert _scheduled(_program(tmp_path, libraries, {"tasks.py": body})) == [
        (_CLEANUP, "interval", "", "60", "resolved"),
        ("app/tasks#report", "interval", "", "90", "resolved"),
    ]


def test_an_imported_task_is_the_handler(tmp_path, libraries):
    files = {
        "tasks.py": "from celery import Celery\napp = Celery('p')\n@app.task\ndef cleanup(): pass\n",
        "beat.py": "from celery import Celery\nfrom app.tasks import app, cleanup\n"
        "@app.on_after_configure.connect\ndef setup(sender: Celery, **kwargs):\n"
        "    sender.add_periodic_task(60, cleanup.s())\n",
    }
    assert _scheduled(_program(tmp_path, libraries, files)) == [
        (_CLEANUP, "interval", "", "60", "resolved")
    ]


def test_a_subclass_app_schedules_as_celery_does(tmp_path, libraries):
    body = (
        "from celery import Celery\nclass Own(Celery): pass\napp = Own('p')\n"
        "@app.task\ndef cleanup(): pass\n"
        "def run():\n    app.add_periodic_task(60, cleanup.s())\n"
    )
    assert _scheduled(_program(tmp_path, libraries, {"tasks.py": body})) == [
        (_CLEANUP, "interval", "", "60", "resolved")
    ]


def test_an_unread_signature_is_a_row_with_no_handler(tmp_path, libraries):
    body = (
        "from celery import Celery\n"
        "def add(sender: Celery, sig):\n    sender.add_periodic_task(60, sig, name='n')\n"
    )
    assert _scheduled(_program(tmp_path, libraries, {"tasks.py": body})) == [
        (None, "interval", "n", "60", "resolved")
    ]
    assert not list(_program(tmp_path, libraries, {"tasks.py": body}).query("roots"))


def test_an_untyped_sender_gives_no_row(tmp_path, libraries):
    body = _BEAT.format(call="sender.add_periodic_task(60, cleanup.s())").replace(
        "sender: Celery", "sender"
    )
    assert _scheduled(_program(tmp_path, libraries, {"tasks.py": body})) == []


@pytest.mark.declines("celery-beat")
@pytest.mark.pins("scheduled_call.call-site-owner")
def test_an_add_periodic_task_of_the_modules_own_class_derives_nothing(tmp_path, libraries):
    body = (
        "from celery import Celery\n"
        "class Bus:\n    def add_periodic_task(self, schedule, sig): pass\n"
        "app = Celery('p')\n@app.task\ndef cleanup(): pass\n"
        "def run():\n    Bus().add_periodic_task(60, cleanup.s())\n"
    )
    assert _scheduled(_program(tmp_path, libraries, {"tasks.py": body})) == []


def test_a_send_on_a_signature_with_options_set_is_a_hop(tmp_path, libraries):
    body = "def run():\n    send_email.s(1).set(queue='q').delay()\n"
    assert [hop[-1] for hop in _hops(_send(tmp_path, libraries, body))] == ["app/tasks#send_email"]
