"""A function view's methods, narrowed by the decorators Django defines (plan
2026-11-22-python-django-core-inbound, Task 4; rulings R10–R12).

A function view serves every method (probe, "Function views"): one row with no method. A
`require_*` decorator of `django.views.decorators.http` narrows it to exactly its set, one row
per method (`annotations` in `django.yml`, the `spring-mvc.yml` words). The rules are Django's own, measured in
`scripts/probes/django_rules.md`; the harness is `test_django_routes`'s.
"""

import json
from pathlib import Path

import pytest
import test_django_routes
from test_django_routes import _handler, _not_read, _resolved, _rows

libraries = test_django_routes.libraries
orders_django_env = test_django_routes.orders_django_env

_HTTP = (
    "from django.urls import path\n"
    "from django.views.decorators.http import require_GET, require_POST, require_safe, "
    "require_http_methods\n"
    "from django.contrib.auth.decorators import login_required\n"
)


def _view(tmp_path: Path, libraries, body: str, route: str = "path('x/', v)"):
    """The rows of `urls.py` holding `body` and `urlpatterns = [<route>]`."""
    return _rows(
        _resolved(tmp_path, libraries, {"urls.py": _HTTP + body + f"urlpatterns = [{route}]\n"})
    )


_DEF = "def v(request):\n    return None\n"


def test_require_post_serves_post_alone(tmp_path: Path, libraries):
    """Review Focus 3: `@require_POST` gives one POST row and no other (probe: POST 200, GET,
    PUT, DELETE 405)."""
    rows = _view(tmp_path, libraries, "@require_POST\n" + _DEF)

    assert rows == [("POST", None, "/x/", _handler("v"), "resolved")]


def test_require_get_serves_get_alone(tmp_path: Path, libraries):
    """Probe: `require_GET` answers HEAD and OPTIONS 405, so GET is its only row."""
    rows = _view(tmp_path, libraries, "@require_GET\n" + _DEF)

    assert rows == [("GET", None, "/x/", _handler("v"), "resolved")]


def test_require_safe_serves_get_and_head(tmp_path: Path, libraries):
    """Probe: `require_safe` answers GET and HEAD 200. HEAD is a row: the program wrote it."""
    rows = _view(tmp_path, libraries, "@require_safe\n" + _DEF)

    assert rows == [
        ("GET", None, "/x/", _handler("v"), "resolved"),
        ("HEAD", None, "/x/", _handler("v"), "resolved"),
    ]


def test_require_http_methods_serves_its_list(tmp_path: Path, libraries):
    """Review Focus 3: `@require_http_methods(["GET", "POST"])` gives two rows."""
    rows = _view(tmp_path, libraries, "@require_http_methods(['GET', 'POST'])\n" + _DEF)

    assert rows == [
        ("GET", None, "/x/", _handler("v"), "resolved"),
        ("POST", None, "/x/", _handler("v"), "resolved"),
    ]


def test_require_http_methods_by_keyword_serves_its_list(tmp_path: Path, libraries):
    """`method_from: { arg: 0, keyword: request_method_list }` (design 2026-11-23 §4b): the
    list written by keyword is read as the one written by position."""
    rows = _view(
        tmp_path,
        libraries,
        "@require_http_methods(request_method_list=['GET', 'POST'])\n" + _DEF,
    )

    assert rows == [
        ("GET", None, "/x/", _handler("v"), "resolved"),
        ("POST", None, "/x/", _handler("v"), "resolved"),
    ]


def test_require_http_methods_with_a_list_held_in_a_module_name_serves_its_list(
    tmp_path: Path, libraries
):
    """R12: the list is read by the value walk, which reads a list a module name holds when
    its exact values are known (ruled 2026-11-23, `test_fastapi_routes`: "a verb list held in
    a module name is read"): one row per method, `resolved`."""
    rows = _view(
        tmp_path,
        libraries,
        "ALLOWED = ['PUT', 'DELETE']\n@require_http_methods(ALLOWED)\n" + _DEF,
    )

    assert rows == [
        ("DELETE", None, "/x/", _handler("v"), "resolved"),
        ("PUT", None, "/x/", _handler("v"), "resolved"),
    ]


def test_require_http_methods_with_a_list_not_read_guesses_no_method(tmp_path: Path, libraries):
    """R12: a list the walk cannot read (a parameter of an unread call) names no method: the
    row is `unresolved` with method NULL, never the any-method row."""
    rows = _view(
        tmp_path,
        libraries,
        "import os\n@require_http_methods(os.environ['M'].split())\n" + _DEF,
    )

    assert rows == [(None, None, "/x/", _handler("v"), "unresolved")]


def test_no_decorator_is_the_any_method_row(tmp_path: Path, libraries):
    rows = _view(tmp_path, libraries, _DEF)

    assert rows == [(None, "any", "/x/", _handler("v"), "resolved")]


def test_login_required_above_require_post_still_narrows(tmp_path: Path, libraries):
    """`login_required` hands the view on (probe, "View decorators that hand the view on";
    `value-models/django.yml`): the handler is the function, and the `require_POST` below it
    narrows the row."""
    rows = _view(tmp_path, libraries, "@login_required\n@require_POST\n" + _DEF)

    assert rows == [("POST", None, "/x/", _handler("v"), "resolved")]


def test_login_required_below_require_post_still_narrows(tmp_path: Path, libraries):
    rows = _view(tmp_path, libraries, "@require_POST\n@login_required\n" + _DEF)

    assert rows == [("POST", None, "/x/", _handler("v"), "resolved")]


def test_login_required_alone_keeps_the_handler_and_every_method(tmp_path: Path, libraries):
    """R13: `login_required` is a stated pass-through, so the function is the handler; it
    narrows nothing, so the row is the any-method row."""
    rows = _view(tmp_path, libraries, "@login_required\n" + _DEF)

    assert rows == [(None, "any", "/x/", _handler("v"), "resolved")]


def _questions(workspace) -> list[dict]:
    return [
        row
        for row in workspace.query("open_questions")
        if row["question"] == "handler_pass_through"
    ]


