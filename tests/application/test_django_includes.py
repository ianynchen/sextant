"""Django `include`: a list is a router, and `path(prefix, include(x))` serves `x`'s routes
behind `prefix` (plan 2026-11-22-python-django-core-inbound, Task 3; design §5b capabilities
1-3, §5d).

The rules are Django's own, measured in `scripts/probes/django_rules.md` ("Paths",
"`include`"): prefix and child route concatenate with nothing between, the served path is
that string with a leading `/`, `include` takes a dotted string, a module object, a list or a
`(list, app_name)` tuple, the variable read from a module is `urlpatterns`, and one list
included at two prefixes is served at both. Django serves what the root reaches: the
`urlpatterns` of the module `ROOT_URLCONF` names, and through each mount (design 2026-11-23
§4a). A list no root and no readable mount reaches is behind the named hole at `partial`.

Each test writes a small Django program and runs the real scanner and pipeline with the
shipped catalogs (`test_django_routes._resolved`).
"""

import json
from pathlib import Path

import test_django_routes
from test_django_routes import _handler, _resolved, _rows

from sextant.application.resolve.value_walk.index_build import value_index
from sextant.application.resolve.values import resolve_site
from sextant.ingress.catalogs.yaml_source import YamlCatalogSource
from sextant.resources import catalogs_dir

libraries = test_django_routes.libraries
orders_django_env = test_django_routes.orders_django_env

_HEAD = "from django.urls import include, path\nfrom app.views import v\n\n"
_VIEWS = {"views.py": "def v(request):\n    return None\n"}
_V = _handler("v", "app/views")
_NOT_EVALUATED = "a condition this analysis does not evaluate: "


def _program(tmp_path: Path, libraries, modules: dict[str, str]):
    """`modules` by file name under `app/`, each behind the common imports."""
    files = {**_VIEWS, **{name: _HEAD + body for name, body in modules.items()}}
    return _resolved(tmp_path, libraries, files)


def _served(tmp_path: Path, libraries, modules: dict[str, str]) -> list[tuple[object, ...]]:
    return _rows(_program(tmp_path, libraries, modules))


def _row(path: str, resolution: str = "resolved") -> tuple[object, ...]:
    return (None, "any", path, _V, resolution)


def _sunk(tmp_path: Path, libraries, urls: str) -> list[list[tuple[object, str | None]]]:
    """What each `sink(...)` call in `urls.py` is handed, in the order written: the value
    walk's answers, `(value, reason)`, read with the shipped value models."""
    workspace = _resolved(tmp_path, libraries, {**_VIEWS, "urls.py": urls})
    index = value_index(
        workspace, returns_arguments=YamlCatalogSource(catalogs_dir()).returns_arguments()
    )
    sites = sorted(
        (row for row in workspace.query("call_sites") if row["name"] == "sink"),
        key=lambda row: row["ordinal"],
    )
    return [
        [
            (binding.slots[0].value, binding.slots[0].reason)
            for binding in resolve_site(workspace, dict(row), index)
        ]
        for row in sites
    ]


_SINK = "def sink(x):\n    return None\n"


# -- Review Focus 1: the join adds nothing ---------------------------------------------------


def test_a_trailing_slash_prefix_and_a_route_concatenate(tmp_path, libraries):
    """`'api/'` + `'items/'` is `api/items/`, served with a leading `/` (probe, "Paths"). The
    mounting `path` call is no route of its own: it serves only what it includes."""
    rows = _served(
        tmp_path,
        libraries,
        {"urls.py": "items = [path('items/', v)]\nurlpatterns = [path('api/', include(items))]\n"},
    )

    assert rows == [_row("/api/items/")]


def test_a_prefix_without_a_slash_joins_with_nothing_between(tmp_path, libraries):
    """`'api'` + `'items/'` is `apiitems/` (probe, "Paths": `'api'` + `'x'` is `apix`)."""
    rows = _served(
        tmp_path,
        libraries,
        {"urls.py": "items = [path('items/', v)]\nurlpatterns = [path('api', include(items))]\n"},
    )

    assert rows == [_row("/apiitems/")]


def test_a_child_route_starting_with_a_slash_serves_a_double_slash(tmp_path, libraries):
    """Ruling R5 (probe, "Differs from the design" item 3): `'api/'` + `'/lead'` is
    `api//lead`; nothing is stripped."""
    rows = _served(
        tmp_path,
        libraries,
        {"urls.py": "inner = [path('/lead', v)]\nurlpatterns = [path('api/', include(inner))]\n"},
    )

    assert rows == [_row("/api//lead")]


# -- Review Focus 2: one list, two prefixes; by name or by object ----------------------------


def test_one_list_included_at_two_prefixes_serves_at_both(tmp_path, libraries):
    """Probe, "`include`": "One list included at two prefixes mounts at both"."""
    rows = _served(
        tmp_path,
        libraries,
        {
            "urls.py": "leaf = [path('leaf', v)]\n"
            "urlpatterns = [path('twice1/', include(leaf)), path('twice2/', include(leaf))]\n"
        },
    )

    assert rows == [_row("/twice1/leaf"), _row("/twice2/leaf")]


def test_a_module_by_name_and_by_object_give_the_same_rows(tmp_path, libraries):
    """`include("app.api_urls")` and `include(api_urls)` read the same `urlpatterns`."""
    api = {"api_urls.py": "urlpatterns = [path('a/', v)]\n"}
    by_name = _served(
        tmp_path / "name",
        libraries,
        {**api, "urls.py": "urlpatterns = [path('api/', include('app.api_urls'))]\n"},
    )
    by_object = _served(
        tmp_path / "object",
        libraries,
        {
            **api,
            "urls.py": "from app import api_urls\n"
            "urlpatterns = [path('api/', include(api_urls))]\n",
        },
    )

    assert by_name == by_object == [_row("/api/a/")]


# -- every include form ------------------------------------------------------------------------


def test_include_a_module_by_its_dotted_name(tmp_path, libraries):
    """The variable Django reads from an included module is `urlpatterns` (probe)."""
    rows = _served(
        tmp_path,
        libraries,
        {
            "api_urls.py": "urlpatterns = [path('a/', v), path('b/<int:id>/', v)]\n",
            "urls.py": "urlpatterns = [path('api/', include('app.api_urls'))]\n",
        },
    )

    assert rows == [_row("/api/a/"), _row("/api/b/<int:id>/")]


def test_include_a_list_written_in_the_call(tmp_path, libraries):
    rows = _served(
        tmp_path,
        libraries,
        {"urls.py": "urlpatterns = [path('l/', include([path('in/', v)]))]\n"},
    )

    assert rows == [_row("/l/in/")]


