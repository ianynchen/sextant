"""Entries of a settings dict, and the periodic tasks Celery reads from one (design
2026-12-21-python-celery §5f, D7, D10).

Each test writes a small Django program with Celery and runs the real pipeline with the
shipped catalogs, against the libraries `fixtures/orders-celery` and `fixtures/orders-django`
lock."""

import json
from dataclasses import replace

import pytest
from resolving import resolve_site
from test_fastapi_routes import _bare, _resolved

from fixture_python import FIXTURES
from sextant.application.ports.catalogs import CatalogError
from sextant.application.ports.detector import LibraryRoot
from sextant.application.resolve.engines.scheduled_call.words import words_of
from sextant.domain.redaction import Redactor
from sextant.ingress.catalogs.yaml_source import YamlCatalogSource
from sextant.resources import catalogs_dir

_LOCKED = {"celery": "5.7.0", "django": "5.2.8"}
_ROOT = "ROOT_URLCONF = 'app.urls'\n"
_TASKS = (
    "from celery import shared_task\n@shared_task\ndef send_email(): pass\n"
    "@shared_task\ndef clean(): pass\n"
)


@pytest.fixture(scope="module")
def libraries(orders_celery_env, orders_django_env) -> tuple[LibraryRoot, ...]:
    found = []
    for fixture, name in (("orders-celery", "celery"), ("orders-django", "django")):
        (site,) = (FIXTURES / fixture / ".venv" / "lib").glob("python*/site-packages")
        found.append(LibraryRoot(name, _LOCKED[name], site))
    return tuple(found)


def _settings(tmp_path, libraries, settings: str, **more: str):
    files = {f"{name}.py": body for name, body in more.items()}
    files |= {"settings.py": _ROOT + settings, "tasks.py": _TASKS, "urls.py": "urlpatterns = []\n"}
    return _resolved(tmp_path, libraries, files, locked=_LOCKED)


def _config(workspace, name: str, environment: str = "app.settings") -> dict[str, tuple]:
    """Each key of the setting `name`, to its value and reason."""
    return {
        str(row["key"]): (row["value"], row["unresolved_reason"])
        for row in workspace.query("resolved_config")
        if row["environment"] == environment and str(row["key"]).split(".")[0].startswith(name)
    }


def _tested(workspace) -> dict[str, str]:
    return {
        str(row["key"]): json.loads(row["expression"])["test"]
        for row in workspace.query("config_existence")
    }


# --- D7: a settings dict is one key per leaf ------------------------------------------------


def test_each_leaf_of_a_settings_dict_is_a_key(tmp_path, libraries):
    body = (
        "import os\nPERIOD = 30\n"
        "CACHES = {'a b': {'n': PERIOD, 'on': True, 'hosts': ['x', 'y'], 'none': None},\n"
        "  'u': os.environ.get('U', 'local'), 'e': {}, 'call': len('x')}\n"
    )
    assert _config(_settings(tmp_path, libraries, body), "CACHES") == {
        "CACHES.a b.n": ("30", None),
        "CACHES.a b.on": ("True", None),
        "CACHES.a b.hosts[0]": ("x", None),
        "CACHES.a b.hosts[1]": ("y", None),
        "CACHES.a b.none": (None, "not_readable"),
        "CACHES.u": ("${U:-local}", None),
        "CACHES.e": (None, "not_readable"),
        "CACHES.call": (None, "external"),
    }


def test_an_entry_that_names_a_list_or_a_dict_has_its_members(tmp_path, libraries):
    body = "HOSTS = ['x']\nINNER = {'k': 1}\nS = {'hosts': HOSTS, 'inner': INNER}\n"
    assert _config(_settings(tmp_path, libraries, body), "S") == {
        "S.hosts[0]": ("x", None),
        "S.inner.k": ("1", None),
    }


def test_a_star_import_brings_the_entries(tmp_path, libraries):
    base = "S = {'a': 1}\nS['b'] = 2\n"
    workspace = _settings(tmp_path, libraries, "from app.base import *\n", base=base)
    assert _config(workspace, "S") == {"S.a": ("1", None), "S.b": ("2", None)}


def test_an_entry_stored_under_a_test_exists_under_it(tmp_path, libraries):
    body = "import os\nON = os.environ.get('ON')\nS = {'a': 1}\nif ON:\n    S['b'] = {'c': 2}\n"
    workspace = _settings(tmp_path, libraries, body)
    assert _config(workspace, "S") == {"S.a": ("1", None), "S.b.c": ("2", None)}
    assert _tested(workspace) == {"S.b.c": "ON"}


@pytest.mark.pins("settings-entries.changed-inside")
@pytest.mark.parametrize(
    "change",
    [
        "S.update(a=2)",
        "S.pop('a')",
        "del S['a']",
        "S['a'] = 2",
        "S['b']['c'] = 2",
        "S['b'].update(c=2)",
        "S['b']['l'].append(1)",
        "T = S\nT['a'] = 2",
        "def f():\n    S['b']['c'] = 2\nf()",
    ],
)
def test_a_dict_changed_in_a_way_not_stated_is_not_read(tmp_path, libraries, change):
    body = f"S = {{'a': 1, 'b': {{'c': 1, 'l': []}}}}\n{change}\n"
    found = _config(_settings(tmp_path, libraries, body), "S")
    assert found == {"S": (None, "escapes")}


def test_a_dict_read_as_a_value_is_as_before(tmp_path, libraries):
    """`f(S)` and `f(S['a'])` take no entry for the value."""
    body = "S = {'a': 1}\ndef f(x): pass\nf(S)\nf(S['a'])\n"
    workspace = _settings(tmp_path, libraries, body)
    sites = [row for row in workspace.query("call_sites") if row["name"] == "f"]
    assert [
        [(b.slots[0].kind, b.slots[0].reason) for b in resolve_site(workspace, site)]
        for site in sites
    ] == [[("unresolved", "not_readable")], [("unresolved", "external")]]