def test_a_project_decorator_on_the_def_is_read_through_to_the_function_it_wraps(
    tmp_path: Path, libraries
):
    """The module's own decorator returns an inner function that calls the one it captured
    with what it was given (spec 2026-11-23 §4e): the handler is the wrapped `v`, and the
    `require_POST` under it still narrows the row."""
    workspace = _resolved(
        tmp_path,
        libraries,
        {
            "urls.py": _HTTP
            + "import functools\n"
            + "def audited(f):\n    @functools.wraps(f)\n    def inner(*a):\n        return f(*a)\n"
            + "    return inner\n"
            + "@audited\n@require_POST\n"
            + _DEF
            + "urlpatterns = [path('x/', v)]\n"
        },
    )

    assert _rows(workspace) == [("POST", None, "/x/", _handler("v"), "resolved")]
    assert _questions(workspace) == []


def test_an_unknown_library_decorator_on_the_def_ends_the_handler_walk(tmp_path: Path, libraries):
    """R13, the same for a library decorator no value model states."""
    workspace = _resolved(
        tmp_path,
        libraries,
        {
            "urls.py": _HTTP
            + "from functools import singledispatch\n@singledispatch\n"
            + _DEF
            + "urlpatterns = [path('x/', v)]\n"
        },
    )

    assert _rows(workspace) == [(None, "any", "/x/", None, "partial")]
    (question,) = _questions(workspace)
    ((unread,),) = [json.loads(question["candidates"])[0]["unread"]]
    assert unread["reason"] == "external"
    assert "singledispatch" in unread["detail"]


def test_a_view_imported_from_another_module_is_narrowed(tmp_path: Path, libraries):
    workspace = _resolved(
        tmp_path,
        libraries,
        {
            "views.py": "from django.views.decorators.http import require_POST\n"
            "from django.contrib.auth.decorators import login_required\n"
            "@login_required\n@require_POST\ndef buy(request):\n    return None\n",
            "urls.py": "from django.urls import path\nfrom app import views\n"
            "urlpatterns = [path('buy/', views.buy)]\n",
        },
    )

    assert _rows(workspace) == [("POST", None, "/buy/", _handler("buy", "app/views"), "resolved")]


def test_csrf_exempt_in_the_registration_keeps_the_def_narrowed(tmp_path: Path, libraries):
    """Review Focus 3, probe: `csrf_exempt(require_POST(f))` serves POST alone."""
    rows = _view(
        tmp_path,
        libraries,
        "from django.views.decorators.csrf import csrf_exempt\n@require_POST\n" + _DEF,
        "path('x/', csrf_exempt(v))",
    )

    assert rows == [("POST", None, "/x/", _handler("v"), "resolved")]


def test_cache_page_in_the_registration_keeps_the_def_narrowed(tmp_path: Path, libraries):
    """Probe: `cache_page(60)(require_GET(f))` serves GET alone."""
    rows = _view(
        tmp_path,
        libraries,
        "from django.views.decorators.cache import cache_page\n@require_GET\n" + _DEF,
        "path('x/', cache_page(60)(v))",
    )

    assert rows == [("GET", None, "/x/", _handler("v"), "resolved")]


def test_a_narrowing_call_written_in_the_registration_narrows(tmp_path: Path, libraries):
    rows = _view(tmp_path, libraries, _DEF, "path('x/', require_POST(v))")

    assert rows == [("POST", None, "/x/", _handler("v"), "resolved")]


def test_an_unknown_wrapper_in_the_registration_is_partial_with_a_question(
    tmp_path: Path, libraries
):
    """R13: a library wrapper call nothing states hides which function runs: the row keeps its
    path, names no handler, is `partial`, and a `handler_pass_through` question names the call.
    Never a `resolved` any-method row with no handler."""
    workspace = _resolved(
        tmp_path,
        libraries,
        {
            "urls.py": _HTTP
            + "from django.views.decorators.gzip import gzip_page\n"
            + "from django.utils.decorators import decorator_from_middleware\n"
            + "from django.middleware.common import CommonMiddleware\n"
            + "own_wrapper = decorator_from_middleware(CommonMiddleware)\n"
            + _DEF
            + "urlpatterns = [path('x/', own_wrapper(v))]\n"
        },
    )

    assert _rows(workspace) == [(None, "any", "/x/", None, "partial")]
    questions = [
        row
        for row in workspace.query("open_questions")
        if row["question"] == "handler_pass_through"
    ]
    assert len(questions) == 1
    assert json.loads(questions[0]["candidates"])


def test_two_narrowing_decorators_serve_their_intersection(tmp_path: Path, libraries):
    """Django applies both: a method passes only if each allows it."""
    rows = _view(
        tmp_path,
        libraries,
        "@require_POST\n@require_http_methods(['GET', 'POST'])\n" + _DEF,
    )

    assert rows == [("POST", None, "/x/", _handler("v"), "resolved")]


def test_two_narrowing_decorators_with_no_method_in_common_serve_no_method(
    tmp_path: Path, libraries
):
    """Each refuses what it does not list, so no method passes both: no method row."""
    rows = _view(tmp_path, libraries, "@require_POST\n@require_GET\n" + _DEF)

    assert [row[:2] for row in rows] == []


def test_an_unknown_decorator_above_require_post_keeps_the_narrowing_and_asks(
    tmp_path: Path, libraries
):
    """The walk to the function ends at `singledispatch`, which no value model states: the
    handler is not named and a `handler_pass_through` question is asked, and the `require_POST`
    below it still narrows the row (Django runs it on the way to the view)."""
    workspace = _resolved(
        tmp_path,
        libraries,
        {
            "urls.py": _HTTP
            + "from functools import singledispatch\n@singledispatch\n@require_POST\n"
            + _DEF
            + "urlpatterns = [path('x/', v)]\n"
        },
    )

    assert _rows(workspace) == [("POST", None, "/x/", None, "partial")]
    assert len(_questions(workspace)) == 1


def test_a_written_return_does_not_hide_the_decorators_of_a_view(tmp_path: Path, libraries):
    """weblate's `@login_not_required @require_POST def v(...) -> HttpResponse`: the name has the
    type of the function, and still answers POST alone."""
    rows = _view(
        tmp_path,
        libraries,
        "from django.http import HttpRequest, HttpResponse\n"
        "from django.contrib.auth.decorators import login_not_required\n"
        "@login_not_required\n@require_POST\n"
        "def v(request: HttpRequest) -> HttpResponse:\n    return HttpResponse()\n",
    )

    assert rows == [("POST", None, "/x/", None, "partial")]


