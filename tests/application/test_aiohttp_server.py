"""aiohttp server routes (`catalogs/aiohttp-server.yml`): the three ways a route is
registered, class views, and sub-applications.

Each test writes a small program and runs the real pipeline with the shipped catalogs
(`test_fastapi_routes._resolved`), against the aiohttp that `fixtures/orders-fastapi` locks.
Every expected row is aiohttp's own route table, measured in
`scripts/probes/aiohttp_server_rules.md`.
"""

import pytest
from test_fastapi_routes import _bare, _resolved
from test_python_outbound import _CLIENTS

from fixture_python import FIXTURES
from sextant.application.ports.detector import LibraryRoot

_HEAD = (
    "from aiohttp import web\n"
    "async def h(request):\n"
    "    return web.Response()\n"
    "async def g(request):\n"
    "    return web.Response()\n"
    "class V(web.View):\n"
    "    async def get(self):\n"
    "        return web.Response()\n"
    "    async def post(self):\n"
    "        return web.Response()\n"
    "    async def helper(self):\n"
    "        return 1\n"
)
_H, _G = "app/main#h(sig_", "app/main#g(sig_"
_V_GET, _V_POST = "app/main/V#get(sig_", "app/main/V#post(sig_"


@pytest.fixture(scope="module")
def libraries(orders_fastapi_env) -> tuple[LibraryRoot, ...]:
    (site,) = (FIXTURES / "orders-fastapi" / ".venv" / "lib").glob("python*/site-packages")
    return tuple(LibraryRoot(name, version, site) for name, version in _CLIENTS.items())


def _workspace(tmp_path, libraries, body: str):
    return _resolved(tmp_path, libraries, {"main.py": _HEAD + body}, locked=_CLIENTS)


def _rows(tmp_path, libraries, body: str) -> list[tuple[object, ...]]:
    return sorted(
        (
            row["method"] or "",
            row["path"],
            _bare(row["handler"]) if row["handler"] else None,
            row["resolution"],
        )
        for row in _workspace(tmp_path, libraries, body).query("endpoints")
        if row["catalog_id"] == "aiohttp-server"
    )


def test_a_route_added_on_the_router_is_one_row(tmp_path, libraries):
    """`add_get` registers GET (its automatic HEAD is a stated boundary); `add_route` takes
    the method as its first argument, upper-cased by aiohttp."""
    assert _rows(
        tmp_path,
        libraries,
        "app = web.Application()\n"
        "app.router.add_get('/g', h)\n"
        "app.router.add_post('/p', g)\n"
        "app.router.add_route('put', '/r', h)\n",
    ) == [
        ("GET", "/g", _H, "resolved"),
        ("POST", "/p", _G, "resolved"),
        ("PUT", "/r", _H, "resolved"),
    ]


def test_a_route_definition_handed_to_add_routes_is_one_row(tmp_path, libraries):
    """`web.get(path, handler)` makes a route definition; `add_routes` serves it. The list
    may be written in place or held in a name."""
    assert _rows(
        tmp_path,
        libraries,
        "ROUTES = [web.post('/p', g), web.route('DELETE', '/d', g)]\n"
        "app = web.Application()\n"
        "app.add_routes([web.get('/l', h)])\n"
        "app.router.add_routes(ROUTES)\n",
    ) == [
        ("DELETE", "/d", _G, "resolved"),
        ("GET", "/l", _H, "resolved"),
        ("POST", "/p", _G, "resolved"),
    ]


def test_a_route_table_decorator_is_one_row(tmp_path, libraries):
    assert _rows(
        tmp_path,
        libraries,
        "routes = web.RouteTableDef()\n"
        "@routes.get('/t')\n"
        "async def t(request):\n"
        "    return web.Response()\n"
        "@routes.route('PATCH', '/u')\n"
        "async def u(request):\n"
        "    return web.Response()\n"
        "app = web.Application()\n"
        "app.add_routes(routes)\n",
    ) == [
        ("GET", "/t", "app/main#t(sig_", "resolved"),
        ("PATCH", "/u", "app/main#u(sig_", "resolved"),
    ]