def test_include_a_list_and_app_name_tuple(tmp_path, libraries):
    """A `(list, app_name)` tuple mounts the list (probe, "`include`")."""
    rows = _served(
        tmp_path,
        libraries,
        {
            "urls.py": "extra = [path('e/', v)]\n"
            "urlpatterns = [path('t/', include((extra, 'shop')))]\n"
        },
    )

    assert rows == [_row("/t/e/")]


def test_include_a_list_and_app_name_tuple_held_in_a_name(tmp_path, libraries):
    """OI-526: `x = (extra, 'app.other')`, `include(x)`: the app name is no member, also
    where it is a module's dotted name; only the list is mounted."""
    rows = _served(
        tmp_path,
        libraries,
        {
            "other.py": "urlpatterns = [path('o/', v)]\n",
            "urls.py": "extra = [path('e/', v)]\nx = (extra, 'app.other')\n"
            "urlpatterns = [path('t/', include(x))]\n",
        },
    )

    assert rows == [_row("/<prefix>o/", "partial"), _row("/t/e/")]


def test_include_with_a_namespace(tmp_path, libraries):
    """`namespace=` names the instance; it changes no path."""
    rows = _served(
        tmp_path,
        libraries,
        {
            "api_urls.py": "app_name = 'api'\nurlpatterns = [path('a/', v)]\n",
            "urls.py": "urlpatterns = [path('api/', include('app.api_urls', namespace='n'))]\n",
        },
    )

    assert rows == [_row("/api/a/")]


def test_three_levels_of_include(tmp_path, libraries):
    rows = _served(
        tmp_path,
        libraries,
        {
            "c_urls.py": "urlpatterns = [path('c/', v)]\n",
            "b_urls.py": "urlpatterns = [path('b/', include('app.c_urls'))]\n",
            "urls.py": "urlpatterns = [path('a/', include('app.b_urls'))]\n",
        },
    )

    assert rows == [_row("/a/b/c/")]


# -- capability 1: what a list holds -------------------------------------------------------------


def test_a_list_made_of_two_lists_holds_both(tmp_path, libraries):
    """`urlpatterns = a + b` is one list holding the routes of both."""
    rows = _served(
        tmp_path,
        libraries,
        {
            "api_urls.py": "a = [path('a/', v)]\nb = [path('b/', v)]\nurlpatterns = a + b\n",
            "urls.py": "urlpatterns = [path('api/', include('app.api_urls'))]\n",
        },
    )

    assert rows == [_row("/api/a/"), _row("/api/b/")]


def test_routes_added_with_plus_equals_are_in_the_list(tmp_path, libraries):
    rows = _served(
        tmp_path,
        libraries,
        {
            "api_urls.py": "urlpatterns = [path('a/', v)]\nurlpatterns += [path('b/', v)]\n",
            "urls.py": "urlpatterns = [path('api/', include('app.api_urls'))]\n",
        },
    )

    assert rows == [_row("/api/a/"), _row("/api/b/")]


def test_routes_added_with_extend_and_append_are_in_the_list(tmp_path, libraries):
    rows = _served(
        tmp_path,
        libraries,
        {
            "api_urls.py": "urlpatterns = [path('a/', v)]\n"
            "urlpatterns.extend([path('b/', v)])\n"
            "urlpatterns.append(path('c/', v))\n",
            "urls.py": "urlpatterns = [path('api/', include('app.api_urls'))]\n",
        },
    )

    assert rows == [_row("/api/a/"), _row("/api/b/"), _row("/api/c/")]


def test_routes_added_under_debug_are_not_evaluated(tmp_path, libraries):
    """`if settings.DEBUG: urlpatterns += [...]`: the deployment decides the test (ruling
    2026-10-23), so the row's existence is "not evaluated"; the row itself is unchanged and
    the route outside the test has no condition of the code. The test reads a setting, so
    its evidence is what the settings module sets for the key (ruling R3 of 2026-11-25):
    here nothing."""
    workspace = _program(
        tmp_path,
        libraries,
        {
            "api_urls.py": "from django.conf import settings\n"
            "urlpatterns = [path('a/', v)]\n"
            "if settings.DEBUG:\n    urlpatterns += [path('dbg/', v)]\n",
            "urls.py": "urlpatterns = [path('api/', include('app.api_urls'))]\n",
        },
    )

    assert _rows(workspace) == [_row("/api/a/"), _row("/api/dbg/")]
    live = {row["row_id"]: row["path"] for row in workspace.query("endpoints")}
    conditions = sorted(
        (
            live[row["row_id"]],
            json.loads(str(row["expression"]))["test"],
            row["holds"],
            row["evidence"],
        )
        for row in workspace.query("endpoint_existence")
        if "having_value" not in json.loads(str(row["expression"]))
    )
    assert conditions == [
        (
            "/api/dbg/",
            "settings.DEBUG",
            "unresolved",
            (
                "`DEBUG` is set by the deployment; this module's `app.settings` configuration "
                "sets nothing"
            ),
        )
    ]


def test_a_mount_written_under_a_test_gives_its_routes_the_condition(tmp_path, libraries):
    """`if "app.legal" in settings.INSTALLED_APPS: urlpatterns += [path("legal/",
    include("app.legal_urls"))]`: the mount is one of the calls the routes below it are
    registered through, so each of them is "not evaluated" as the mount is (weblate's
    `legal/` routes); a route outside the test has no condition."""
    workspace = _program(
        tmp_path,
        libraries,
        {
            "legal_urls.py": "urlpatterns = [path('terms/', v)]\n",
            "urls.py": "from django.conf import settings\n"
            "urlpatterns = [path('a/', v)]\n"
            "if settings.LEGAL:\n"
            "    urlpatterns += [path('legal/', include('app.legal_urls'))]\n",
        },
    )

    assert _rows(workspace) == [_row("/a/"), _row("/legal/terms/")]
    assert _conditions(workspace) == [("/legal/terms/", "settings.LEGAL", "unresolved")]


def test_a_plain_write_a_write_under_a_test_replaces_takes_the_opposite_test(tmp_path, libraries):
    """healthchecks `hc/urls.py`: `prefix = ""`, then `if _path: prefix = f"{_path}/"`. The
    routes read through the plain write are served only where the test is false: 179 rows
    said so of nothing, beside 177 twins "not evaluated" (ruled 2026-11-27, option A). The
    plain write is taken to come first. An addition to the name under a test (`x += [...]`)
    replaces nothing: it holds what the name had."""
    workspace = _program(
        tmp_path,
        libraries,
        {
            "sub_urls.py": "urlpatterns = [path('a/', v)]\n",
            "settings.py": "import os\nROOT_URLCONF = 'app.urls'\n"
            "SITE_ROOT = os.environ.get('SITE_ROOT', '')\n",
            "urls.py": "from urllib.parse import urlparse\n"
            "from django.conf import settings\n"
            "import os\n"
            "prefix = ''\n"
            "if _path := urlparse(settings.SITE_ROOT).path.lstrip('/'):\n"
            "    prefix = f'{_path}/'\n"
            "urlpatterns = [path(prefix, include('app.sub_urls'))]\n"
            "if os.environ.get('MORE'):\n"
            "    urlpatterns += [path('m/', v)]\n",
        },
    )

    assert _rows(workspace) == [_row("/<prefix>a/", "partial"), _row("/a/"), _row("/m/")]
    found = sorted(
        (
            row["path"],
            json.loads(str(row["expression"]))["test"],
            json.loads(str(row["expression"]))["holds"],
        )
        for row in workspace.query("endpoint_existence")
        if row["kind"] == "test"
    )
    assert found == [
        ("/<prefix>a/", "(_path := urlparse(settings.SITE_ROOT).path.lstrip('/'))", True),
        ("/a/", "(_path := urlparse(settings.SITE_ROOT).path.lstrip('/'))", False),
        ("/m/", "os.environ.get('MORE')", True),
    ]


