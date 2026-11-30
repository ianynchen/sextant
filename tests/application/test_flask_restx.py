"""Flask-RESTX resource classes: `@ns.route(url)` on a `Resource` class gives one row for each
method function the class defines, under the path the namespace is put on the Api at, the
Api's own prefix, and the prefix of the app or blueprint the Api is on.

Each test writes a small program and runs the real pipeline with the shipped catalogs
(`test_flask_routes._resolved`), against the Flask-RESTX that `fixtures/orders-flask` locks.
The rules are measured in `scripts/probes/flask_rules.md`, section "Flask-RESTX".
"""

import pytest
import test_flask_routes

from fixture_python import FIXTURES
from sextant.application.ports.detector import LibraryRoot

orders_flask_env = test_flask_routes.orders_flask_env

_LOCKED = {**test_flask_routes._LOCKED, "flask-restx": "1.3.0"}
_HEAD = (
    "from flask import Blueprint, Flask\n"
    "from flask_restx import Api, Namespace, Resource\n"
    "app = Flask(__name__)\n"
)
_TAGS = (
    "class Tags(Resource):\n"
    "    def get(self):\n"
    "        return []\n"
    "    def post(self):\n"
    "        return {}\n"
    "    def helper(self):\n"
    "        return 1\n"
)


@pytest.fixture(scope="module")
def libraries(orders_flask_env) -> tuple[LibraryRoot, ...]:
    (site,) = (FIXTURES / "orders-flask" / ".venv" / "lib").glob("python*/site-packages")
    return tuple(LibraryRoot(name, version, site) for name, version in _LOCKED.items())


def _rows(tmp_path, libraries, body: str) -> list[tuple[object, ...]]:
    workspace = test_flask_routes._resolved(
        tmp_path, libraries, {"main.py": _HEAD + body}, locked=_LOCKED
    )
    return sorted(
        (str(row["method"]), str(row["path"]), row["resolution"])
        for row in workspace.query("endpoints")
        if row["catalog_id"] == "flask-restx"
    )


_ROUTE = "@ns.route('/all')\n" + _TAGS


def _at(path: str, resolution: str = "resolved") -> list[tuple[str, str, str]]:
    return [("GET", path, resolution), ("POST", path, resolution)]


def test_a_resource_class_is_one_row_for_each_method_function(tmp_path, libraries):
    workspace = test_flask_routes._resolved(
        tmp_path,
        libraries,
        {
            "main.py": _HEAD
            + "api = Api(app)\nns = Namespace('tags')\n"
            + _ROUTE
            + "api.add_namespace(ns, '/t')\n"
        },
        locked=_LOCKED,
    )
    rows = sorted(
        (row["method"], row["path"], test_flask_routes._bare(row["handler"]), row["resolution"])
        for row in workspace.query("endpoints")
        if row["catalog_id"] == "flask-restx"
    )

    assert rows == [
        ("GET", "/t/all", "app/main/Tags#get(sig_", "resolved"),
        ("POST", "/t/all", "app/main/Tags#post(sig_", "resolved"),
    ]


@pytest.mark.parametrize(
    ("made", "added", "path"),
    [
        ("Namespace('tags')", "api.add_namespace(ns, '/t')", "/t/all"),
        ("Namespace('tags')", "api.add_namespace(ns)", "/tags/all"),
        ("Namespace('tags', path='/own/')", "api.add_namespace(ns)", "/own/all"),
        ("Namespace('tags', path='/own')", "api.add_namespace(ns, '/t')", "/t/all"),
    ],
    ids=["path at add", "path from the name", "own path", "path at add replaces own"],
)
def test_a_namespace_is_at_the_first_path_written_for_it_or_at_its_name(
    tmp_path, libraries, made, added, path
):
    """Measured on Flask-RESTX 1.3.0 (`flask_rules.md`): the path `add_namespace` writes, else
    the namespace's own `path=` less its trailing `/`, else `"/" + name`."""
    body = f"api = Api(app)\nns = {made}\n" + _ROUTE + added + "\n"

    assert _rows(tmp_path, libraries, body) == _at(path)


def test_a_namespace_the_api_makes_is_on_that_api_at_its_name(tmp_path, libraries):
    """`ns = api.namespace('tags')` makes the namespace and adds it: `/v1/p/tags/all`."""
    body = (
        "bp = Blueprint('b', __name__, url_prefix='/own')\n"
        "api = Api(bp, prefix='/p')\n"
        "ns = api.namespace('tags')\n" + _ROUTE + "app.register_blueprint(bp, url_prefix='/v1')\n"
    )

    assert _rows(tmp_path, libraries, body) == _at("/v1/p/tags/all")


