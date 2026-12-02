# aiohttp server routing rules

Measured by `aiohttp_server_rules.py`, run as
`fixtures/orders-fastapi/.venv/bin/python -I scripts/probes/aiohttp_server_rules.py`.
Every rule below is an `assert` in the script. Each rule reads the application's own route
table (`app.router.routes()`); no server is started and there is no network.

**Version scope.** aiohttp 3.14.5, pinned in the fixture's `uv.lock`. The running process
prints the version on its first line. Every verdict holds for this version and no other.

## Output of the run

```
aiohttp 3.14.5
RULE: Defining symbols: add_<verb>, add_view, add_route, add_routes on aiohttp.web_urldispatcher.UrlDispatcher; add_routes, add_subapp, router on aiohttp.web_app.Application; the decorators on aiohttp.web_routedef.RouteTableDef; get ... route are functions of aiohttp.web_routedef that return a RouteDef
RULE: app.router is the application's own UrlDispatcher
RULE: GET also gives HEAD (allow_head=True is the default); no other verb adds a row
RULE: add_route('post', ...) -> POST: the method text is upper-cased
RULE: a route table's decorator returns the same object it is given (function or class)
RULE: add_routes serves route definitions and a route table at their own paths
RULE: Class views: add_view registers the class for every method; View._iter (run by __await__) calls the function named by the request's method in lower case, for the nine methods of hdrs.METH_ALL, and answers 405 where the class has none
RULE: an object of a view class cannot be made without a request: add_view(V()) raises TypeError
RULE: the empty path is accepted; "bad" raises "path should be started with / or be empty"
RULE: Sub-applications: add_subapp('/sub/', sub) serves /in at /sub/in (one '/'), '' at /sub
RULE: a sub-application prefix with no leading '/' is refused
RULE: Request reads: method, query, headers, cookies are properties of BaseRequest
OK
```

## What the catalog takes from each rule

| Rule | Catalog |
|---|---|
| Defining symbols | the `owner` of each root, mount and value-model entry |
| `app.router` is the application's own router | value model `returns_receiver` on `Application.router` |
| GET also gives HEAD | a stated boundary: the automatic HEAD row is not published |
| the method text is upper-cased | `http_method: { arg: 0, case: upper }` |
| a decorator returns the same object | value model `result_returns: arg0` |
| `add_routes` serves at the routes' own paths | a `mount` entry with a `router_arg` and no prefix |
| Class views | `supertype`, `dispatch` (nine names), `bypassed_by` (`_iter`, `__await__`) |
| the empty path is accepted | `refuses_unrooted_path: false` |
| Sub-applications | `mount` `add_subapp`, `path_join: single_slash`, `refuses: [unrooted]` |
| Request reads | `request_reads` on `aiohttp.web_request.BaseRequest` |

## Observations

| Check | 3.14.5 |
|---|---|
| Assertions in `scripts/probes/aiohttp_server_rules.py` | all pass; the run prints `OK` |
| `RULE:` lines printed | 12 |

The `3.14.5` column is the version the process under test printed on its first line
(`aiohttp.__version__`, run by `scripts/probes/aiohttp_server_rules.py` inside
`fixtures/orders-fastapi/.venv`), not the version the fixture's `pyproject.toml` asked for.
