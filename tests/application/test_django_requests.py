"""Django request reads: what a view's body reads off the request it is given (`request_reads`
in `django.yml`).

A view's `request` parameter carries no written class as a rule (`def view(request)`), so the
read is matched on a parameter whose class the facts do not name, the rule a read of
`request.method` has. `.get` states no requirement; a subscript needs the value. The rules are
measured in `scripts/probes/django_rules.md`, "Request reads".
"""

import test_django_routes

libraries = test_django_routes.libraries
orders_django_env = test_django_routes.orders_django_env

_HEAD = (
    "from django.urls import path\nfrom django.views import View\n"
    "from django.http import HttpRequest\n"
)


def _reads(tmp_path, libraries, body: str) -> list[tuple]:
    workspace = test_django_routes._resolved(tmp_path, libraries, {"urls.py": _HEAD + body})
    return sorted(
        (row["kind"], row["name"], row["requirement"], row["resolution"])
        for row in workspace.query("endpoint_metadata")
        if row["direction"] == "inbound"
    )


def test_a_view_with_no_written_request_class_has_its_reads(tmp_path, libraries):
    body = (
        "def v(request):\n"
        "    request.GET.get('q')\n    request.GET.get('d', 1)\n    request.GET['r']\n"
        "    request.headers.get('X-A')\n    request.headers['X-B']\n"
        "    request.COOKIES.get('sid')\n    request.COOKIES['tok']\n"
        "    return None\n"
        "urlpatterns = [path('x/', v)]\n"
    )

    assert _reads(tmp_path, libraries, body) == [
        ("cookie", "sid", None, "resolved"),
        ("cookie", "tok", "required", "resolved"),
        ("header", "X-A", None, "resolved"),
        ("header", "X-B", "required", "resolved"),
        ("query", "d", None, "resolved"),
        ("query", "q", None, "resolved"),
        ("query", "r", "required", "resolved"),
    ]


def test_a_view_with_a_written_request_class_and_a_class_view_have_their_reads(tmp_path, libraries):
    body = (
        "def t(request: HttpRequest):\n"
        "    request.GET.get('tq')\n    request.headers['X-T']\n    return None\n"
        "class C(View):\n"
        "    def get(self, request):\n"
        "        request.GET.get('cq')\n        return None\n"
        "urlpatterns = [path('t/', t), path('c/', C.as_view())]\n"
    )

    assert _reads(tmp_path, libraries, body) == [
        ("header", "X-T", "required", "resolved"),
        ("query", "cq", None, "resolved"),
        ("query", "tq", None, "resolved"),
    ]


def test_a_name_that_is_not_a_literal_is_an_unresolved_read(tmp_path, libraries):
    body = (
        "def name():\n    return 'q'\n"
        "def v(request):\n    request.GET.get(name())\n    return None\n"
        "urlpatterns = [path('x/', v)]\n"
    )

    assert _reads(tmp_path, libraries, body) == [("query", None, None, "unresolved")]


def test_a_read_on_a_value_that_is_no_parameter_is_no_request_read(tmp_path, libraries):
    """`GET` on a local name of no known class is not the request's: only a parameter is."""
    body = (
        "def v(request):\n    other = make()\n    other.GET.get('q')\n    return None\n"
        "def make():\n    return object()\n"
        "urlpatterns = [path('x/', v)]\n"
    )

    assert _reads(tmp_path, libraries, body) == []


def test_a_field_of_a_form_body_is_a_form_read(tmp_path, libraries):
    """`request.POST` holds the form body's fields, never the query string (probe)."""
    body = (
        "def v(request):\n"
        "    request.POST.get('name')\n    request.POST.get('age', 0)\n    request.POST['token']\n"
        "    return None\n"
        "urlpatterns = [path('x/', v)]\n"
    )

    assert _reads(tmp_path, libraries, body) == [
        ("form", "age", None, "resolved"),
        ("form", "name", None, "resolved"),
        ("form", "token", "required", "resolved"),
    ]


def test_a_subscript_under_a_test_states_no_requirement(tmp_path, libraries):
    """A GET of the route does not need the field: the read runs for some requests only."""
    body = (
        "def v(request):\n"
        "    if request.method == 'POST':\n        request.POST['name']\n"
        "    if 'q' in request.GET:\n        request.GET['q']\n"
        "    return None\n"
        "urlpatterns = [path('x/', v)]\n"
    )

    assert _reads(tmp_path, libraries, body) == [
        ("form", "name", None, "resolved"),
        ("query", "q", None, "resolved"),
    ]
