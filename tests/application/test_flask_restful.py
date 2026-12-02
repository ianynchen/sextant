"""Flask-RESTful resource classes: `Api.add_resource(Resource, url)` gives one row for each
method function the class defines, under the Api's own prefix and the prefix of the app or
blueprint the Api is put on (`mount[].parent_arg`, approved 2026-11-29).

Each test writes a small program and runs the real pipeline with the shipped catalogs
(`test_flask_routes._resolved`), against the Flask-RESTful that `fixtures/orders-flask` locks.
"""

import pytest
import test_flask_routes

from fixture_python import FIXTURES
from sextant.application.ports.detector import LibraryRoot

orders_flask_env = test_flask_routes.orders_flask_env

_LOCKED = {**test_flask_routes._LOCKED, "flask-restful": "0.3.10"}
_HEAD = (
    "from flask import Blueprint, Flask\n"
    "from flask_restful import Api, Resource\n"
    "app = Flask(__name__)\n"
    "class Notes(Resource):\n"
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
        (row["method"], row["path"], row["resolution"])
        for row in workspace.query("endpoints")
        if row["catalog_id"] == "flask-restful"
    )


def test_a_resource_class_is_one_row_for_each_method_function(tmp_path, libraries):
    workspace = test_flask_routes._resolved(
        tmp_path,
        libraries,
        {"main.py": _HEAD + "api = Api(app)\napi.add_resource(Notes, '/notes')\n"},
        locked=_LOCKED,
    )
    rows = sorted(
        (row["method"], row["path"], test_flask_routes._bare(row["handler"]), row["resolution"])
        for row in workspace.query("endpoints")
        if row["catalog_id"] == "flask-restful"
    )

    assert rows == [
        ("GET", "/notes", "app/main/Notes#get(sig_", "resolved"),
        ("POST", "/notes", "app/main/Notes#post(sig_", "resolved"),
    ]


def test_a_resource_object_is_one_row_for_each_method_function_of_its_class(tmp_path, libraries):
    """`add_resource(Notes(), ..., endpoint=...)`: Flask-RESTful calls `as_view` on what it is
    given, a `classmethod`, so an object serves the methods of its class (measured 2026-12-02,
    `scripts/probes/flask_rules.md`). Before, the object gave one any-method row."""
    body = "api = Api(app)\napi.add_resource(Notes(), '/notes', endpoint='notes')\n"

    assert _rows(tmp_path, libraries, body) == [
        ("GET", "/notes", "resolved"),
        ("POST", "/notes", "resolved"),
    ]


def test_the_apis_own_prefix_goes_before_the_url(tmp_path, libraries):
    body = "api = Api(app, prefix='/api')\napi.add_resource(Notes, '/notes')\n"

    assert _rows(tmp_path, libraries, body) == [
        ("GET", "/api/notes", "resolved"),
        ("POST", "/api/notes", "resolved"),
    ]


@pytest.mark.parametrize(
    ("registered", "prefix"),
    [
        ("app.register_blueprint(bp, url_prefix='/v1')\n", "/v1"),
        ("app.register_blueprint(bp)\n", "/own"),
    ],
    ids=["a prefix at registration", "the blueprint's own prefix"],
)
def test_an_api_on_a_blueprint_is_under_the_prefix_the_blueprint_is_registered_at(
    tmp_path, libraries, registered, prefix
):
    """Measured on Flask-RESTful 0.3.10: `/v1/api/notes` and `/own/api/notes`."""
    body = (
        "bp = Blueprint('bp', __name__, url_prefix='/own')\n"
        "api = Api(bp, prefix='/api')\n"
        "api.add_resource(Notes, '/notes')\n" + registered
    )

    assert _rows(tmp_path, libraries, body) == [
        ("GET", f"{prefix}/api/notes", "resolved"),
        ("POST", f"{prefix}/api/notes", "resolved"),
    ]


def test_an_api_put_on_an_app_later_keeps_its_prefix(tmp_path, libraries):
    body = "api = Api(prefix='/api')\napi.add_resource(Notes, '/notes')\napi.init_app(app)\n"

    assert _rows(tmp_path, libraries, body) == [
        ("GET", "/api/notes", "resolved"),
        ("POST", "/api/notes", "resolved"),
    ]


def test_an_api_no_read_call_puts_anywhere_is_behind_the_hole(tmp_path, libraries):
    """An Api serves nothing until it is put on an app (`served_only_mounted`)."""
    body = "api = Api(prefix='/api')\napi.add_resource(Notes, '/notes')\n"

    assert _rows(tmp_path, libraries, body) == [
        ("GET", "<prefix>/api/notes", "partial"),
        ("POST", "<prefix>/api/notes", "partial"),
    ]


def test_a_helper_that_registers_reads_the_url_and_the_class_on_the_same_call(tmp_path, libraries):
    """Each caller's url with that caller's class, never with another caller's."""
    body = (
        "class Other(Resource):\n"
        "    def delete(self):\n"
        "        return {}\n"
        "api = Api(app)\n"
        "def add(resource, url):\n"
        "    api.add_resource(resource, url)\n"
        "add(Notes, '/notes')\n"
        "add(Other, '/other')\n"
    )

    assert _rows(tmp_path, libraries, body) == [
        ("DELETE", "/other", "resolved"),
        ("GET", "/notes", "resolved"),
        ("POST", "/notes", "resolved"),
    ]


@pytest.mark.declines("flask-restful")
@pytest.mark.pins("fluent.root-owner-is-the-declared-type")
def test_add_resource_on_anything_but_an_api_derives_nothing(tmp_path, libraries):
    """`add_resource` on the module's own class is a call on no Flask-RESTful type."""
    body = (
        "class Registry:\n"
        "    def add_resource(self, resource, url):\n"
        "        return None\n"
        "Registry().add_resource(Notes, '/notes')\n"
    )

    assert _rows(tmp_path, libraries, body) == []


def test_the_decorator_form_registers_the_class_it_is_on(tmp_path, libraries):
    body = (
        "api = Api(app, prefix='/api')\n"
        "@api.resource('/deco')\n"
        "class Deco(Resource):\n"
        "    def get(self):\n"
        "        return 1\n"
    )

    assert _rows(tmp_path, libraries, body) == [("GET", "/api/deco", "resolved")]


def test_an_api_built_in_one_file_and_put_on_the_app_in_another_is_on_that_app(tmp_path, libraries):
    """`from app.notes import api`, `api.init_app(bp)`: the call's owner is the binding's."""
    workspace = test_flask_routes._resolved(
        tmp_path,
        libraries,
        {
            "notes.py": "from flask_restful import Api, Resource\n"
            "api = Api(prefix='/api')\n"
            "class N(Resource):\n"
            "    def get(self):\n"
            "        return 1\n"
            "api.add_resource(N, '/n')\n",
            "main.py": "from flask import Blueprint, Flask\n"
            "from app.notes import api\n"
            "app = Flask(__name__)\n"
            "bp = Blueprint('bp', __name__, url_prefix='/v1')\n"
            "api.init_app(bp)\n"
            "app.register_blueprint(bp)\n",
        },
        locked=_LOCKED,
    )
    rows = sorted(
        (row["method"], row["path"], row["resolution"])
        for row in workspace.query("endpoints")
        if row["catalog_id"] == "flask-restful"
    )

    assert rows == [("GET", "/v1/api/n", "resolved")]