def test_a_project_wrapper_in_the_registration_is_followed_into(tmp_path: Path, libraries):
    """A wrapper the module defines is followed into its code, as every catalog's handler is
    (design 2026-11-06-reading-decorators §6): its inner `def` calls the function it captured
    with the request, so the handler is that function (spec 2026-11-23 §4e)."""
    rows = _view(
        tmp_path,
        libraries,
        "def own_wrapper(f):\n    def inner(request):\n        return f(request)\n"
        "    return inner\n" + _DEF,
        "path('x/', own_wrapper(v))",
    )

    assert rows == [(None, "any", "/x/", _handler("v"), "resolved")]


def test_a_handler_read_on_one_path_and_not_on_another_names_no_function(tmp_path: Path, libraries):
    """`deco` hands back `wrap(f)` on one path and what a library call no value model states
    makes on another, under a test that is not decided (`==`, ruling R2 of 2026-11-25): the
    handler is the wrapped `v`, or what was not read. No function is named as the one that
    answers (spec 2026-11-23 §9a); naming `v` would be a guess."""
    workspace = _resolved(
        tmp_path,
        libraries,
        {
            "urls.py": _HTTP
            + "from lib import fallback\n"
            + "def wrap(f):\n    def inner(request):\n        return f(request)\n"
            + "    return inner\n"
            + "def deco(f=None, n=1):\n    if n == 1:\n        return wrap(f)\n"
            + "    return fallback()\n"
            + "@deco\n"
            + _DEF
            + "urlpatterns = [path('x/', v)]\n"
        },
    )

    assert _rows(workspace) == [(None, "any", "/x/", None, "partial")]
    assert len(_questions(workspace)) == 1


def test_a_decorator_that_hands_back_a_bare_function_on_one_path_names_both(
    tmp_path: Path, libraries
):
    """`deco` hands back `wrap(f)` on one path and the bare `wrap` on another, under a test
    that is not decided (`==`, ruling R2 of 2026-11-25): the handler is the wrapped `v` or
    `wrap` itself, both read, one alternative each. Under `if f:` the test is decided
    (`test_a_decorator_usable_bare_or_with_arguments_names_the_view`)."""
    workspace = _resolved(
        tmp_path,
        libraries,
        {
            "urls.py": _HTTP
            + "def wrap(f):\n    def inner(request):\n        return f(request)\n"
            + "    return inner\n"
            + "def deco(f=None, n=1):\n    if n == 1:\n        return wrap(f)\n    return wrap\n"
            + "@deco\n"
            + _DEF
            + "urlpatterns = [path('x/', v)]\n"
        },
    )

    assert _rows(workspace) == [
        (None, "any", "/x/", _handler("v"), "narrowed"),
        (None, "any", "/x/", _handler("wrap"), "narrowed"),
    ]


def test_one_decorator_factory_applied_twice_to_one_view_names_the_view(tmp_path: Path, libraries):
    """`guard`'s wrapper is entered once per application, each under its own call (OI-537,
    healthchecks' `require_setting`): the second entry is no cycle, and the handler is the
    view, never the wrapper."""
    workspace = _resolved(
        tmp_path,
        libraries,
        {
            "urls.py": _HTTP
            + "def guard(name):\n    def deco(f):\n        def inner(request):\n"
            + "            return f(request) if name else None\n"
            + "        return inner\n    return deco\n"
            + "@guard('a')\n@guard('b')\n"
            + _DEF
            + "urlpatterns = [path('x/', v)]\n"
        },
    )

    assert _rows(workspace) == [(None, "any", "/x/", _handler("v"), "resolved")]


def test_a_module_wrapper_the_view_runs_through_is_a_root_at_the_address(tmp_path: Path, libraries):
    """`@track def v`: the request runs `track`'s wrapper before the view, so the wrapper's own
    calls are on the route's trace: one `roots` row for it at the route's address, as for a
    recipe the framework runs first (OI-534); the view keeps its own."""
    workspace = _resolved(
        tmp_path,
        libraries,
        {
            "urls.py": _HTTP
            + "def track(f):\n    def inner(request):\n        print(request)\n"
            + "        return f(request)\n    return inner\n"
            + "@track\n"
            + _DEF
            + "urlpatterns = [path('x/', v)]\n"
        },
    )

    assert sorted(
        (test_django_routes._bare(row["handler"]), row["root_kind"], row["path"])
        for row in workspace.query("roots")
    ) == [
        (_handler("track$inner"), "inbound_endpoint", "/x/"),
        (_handler("v"), "inbound_endpoint", "/x/"),
    ]


def test_an_unknown_wrapper_over_a_narrowing_call_is_partial_and_narrowed(
    tmp_path: Path, libraries
):
    """Review item 2: the unstated wrapper is found over a call, not only over the name; the
    `require_POST` under it still narrows the row."""
    workspace = _resolved(
        tmp_path,
        libraries,
        {
            "urls.py": _HTTP
            + "from functools import singledispatch\n"
            + _DEF
            + "urlpatterns = [path('x/', singledispatch(require_POST(v)))]\n"
        },
    )

    assert _rows(workspace) == [("POST", None, "/x/", None, "partial")]
    assert len(_questions(workspace)) == 1


def test_an_unknown_wrapper_over_a_stated_wrapper_is_partial(tmp_path: Path, libraries):
    workspace = _resolved(
        tmp_path,
        libraries,
        {
            "urls.py": _HTTP
            + "from functools import singledispatch\n"
            + "from django.views.decorators.csrf import csrf_exempt\n"
            + _DEF
            + "urlpatterns = [path('x/', singledispatch(csrf_exempt(v)))]\n"
        },
    )

    assert _rows(workspace) == [(None, "any", "/x/", None, "partial")]
    assert len(_questions(workspace)) == 1


def test_login_required_over_a_narrowing_call_in_the_registration(tmp_path: Path, libraries):
    rows = _view(tmp_path, libraries, _DEF, "path('x/', login_required(require_POST(v)))")

    assert rows == [("POST", None, "/x/", _handler("v"), "resolved")]


def test_require_http_methods_publishes_its_list_as_written(tmp_path: Path, libraries):
    """R12: Django compares the list unchanged (probe, "Function views"), so `'get'` is
    published as written, never respelled."""
    rows = _view(tmp_path, libraries, "@require_http_methods(['get'])\n" + _DEF)

    assert rows == [("get", None, "/x/", _handler("v"), "resolved")]


_KEYWORD_GUARDED = [
    "@login_required(login_url='/l')\n",
    "@login_required()\n",
    (
        "from django.contrib.admin.views.decorators import staff_member_required\n"
        "@staff_member_required(login_url='/l')\n"
    ),
]