def _tests_of(workspace):
    return sorted(
        (
            row["path"],
            json.loads(str(row["expression"]))["test"],
            json.loads(str(row["expression"]))["holds"],
        )
        for row in workspace.query("endpoint_existence")
        if row["kind"] == "test"
    )


def test_a_write_of_an_or_under_a_test_still_gives_the_plain_write_the_opposite_test(
    tmp_path, libraries
):
    """`prefix = ''`, then `if P: prefix = Q or 'x/'`: the second write is two writes (one per
    arm of `Q`) under `P`, which cover both arms of `Q`, so it replaces the plain write where
    `P` holds: `/a/` is served only where `P` is false, and the write's own arms are the
    prefix row's conditions."""
    workspace = _program(
        tmp_path,
        libraries,
        {
            "sub_urls.py": "urlpatterns = [path('a/', v)]\n",
            "settings.py": "ROOT_URLCONF = 'app.urls'\n",
            "urls.py": "import os\n"
            "prefix = ''\n"
            "if os.environ.get('P'):\n"
            "    prefix = os.environ.get('Q') or 'x/'\n"
            "urlpatterns = [path(prefix, include('app.sub_urls'))]\n",
        },
    )

    assert _tests_of(workspace) == [
        ("/<prefix>a/", "os.environ.get('P')", True),
        ("/<prefix>a/", "os.environ.get('Q')", True),
        ("/a/", "os.environ.get('P')", False),
        ("/x/a/", "os.environ.get('P')", True),
        ("/x/a/", "os.environ.get('Q')", False),
    ]


def test_an_inner_test_the_language_decides_does_not_hide_the_plain_writes_condition(
    tmp_path, libraries
):
    """`BASE = ''`, `prefix = ''`, then `if P: prefix = BASE or 'x/'`: `BASE` is written
    false, so only the second arm runs, and it writes the name wherever `P` holds: `/a/` is
    served only where `P` is false."""
    workspace = _program(
        tmp_path,
        libraries,
        {
            "sub_urls.py": "urlpatterns = [path('a/', v)]\n",
            "settings.py": "ROOT_URLCONF = 'app.urls'\n",
            "urls.py": "import os\n"
            "BASE = ''\n"
            "prefix = ''\n"
            "if os.environ.get('P'):\n"
            "    prefix = BASE or 'x/'\n"
            "urlpatterns = [path(prefix, include('app.sub_urls'))]\n",
        },
    )

    assert ("/a/", "os.environ.get('P')", False) in _tests_of(workspace)
    assert ("/x/a/", "os.environ.get('P')", True) in _tests_of(workspace)


def test_both_arms_of_a_test_each_an_or_leave_no_plain_write(tmp_path, libraries):
    """`prefix = ''`, then `if P: prefix = 'x/'` `else: prefix = Q or 'y/'`: both arms of `P`
    write the name again, so `''` is read on no path: no row `/a/` and no condition on it."""
    workspace = _program(
        tmp_path,
        libraries,
        {
            "sub_urls.py": "urlpatterns = [path('a/', v)]\n",
            "settings.py": "ROOT_URLCONF = 'app.urls'\n",
            "urls.py": "import os\n"
            "prefix = ''\n"
            "if os.environ.get('P'):\n"
            "    prefix = 'x/'\n"
            "else:\n"
            "    prefix = os.environ.get('Q') or 'y/'\n"
            "urlpatterns = [path(prefix, include('app.sub_urls'))]\n",
        },
    )

    assert [row[2] for row in _rows(workspace)] == ["/<prefix>a/", "/x/a/", "/y/a/"]
    assert ("/y/a/", "os.environ.get('P')", False) in _tests_of(workspace)


# -- design 2026-11-23 §4a: the roots --------------------------------------------------------------


def test_a_list_no_mount_and_no_root_reaches_is_the_hole(tmp_path, libraries):
    """Design 2026-11-23 §4a: Django serves what `ROOT_URLCONF`'s module reaches. A list no
    mount and no root reaches is served where nothing here says: behind `<prefix>` at
    `partial`, with one `mount_prefix` question; never `resolved`."""
    workspace = _program(
        tmp_path,
        libraries,
        {
            "api_urls.py": "urlpatterns = [path('a/', v)]\n",
            "urls.py": "urlpatterns = [path('home/', v), path('api/', include('app.api_urls'))]\n",
            "other_urls.py": "urlpatterns = [path('o/', v)]\n",
        },
    )

    assert _rows(workspace) == [
        _row("/<prefix>o/", "partial"),
        _row("/api/a/"),
        _row("/home/"),
    ]
    assert _questions(workspace, "mount_prefix") == ["/<prefix>o/"]


def test_the_root_is_the_module_root_urlconf_names(tmp_path, libraries):
    """The root is the `urlpatterns` of the module the written `ROOT_URLCONF` names, not a
    module called `urls`; two written roots (two projects in one repository) are both."""
    one = _served(
        tmp_path / "one",
        libraries,
        {
            "settings.py": "ROOT_URLCONF = 'app.site'\n",
            "site.py": "urlpatterns = [path('s/', v)]\n",
            "urls.py": "urlpatterns = [path('u/', v)]\n",
        },
    )
    two = _served(
        tmp_path / "two",
        libraries,
        {
            "settings.py": "ROOT_URLCONF = 'app.site'\n",
            "other_settings.py": "ROOT_URLCONF = 'app.urls'\n",
            "site.py": "urlpatterns = [path('s/', v)]\n",
            "urls.py": "urlpatterns = [path('u/', v)]\n",
        },
    )

    assert one == [_row("/<prefix>u/", "partial"), _row("/s/")]
    assert two == [_row("/s/"), _row("/u/")]


