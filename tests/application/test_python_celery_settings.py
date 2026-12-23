"""Entries of a settings dict, and the periodic tasks Celery reads from one (design
2026-12-21-python-celery §5f, D7, D10).

Each test writes a small Django program with Celery and runs the real pipeline with the
shipped catalogs, against the libraries `fixtures/orders-celery` and `fixtures/orders-django`
lock."""

import json
from dataclasses import replace

import duckdb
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


@pytest.mark.parametrize(
    "change",
    [
        "S['b']['c'] = 2",
        "S['a'] = 2",
        "S['new'] = 2",
        "S.update(a=2)",
        "del S['a']",
        "if ON:\n    S['b']['c'] = 2",
        "def f():\n    S['b']['c'] = 2\nf()",
    ],
)
@pytest.mark.parametrize("name", ["*", "S, ON"])
def test_a_dict_an_import_brings_and_this_module_changes(tmp_path, libraries, name, change):
    """The usual split settings package: `prod.py` takes `base.py` and changes one entry."""
    base = "import os\nON = os.environ.get('ON')\nS = {'a': 1, 'b': {'c': 1}}\n"
    body = f"from app.base import {name}\n{change}\n"
    found = _config(_settings(tmp_path, libraries, body, base=base), "S")
    assert found == {"S": (None, "escapes")}


def test_a_list_a_star_import_brings_and_this_module_changes(tmp_path, libraries):
    body = "from app.base import *\nL.remove('a')\n"
    found = _config(_settings(tmp_path, libraries, body, base="L = ['a', 'b']\n"), "L")
    assert found == {"L": (None, "escapes")}


@pytest.mark.parametrize(
    "change",
    [
        "d = S['b']\nd['c'] = 2",
        "d = S['b']\ne = d\ne['c'] = 2",
        "def f(d):\n    d['c'] = 2\nf(S['b'])",
        "def f(d):\n    d['b']['c'] = 2\nf(S)",
        "def g(d):\n    d['c'] = 2\ndef f(d):\n    g(d['b'])\nf(S)",
    ],
)
def test_a_dict_changed_through_another_name_is_not_read(tmp_path, libraries, change):
    body = f"S = {{'a': 1, 'b': {{'c': 1}}}}\n{change}\n"
    found = _config(_settings(tmp_path, libraries, body), "S")
    assert found == {"S": (None, "escapes")}


@pytest.mark.parametrize("first", ["{'a': 1}", "BASE"])
@pytest.mark.parametrize("second", ["{'b': 2}", "OTHER"])
def test_a_dict_written_twice_is_not_the_two_joined(tmp_path, libraries, first, second):
    body = f"BASE = {{'a': 1}}\nOTHER = {{'b': 2}}\nS = {first}\nS = {second}\n"
    found = _config(_settings(tmp_path, libraries, body), "S")
    assert found == {"S": (None, "not_readable")}


@pytest.mark.parametrize(
    "debug",
    [
        "from app.base import *",
        "from app.base import DEBUG",
        "OFF = False\nDEBUG = OFF",
        "def off():\n    return False\nDEBUG = off()",
    ],
)
def test_what_a_test_the_code_decides_keeps_out_is_not_shown_as_set(tmp_path, libraries, debug):
    body = (
        f"{debug}\nS = {{'a': 1}}\nif DEBUG:\n    X = 1\n    S['b'] = 2\nif not DEBUG:\n    Z = 3\n"
    )
    workspace = _settings(tmp_path, libraries, body, base="DEBUG = False\n")
    assert _config(workspace, "Z") == {"Z": ("3", None)}
    # Not read, or said to depend on the test: never a value that is always set.
    tested = _tested(workspace)
    for name in ("X", "S.b"):
        value, _ = _config(workspace, name.split(".")[0]).get(name, (None, None))
        assert value is None or tested.get(name) == "DEBUG"


def test_a_debug_job_the_code_turns_off_is_no_job(tmp_path, libraries):
    body = (
        "from app.base import *\nCELERY_BEAT_SCHEDULE = {}\nif DEBUG:\n"
        "    CELERY_BEAT_SCHEDULE['a'] = {'task': 'app.tasks.clean', 'schedule': 5}\n"
    )
    assert _jobs(_settings(tmp_path, libraries, body, base="DEBUG = False\n")) == []