@pytest.mark.parametrize("decorator", _KEYWORD_GUARDED)
def test_a_stated_decorator_called_without_the_view_hands_the_view_on(
    tmp_path: Path, libraries, decorator: str
):
    """Ruling R5/A1 of 2026-11-25 (OI-557): `login_required(login_url=...)` writes no argument
    0, and the value-model entry states that use too (`result_returns: arg0` beside
    `result_calls: arg0`): the call made a decorator, and what it is applied to is the view.
    The handler is the view, as with the bare `@login_required` (probe, "View decorators that
    hand the view on")."""
    workspace = _resolved(
        tmp_path,
        libraries,
        {"urls.py": _HTTP + decorator + _DEF + "urlpatterns = [path('x/', v)]\n"},
    )

    assert _rows(workspace) == [(None, "any", "/x/", _handler("v"), "resolved")]
    assert _questions(workspace) == []


@pytest.mark.parametrize("decorator", _KEYWORD_GUARDED)
def test_a_stated_decorator_called_without_the_view_still_lets_require_post_narrow(
    tmp_path: Path, libraries, decorator: str
):
    workspace = _resolved(
        tmp_path,
        libraries,
        {
            "urls.py": _HTTP
            + decorator
            + "@require_POST\n"
            + _DEF
            + "urlpatterns = [path('x/', v)]\n"
        },
    )

    assert _rows(workspace) == [("POST", None, "/x/", _handler("v"), "resolved")]
    assert _questions(workspace) == []


@pytest.mark.parametrize(
    "wrapper",
    [
        "login_required(login_url='/l')",
        "login_required()",
        "staff_member_required(login_url='/l')",
    ],
)
def test_the_registration_spelling_of_a_decorator_without_the_view_gives_the_same_row(
    tmp_path: Path, libraries, wrapper: str
):
    workspace = _resolved(
        tmp_path,
        libraries,
        {
            "urls.py": _HTTP
            + "from django.contrib.admin.views.decorators import staff_member_required\n"
            + _DEF
            + f"urlpatterns = [path('x/', {wrapper}(v))]\n"
        },
    )

    assert _rows(workspace) == [(None, "any", "/x/", _handler("v"), "resolved")]
    assert _questions(workspace) == []


def test_any_stated_decorator_called_without_its_function_is_never_resolved_without_a_handler(
    tmp_path: Path, libraries
):
    """The safety net, on a value model that is not Django's: `functools.lru_cache` is stated
    `result_calls: arg0` (`value-models/python-wrappers.yml`); `lru_cache(maxsize=8)` writes no
    argument 0 and returns a decorator, which states nothing."""
    workspace = _resolved(
        tmp_path,
        libraries,
        {
            "urls.py": _HTTP
            + "import functools\n@functools.lru_cache(maxsize=8)\n"
            + _DEF
            + "urlpatterns = [path('x/', v)]\n"
        },
    )

    assert _rows(workspace) == [(None, "any", "/x/", None, "partial")]
    assert len(_questions(workspace)) == 1


# -- What "any method" means (design 2026-11-23 §4d; plan Task 7a) ---------------------------
#
# The any-method row says the endpoint answers every method. Where the code a request to it
# runs through reads the method off the request, or hands it to another view, the row is no
# surer than `partial`. A request handed to a library function is no reason.


def test_a_view_that_reads_request_method_is_partial(tmp_path: Path, libraries):
    rows = _view(
        tmp_path,
        libraries,
        "HANDLERS = {}\ndef v(request):\n    return HANDLERS[request.method](request)\n",
    )

    assert rows == [(None, "any", "/x/", _handler("v"), "partial")]


@pytest.mark.parametrize(
    "test",
    [
        "request.method == 'POST'",
        "request.method != 'POST'",
        "request.method in ('GET', 'HEAD')",
        "request.method not in {'GET'}",
        "request.method == 'POST' and request.body",
    ],
)
def test_a_view_that_only_compares_the_method_with_a_text_is_resolved(
    tmp_path: Path, libraries, test: str
):
    """A comparison of the method with a written text only picks what the view does: the
    view runs for every method, which is what the row says (approved 2026-12-01, option A)."""
    rows = _view(
        tmp_path, libraries, f"def v(request):\n    if {test}:\n        return 1\n    return None\n"
    )

    assert rows == [(None, "any", "/x/", _handler("v"), "resolved")]


@pytest.mark.parametrize(
    "test",
    ["request.method == POST", "request.method in ALLOWED", "request.method.lower() == 'post'"],
)
def test_a_method_compared_with_what_is_no_written_text_is_partial(
    tmp_path: Path, libraries, test: str
):
    rows = _view(
        tmp_path,
        libraries,
        "POST = 'POST'\nALLOWED = [POST]\n"
        f"def v(request):\n    if {test}:\n        return 1\n    return None\n",
    )

    assert rows == [(None, "any", "/x/", _handler("v"), "partial")]


_GUARDED = (
    "def only(f):\n    def inner(request, *a, **k):\n"
    "        if {test}:\n            return None\n"
    "        return f(request, *a, **k)\n    return inner\n"
    "@only\n" + _DEF
)


@pytest.mark.parametrize(
    ("test", "methods"),
    [
        ("request.method != 'POST'", ["POST"]),
        ("not request.method == 'POST'", ["POST"]),
        ("request.method not in ('GET', 'HEAD')", ["GET", "HEAD"]),
    ],
)
def test_a_wrapper_that_hands_the_request_on_for_some_methods_gives_a_row_for_each(
    tmp_path: Path, libraries, test: str, methods: list[str]
):
    """`require_post` written by hand (approved 2026-12-01, decision 2, option A): the view
    runs for the methods the wrapper's test lets through, one `resolved` row each. The
    wrapper answers the other methods itself, in a way not read: one any-method row naming
    the wrapper, `partial`."""
    rows = _view(tmp_path, libraries, _GUARDED.format(test=test))

    assert sorted(rows, key=str) == sorted(
        [
            (None, "any", "/x/", _handler("only$inner"), "partial"),
            *((method, None, "/x/", _handler("v"), "resolved") for method in methods),
        ],
        key=str,
    )