def test_a_repository_with_no_root_urlconf_has_no_resolved_row(tmp_path, libraries):
    """A reusable app writes no `ROOT_URLCONF`: where its lists are served is not read, so
    every row is behind `<prefix>` at `partial`, a mounted list too."""
    workspace = _resolved(
        tmp_path,
        libraries,
        {
            **_VIEWS,
            "api_urls.py": _HEAD + "urlpatterns = [path('a/', v)]\n",
            "urls.py": _HEAD
            + "urlpatterns = [path('h/', v), path('api/', include('app.api_urls'))]\n",
        },
        settings=None,
    )

    assert _rows(workspace) == [_row("/<prefix>a/", "partial"), _row("/<prefix>h/", "partial")]
    assert _questions(workspace, "mount_prefix") == ["/<prefix>a/", "/<prefix>h/"]


# -- what is not read ------------------------------------------------------------------------------


def test_an_unread_prefix_row_and_its_question_carry_the_leading_slash(tmp_path, libraries):
    """A mount whose route is not read gives `<prefix>` at `partial` (never a guessed path),
    and the `mount_prefix` question names the row by the path the row publishes: with the
    catalog's leading `/` (Task 2 review)."""
    workspace = _program(
        tmp_path,
        libraries,
        {
            "urls.py": "import os\n"
            "extra = [path('e/', v)]\n"
            "urlpatterns = [path(os.environ['P'], include(extra))]\n"
        },
    )

    assert _rows(workspace) == [_row("/<prefix>e/", "partial")]
    questions = [
        (row["question"], row["path"])
        for row in workspace.query("open_questions")
        if row["question"] == "mount_prefix"
    ]
    assert questions == [("mount_prefix", "/<prefix>e/")]


def test_include_of_an_object_no_code_here_builds_is_a_route_at_partial(tmp_path, libraries):
    """`include(router.urls)` on an object no catalog reads (Django REST Framework's router,
    plan 7): the router argument reads as no value, so the call is no readable mount and is
    published as a route with no handler (design 2026-11-23 §9b, a known limit), never
    `resolved`; `include(unknown())` of a library call no value model states the same."""
    rows = _served(
        tmp_path,
        libraries,
        {
            "urls.py": "from app.lib import unknown\n"
            "class Router:\n    urls = []\n"
            "router = Router()\n"
            "urlpatterns = [path('home/', v), path('api/', include(router.urls)),"
            " path('w/', include(unknown()))]\n"
        },
    )

    assert rows == [
        (None, "any", "/api/", None, "partial"),
        _row("/home/"),
        (None, "any", "/w/", None, "partial"),
    ]


def test_the_app_name_of_a_tuple_is_no_module(tmp_path, libraries):
    """`include((patterns, "app"))`: only the tuple's first element is the router (probe,
    "`include`": the tuple is `(list, app_name)`). A package named like the app name, with a
    `urlpatterns` of its own, is not mounted there: no root and no mount reaches it, so it is
    behind the hole."""
    rows = _served(
        tmp_path,
        libraries,
        {
            "__init__.py": "urlpatterns = [path('own/', v)]\n",
            "urls.py": "extra = [path('e/', v)]\n"
            "urlpatterns = [path('t/', include((extra, 'app')))]\n",
        },
    )

    assert rows == [_row("/<prefix>own/", "partial"), _row("/t/e/")]


# -- `include` read by the value walk (plan 2026-11-23-python-django-redesign, Task 5) -----


def test_element_reads_the_first_of_a_written_tuple(tmp_path, libraries):
    """`include` hands back its argument, and of a written `(list, app_name)` tuple its first
    element (`value-models/django.yml`, `returns: { arg: 0, element: 0 }`; probe, "`include`").
    The app name `"app"` is never the value, of a tuple held in a name too (the shape Django's
    documentation shows). A written LIST is the list itself, every member,
    never its first; a tuple with no element 0, or with an unpacked member before it, is
    `not_readable`."""
    sunk = _sunk(
        tmp_path,
        libraries,
        "from django.urls import include\n" + _SINK + "patterns = ['p1', 'p2']\n"
        "named = (patterns, 'app')\n"
        "def read():\n"
        "    sink(include(named))\n"
        "    sink(include((patterns, 'app')))\n"
        "    sink(include(patterns))\n"
        "    sink(include(['l1', 'l2']))\n"
        "    sink(include(()))\n"
        "    sink(include((*patterns, 'x')))\n",
    )

    assert sunk == [
        [("p1", None), ("p2", None)],
        [("p1", None), ("p2", None)],
        [("p1", None), ("p2", None)],
        [("l1", None), ("l2", None)],
        [(None, "not_readable")],
        [(None, "not_readable")],
    ]


def test_include_of_a_module_name_arrives_as_its_name(tmp_path, libraries):
    """`include("a.urls")`: the value is the dotted name, a literal string."""
    sunk = _sunk(
        tmp_path,
        libraries,
        "from django.urls import include\n" + _SINK + "def read():\n    sink(include('a.urls'))\n",
    )

    assert sunk == [[("a.urls", None)]]


def test_a_path_whose_view_is_not_an_include_is_a_route_not_a_mount(tmp_path, libraries):
    """Only an `include` call in the view position mounts; a view is a route as before."""
    rows = _served(tmp_path, libraries, {"urls.py": "urlpatterns = [path('x/', v)]\n"})

    assert rows == [_row("/x/")]


# -- fix round 1 (Task 3 review) -----------------------------------------------------------------


def _questions(workspace, kind: str) -> list[object]:
    return sorted(
        row["path"] for row in workspace.query("open_questions") if row["question"] == kind
    )


def test_include_of_a_list_sum_mounts_every_operand(tmp_path, libraries):
    """Critical 1: `include(a + b)` mounts both lists; nothing of either serves at the root."""
    rows = _served(
        tmp_path,
        libraries,
        {
            "urls.py": "a = [path('a/', v)]\nb = [path('b/', v)]\n"
            "urlpatterns = [path('api/', include(a + b))]\n"
        },
    )

    assert rows == [_row("/api/a/"), _row("/api/b/")]


def test_a_mount_of_a_library_module_adds_nothing(tmp_path, libraries):
    """Ruling 7 (design 2026-11-23 §2): `include("django_scim.urls")` names a module the scan
    does not hold: the mount adds nothing, no row and no question, as a Vert.x or FastAPI
    mount of a library's router."""
    workspace = _program(
        tmp_path,
        libraries,
        {"urls.py": "urlpatterns = [path('scim/', include('django_scim.urls'))]\n"},
    )

    assert _rows(workspace) == []
    assert workspace.query("open_questions") == []


def test_a_list_extended_by_an_unread_value_publishes_what_is_read(tmp_path, libraries):
    """Ruling R6 (b), ruling 7 of 2026-11-23: `urlpatterns += router.urls` on an object no
    code here builds: the routes read are published under the prefix; the part not read adds
    nothing."""
    workspace = _program(
        tmp_path,
        libraries,
        {
            "api_urls.py": "class Router:\n    urls = []\nrouter = Router()\n"
            "urlpatterns = [path('x/', v)]\nurlpatterns += router.urls\n",
            "urls.py": "urlpatterns = [path('api/', include('app.api_urls'))]\n",
        },
    )

    assert _rows(workspace) == [_row("/api/x/")]
    assert workspace.query("open_questions") == []