def test_a_route_on_the_api_itself_is_at_the_apis_root(tmp_path, libraries):
    body = "api = Api(app, prefix='/p')\n@api.route('/all')\n" + _TAGS

    assert _rows(tmp_path, libraries, body) == _at("/p/all")


def test_an_api_put_on_an_app_later_keeps_its_prefix(tmp_path, libraries):
    body = (
        "api = Api(prefix='/p')\nns = Namespace('tags')\n"
        + _ROUTE
        + "api.add_namespace(ns, '/t')\napi.init_app(app)\n"
    )

    assert _rows(tmp_path, libraries, body) == _at("/p/t/all")


def test_a_class_under_a_documentation_decorator_is_the_class_registered(tmp_path, libraries):
    body = (
        "api = Api(app)\nns = Namespace('tags')\n"
        "@ns.route('/all')\n@ns.doc(params={})\n@ns.param('q', 'a query')\n"
        + _TAGS
        + "api.add_namespace(ns, '/t')\n"
    )

    assert _rows(tmp_path, libraries, body) == _at("/t/all")


@pytest.mark.parametrize(
    ("body", "path"),
    [
        ("ns = Namespace('tags')\n" + _ROUTE, "<prefix>/tags/all"),
        (
            "api = Api(app, prefix='/p')\nns = Namespace('tags')\n"
            + _ROUTE
            + "for each in [ns]:\n    api.add_namespace(each)\n",
            "<prefix>/tags/all",
        ),
        (
            "api = Api(prefix='/p')\nns = Namespace('tags')\n"
            + _ROUTE
            + "api.add_namespace(ns, '/t')\n",
            "<prefix>/p/t/all",
        ),
    ],
    ids=["a namespace never added", "a namespace added in a loop", "an api put on nothing"],
)
def test_a_namespace_or_an_api_no_read_call_puts_anywhere_is_behind_the_hole(
    tmp_path, libraries, body, path
):
    """They serve nothing until they are put on an app (`served_only_mounted`): where no call
    read here does that, what is before the path is not read, and the row says so."""
    assert _rows(tmp_path, libraries, body) == _at(path, "partial")


def test_a_namespace_whose_name_is_not_read_is_behind_the_hole(tmp_path, libraries):
    body = (
        "import os\napi = Api(app)\nns = Namespace(os.environ['N'])\n"
        + _ROUTE
        + "api.add_namespace(ns)\n"
    )

    assert _rows(tmp_path, libraries, body) == _at("<prefix>/all", "partial")


@pytest.mark.declines("flask-restx")
@pytest.mark.pins("fluent.root-owner-is-the-declared-type")
def test_route_on_anything_but_a_namespace_or_an_api_derives_nothing(tmp_path, libraries):
    """A route-shaped decorator of the module's own class is a call on no Flask-RESTX type."""
    body = (
        "class Registry:\n"
        "    def route(self, url):\n"
        "        return lambda cls: cls\n"
        "@Registry().route('/all')\n" + _TAGS
    )

    assert _rows(tmp_path, libraries, body) == []


def test_a_class_under_deprecated_keeps_its_methods(tmp_path, libraries):
    body = "api = Api(app)\nns = api.namespace('tags')\n@ns.route('/all')\n@ns.deprecated\n" + _TAGS

    assert _rows(tmp_path, libraries, body) == _at("/tags/all")


def test_a_namespace_made_on_an_api_of_another_file_is_on_that_api(tmp_path, libraries):
    """`from app.ext import api`, `ns = api.namespace('tags')`: the type of `ns` is the one the
    value model states the call returns (`returns_new`), so `@ns.route` has its owner."""
    workspace = test_flask_routes._resolved(
        tmp_path,
        libraries,
        {
            "ext.py": "from flask import Flask\n"
            "from flask_restx import Api\n"
            "app = Flask(__name__)\n"
            "api = Api(app, prefix='/p')\n",
            "main.py": "from flask_restx import Resource\n"
            "from app.ext import api\n"
            "ns = api.namespace('tags')\n" + _ROUTE,
        },
        locked=_LOCKED,
    )
    rows = sorted(
        (str(row["method"]), str(row["path"]), row["resolution"])
        for row in workspace.query("endpoints")
        if row["catalog_id"] == "flask-restx"
    )

    assert rows == _at("/p/tags/all")