def test_a_wrapper_that_hands_on_in_the_arm_of_its_test_gives_a_row_for_each_method(
    tmp_path: Path, libraries
):
    rows = _view(
        tmp_path,
        libraries,
        "def only(f):\n    def inner(request, *a, **k):\n"
        "        if request.method == 'OPTIONS':\n            return None\n"
        "        elif request.method in ('GET', 'POST'):\n            return f(request, *a, **k)\n"
        "        return None\n    return inner\n"
        "@only\n" + _DEF,
    )

    assert sorted(rows, key=str) == sorted(
        [
            (None, "any", "/x/", _handler("only$inner"), "partial"),
            ("GET", None, "/x/", _handler("v"), "resolved"),
            ("POST", None, "/x/", _handler("v"), "resolved"),
        ],
        key=str,
    )


@pytest.mark.parametrize(
    "test",
    ["request.method == 'OPTIONS'", "request.method != 'POST' and request.body", "request.user"],
)
def test_a_wrapper_whose_test_names_no_method_it_lets_through_is_one_partial_row(
    tmp_path: Path, libraries, test: str
):
    """A test that only removes a method (`== 'OPTIONS'`: every other method goes on), a test
    of two parts, and a test of something else name no method the view serves."""
    rows = _view(tmp_path, libraries, _GUARDED.format(test=test))

    assert [(row[0], row[1], row[3]) for row in rows] == [(None, "any", _handler("v"))]
    assert rows[0][4] == ("resolved" if test == "request.user" else "partial")


_CORS = (
    "import functools\n"
    "def cors(*methods):\n"
    "    def decorator(f):\n"
    "        @functools.wraps(f)\n"
    "        def wrapper(request, *args, **kwds):\n"
    "            if request.method == 'OPTIONS':\n"
    "                response = None\n"
    "            elif request.method in methods:\n"
    "                response = f(request, *args, **kwds)\n"
    "            else:\n"
    "                response = None\n"
    "            return response\n"
    "        return wrapper\n"
    "    return decorator\n"
)


def test_a_wrapper_that_compares_the_method_with_its_decorators_arguments(
    tmp_path: Path, libraries
):
    """healthchecks' `cors("GET", "POST")` (approved 2026-12-01, decision 3, option A): the
    wrapper's test is `request.method in methods`, and `methods` is the star parameter of the
    decorator call, read on the path to each view: each view gets its own call's methods. The
    wrapper's any-method row is there once for each route."""
    rows = _rows(
        _resolved(
            tmp_path,
            libraries,
            {
                "urls.py": _HTTP
                + _CORS
                + "@cors('GET', 'POST')\ndef v(request):\n    return None\n"
                "@cors('DELETE')\ndef w(request):\n    return None\n"
                "urlpatterns = [path('x/', v), path('y/', w)]\n"
            },
        )
    )

    wrapper = _handler("cors$decorator$wrapper")
    assert sorted(rows, key=str) == sorted(
        [
            ("GET", None, "/x/", _handler("v"), "resolved"),
            ("POST", None, "/x/", _handler("v"), "resolved"),
            (None, "any", "/x/", wrapper, "partial"),
            ("DELETE", None, "/y/", _handler("w"), "resolved"),
            (None, "any", "/y/", wrapper, "partial"),
        ],
        key=str,
    )


def test_a_wrapper_under_one_that_refuses_no_method_still_narrows(tmp_path: Path, libraries):
    """healthchecks' `@cors("GET") @authorize`: the second wrapper compares the method only to
    pick what it does (`if request.method == "POST" and request.body:`) and hands the request
    on under no test of it, so it refuses no method."""
    rows = _view(
        tmp_path,
        libraries,
        _CORS + "def authorize(f):\n    def inner(request, *a, **k):\n"
        "        if request.method == 'POST' and request.body:\n            request.json = 1\n"
        "        return f(request, *a, **k)\n    return inner\n"
        "@cors('GET')\n@authorize\n" + _DEF,
    )

    assert sorted(((row[0], row[1], row[4]) for row in rows), key=str) == sorted(
        [("GET", None, "resolved"), (None, "any", "partial")], key=str
    )


@pytest.mark.parametrize("test", ["len(key) != 32", "key is None", "not key", "a"])
def test_a_test_of_another_value_is_no_test_of_the_method(tmp_path: Path, libraries, test: str):
    """The second wrapper reads the method first, and hands the request on under a test of
    another value alone (healthchecks' `if len(api_key) != 32: return error(...)`)."""
    rows = _view(
        tmp_path,
        libraries,
        _CORS + "from django.http import HttpRequest\n"
        "def authorize(f):\n    def inner(request: HttpRequest, *a, **k):\n"
        "        if request.method == 'POST':\n            request.json = 1\n"
        "        key = request.headers['key']\n"
        f"        if {test}:\n            return None\n"
        "        return f(request, *a, **k)\n    return inner\n"
        "@cors('GET')\n@authorize\n" + _DEF,
    )

    assert sorted(((row[0], row[1], row[4]) for row in rows), key=str) == sorted(
        [("GET", None, "resolved"), (None, "any", "partial")], key=str
    )


def test_a_second_wrapper_with_a_test_of_two_parts_on_its_hand_over_stops_the_narrowing(
    tmp_path: Path, libraries
):
    """The second wrapper refuses GET in a test of two parts, the method the second part."""
    rows = _view(
        tmp_path,
        libraries,
        _CORS + "def json_post(f):\n    def inner(request, *a, **k):\n"
        "        if request.content_type != 'application/json' or request.method != 'POST':\n"
        "            return None\n"
        "        return f(request, *a, **k)\n    return inner\n"
        "@cors('GET', 'POST')\n@json_post\n" + _DEF,
    )

    assert [(row[0], row[1], row[4]) for row in rows] == [(None, "any", "partial")]


def test_a_wrapper_that_compares_with_a_value_not_read_is_one_partial_row(
    tmp_path: Path, libraries
):
    rows = _view(
        tmp_path,
        libraries,
        "import os\nALLOWED = os.environ['M'].split(',')\n"
        + _GUARDED.format(test="request.method not in ALLOWED"),
    )

    assert [(row[0], row[1], row[4]) for row in rows] == [(None, "any", "partial")]


def test_a_second_wrapper_that_reads_the_method_stops_the_narrowing(tmp_path: Path, libraries):
    rows = _view(
        tmp_path,
        libraries,
        "def log(f):\n    def inner(request, *a, **k):\n"
        "        print(request.method)\n        return f(request, *a, **k)\n    return inner\n"
        + _GUARDED.format(test="request.method != 'POST'").replace("@only\n", "@only\n@log\n"),
    )

    assert [(row[0], row[1], row[4]) for row in rows] == [(None, "any", "partial")]