def test_include_of_an_unread_value_plus_a_list_publishes_the_list(tmp_path, libraries):
    """Ruling R6 (c), ruling 7 of 2026-11-23: `include(router.urls + extra)`."""
    workspace = _program(
        tmp_path,
        libraries,
        {
            "urls.py": "class Router:\n    urls = []\nrouter = Router()\n"
            "extra = [path('e/', v)]\n"
            "urlpatterns = [path('api/', include(router.urls + extra))]\n"
        },
    )

    assert _rows(workspace) == [_row("/api/e/")]
    assert workspace.query("open_questions") == []


def test_a_list_display_unpacking_a_list_holds_both(tmp_path, libraries):
    """Ruling R8: `[*base, path(...)]` is one list holding `base`'s routes and its own."""
    rows = _served(
        tmp_path,
        libraries,
        {
            "api_urls.py": "base = [path('b/', v)]\nurlpatterns = [*base, path('x/', v)]\n",
            "urls.py": "urlpatterns = [path('api/', include('app.api_urls'))]\n",
        },
    )

    assert rows == [_row("/api/b/"), _row("/api/x/")]


def test_a_list_a_library_call_holds_is_behind_an_unread_prefix(tmp_path, libraries):
    """Ruling R8: a list a call the catalog does not know holds (`format_suffix_patterns`)
    cannot be placed: its route publishes behind `<prefix>` at `partial`, with the
    `mount_prefix` question; never at the root as `resolved`."""
    workspace = _program(
        tmp_path,
        libraries,
        {
            "urls.py": "from django.urls import get_resolver\n"
            "urlpatterns = get_resolver([path('x/', v)])\n"
        },
    )

    assert _rows(workspace) == [_row("/<prefix>x/", "partial")]
    assert _questions(workspace, "mount_prefix") == ["/<prefix>x/"]


def test_include_of_a_function_result_reads_what_it_returns(tmp_path, libraries):
    """`include(extra())` where `extra()` returns a list holding a route: the value walk
    follows the helper (design 2026-11-23 §4a step 2), so the route is under the prefix."""
    workspace = _program(
        tmp_path,
        libraries,
        {
            "urls.py": "def extra():\n    return [path('e/', v)]\n"
            "urlpatterns = [path('api/', include(extra()))]\n"
        },
    )

    assert _rows(workspace) == [_row("/api/e/")]
    assert _questions(workspace, "mount_prefix") == []


# -- fix round 2 (ruling R9) ------------------------------------------------------------------------

_INCLUDED = {"urls.py": "urlpatterns = [path('api/', include('app.api_urls'))]\n"}
# A program whose root is `api_urls` itself.
_API_ROOT = {"settings.py": "ROOT_URLCONF = 'app.api_urls'\n"}


def test_an_aliased_list_is_mounted(tmp_path, libraries):
    """R9 part 1: `urlpatterns = base` is the list `base`; the mount follows the name."""
    workspace = _program(
        tmp_path,
        libraries,
        {**_INCLUDED, "api_urls.py": "base = [path('x/', v)]\nurlpatterns = base\n"},
    )

    assert _rows(workspace) == [_row("/api/x/")]
    assert _questions(workspace, "mount_prefix") == []


def test_a_re_exported_list_is_mounted(tmp_path, libraries):
    """R9 part 1: `from app.other import urlpatterns` binds the name to the other module's
    list, any number of steps."""
    workspace = _program(
        tmp_path,
        libraries,
        {
            **_INCLUDED,
            "other.py": "urlpatterns = [path('x/', v)]\n",
            "middle.py": "from app.other import urlpatterns\n",
            "api_urls.py": "from app.middle import urlpatterns\n",
        },
    )

    assert _rows(workspace) == [_row("/api/x/")]


def test_an_aliased_or_re_exported_list_in_a_root_module_stays_at_the_root(tmp_path, libraries):
    """R9 part 1, unchanged: the same modules used as roots (`ROOT_URLCONF`) serve `/x/` at
    `resolved`."""
    alias = _served(
        tmp_path / "alias",
        libraries,
        {**_API_ROOT, "api_urls.py": "base = [path('x/', v)]\nurlpatterns = base\n"},
    )
    reexport = _served(
        tmp_path / "reexport",
        libraries,
        {
            **_API_ROOT,
            "other.py": "urlpatterns = [path('x/', v)]\n",
            "api_urls.py": "from app.other import urlpatterns\n",
        },
    )

    assert alias == reexport == [_row("/x/")]


def test_a_list_handed_to_a_call_no_catalog_reads_is_behind_an_unread_prefix(tmp_path, libraries):
    """R9 part 2: `urlpatterns = copy.copy(base)` included at `api/`: `base` is handed to a
    call that is not read, a mount whose prefix is not read (ruled 2026-11-24, OI-550): its
    routes are behind `api/` and the hole; nothing is `resolved`."""
    workspace = _program(
        tmp_path,
        libraries,
        {
            **_INCLUDED,
            "api_urls.py": "import copy\nbase = [path('x/', v)]\nurlpatterns = copy.copy(base)\n",
        },
    )

    assert _rows(workspace) == [_row("/api/<prefix>x/", "partial")]
    assert _questions(workspace, "mount_prefix") == ["/api/<prefix>x/"]


def test_a_list_of_a_list_is_mounted(tmp_path, libraries):
    """`urlpatterns = list(base)` is a new list of `base`'s elements (`[*base]`): mounted."""
    workspace = _program(
        tmp_path,
        libraries,
        {**_INCLUDED, "api_urls.py": "base = [path('x/', v)]\nurlpatterns = list(base)\n"},
    )

    assert _rows(workspace) == [_row("/api/x/")]


def test_a_list_unpacked_into_a_call_no_catalog_reads_is_behind_an_unread_prefix(
    tmp_path, libraries
):
    """R9 part 2, the starred form: `wrap(*base)`."""
    workspace = _program(
        tmp_path,
        libraries,
        {
            **_INCLUDED,
            "api_urls.py": "def wrap(*items):\n    return list(items)\n"
            "base = [path('x/', v)]\nurlpatterns = wrap(*base)\n",
        },
    )

    assert [row[2:] for row in _rows(workspace)] == [("/<prefix>x/", _V, "partial")]


def test_a_root_list_passed_nowhere_stays_at_the_root(tmp_path, libraries):
    """R9 part 2 leaves design §5d: a module-level list nothing unread uses is the root."""
    rows = _served(tmp_path, libraries, {"urls.py": "urlpatterns = [path('x/', v)]\n"})

    assert rows == [_row("/x/")]