def test_a_class_view_is_one_row_for_each_method_function(tmp_path, libraries):
    """`View._iter` runs the function named by the request's method; `helper` is no method.
    The three ways to register a class give the same rows."""
    assert _rows(
        tmp_path,
        libraries,
        "routes = web.RouteTableDef()\n"
        "@routes.view('/tv')\n"
        "class TV(web.View):\n"
        "    async def delete(self):\n"
        "        return web.Response()\n"
        "app = web.Application()\n"
        "app.router.add_view('/v', V)\n"
        "app.add_routes([web.view('/lv', V)])\n"
        "app.add_routes(routes)\n",
    ) == [
        ("DELETE", "/tv", "app/main/TV#delete(sig_", "resolved"),
        ("GET", "/lv", _V_GET, "resolved"),
        ("GET", "/v", _V_GET, "resolved"),
        ("POST", "/lv", _V_POST, "resolved"),
        ("POST", "/v", _V_POST, "resolved"),
    ]


def test_a_class_view_registered_for_one_method_serves_that_method_alone(tmp_path, libraries):
    """Probe "Class views": `add_get('/x', V)` registers GET alone; the method text `*`
    registers every method."""
    assert _rows(
        tmp_path,
        libraries,
        "app = web.Application()\n"
        "app.router.add_get('/x', V)\n"
        "app.router.add_route('post', '/y', V)\n"
        "app.add_routes([web.post('/l', V)])\n"
        "app.router.add_route('*', '/s', V)\n",
    ) == [
        ("GET", "/s", _V_GET, "resolved"),
        ("GET", "/x", _V_GET, "resolved"),
        ("POST", "/l", _V_POST, "resolved"),
        ("POST", "/s", _V_POST, "resolved"),
        ("POST", "/y", _V_POST, "resolved"),
    ]


def test_a_class_view_that_replaces_the_dispatch_is_one_any_method_row(tmp_path, libraries):
    rows = _rows(
        tmp_path,
        libraries,
        "class W(web.View):\n"
        "    async def _iter(self):\n"
        "        return web.Response()\n"
        "    async def get(self):\n"
        "        return web.Response()\n"
        "app = web.Application()\n"
        "app.router.add_view('/w', W)\n",
    )
    assert rows == [("", "/w", "app/main/W#_iter(sig_", "resolved")]


def test_a_sub_application_serves_its_routes_below_its_prefix(tmp_path, libraries):
    """Probe "Sub-applications": the prefix loses its trailing `/`; a route added on the
    router, a route definition in a list and a route table are all below it; the empty path
    serves the prefix itself."""
    assert _rows(
        tmp_path,
        libraries,
        "routes = web.RouteTableDef()\n"
        "@routes.get('/t')\n"
        "async def t(request):\n"
        "    return web.Response()\n"
        "app = web.Application()\n"
        "sub = web.Application()\n"
        "sub.router.add_get('/in', h)\n"
        "sub.router.add_get('', h)\n"
        "sub.add_routes([web.post('/l', g)])\n"
        "sub.add_routes(routes)\n"
        "app.add_subapp('/sub/', sub)\n"
        "app.router.add_get('/top', g)\n",
    ) == [
        ("GET", "/sub", _H, "resolved"),
        ("GET", "/sub/in", _H, "resolved"),
        ("GET", "/sub/t", "app/main#t(sig_", "resolved"),
        ("GET", "/top", _G, "resolved"),
        ("POST", "/sub/l", _G, "resolved"),
    ]