def test_a_wrapper_whose_helper_compares_the_method_is_partial(tmp_path: Path, libraries):
    """The wrapper's test is in a helper it hands the request to: the same doubt."""
    rows = _view(
        tmp_path,
        libraries,
        "def is_post(r):\n    return r.method == 'POST'\n"
        "def only_post(f):\n    def inner(request, *a, **k):\n"
        "        if not is_post(request):\n            return None\n"
        "        return f(request, *a, **k)\n    return inner\n"
        "@only_post\n" + _DEF,
    )

    assert rows == [(None, "any", "/x/", _handler("v"), "partial")]


def test_a_view_whose_helper_compares_the_method_is_resolved(tmp_path: Path, libraries):
    rows = _view(
        tmp_path,
        libraries,
        "def is_post(r):\n    return r.method == 'POST'\n"
        "def v(request):\n    return is_post(request)\n",
    )

    assert rows == [(None, "any", "/x/", _handler("v"), "resolved")]


def test_a_typed_request_that_reads_its_method_is_partial(tmp_path: Path, libraries):
    rows = _view(
        tmp_path,
        libraries,
        "from django.http import HttpRequest\n"
        "def v(request: HttpRequest):\n    return request.method\n",
    )

    assert rows == [(None, "any", "/x/", _handler("v"), "partial")]


def test_a_view_that_hands_its_request_to_a_helper_that_reads_the_method_is_partial(
    tmp_path: Path, libraries
):
    rows = _view(
        tmp_path,
        libraries,
        "def is_post(r):\n    return r.method\ndef v(request):\n    return is_post(request)\n",
    )

    assert rows == [(None, "any", "/x/", _handler("v"), "partial")]


def test_the_method_read_two_helpers_down_is_followed(tmp_path: Path, libraries):
    rows = _view(
        tmp_path,
        libraries,
        "def is_post(r):\n    return r.method\n"
        "def check(req, n):\n    return is_post(req)\n"
        "def v(request):\n    return check(request, 1)\n",
    )

    assert rows == [(None, "any", "/x/", _handler("v"), "partial")]


def test_a_view_that_hands_its_request_only_to_a_library_function_is_resolved(
    tmp_path: Path, libraries
):
    rows = _view(
        tmp_path,
        libraries,
        "from django.shortcuts import render\n"
        "def v(request):\n    return render(request, 'x.html')\n",
    )

    assert rows == [(None, "any", "/x/", _handler("v"), "resolved")]


def test_a_view_that_reads_another_attribute_of_its_request_is_resolved(tmp_path: Path, libraries):
    rows = _view(tmp_path, libraries, "def v(request):\n    return request.user\n")

    assert rows == [(None, "any", "/x/", _handler("v"), "resolved")]


def test_a_wrapper_on_the_path_that_reads_the_method_leaves_the_wrapped_view_partial(
    tmp_path: Path, libraries
):
    """The `cors("GET")` shape: the module's wrapper answers some methods itself and hands the
    rest to the view it captured. The handler is that view; the row is `partial`."""
    rows = _view(
        tmp_path,
        libraries,
        "def cors(allowed):\n"
        "    def deco(f):\n"
        "        def inner(request, *a, **k):\n"
        "            if request.method == 'OPTIONS':\n"
        "                return None\n"
        "            return f(request, *a, **k)\n"
        "        return inner\n"
        "    return deco\n"
        "@cors('GET')\n" + _DEF,
    )

    assert rows == [(None, "any", "/x/", _handler("v"), "partial")]


def test_a_wrapper_that_reads_no_method_keeps_the_row_resolved(tmp_path: Path, libraries):
    """A call of the captured view inside the wrapper (`f(request)`) runs the path's own
    function, which the row names: it is not followed again."""
    rows = _view(
        tmp_path,
        libraries,
        "def audited(f):\n"
        "    def inner(request):\n"
        "        return f(request)\n"
        "    return inner\n"
        "@audited\n" + _DEF,
    )

    assert rows == [(None, "any", "/x/", _handler("v"), "resolved")]


def test_a_view_that_calls_another_view_with_its_request_is_partial(tmp_path: Path, libraries):
    rows = _view(
        tmp_path,
        libraries,
        "from django.views import View\n"
        "class Other(View):\n    def get(self, request):\n        return None\n"
        "def v(request):\n    return Other.as_view()(request)\n",
    )

    assert rows == [(None, "any", "/x/", _handler("v"), "partial")]


def test_a_narrowed_view_that_reads_the_method_keeps_its_method(tmp_path: Path, libraries):
    """The rule is for any-method rows: a `require_POST` view serves POST alone, whatever its
    body reads."""
    rows = _view(
        tmp_path,
        libraries,
        "@require_POST\ndef v(request):\n    return request.method\n",
    )

    assert rows == [("POST", None, "/x/", _handler("v"), "resolved")]


def test_a_class_whose_own_dispatch_reads_the_method_is_partial(tmp_path: Path, libraries):
    rows = _view(
        tmp_path,
        libraries,
        "from django.views import View\n"
        "class Items(View):\n"
        "    def dispatch(self, request, *a, **k):\n"
        "        return request.method\n",
        "path('x/', Items.as_view())",
    )

    assert rows == [(None, "any", "/x/", _handler("dispatch", "app/urls/Items"), "partial")]


def test_a_view_object_names_its_call_method(tmp_path: Path, libraries):
    """`path("rss", Feed())`: calling an object runs its class's `__call__` (design §4d), the
    handler of the any-method row (OI-539). Its body reads no method: `resolved`."""
    rows = _view(
        tmp_path,
        libraries,
        "class Feed:\n    def __call__(self, request):\n        return None\n",
        "path('x/', Feed())",
    )

    assert rows == [(None, "any", "/x/", _handler("__call__", "app/urls/Feed"), "resolved")]


# One reader of one path (final review, C1): the methods are read from the stated calls the
# value walk passed through to the handler, so a project decorator, a held decorator and a
# stated call inside a wrapper narrow the row as one written on the def does.


def test_a_project_decorator_that_applies_require_post_narrows(tmp_path: Path, libraries):
    rows = _view(
        tmp_path,
        libraries,
        "from django.views.decorators.csrf import csrf_exempt\n"
        "def api_post(f):\n    return csrf_exempt(require_POST(f))\n"
        "@api_post\n" + _DEF,
    )

    assert rows == [("POST", None, "/x/", _handler("v"), "resolved")]