def test_a_named_list_extended_into_an_included_list_is_mounted(tmp_path, libraries):
    """`urlpatterns.extend(other)` is the write `[*urlpatterns, *other]`, so `other`'s routes
    are in `urlpatterns`: mounted with it, and at the root where it is the root."""
    body = "other = [path('o/', v)]\nurlpatterns = [path('x/', v)]\nurlpatterns.extend(other)\n"
    included = _served(tmp_path / "included", libraries, {**_INCLUDED, "api_urls.py": body})
    root = _served(tmp_path / "root", libraries, {**_API_ROOT, "api_urls.py": body})

    assert included == [_row("/api/o/"), _row("/api/x/")]
    assert root == [_row("/o/"), _row("/x/")]


def test_a_re_export_beside_an_own_variable_is_mounted(tmp_path, libraries):
    """Fix round 3: the importing file also has a variable of its own."""
    workspace = _program(
        tmp_path,
        libraries,
        {
            **_INCLUDED,
            "other.py": "urlpatterns = [path('x/', v)]\n",
            "api_urls.py": "from app.other import urlpatterns\napp_name = 'api'\n",
        },
    )

    assert _rows(workspace) == [_row("/api/x/")]


def test_an_imported_list_the_file_extends(tmp_path, libraries):
    """Fix round 3, the mirror case: `from app.other import urlpatterns` then
    `urlpatterns += [...]`. The file rebinds the name, so the import writes no field; but the
    `+=` reads the name where it runs, as the imported list, so the sum unpacks it: both
    routes are served under the prefix, as Django serves them."""
    rows = _served(
        tmp_path,
        libraries,
        {
            **_INCLUDED,
            "other.py": "urlpatterns = [path('x/', v)]\n",
            "api_urls.py": "from app.other import urlpatterns\nurlpatterns += [path('y/', v)]\n",
        },
    )

    assert rows == [_row("/api/x/"), _row("/api/y/")]


# -- the join, top-down (plan 2026-11-23-python-django-redesign, Task 6) -------------------


def test_a_helper_that_returns_a_route_keeps_each_callers_path_and_prefix(tmp_path, libraries):
    """zulip's `rest_path`: a helper builds the registration from its caller's arguments. The
    value walk follows each caller on its own path, so each route has its own path under its
    own list's prefix, never the other's."""
    rows = _served(
        tmp_path,
        libraries,
        {
            "helpers.py": "def rest_path(route, view):\n    return path(route, view)\n",
            "urls.py": "from app.helpers import rest_path\n"
            "a = [rest_path('one/', v)]\nb = [rest_path('two/', v)]\n"
            "urlpatterns = [path('a/', include(a)), path('b/', include(b))]\n",
        },
    )

    assert rows == [_row("/a/one/"), _row("/b/two/")]


def test_a_library_call_that_takes_the_list_is_a_mount_whose_prefix_is_not_read(
    tmp_path, libraries
):
    """Ruled 2026-11-24 (OI-550, option A): `i18n_patterns(*x)` takes a route list and its
    result is a member of a route list, so it is a mount whose prefix is not read: `x`'s
    routes are behind the hole at `partial`, with the `mount_prefix` question naming the
    call, also where a root reaches `x` another way (`urls = list(x)`)."""
    for written, rows in (
        (
            "urlpatterns = [path('h/', v)]\nurlpatterns += i18n_patterns(*x)\n",
            [_row("/<prefix>a/", "partial"), _row("/h/")],
        ),
        (
            "urls = list(x)\nurlpatterns = i18n_patterns(*x) + urls\n",
            [_row("/<prefix>a/", "partial"), _row("/a/")],
        ),
        (
            "urlpatterns = i18n_patterns(*x) + x\n",
            [_row("/<prefix>a/", "partial"), _row("/a/")],
        ),
    ):
        workspace = _program(
            tmp_path / str(len(written)),
            libraries,
            {
                "urls.py": "from django.conf.urls.i18n import i18n_patterns\n"
                "x = [path('a/', v)]\n" + written
            },
        )

        assert _rows(workspace) == rows, written
        assert _questions(workspace, "mount_prefix") == ["/<prefix>a/"], written
        call = next(row for row in workspace.query("call_sites") if row["name"] == "i18n_patterns")
        assert [
            (candidate["mount"], candidate["mount_ordinal"])
            for row in workspace.query("open_questions")
            for candidate in json.loads(row["candidates"])
        ] == [(call["caller"], call["ordinal"])], written


def test_two_holes_with_one_text_keep_both_mounts_in_the_question(tmp_path, libraries):
    """OI-527: two lists behind `<prefix>` give one row `/<prefix>x/`; its `mount_prefix`
    question names both, for lists no root reaches and for two mounts not read."""
    for name, written, read in (
        ("unplaced", "urlpatterns = []\n", "a list no readable mount and no root reaches"),
        (
            "unread",
            (
                "urlpatterns = [path(os.environ['P'], include(a)),"
                " path(os.environ['Q'], include(b))]\n"
            ),
            None,
        ),
    ):
        workspace = _program(
            tmp_path / name,
            libraries,
            {"urls.py": "import os\na = [path('x/', v)]\nb = [path('x/', v)]\n" + written},
        )

        assert _rows(workspace) == [_row("/<prefix>x/", "partial")], name
        (question,) = workspace.query("open_questions")
        candidates = json.loads(question["candidates"])
        assert len({candidate["mount_ordinal"] for candidate in candidates}) == 2, name
        assert read is None or {candidate["read"] for candidate in candidates} == {read}, name


def test_a_call_already_open_on_the_read_is_not_entered_again(tmp_path, libraries):
    """`urlpatterns = format_suffix_patterns(urlpatterns)` (the DRF tutorial shape): the
    argument reads every write of the name, the call's own too. A call already open on the
    path the read took is not entered again (the walk's `cycle`): the earlier write's route
    keeps its `resolved` row, and the call adds it once behind its one hole."""
    for name, written, rows in (
        (
            "suffix",
            (
                "from rest_framework.urlpatterns import format_suffix_patterns\n"
                "urlpatterns = [path('a/', v)]\n"
                "urlpatterns = format_suffix_patterns(urlpatterns)\n"
            ),
            [_row("/<prefix>a/", "partial"), _row("/a/")],
        ),
        (
            "i18n",
            (
                "from django.conf.urls.i18n import i18n_patterns\n"
                "urlpatterns = [path('a/', v)]\nurlpatterns = i18n_patterns(*urlpatterns)\n"
            ),
            [_row("/<prefix>a/", "partial"), _row("/a/")],
        ),
        (
            "include",
            (
                "from nolib import wrap\nother = [path('a/', v)]\nother = wrap(other)\n"
                "urlpatterns = [path('p/', include(other))]\n"
            ),
            [_row("/p/<prefix>a/", "partial"), _row("/p/a/")],
        ),
    ):
        workspace = _program(tmp_path / name, libraries, {"urls.py": written})

        assert _rows(workspace) == rows, name


