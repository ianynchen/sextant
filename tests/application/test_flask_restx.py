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