def test_a_held_require_http_methods_decorator_narrows(tmp_path: Path, libraries):
    rows = _view(
        tmp_path,
        libraries,
        "get_or_post = require_http_methods(['GET', 'POST'])\n@login_required\n@get_or_post\n"
        + _DEF,
    )

    assert rows == [
        ("GET", None, "/x/", _handler("v"), "resolved"),
        ("POST", None, "/x/", _handler("v"), "resolved"),
    ]


_ONLY = "def only(ms):\n    def d(f):\n        return require_http_methods(ms)(f)\n    return d\n"


def test_one_project_decorator_factory_on_two_views_narrows_each_by_its_own_list(
    tmp_path: Path, libraries
):
    """`only(ms)` applies `require_http_methods(ms)`: each view's list is read on the path the
    walk took to that view, never every caller's list."""
    rows = _view(
        tmp_path,
        libraries,
        _ONLY
        + "@only(['GET'])\ndef a(request):\n    return None\n"
        + "@only(['POST'])\ndef b(request):\n    return None\n",
        "path('a/', a), path('b/', b)",
    )

    assert rows == [
        ("GET", None, "/a/", _handler("a"), "resolved"),
        ("POST", None, "/b/", _handler("b"), "resolved"),
    ]


@pytest.mark.parametrize(
    ("decorated", "handler"),
    [
        ("@only(['GET'])\n@only(['POST'])\n" + _DEF, _handler("v")),
        ("@only(['GET', 'POST'])\n@only(['POST'])\n" + _DEF, _handler("v")),
        (_DEF + "v = only(['GET', 'POST'])(only(['POST'])(v))\n", None),
    ],
    ids=["no-common-method", "intersection", "nested-call"],
)
def test_one_project_decorator_factory_applied_twice_reads_no_method(
    tmp_path: Path, libraries, decorated: str, handler: str | None
):
    """One path passes the one `require_http_methods(ms)` site twice, under two calls of `only`
    with two lists. The path holds the first call of `only` alone (`Path.entered_twice`), so
    which list each pass read is not on it: the list is not read, one row naming no method,
    never a method the code refuses `resolved` (Django serves the intersection: none, POST,
    POST)."""
    rows = _view(tmp_path, libraries, _ONLY + decorated)

    assert rows == [(None, None, "/x/", handler, "unresolved")]


def test_a_wrapper_returned_through_require_post_narrows(tmp_path: Path, libraries):
    rows = _view(
        tmp_path,
        libraries,
        "import functools\n"
        "def api_post(f):\n    @functools.wraps(f)\n    def inner(request, *a, **k):\n"
        "        return f(request, *a, **k)\n    return require_POST(inner)\n"
        "@api_post\n" + _DEF,
    )

    assert rows == [("POST", None, "/x/", _handler("v"), "resolved")]


def test_require_post_written_on_a_wrappers_inner_function_narrows(tmp_path: Path, libraries):
    rows = _view(
        tmp_path,
        libraries,
        "import functools\n"
        "def api_post(f):\n    @require_POST\n    @functools.wraps(f)\n"
        "    def inner(request, *a, **k):\n        return f(request, *a, **k)\n    return inner\n"
        "@api_post\n" + _DEF,
    )

    assert rows == [("POST", None, "/x/", _handler("v"), "resolved")]


def test_require_post_on_one_branch_of_a_project_decorator_is_partial(tmp_path: Path, libraries):
    """One path of the handler value passes `require_POST`, the other does not: the view may
    serve POST alone or every method. The rows of the paths, each no surer than `partial` (the
    rule `class_view` applies to a handler value with a path that names no class): here the
    any-method row, which holds POST."""
    rows = _view(
        tmp_path,
        libraries,
        "from django.conf import settings\n"
        "def maybe_post(f):\n    if settings.STRICT:\n        return require_POST(f)\n"
        "    return f\n"
        "@maybe_post\n" + _DEF,
    )

    assert rows == [(None, "any", "/x/", _handler("v"), "partial")]


def test_two_methods_on_two_branches_of_a_project_decorator_are_both_partial(
    tmp_path: Path, libraries
):
    rows = _view(
        tmp_path,
        libraries,
        "from django.conf import settings\n"
        "def one_way(f):\n    if settings.STRICT:\n        return require_POST(f)\n"
        "    return require_GET(f)\n"
        "@one_way\n" + _DEF,
    )

    assert sorted(rows) == [
        ("GET", None, "/x/", _handler("v"), "partial"),
        ("POST", None, "/x/", _handler("v"), "partial"),
    ]


def test_require_post_twice_on_one_path_still_serves_post(tmp_path: Path, libraries):
    rows = _view(
        tmp_path,
        libraries,
        "def api_post(f):\n    return require_POST(f)\n@api_post\n@require_POST\n" + _DEF,
    )

    assert rows == [("POST", None, "/x/", _handler("v"), "resolved")]


def test_require_get_and_require_post_on_one_path_through_a_decorator_serve_no_method(
    tmp_path: Path, libraries
):
    """The intersection rule on a path the walk read: no method passes both, no method row."""
    rows = _view(
        tmp_path,
        libraries,
        "def get_only(f):\n    return require_GET(f)\n@get_only\n@require_POST\n" + _DEF,
    )

    assert [row[:2] for row in rows] == []


# A wrapper that calls the view and does not return its result as it is (final review I1).

_JSON = (
    "import functools\n"
    "from django.http import JsonResponse\n"
    "def ajax(f):\n    @functools.wraps(f)\n    def inner(request, *a, **k):\n"
    "        return JsonResponse(f(request, *a, **k))\n    return inner\n"
)


def test_a_json_wrapper_over_a_view_that_reads_the_method_names_the_view_partial(
    tmp_path: Path, libraries
):
    rows = _view(
        tmp_path,
        libraries,
        _JSON + "@ajax\ndef v(request):\n    return {'m': request.method}\n",
    )

    assert rows == [(None, "any", "/x/", _handler("v"), "partial")]


def test_a_json_wrapper_over_a_view_that_reads_nothing_names_the_view(tmp_path: Path, libraries):
    rows = _view(tmp_path, libraries, _JSON + "@ajax\n" + _DEF)

    assert rows == [(None, "any", "/x/", _handler("v"), "resolved")]