def test_a_module_that_includes_itself_is_read_once(tmp_path, libraries):
    """OI-530: `path('x/', include('app.urls'))` inside `app/urls.py`. Django fails at start;
    the read stops where the module comes back on its own path (the walk's `cycle`): the
    analysis ends, with the module's own rows and none through the mount of itself."""
    workspace = _program(
        tmp_path,
        libraries,
        {"urls.py": "urlpatterns = [path('a/', v), path('x/', include('app.urls'))]\n"},
    )

    assert _rows(workspace) == [_row("/a/")]


def _conditions(workspace) -> list[tuple[object, str, object]]:
    """The tests of the code each row runs under. The condition every route of a root has,
    "`ROOT_URLCONF` is `<root>`" (it states a `having_value`), is left out: it is read in
    `test_django_settings.py`."""
    live = {row["row_id"]: row["path"] for row in workspace.query("endpoints")}
    return sorted(
        (live[row["row_id"]], expression["test"], row["holds"])
        for row in workspace.query("endpoint_existence")
        for expression in (json.loads(str(row["expression"])),)
        if "having_value" not in expression
    )


def test_a_list_added_under_a_test_gives_its_routes_the_condition(tmp_path, libraries):
    """`if settings.DEVELOPMENT: urlpatterns += dev_urls.urlpatterns`: the other list's
    routes are served only where the test holds, and the write says so (`field_write.guards`,
    ruling R1 of 2026-11-25, OI-508): each is at its real address and "not evaluated", as a
    route under a mount written under a test is. The list outside the test has no condition.
    `urlpatterns = urlpatterns + other` is the same write."""
    for added in (
        "urlpatterns += dev_urls.urlpatterns",
        "urlpatterns = urlpatterns + dev_urls.urlpatterns",
    ):
        workspace = _program(
            tmp_path / str(len(added)),
            libraries,
            {
                "dev_urls.py": "urlpatterns = [path('dev/', v)]\n",
                "urls.py": "from django.conf import settings\nfrom app import dev_urls\n"
                "urlpatterns = [path('a/', v)]\n"
                f"if settings.DEVELOPMENT:\n    {added}\n",
            },
        )

        assert _rows(workspace) == [_row("/a/"), _row("/dev/")]
        assert _conditions(workspace) == [("/dev/", "settings.DEVELOPMENT", "unresolved")]
        assert _questions(workspace, "mount_prefix") == []


def test_a_list_added_under_a_test_the_code_fixes_is_decided(tmp_path, libraries):
    """Ruling R2 of 2026-11-25: `DEV = True`, `if DEV: urlpatterns += ...`: the test is one
    name with one written value, so it is decided. Decided true, the routes have no condition
    from it; decided false, the write gives nothing: the list is one no root reaches. A name
    read from the environment is not decided."""
    for position, (fixed, rows, conditions) in enumerate(
        (
            ("DEV = True\n", [_row("/a/"), _row("/dev/")], []),
            # No root reaches the other list now: it is the list no mount reaches, the hole.
            ("DEV = False\n", [_row("/<prefix>dev/", "partial"), _row("/a/")], []),
            (
                "import os\nDEV = os.environ.get('DEV')\n",
                [_row("/a/"), _row("/dev/")],
                [("/dev/", "DEV", "unresolved")],
            ),
        )
    ):
        workspace = _program(
            tmp_path / str(position),
            libraries,
            {
                "dev_urls.py": "urlpatterns = [path('dev/', v)]\n",
                "urls.py": "from app import dev_urls\n" + fixed + "urlpatterns = [path('a/', v)]\n"
                "if DEV:\n    urlpatterns += dev_urls.urlpatterns\n",
            },
        )

        assert _rows(workspace) == rows
        assert _conditions(workspace) == conditions


def test_a_test_on_a_list_written_more_than_once_is_not_decided(tmp_path, libraries):
    """Ruling R2: a name with several writes on one path is not decided, and an addition to a
    held list is a write. `api = []`, then an addition, then `if api:`: the test is not
    evaluated and the routes under it stay, with the condition. The list tested can be the one
    the rows are in, or the list of another module."""
    condition = [("/x/p/", "api", "unresolved")]
    for position, (urls, extra, rows, conditions) in enumerate(
        (
            (
                (
                    "api = []\napi.append(path('p/', v))\nurlpatterns = [path('a/', v)]\n"
                    "if api:\n    urlpatterns += [path('x/', include(api))]\n"
                ),
                {},
                [_row("/a/"), _row("/x/p/")],
                condition,
            ),
            (
                (
                    "api = []\napi += [path('p/', v)]\nurlpatterns = [path('a/', v)]\n"
                    "if api:\n    urlpatterns += [path('x/', include(api))]\n"
                ),
                {},
                [_row("/a/"), _row("/x/p/")],
                condition,
            ),
            (
                (
                    "urlpatterns = []\nurlpatterns += [path('a/', v)]\n"
                    "if urlpatterns:\n    urlpatterns += [path('b/', v)]\n"
                ),
                {},
                [_row("/a/"), _row("/b/")],
                [("/b/", "urlpatterns", "unresolved")],
            ),
            (
                (
                    "from app import api\nurlpatterns = [path('a/', v)]\n"
                    "if api.urlpatterns:\n    urlpatterns += [path('x/', include(api.urlpatterns))]\n"
                ),
                {"api.py": "urlpatterns = []\nurlpatterns += [path('p/', v)]\n"},
                [_row("/a/"), _row("/x/p/")],
                [("/x/p/", "api.urlpatterns", "unresolved")],
            ),
        )
    ):
        workspace = _program(tmp_path / str(position), libraries, {**extra, "urls.py": urls})

        assert _rows(workspace) == rows, position
        assert _conditions(workspace) == conditions, position


def test_a_test_on_an_empty_list_never_written_again_is_decided(tmp_path, libraries):
    """The control: `api = []` and no other write, `if api:` is decided false, the write under
    it gives nothing."""
    workspace = _program(
        tmp_path,
        libraries,
        {
            "urls.py": "api = []\nurlpatterns = [path('a/', v)]\n"
            "if api:\n    urlpatterns += [path('x/', v)]\n",
        },
    )

    assert _rows(workspace) == [_row("/a/")]
    assert _conditions(workspace) == []