def test_an_empty_inner_dict_filled_later_is_its_entries(tmp_path, libraries):
    body = "S = {'a': {}, 'b': {}}\nS['a']['k'] = 1\n"
    assert _config(_settings(tmp_path, libraries, body), "S") == {
        "S.a.k": ("1", None),
        "S.b": (None, "not_readable"),
    }


def test_a_list_that_holds_a_dict_keeps_its_other_members(tmp_path, libraries):
    body = "I = {'k': 'w'}\nS = [I, 'x']\n"
    assert _config(_settings(tmp_path, libraries, body), "S")["S[1]"] == ("x", None)


def test_a_dict_read_as_a_value_is_as_before(tmp_path, libraries):
    """`f(S)` and `f(S['a'])` take no entry for the value."""
    body = "S = {'a': 1}\ndef f(x): pass\nf(S)\nf(S['a'])\n"
    workspace = _settings(tmp_path, libraries, body)
    sites = [row for row in workspace.query("call_sites") if row["name"] == "f"]
    assert [
        [(b.slots[0].kind, b.slots[0].reason) for b in resolve_site(workspace, site)]
        for site in sites
    ] == [[("unresolved", "not_readable")], [("unresolved", "external")]]


def test_a_secret_in_a_settings_dict_leaves_the_bundle_masked(tmp_path, libraries):
    """At any depth, stored later, and under a name that itself says it holds secrets."""
    body = (
        "DATABASES = {'default': {'PASSWORD': 'shown-1', 'OPTIONS': {'api_token': 'shown-2'}}}\n"
        "DATABASES['other'] = {'PASSWORD': 'shown-3', 'HOST': 'db.local'}\n"
        "API_TOKENS = {'stripe': 'shown-4', 'more': {'x': ['shown-5']}}\n"
        "def connect(password): pass\nconnect(password='shown-6')\n"
        "import os\nX = os.environ['X']\n"
        "MORE = {'token': 'shown-7' + X, 'secret': f'shown-8{X}', 'my password': 'shown-9',\n"
        "  'db/password': 'shown-10', 'pin_token': 987654321}\n"
    )
    workspace = _settings(tmp_path, libraries, body)
    out = tmp_path / "bundle"
    (out / "facts").mkdir(parents=True)
    (out / "graph").mkdir()
    workspace.export_tables(out / "graph", Redactor.from_rules())
    workspace.export_facts(out / "facts", Redactor.from_rules())
    text = {
        str(file.name): str(duckdb.sql(f"SELECT * FROM '{file}'").fetchall())
        for file in out.rglob("*.parquet")
    }
    assert {n for n, held in text.items() if "shown-" in held or "987654321" in held} == set()
    assert {"field_writes.parquet", "raw_facts.parquet"} <= {
        name for name, held in text.items() if "db.local" in held
    }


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


def test_a_job_in_a_dict_this_module_did_not_read_is_not_called_unset(tmp_path, libraries):
    base = f"CELERY_BEAT_SCHEDULE = {{\n{_entry('a', '60')}}}\n"
    prod = (
        f"{_ROOT}from app.base import *\n"
        "CELERY_BEAT_SCHEDULE = {**CELERY_BEAT_SCHEDULE, 'b': {'schedule': 5}}\n"
    )
    workspace = _beat(tmp_path, libraries, _entry("a", "PERIOD"), prod=prod, base=base)
    assert _values(workspace) == {
        ("a", "app.prod"): (None, "not_readable"),
        ("a", "app.settings"): ("30", None),
    }


@pytest.mark.parametrize("entry", ["entry()", "{**COMMON, 'schedule': 3}"])
def test_an_entry_not_read_is_a_job_with_no_handler(tmp_path, libraries, entry):
    body = (
        "COMMON = {'task': 'app.tasks.clean'}\ndef entry(): return dict(COMMON)\n"
        f"CELERY_BEAT_SCHEDULE = {{'a': {entry}}}\n"
    )
    workspace = _settings(tmp_path, libraries, body)
    assert _jobs(workspace) == [("a", None, None)]
    assert _values(workspace) == {("a", "app.settings"): (None, "not_readable")}


def test_a_settings_entry_states_its_four_words(tmp_path):
    (catalog,) = [c for c in YamlCatalogSource(catalogs_dir()).load() if c.id == "celery-beat"]
    broken = [{"key": "CELERY_BEAT_SCHEDULE", "handler_name": "task"}]
    with pytest.raises(CatalogError, match="settings_entries"):
        words_of(replace(catalog, matches={**catalog.matches, "settings_entries": broken}))