def test_a_wrapper_that_changes_the_views_response_names_the_view(tmp_path: Path, libraries):
    rows = _view(
        tmp_path,
        libraries,
        "def headers(f):\n    def inner(request):\n        response = f(request)\n"
        "        response['X'] = 1\n        return response\n    return inner\n"
        "@headers\n" + _DEF,
    )

    assert rows == [(None, "any", "/x/", _handler("v"), "resolved")]


def test_a_predicate_wrapper_names_the_view_it_returns(tmp_path: Path, libraries):
    rows = _view(
        tmp_path,
        libraries,
        "def check(request):\n    return True\n"
        "def guard(test):\n    def deco(view):\n        def inner(request):\n"
        "            if test(request):\n                return view(request)\n"
        "            return None\n        return inner\n    return deco\n"
        "@guard(check)\n" + _DEF,
    )

    assert rows == [(None, "any", "/x/", _handler("v"), "resolved")]


def test_a_wrapper_whose_return_takes_two_captured_views_results_names_both(
    tmp_path: Path, libraries
):
    workspace = _resolved(
        tmp_path,
        libraries,
        {
            "urls.py": _HTTP
            + "def other(request):\n    return None\n"
            + "def both(f, g):\n    def inner(request):\n"
            + "        return merge(f(request), g(request))\n    return inner\n"
            + _DEF
            + "urlpatterns = [path('x/', both(v, other))]\n"
        },
    )

    assert _rows(workspace) == [
        (None, "any", "/x/", "app/urls#other(sig_", "narrowed"),
        (None, "any", "/x/", "app/urls#v(sig_", "narrowed"),
    ]


def test_a_hook_the_wrapper_calls_and_does_not_return_is_not_the_handler(tmp_path: Path, libraries):
    """`logger(request)` gives nothing the wrapper returns and the view is never called: the
    wrapper answers, and the row names it, never the logger (review of 2026-11-24)."""
    rows = _view(
        tmp_path,
        libraries,
        "def log_it(request):\n    return None\n"
        "def audited(f, logger=log_it):\n    def inner(request):\n"
        "        logger(request)\n        return None\n    return inner\n"
        "@audited\n" + _DEF,
    )

    assert [(row[3], row[4]) for row in rows] == [("app/urls#audited$inner(sig_", "resolved")]


_TWO_USES = {
    "def": "    def actual(f):\n        def inner(request):\n            return f(request)\n"
    "        return inner\n",
    "lambda": "    actual = lambda f: (lambda request: f(request))\n",
}


@pytest.mark.parametrize("form", ["def", "lambda"])
@pytest.mark.parametrize("use", ["@lr\n", "@lr(x=2)\n", "@lr()\n"])
def test_a_decorator_usable_bare_or_with_arguments_names_the_view(
    tmp_path: Path, libraries, form: str, use: str
):
    """`def lr(function=None, x=1): ...; if function: return actual(function); return actual`
    (OI-532, ruling R5 of 2026-11-25, zulip's `zulip_login_required`): which `return` runs is
    decided on the path (`method_return.guards`, ruling R2). With `@lr` the parameter holds
    the view, a function, so the first runs; with `@lr(x=2)` it holds its default `None`, so
    the second does. Each use gives the view alone, never the decorator's own function."""
    workspace = _resolved(
        tmp_path,
        libraries,
        {
            "urls.py": _HTTP
            + "def lr(function=None, x=1):\n"
            + _TWO_USES[form]
            + "    if function:\n        return actual(function)\n    return actual\n"
            + use
            + _DEF
            + "urlpatterns = [path('x/', v)]\n"
        },
    )

    assert _rows(workspace) == [(None, "any", "/x/", _handler("v"), "resolved")]


def test_a_return_under_a_test_not_decided_stays_one_path_per_return(tmp_path: Path, libraries):
    """A test that reads more than one value is not decided (ruling R2: `and`, `==`, `in` stay
    "not evaluated"): each `return` is a path, as before."""
    workspace = _resolved(
        tmp_path,
        libraries,
        {
            "urls.py": _HTTP
            + "def other(request):\n    return None\n"
            + "def pick(f, n=1):\n    if n == 1:\n        return f\n    return other\n"
            + "urlpatterns = [path('x/', pick(v))]\n"
            + _DEF
        },
    )

    assert sorted(row[3] for row in _rows(workspace)) == [_handler("other"), _handler("v")]


def _doubted(tmp_path: Path, libraries, body: str) -> list[tuple[object, ...]]:
    return _not_read(
        _resolved(
            tmp_path, libraries, {"urls.py": _HTTP + body + "urlpatterns = [path('x/', v)]\n"}
        )
    )


@pytest.mark.pins("inbound_routes.a-doubted-any-method-row-files-its-reason")
def test_a_view_that_reads_request_method_files_a_not_read_question(tmp_path: Path, libraries):
    """The doubted any-method row says why (ruled 2026-11-25, R4, OI-540): column `method`,
    `not_readable`, at the body that reads the method."""
    found = _doubted(tmp_path, libraries, "def v(request):\n    return request.method\n")

    assert found == [
        (None, "/x/", [("method", "not_readable", _handler("v"), "app/urls#<clinit>(sig_")])
    ]


def test_a_helper_that_reads_the_method_is_the_code_the_question_names(tmp_path: Path, libraries):
    found = _doubted(
        tmp_path,
        libraries,
        "def helper(r):\n    return r.method\ndef v(request):\n    return helper(request)\n",
    )

    assert found == [
        (None, "/x/", [("method", "not_readable", _handler("helper"), "app/urls#<clinit>(sig_")])
    ]


def test_a_view_no_code_doubts_files_no_not_read_question(tmp_path: Path, libraries):
    assert _doubted(tmp_path, libraries, _DEF) == []


@pytest.mark.parametrize("decorator", ["@atomic\n", "@atomic()\n", "@atomic(using='default')\n"])
def test_a_view_under_atomic_is_the_view(tmp_path: Path, libraries, decorator: str):
    """`django.db.transaction.atomic` wraps the function and runs it, bare or with arguments
    (probe, "View decorators that hand the view on")."""
    workspace = _resolved(
        tmp_path,
        libraries,
        {
            "urls.py": _HTTP
            + "from django.db.transaction import atomic\n"
            + decorator
            + _DEF
            + "urlpatterns = [path('x/', v)]\n"
        },
    )

    assert _rows(workspace) == [(None, "any", "/x/", _handler("v"), "resolved")]