def test_a_list_added_under_a_test_the_language_decides_false_gives_nothing(tmp_path, libraries):
    """`if False: urlpatterns += dev_urls.urlpatterns` (OI-562): the arm never runs, so the
    write gives nothing, as a write under a test the resolver decides false. The other list is
    one no root reaches."""
    workspace = _program(
        tmp_path,
        libraries,
        {
            "dev_urls.py": "urlpatterns = [path('dev/', v)]\n",
            "urls.py": "from app import dev_urls\n"
            "urlpatterns = [path('a/', v)]\n"
            "if False:\n    urlpatterns += dev_urls.urlpatterns\n",
        },
    )

    assert _rows(workspace) == [_row("/<prefix>dev/", "partial"), _row("/a/")]
    assert _conditions(workspace) == []


def test_a_list_added_under_a_test_in_a_mounted_module_keeps_the_mount_and_the_test(
    tmp_path, libraries
):
    """The write under a test is one more thing the row's registration ran through: behind a
    mount under another test, the row carries both, the mount's first."""
    workspace = _program(
        tmp_path,
        libraries,
        {
            "dev_urls.py": "urlpatterns = [path('dev/', v)]\n",
            "api_urls.py": "from django.conf import settings\nfrom app import dev_urls\n"
            "urlpatterns = [path('a/', v)]\n"
            "if settings.DEVELOPMENT:\n    urlpatterns += dev_urls.urlpatterns\n",
            "urls.py": "from django.conf import settings\n"
            "urlpatterns = []\n"
            "if settings.API:\n    urlpatterns += [path('api/', include('app.api_urls'))]\n",
        },
    )

    assert _rows(workspace) == [_row("/api/a/"), _row("/api/dev/")]
    assert _conditions(workspace) == [
        ("/api/a/", "settings.API", "unresolved"),
        ("/api/dev/", "settings.API", "unresolved"),
        ("/api/dev/", "settings.DEVELOPMENT", "unresolved"),
    ]


def test_a_root_setting_written_under_a_test_gives_its_routes_the_condition(tmp_path, libraries):
    """`ROOT_URLCONF = "app.urls"`, then `if T: ROOT_URLCONF = "app.other_urls"` (zulip's
    `RUNNING_INSIDE_TORNADO`): the routes served from the root written under the test carry
    the test, "not evaluated" (ruling R1 of 2026-11-25, OI-509); the routes of the other root
    keep what they have."""
    workspace = _program(
        tmp_path,
        libraries,
        {
            "settings.py": "import sys\nROOT_URLCONF = 'app.urls'\n"
            "TORNADO = len(sys.argv) > 1\n"
            "if TORNADO:\n    ROOT_URLCONF = 'app.other_urls'\n",
            "urls.py": "urlpatterns = [path('u/', v)]\n",
            "other_urls.py": "urlpatterns = [path('o/', v)]\n",
        },
    )

    assert _rows(workspace) == [_row("/o/"), _row("/u/")]
    assert _conditions(workspace) == [("/o/", "TORNADO", "unresolved")]


def test_a_call_that_may_be_a_mount_is_one_only_where_its_router_reads_as_one(tmp_path, libraries):
    """`path(p, x)` is a mount where `x` reaches a registration or names a module; a view is
    a route: a function, a class view, a view a stated decorator wraps."""
    rows = _served(
        tmp_path,
        libraries,
        {
            "urls.py": "from django.views import View\n"
            "from django.contrib.auth.decorators import login_required\n"
            "class Items(View):\n    def get(self, request):\n        return None\n"
            "inner = [path('i/', v)]\n"
            "urlpatterns = [path('f/', v), path('c/', Items.as_view()),"
            " path('w/', login_required(v)), path('m/', include(inner))]\n"
        },
    )

    assert rows == [
        _row("/f/"),
        _row("/m/i/"),
        _row("/w/"),
        ("GET", None, "/c/", _handler("get", "app/urls/Items"), "resolved"),
    ]


def test_a_route_list_of_three_hundred_members_is_read(tmp_path, libraries):
    """bookwyrm's root list has 296 members: each is its own read, none is cut by the path
    limit (ruling 5)."""
    members = ", ".join(f"path('r{n}/', v)" for n in range(300))
    rows = _served(tmp_path, libraries, {"urls.py": f"urlpatterns = [{members}]\n"})

    assert sorted(rows) == sorted(_row(f"/r{n}/") for n in range(300))


def test_a_route_text_joined_from_a_name_with_two_writes_is_one_row_for_each(tmp_path, libraries):
    """healthchecks `hc/urls.py:16`: `path(f"{prefix}admin/", ...)`, `prefix` written `""` and
    again under a test. One row per value the joined text has, as a parameter's callers give
    (ruled 2026-11-28; OI-499): the second was dropped, and `/admin/` read as served always.
    Each row is served where its write runs, and the piece not read is the prefix hole, never
    a host."""
    workspace = _program(
        tmp_path,
        libraries,
        {
            "settings.py": "import os\nROOT_URLCONF = 'app.urls'\n"
            "SITE_ROOT = os.environ.get('SITE_ROOT', '')\n",
            "urls.py": "from urllib.parse import urlparse\n"
            "from django.conf import settings\n"
            "prefix = ''\n"
            "if _path := urlparse(settings.SITE_ROOT).path.lstrip('/'):\n"
            "    prefix = f'{_path}/'\n"
            "urlpatterns = [path(f'{prefix}x/', v), path(prefix + 'y/', v)]\n",
        },
    )

    assert _rows(workspace) == [
        _row("/<prefix>x/", "partial"),
        _row("/<prefix>y/", "partial"),
        _row("/x/"),
        _row("/y/"),
    ]
    found = sorted(
        (row["path"], json.loads(str(row["expression"]))["holds"])
        for row in workspace.query("endpoint_existence")
        if row["kind"] == "test"
    )
    assert found == [("/<prefix>x/", True), ("/<prefix>y/", True), ("/x/", False), ("/y/", False)]


def test_a_name_written_or_under_a_test_in_a_function_keeps_the_plain_writes_opposite_test(
    tmp_path, libraries
):
    """The same rule for a name a function writes (`global prefix`): `prefix = ''`, then
    `if P: prefix = Q or 'x/'`, both in `setup`, which the module calls."""
    workspace = _program(
        tmp_path,
        libraries,
        {
            "sub_urls.py": "urlpatterns = [path('a/', v)]\n",
            "settings.py": "ROOT_URLCONF = 'app.urls'\n",
            "urls.py": "import os\n"
            "prefix = None\n"
            "def setup():\n"
            "    global prefix\n"
            "    prefix = ''\n"
            "    if os.environ.get('P'):\n"
            "        prefix = os.environ.get('Q') or 'x/'\n"
            "setup()\n"
            "urlpatterns = [path(prefix, include('app.sub_urls'))]\n",
        },
    )
    assert [row[2] for row in _rows(workspace)] == ["/<prefix>a/", "/a/", "/x/a/"]
    assert _tests_of(workspace) == [
        ("/a/", "os.environ.get('P')", False),
        ("/x/a/", "os.environ.get('P')", True),
        ("/x/a/", "os.environ.get('Q')", False),
    ]
