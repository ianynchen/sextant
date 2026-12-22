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
        metadata: [{ keyword: queue, kind: task_queue }] }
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