def test_a_secret_in_a_settings_dict_is_masked(tmp_path, libraries):
    body = "DATABASES = {'default': {'PASSWORD': 'hunter2'}}\n"
    assert _config(_settings(tmp_path, libraries, body), "DATABASES") == {
        "DATABASES.default.PASSWORD": ("hunter2", None)
    }
    assert Redactor.from_rules().masks_key("DATABASES.default.PASSWORD")


# --- D10: each entry of `CELERY_BEAT_SCHEDULE` is a job ---------------------------------------

_BEAT = (
    "import os\nfrom datetime import timedelta\nfrom celery.schedules import crontab\n"
    "from app.own import own\nPERIOD = 30\nEVERY = timedelta(seconds=int(os.environ['E']))\n"
)
_OWN = "from celery.schedules import BaseSchedule\nclass Own(BaseSchedule): pass\nown = Own()\n"


def _entry(name: str, schedule: str, task: str = "app.tasks.send_email") -> str:
    return f"    {name!r}: {{'task': {task!r}, 'schedule': {schedule}}},\n"


def _beat(tmp_path, libraries, *entries: str, after: str = "", **more: str):
    body = f"{_BEAT}CELERY_BEAT_SCHEDULE = {{\n{''.join(entries)}}}\n{after}"
    return _settings(tmp_path, libraries, body, own=_OWN, **more)


def _jobs(workspace) -> list[tuple]:
    return sorted(
        (
            row["name"],
            None if row["handler"] is None else str(_bare(row["handler"])).split("(")[0],
            row["trigger"],
        )
        for row in workspace.query("scheduled_work")
    )


def _values(workspace) -> dict[tuple[str, str], tuple]:
    """Each job in each environment, to its value and reason."""
    return {
        (row["name"], row["environment"]): (row["value"], row["unresolved_reason"])
        for row in workspace.query("resolved_schedules")
    }


@pytest.mark.parametrize(
    ("schedule", "kind", "value", "reason"),
    [
        ("crontab(hour=1, minute=0)", "crontab", "crontab(hour=1, minute=0)", None),
        ("timedelta(days=1)", "interval", "timedelta(days=1)", None),
        ("30.0", "interval", "30.0", None),
        ("PERIOD", "interval", "30", None),
        ("EVERY", "interval", "timedelta(seconds=<not read>)", "not_readable"),
        ("own", None, None, "not_readable"),
    ],
)
def test_each_form_of_schedule(tmp_path, libraries, schedule, kind, value, reason):
    workspace = _beat(tmp_path, libraries, _entry("a.b", schedule))
    assert _jobs(workspace) == [("a.b", "app/tasks#send_email", kind)]
    assert _values(workspace) == {("a.b", "app.settings"): (value, reason)}
    (row,) = workspace.query("scheduled_work")
    assert row["expression"] == "${CELERY_BEAT_SCHEDULE.a.b.schedule}"
    assert row["resolution"] == "unresolved"
    (configured,) = workspace.query("resolved_schedules")
    assert json.loads(configured["keys"]) == ["CELERY_BEAT_SCHEDULE.a.b.schedule"]


def test_a_task_no_row_serves_keeps_the_job(tmp_path, libraries):
    workspace = _beat(tmp_path, libraries, _entry("a", "PERIOD", task="other.thing"))
    assert _jobs(workspace) == [("a", None, "interval")]


def test_an_entry_stored_under_a_test_is_a_job(tmp_path, libraries):
    stored = (
        "if PERIOD:\n    CELERY_BEAT_SCHEDULE['b'] = "
        "{'task': 'app.tasks.clean', 'schedule': crontab(minute=5)}\n"
    )
    workspace = _beat(tmp_path, libraries, _entry("a", "PERIOD"), after=stored)
    assert _jobs(workspace) == [
        ("a", "app/tasks#send_email", "interval"),
        ("b", "app/tasks#clean", "crontab"),
    ]


def test_each_settings_module_gives_its_own_value(tmp_path, libraries):
    prod = (
        f"{_ROOT}from celery.schedules import crontab\nCELERY_BEAT_SCHEDULE = {{\n"
        f"{_entry('a', 'crontab(minute=5)')}}}\n"
    )
    entries = _entry("a", "PERIOD"), _entry("b", "PERIOD")
    workspace = _beat(tmp_path, libraries, *entries, prod=prod)
    # `a` is of two kinds: the job has none.
    assert _jobs(workspace) == [
        ("a", "app/tasks#send_email", None),
        ("b", "app/tasks#send_email", "interval"),
    ]
    assert _values(workspace) == {
        ("a", "app.prod"): ("crontab(minute=5)", None),
        ("a", "app.settings"): ("30", None),
        ("b", "app.prod"): (None, "external"),
        ("b", "app.settings"): ("30", None),
    }


def test_a_schedule_dict_changed_in_a_way_not_stated_gives_no_job(tmp_path, libraries):
    changed = "CELERY_BEAT_SCHEDULE.pop('a')\n"
    assert _jobs(_beat(tmp_path, libraries, _entry("a", "PERIOD"), after=changed)) == []


def test_a_settings_entry_states_its_four_words(tmp_path):
    (catalog,) = [c for c in YamlCatalogSource(catalogs_dir()).load() if c.id == "celery-beat"]
    broken = [{"key": "CELERY_BEAT_SCHEDULE", "handler_name": "task"}]
    with pytest.raises(CatalogError, match="settings_entries"):
        words_of(replace(catalog, matches={**catalog.matches, "settings_entries": broken}))
