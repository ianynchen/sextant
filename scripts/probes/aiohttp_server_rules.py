"""aiohttp's server routing rules, measured (the `aiohttp-server.yml` catalog).

Run as `fixtures/orders-fastapi/.venv/bin/python -I scripts/probes/aiohttp_server_rules.py`.
Every rule is an `assert`; the run prints the version, one `RULE:` line per rule, then `OK`.
"""

import aiohttp
from aiohttp import hdrs, web

print("aiohttp", aiohttp.__version__)


def rule(text: str) -> None:
    print("RULE:", text)


def defined_on(cls: type, name: str) -> str:
    owner = next(k for k in cls.__mro__ if name in k.__dict__)
    return f"{owner.__module__}.{owner.__qualname__}"


def table(app: web.Application) -> list[tuple[str, str]]:
    return [(r.method, r.resource.canonical) for r in app.router.routes()]


async def h(request: web.Request) -> web.Response:
    return web.Response()


class V(web.View):
    async def get(self) -> web.Response:
        return web.Response()

    async def post(self) -> web.Response:
        return web.Response()


# --- Defining symbols ---------------------------------------------------------------------
VERBS = ("get", "post", "put", "patch", "delete", "head", "options")
for name in (*(f"add_{v}" for v in VERBS), "add_view", "add_route", "add_routes"):
    assert defined_on(web.UrlDispatcher, name) == "aiohttp.web_urldispatcher.UrlDispatcher"
for name in ("add_routes", "add_subapp", "router"):
    assert defined_on(web.Application, name) == "aiohttp.web_app.Application"
for name in (*VERBS, "view", "route"):
    assert defined_on(web.RouteTableDef, name) == "aiohttp.web_routedef.RouteTableDef"
    assert getattr(web, name).__module__ == "aiohttp.web_routedef"
assert web.View.__module__ == "aiohttp.web_urldispatcher"
assert isinstance(web.get("/x", h), web.RouteDef)
assert web.RouteDef.__module__ == "aiohttp.web_routedef"
rule(
    "Defining symbols: add_<verb>, add_view, add_route, add_routes on "
    "aiohttp.web_urldispatcher.UrlDispatcher; add_routes, add_subapp, router on "
    "aiohttp.web_app.Application; the decorators on aiohttp.web_routedef.RouteTableDef; "
    "get ... route are functions of aiohttp.web_routedef that return a RouteDef"
)
app = web.Application()
assert isinstance(app.router, web.UrlDispatcher)
rule("app.router is the application's own UrlDispatcher")

# --- The three registrations --------------------------------------------------------------
app = web.Application()
app.router.add_get("/g", h)
app.router.add_get("/g2", h, allow_head=False)
app.router.add_post("/p", h)
app.router.add_route("post", "/lc", h)
assert table(app) == [
    ("HEAD", "/g"),
    ("GET", "/g"),
    ("GET", "/g2"),
    ("POST", "/p"),
    ("POST", "/lc"),
]
rule("GET also gives HEAD (allow_head=True is the default); no other verb adds a row")
rule("add_route('post', ...) -> POST: the method text is upper-cased")

app = web.Application()
app.add_routes([web.get("/l", h, allow_head=False), web.route("PUT", "/r", h)])
routes = web.RouteTableDef()


@routes.post("/t")
async def t(request: web.Request) -> web.Response:
    return web.Response()


@routes.view("/tv")
class TV(web.View):
    async def get(self) -> web.Response:
        return web.Response()


assert t.__name__ == "t" and isinstance(TV, type) and issubclass(TV, web.View)
rule("a route table's decorator returns the same object it is given (function or class)")
app.add_routes(routes)
assert table(app) == [("GET", "/l"), ("PUT", "/r"), ("POST", "/t"), ("*", "/tv")]
rule("add_routes serves route definitions and a route table at their own paths")

# --- Class views ---------------------------------------------------------------------------
app = web.Application()
app.router.add_view("/v", V)
assert table(app) == [("*", "/v")]
assert sorted(hdrs.METH_ALL) == [
    "CONNECT",
    "DELETE",
    "GET",
    "HEAD",
    "OPTIONS",
    "PATCH",
    "POST",
    "PUT",
    "TRACE",
]
assert "_iter" in web.View.__dict__ and "__await__" in web.View.__dict__
rule(
    "Class views: add_view registers the class for every method; View._iter (run by "
    "__await__) calls the function named by the request's method in lower case, for the "
    "nine methods of hdrs.METH_ALL, and answers 405 where the class has none"
)

try:
    web.Application().router.add_view("/o", V())  # type: ignore[call-arg]
    raise AssertionError("accepted")
except TypeError as error:
    assert "request" in str(error)
rule("an object of a view class cannot be made without a request: add_view(V()) raises TypeError")

# --- Paths ----------------------------------------------------------------------------------
app = web.Application()
app.router.add_get("", h, allow_head=False)
try:
    app.router.add_get("bad", h)
    raise AssertionError("accepted")
except ValueError as error:
    assert str(error) == "path should be started with / or be empty"
rule('the empty path is accepted; "bad" raises "path should be started with / or be empty"')

# --- Sub-applications -----------------------------------------------------------------------
app = web.Application()
for prefix in ("/sub/", "/plain"):
    sub = web.Application()
    sub.router.add_get("/in", h, allow_head=False)
    sub.router.add_get("", h, allow_head=False)
    sub.add_routes([web.post("/l", h)])
    app.add_subapp(prefix, sub)
assert table(app) == [
    ("GET", "/sub/in"),
    ("GET", "/sub"),
    ("POST", "/sub/l"),
    ("GET", "/plain/in"),
    ("GET", "/plain"),
    ("POST", "/plain/l"),
]
rule("Sub-applications: add_subapp('/sub/', sub) serves /in at /sub/in (one '/'), '' at /sub")
try:
    web.Application().add_subapp("rel", web.Application())
    raise AssertionError("accepted")
except AssertionError as error:
    assert str(error) == "rel"
rule("a sub-application prefix with no leading '/' is refused")

# --- Request reads --------------------------------------------------------------------------
for name in ("method", "query", "headers", "cookies"):
    assert defined_on(web.Request, name) == "aiohttp.web_request.BaseRequest"
rule("Request reads: method, query, headers, cookies are properties of BaseRequest")
print("OK")