def test_a_sub_application_built_in_a_helper_is_below_each_callers_prefix(tmp_path, libraries):
    assert _rows(
        tmp_path,
        libraries,
        "def make():\n"
        "    sub = web.Application()\n"
        "    sub.add_routes([web.get('/x', h)])\n"
        "    return sub\n"
        "app = web.Application()\n"
        "app.add_subapp('/a', make())\n"
        "app.add_subapp('/b', make())\n",
    ) == [("GET", "/a/x", _H, "resolved"), ("GET", "/b/x", _H, "resolved")]


def test_a_route_added_in_a_function_is_a_route_of_the_application_it_is_given(tmp_path, libraries):
    """The usual layout: `setup_routes(app)` with no written type, the application made in
    another function and held in a local name; a router held in a local name; a direct call
    on an application held in a field."""
    assert _rows(
        tmp_path,
        libraries,
        "def setup_routes(app):\n"
        "    app.router.add_get('/a', h)\n"
        "    router = app.router\n"
        "    router.add_post('/b', g)\n"
        "def make():\n"
        "    sub = web.Application()\n"
        "    setup_routes(sub)\n"
        "    sub.router.add_get('/c', h)\n"
        "    return sub\n"
        "class Server:\n"
        "    def __init__(self):\n"
        "        self.app = web.Application()\n"
        "    def setup(self):\n"
        "        self.app.add_routes([web.get('/d', g)])\n"
        "        self.app.add_subapp('/api', make())\n"
        "Server().setup()\n",
    ) == [
        ("GET", "/api/a", _H, "resolved"),
        ("GET", "/api/c", _H, "resolved"),
        ("GET", "/d", _G, "resolved"),
        ("POST", "/api/b", _G, "resolved"),
    ]


def test_a_request_read_in_the_handler_is_a_parameter_of_the_route(tmp_path, libraries):
    workspace = _workspace(
        tmp_path,
        libraries,
        "async def r(request: web.Request):\n"
        "    request.query.get('q')\n"
        "    request.headers['X-A']\n"
        "    request.cookies.get('c', '')\n"
        "    return web.Response()\n"
        "app = web.Application()\n"
        "app.router.add_get('/r', r)\n",
    )
    assert sorted(
        (row["kind"], row["name"], row["requirement"])
        for row in workspace.query("endpoint_metadata")
        if row["direction"] == "inbound"
    ) == [("cookie", "c", None), ("header", "X-A", "required"), ("query", "q", None)]


@pytest.mark.declines("aiohttp-server")
@pytest.mark.pins("fluent.root-owner-is-the-declared-type")
def test_add_get_on_anything_but_a_router_derives_nothing(tmp_path, libraries):
    """`add_get` on the module's own class is a call on no aiohttp type."""
    body = (
        "class Registry:\n"
        "    def add_get(self, path, handler):\n"
        "        return None\n"
        "Registry().add_get('/g', h)\n"
    )

    assert _rows(tmp_path, libraries, body) == []


def test_a_typed_callback_called_past_the_path_cap_is_no_route(tmp_path, libraries):
    """`async_add_entities(...)` in Home Assistant: a call of a parameter typed by a `Protocol`
    with `__call__` (no class extends it, so no body runs), handed more values than the walk
    enumerates. `__call__` is the route table
    decorator's step, but a step that names no owner says nothing about the callback's class:
    no row (2026-12-02, 3 false rows in py-home-assistant)."""
    from sextant.application.resolve.value_walk.terms import PATH_CAP

    callers = "".join(
        f"def c{n}(callback: Callback):\n    add(callback)\n" for n in range(PATH_CAP + 2)
    )
    assert _rows(
        tmp_path,
        libraries,
        "app = web.Application()\n"
        "app.router.add_get('/g', h)\n"
        "from typing import Protocol\n"
        "class Callback(Protocol):\n"
        "    def __call__(self, entities) -> None:\n"
        '        """Add the entities."""\n'
        "def add(callback: Callback):\n"
        "    callback([1])\n" + callers,
    ) == [("GET", "/g", _H, "resolved")]
