"""Outbound HTTP calls of `requests` and `httpx` are `single_call` rows (plan 3 Task 2; rulings
R8-R12; Review Focus 2 and 3).

Each test writes a small program, scans it with the real Python scanner against the requests
2.34.2 and httpx 0.28.1 that `fixtures/orders-fastapi` locks, and runs the real pipeline with
the shipped catalogs (`test_fastapi_routes._resolved`). The rules are the libraries' own,
measured in `scripts/probes/requests_httpx_rules.md`.
"""

import json
from pathlib import Path

import pytest
from resolving import resolve_site, run_engine, value_index
from test_fastapi_routes import _LOCKED, _bare, _resolved

from fixture_python import FIXTURES
from sextant.application.ports.catalogs import CatalogError
from sextant.application.ports.detector import LibraryRoot
from sextant.application.ports.scanner import ScanRequest
from sextant.application.resolve.engines import single_call
from sextant.application.resolve.shapes.url_join import APPEND_TO_BASE, join_url
from sextant.domain.factfile import library_fact_root
from sextant.ingress.catalogs.yaml_source import YamlCatalogSource
from sextant.ingress.extract.python.scanner import PythonScanner
from sextant.resources import catalogs_dir
from sextant.storage.duckdb.workspace import DuckDbWorkspace

_CLIENTS = {
    **_LOCKED,
    "requests": "2.34.2",
    "httpx": "0.28.1",
    "httpcore": "1.0.9",
    "anyio": "4.16.0",
    "certifi": "2026.10.23",
    "idna": "3.20",
    "urllib3": "2.8.0",
    "charset-normalizer": "3.5.2",
    "aiohttp": "3.14.5",
    "yarl": "1.25.1",
    "multidict": "7.2.1",
    "aiohappyeyeballs": "2.7.1",
    "aiosignal": "1.4.0",
    "attrs": "26.1.0",
    "frozenlist": "1.8.0",
    "propcache": "0.5.4",
}

_MODELS = (
    "from pydantic import BaseModel, ConfigDict\n"
    "from pydantic.alias_generators import to_camel\n"
    "class Order(BaseModel):\n"
    "    model_config = ConfigDict(alias_generator=to_camel)\n"
    "    order_id: int\n"
)


@pytest.fixture(scope="module")
def libraries(orders_fastapi_env: Path) -> tuple[LibraryRoot, ...]:
    (site,) = (FIXTURES / "orders-fastapi" / ".venv" / "lib").glob("python*/site-packages")
    return tuple(LibraryRoot(name, version, site) for name, version in _CLIENTS.items())


def _outbound(tmp_path: Path, libraries, main: str) -> list[tuple[object, ...]]:
    """Each outbound row of a program whose `app/main.py` is `main`: (method, peer, path,
    caller, resolution, the shape its body names or its wire type)."""
    workspace = _resolved(
        tmp_path, libraries, {"main.py": main, "models.py": _MODELS}, locked=_CLIENTS
    )
    rows = []
    for row in workspace.query("endpoints"):
        if row["direction"] != "outbound":
            continue
        body = None if row["request_shape"] is None else json.loads(row["request_shape"])
        rows.append(
            (
                row["method"],
                row["peer"],
                row["path"],
                str(_bare(row["caller"])).split("(")[0],
                row["resolution"],
                None if body is None else body.get("shape_id") or body["wire_type"],
            )
        )
    workspace.close()
    return sorted(rows, key=repr)


# --- The owner ------------------------------------------------------------------------------


@pytest.mark.declines("requests")
@pytest.mark.declines("httpx")
@pytest.mark.declines("aiohttp")
@pytest.mark.declines("urllib3")
@pytest.mark.pins("single_call.call-site-owner")
def test_a_get_on_anything_but_requests_or_httpx_derives_nothing(tmp_path, libraries):
    """`get`, `post` and `request` are common names: a dict's `get` and a module class with
    the libraries' own method names (`ClientSession` among them) are calls on no `requests` or `httpx` owner."""
    assert (
        _outbound(
            tmp_path,
            libraries,
            "class ClientSession:\n"
            "    def get(self, url: str) -> None: ...\n"
            "class Client:\n"
            "    def get(self, url: str) -> None: ...\n"
            "    def request(self, method: str, url: str) -> None: ...\n"
            "def send(cache: dict[str, str]) -> None:\n"
            "    ClientSession().get('https://a.example/w')\n"
            "    Client().get('https://a.example/x')\n"
            "    Client().request('GET', 'https://a.example/y')\n"
            "    cache.get('https://a.example/z')\n",
        )
        == []
    )


# --- Review Focus 2: the verb ------------------------------------------------------------------


def test_a_verb_held_in_a_variable_is_null_and_the_row_unresolved(tmp_path, libraries):
    assert _outbound(
        tmp_path,
        libraries,
        "import httpx\n"
        "import requests\n"
        "def send(method: str) -> None:\n"
        "    requests.request(method, 'https://a.example/x')\n"
        "    httpx.request(method, 'https://b.example/y')\n",
    ) == [
        (None, "a.example", "/x", "app/main#send", "unresolved", None),
        (None, "b.example", "/y", "app/main#send", "unresolved", None),
    ]


def test_a_verb_written_as_text_is_sent_upper_cased(tmp_path, libraries):
    """Probe "Verb case": both libraries upper-case the method string (ruling R10)."""
    assert _outbound(
        tmp_path,
        libraries,
        "import httpx\n"
        "import requests\n"
        "def send() -> None:\n"
        "    requests.request('get', 'https://a.example/x')\n"
        "    requests.Session().request(method='patch', url='https://a.example/y')\n"
        "    httpx.Client().request('DELETE', 'https://b.example/z')\n",
    ) == [
        ("DELETE", "b.example", "/z", "app/main#send", "resolved", None),
        ("GET", "a.example", "/x", "app/main#send", "resolved", None),
        ("PATCH", "a.example", "/y", "app/main#send", "resolved", None),
    ]


def test_a_session_captured_by_a_nested_function_called_where_it_is_made_is_read(
    tmp_path, libraries
):
    """Weblate's `.devcontainer/application_qa.py`: `run$request` reads the captured
    `session = Session()` and `run` calls it directly, once per path."""
    assert _outbound(
        tmp_path,
        libraries,
        "from requests import Session\n"
        "def run() -> None:\n"
        "    session = Session()\n"
        "    def request(method, path):\n"
        "        return session.request(method, f'http://127.0.0.1:8080{path}')\n"
        "    request('GET', '/api/')\n"
        "    request('POST', '/api/projects/')\n",
    ) == [
        ("GET", "127.0.0.1:8080", "/api/", "app/main#run$request", "resolved", None),
        ("POST", "127.0.0.1:8080", "/api/projects/", "app/main#run$request", "resolved", None),
    ]


# Home Assistant's discord notify (`async_get_clientsession(self.hass)`, the hub reached through
# `notify/legacy.py`'s `@callback async_setup_legacy` and its nested `async_setup_platform`).
_HUB = (
    "from requests import Session\n"
    "class Hub:\n"
    "    def __init__(self):\n"
    "        self.session = Session()\n"
    "def make(hub: Hub) -> Session:\n"
    "    return hub.session\n"
    "class Svc:\n"
    "    def __init__(self, hub: Hub):\n"
    "        self.hub = hub\n"
    "    def fetch(self):\n"
    "        make(self.hub).get('https://a.example/f')\n"
)
_LEGACY = (
    "def {decorator}(func):\n"
    "    {body}\n"
    "    return func\n"
    "@{decorator}\n"
    "def setup_legacy(hub: Hub):\n"
    "    def setup_platform():\n"
    "        Svc(hub).fetch()\n"
    "    setup_platform()\n"
)
# The same code with no written type: only the callers say what the hub is.
_UNTYPED_HUB = _HUB.replace("hub: Hub", "hub").replace(" -> Session", "")
_UNTYPED_LEGACY = _LEGACY.replace("hub: Hub", "hub")
_FETCHED = [("GET", "a.example", "/f", "app/main/Svc#fetch", "resolved", None)]
# Home Assistant's `core.callback` marks the function with `setattr`, which a value model
# states changes nothing of it and hands it nowhere (`value-models/python-builtins.yml`).
_MARK = "setattr(func, '_hass_callback', True)"


def test_a_function_a_module_decorator_hands_back_to_its_own_name_is_read(tmp_path, libraries):
    """`@callback` (Home Assistant's `core.callback`: `setattr(func, ...)`, then `return func`):
    the decorated name still holds the function, so the hand-on to `callback` is read, and the
    hub crossing out of `setup_legacy` to its one caller is not `escapes`."""
    assert (
        _outbound(
            tmp_path,
            libraries,
            _HUB
            + _LEGACY.format(decorator="callback", body=_MARK)
            + "def setup():\n    setup_legacy(Hub())\n",
        )
        == _FETCHED
    )


def test_a_function_imported_by_another_module_and_called_there_is_read(tmp_path, libraries):
    """`from app.main import setup_legacy` in another file binds a name to the function: a
    name, not code that runs it, so the hand-on is still read (`notify/__init__.py`)."""
    workspace = _resolved(
        tmp_path,
        libraries,
        {
            "main.py": _HUB + _LEGACY.format(decorator="callback", body=_MARK),
            "models.py": _MODELS,
            "setup.py": "from app.main import Hub, setup_legacy\n"
            "def setup():\n    setup_legacy(Hub())\n",
        },
        locked=_CLIENTS,
    )
    assert [
        (row["method"], row["peer"], row["path"], row["resolution"])
        for row in workspace.query("endpoints")
        if row["direction"] == "outbound"
    ] == [("GET", "a.example", "/f", "resolved")]


def test_a_written_type_holds_whoever_calls_the_function(tmp_path, libraries):
    """`setup_legacy(hub: Hub)` handed to a library: the library runs it with a value the module
    does not show, and the written type says what that value is (ruled 2026-12-24)."""
    assert (
        _outbound(
            tmp_path,
            libraries,
            "import atexit\n"
            + _HUB
            + _LEGACY.format(decorator="callback", body=_MARK)
            + "def setup():\n    setup_legacy(Hub())\n    atexit.register(setup_legacy, None)\n",
        )
        == _FETCHED
    )


@pytest.mark.parametrize(
    "handed",
    [
        "atexit.register(setup_legacy, None)",
        "asyncio.get_event_loop().call_soon(setup_legacy, None)",
    ],
)
def test_a_decorated_function_later_handed_to_a_library_escapes(tmp_path, libraries, handed):
    """`@callback def setup_legacy`, then the name handed to a library that runs it with a
    value the module does not show: the decorated name's reads are not all followed."""
    rows = _outbound(
        tmp_path,
        libraries,
        "import asyncio\nimport atexit\n"
        + _UNTYPED_HUB
        + _UNTYPED_LEGACY.format(decorator="callback", body=_MARK)
        + f"def setup():\n    setup_legacy(Hub())\n    {handed}\n",
    )
    assert _FETCHED[0] not in rows


@pytest.mark.parametrize(
    "handed",
    [
        "atexit.register(Sub.handler, None)",
        "r = Base()\n    atexit.register(r.handler, None)",
    ],
)
def test_a_class_attribute_alias_read_through_another_spelling_escapes(tmp_path, libraries, handed):
    """`class Base: handler = setup_legacy`, read through a subclass or an object: those reads
    are spelled otherwise, so not all reads of the alias can be found, and it is not read."""
    rows = _outbound(
        tmp_path,
        libraries,
        "import atexit\n"
        + _UNTYPED_HUB
        + _UNTYPED_LEGACY.format(decorator="callback", body=_MARK)
        + "class Base:\n    handler = setup_legacy\n"
        + "class Sub(Base):\n    pass\n"
        + f"def setup():\n    setup_legacy(Hub())\n    {handed}\n",
    )
    assert _FETCHED[0] not in rows


def test_a_function_a_decorator_sets_on_another_object_escapes(tmp_path, libraries):
    """`setattr(REG, 'cb', func)`: the function is the value SET, which the object keeps, and a
    library (`Thread`) later runs `REG.cb` with what the module does not show: not read."""
    rows = _outbound(
        tmp_path,
        libraries,
        "import threading\n"
        + _UNTYPED_HUB
        + "class Registry:\n    pass\n"
        + "REG = Registry()\n"
        + _UNTYPED_LEGACY.format(decorator="register", body="setattr(REG, 'cb', func)")
        + "def setup(other):\n"
        + "    setup_legacy(Hub())\n"
        + "    threading.Thread(target=REG.cb, args=(other,)).start()\n",
    )
    assert _FETCHED[0] not in rows


def test_a_function_a_decorator_also_hands_to_a_library_escapes(tmp_path, libraries):
    """A decorator that also registers the function with a library (`atexit.register`): the
    library runs it with what the module does not show, so the row is not resolved."""
    rows = _outbound(
        tmp_path,
        libraries,
        "import atexit\n"
        + _UNTYPED_HUB
        + _UNTYPED_LEGACY.format(decorator="register", body="atexit.register(func)")
        + "def setup():\n    setup_legacy(Hub())\n",
    )
    assert _FETCHED[0] not in rows


# --- Review Focus 3: a relative address and the client's base ----------------------------------


def test_a_relative_address_with_no_base_keeps_its_path_and_names_no_peer(tmp_path, libraries):
    """A client handed in by a caller nothing reads, a client built without `base_url`, and a
    module function: httpx refuses each relative address (`UnsupportedProtocol`), so no host is
    invented and none is `resolved`."""
    assert _outbound(
        tmp_path,
        libraries,
        "import httpx\n"
        "def given(client: httpx.Client) -> None:\n"
        "    client.get('/status')\n"
        "def bare() -> None:\n"
        "    httpx.Client().get('/health')\n"
        "def module() -> None:\n"
        "    httpx.get('/ping')\n",
    ) == [
        ("GET", None, "/health", "app/main#bare", "unresolved", None),
        ("GET", None, "/ping", "app/main#module", "unresolved", None),
        ("GET", None, "/status", "app/main#given", "unresolved", None),
    ]


def test_a_relative_address_joins_the_base_the_client_was_built_with(tmp_path, libraries):
    """`base_url` read off the construction (an argument rung), the client found through a
    module variable, an instance field the scanner gave no type (its owner from the settled
    binding, ruling R9) and an `async` client; an absolute address ignores the base."""
    assert _outbound(
        tmp_path,
        libraries,
        "import httpx\n"
        "api = httpx.Client(base_url='https://api.example/v1')\n"
        "def listed() -> None:\n"
        "    api.get('/orders')\n"
        "    api.get('https://other.example/x')\n"
        "class Slack:\n"
        "    def __init__(self) -> None:\n"
        "        self.client = httpx.AsyncClient(base_url='https://slack.example/api/')\n"
        "    async def post(self) -> None:\n"
        "        await self.client.post('chat.postMessage')\n",
    ) == [
        ("GET", "api.example", "/v1/orders", "app/main#listed", "resolved", None),
        ("GET", "other.example", "/x", "app/main#listed", "resolved", None),
        ("POST", "slack.example", "/api/chat.postMessage", "app/main/Slack#post", "resolved", None),
    ]


def test_a_client_subclass_joins_the_base_its_construction_was_handed(tmp_path, libraries):
    """OI-525: `Api(httpx.Client)` defines no `__init__`, so `Api(base_url=...)` runs
    `Client.__init__`: the construction is the declared rung's (`Dispatch.heirs`), and a
    relative address joins its base. (Through `with … as`, the call on the name is not bound
    to the class yet: OI-525 stays open for it.)"""
    assert _outbound(
        tmp_path,
        libraries,
        "import httpx\n"
        "class Api(httpx.Client):\n"
        "    pass\n"
        "def listed() -> None:\n"
        "    Api(base_url='https://a.example/v1').get('/w')\n",
    ) == [("GET", "a.example", "/v1/w", "app/main#listed", "resolved", None)]


def test_a_client_a_with_statement_opens_is_the_client_it_built(tmp_path, libraries):
    """Plan 3 R13: `Client.__enter__`, `AsyncClient.__aenter__` and `Session.__enter__` return
    the client itself (`value-models/python-clients.yml`), so the name `with … as` binds is
    that client: its owner, and its base, are the construction's."""
    assert _outbound(
        tmp_path,
        libraries,
        "import httpx\n"
        "import requests\n"
        "def sync() -> None:\n"
        "    with httpx.Client(base_url='https://a.example/v1') as client:\n"
        "        client.get('/x')\n"
        "async def run() -> None:\n"
        "    async with httpx.AsyncClient(base_url='https://b.example') as client:\n"
        "        await client.post('/y')\n"
        "def session() -> None:\n"
        "    with requests.Session() as http:\n"
        "        http.delete('https://c.example/z')\n",
    ) == [
        ("DELETE", "c.example", "/z", "app/main#session", "resolved", None),
        ("GET", "a.example", "/v1/x", "app/main#sync", "resolved", None),
        ("POST", "b.example", "/y", "app/main#run", "resolved", None),
    ]


def test_a_with_statement_on_a_client_subclass_is_the_client_it_built(tmp_path, libraries):
    """The `__enter__` entry is on `httpx.Client`; a subclass that does not define its own
    `__enter__` inherits it, so the name `with … as` binds is the subclass instance (plan
    2026-11-23-python-django-redesign, Task 5: a stated call matches on ancestors). A
    subclass that defines its own `__enter__` runs that body, which is followed."""
    workspace = _resolved(
        tmp_path,
        libraries,
        {
            "main.py": "import httpx\n"
            "class Api(httpx.Client):\n"
            "    pass\n"
            "class Own(httpx.Client):\n"
            "    def __enter__(self) -> str:\n"
            "        return 'own'\n"
            "def sink(x: object) -> None: ...\n"
            "def run(client: Api, own: Own) -> None:\n"
            "    with client as c:\n"
            "        sink(c)\n"
            "    with own as o:\n"
            "        sink(o)\n"
            "def main() -> None:\n"
            "    run(Api(), Own())\n",
            "models.py": _MODELS,
        },
        locked=_CLIENTS,
    )
    index = value_index(
        workspace, returns_arguments=YamlCatalogSource(catalogs_dir()).returns_arguments()
    )
    sites = sorted(
        (row for row in workspace.query("call_sites") if row["name"] == "sink"),
        key=lambda row: row["ordinal"],
    )
    sunk = [[b.slots[0].value for b in resolve_site(workspace, dict(row), index)] for row in sites]
    workspace.close()
    assert sunk == [["app/main/Api#"], ["own"]]


def test_an_unbound_call_through_a_client_subclass_is_its_first_argument(tmp_path, libraries):
    """OI-522: `Api.__enter__(client)` calls `httpx.Client.__enter__`, a method that takes
    `self`, through the class: its receiver is the first argument, the instance, never the
    class `Api`."""
    workspace = _resolved(
        tmp_path,
        libraries,
        {
            "main.py": "import httpx\n"
            "class Api(httpx.Client):\n"
            "    pass\n"
            "def sink(x: object) -> None: ...\n"
            "def run(client: Api) -> None:\n"
            "    sink(Api.__enter__(client))\n"
            "def main() -> None:\n"
            "    run(Api())\n",
            "models.py": _MODELS,
        },
        locked=_CLIENTS,
    )
    index = value_index(
        workspace, returns_arguments=YamlCatalogSource(catalogs_dir()).returns_arguments()
    )
    (site,) = (row for row in workspace.query("call_sites") if row["name"] == "sink")
    sunk = [
        (b.slots[0].value, b.slots[0].class_object)
        for b in resolve_site(workspace, dict(site), index)
    ]
    workspace.close()
    assert sunk == [("app/main/Api#", False)]


@pytest.mark.parametrize(
    ("base", "path", "sent"),
    [
        # Every row of the probe's table ("base_url").
        ("https://h.example/api", "/users", "https://h.example/api/users"),
        ("https://h.example/api", "users", "https://h.example/api/users"),
        ("https://h.example/api/", "/users", "https://h.example/api/users"),
        ("https://h.example", "/users", "https://h.example/users"),
        ("https://h.example/api", "", "https://h.example/api/"),
        ("https://h.example/api", "//other.example/x", "https://h.example/api/x"),
        ("https://h.example/api", "./x", "https://h.example/api/x"),
        ("https://h.example/api", "x?q=1", "https://h.example/api/x?q=1"),
        ("https://h.example/api", "../x", "https://h.example/x"),
        # Not measured: declined.
        ("https://h.example/api", "x#frag", None),
        ("https://h.example/api", "///x", None),
        ("https://h.example/api?k=1", "x", None),
        ("https://h.example/api", "mailto:x", None),
    ],
)
def test_append_to_base_is_httpx_merge_url(base, path, sent):
    assert join_url(base, path, APPEND_TO_BASE) == sent


# --- The body ---------------------------------------------------------------------------------


def test_a_serialised_model_is_the_body_only_with_its_wire_names(tmp_path, libraries):
    """`model_dump(by_alias=True)` writes the shape's wire names; `model_dump()` writes the
    fields' own names (`order_id`, not `orderId`), so that body is not described (N4). The
    `json=` of `requests.put` reaches it through `**kwargs` (ruling R2)."""
    assert _outbound(
        tmp_path,
        libraries,
        "import requests\n"
        "from app.models import Order\n"
        "def wire(order: Order) -> None:\n"
        "    requests.put('https://a.example/w', json=order.model_dump(by_alias=True))\n"
        "def own(order: Order) -> None:\n"
        "    requests.put('https://a.example/o', json=order.model_dump())\n",
    ) == [
        ("PUT", "a.example", "/o", "app/main#own", "unresolved", None),
        ("PUT", "a.example", "/w", "app/main#wire", "resolved", "app/models/Order#"),
    ]


def test_the_body_is_the_first_keyword_in_the_library_precedence(tmp_path, libraries):
    """Probe "Several body keywords": requests sends `data=` over `json=`; httpx `content=` over
    both. A call writing no body keyword has no body, and its row is not marked down for it."""
    assert _outbound(
        tmp_path,
        libraries,
        "import httpx\n"
        "import requests\n"
        "from app.models import Order\n"
        "def form(order: Order, raw: str) -> None:\n"
        "    requests.post('https://a.example/f', json=order.model_dump(by_alias=True), data=raw)\n"
        "    httpx.post('https://b.example/c', json=order.model_dump(by_alias=True), content='x')\n"
        "def empty() -> None:\n"
        "    requests.post('https://a.example/e')\n"
        "    httpx.post('https://b.example/e')\n",
    ) == [
        ("POST", "a.example", "/e", "app/main#empty", "resolved", None),
        ("POST", "a.example", "/f", "app/main#form", "resolved", "string"),
        ("POST", "b.example", "/c", "app/main#form", "resolved", "string"),
        ("POST", "b.example", "/e", "app/main#empty", "resolved", None),
    ]


# --- aiohttp ---------------------------------------------------------------------------------
# Every rule is aiohttp's own, measured in `scripts/probes/aiohttp_urllib3_rules.md`.


def test_aiohttp_relative_address_joins_the_session_base_by_rfc_3986(tmp_path, libraries):
    """Probe "aiohttp `base_url`": a relative path appends to a base ending in `/`, a leading `/`
    resets to the host root, and an absolute address ignores the base; `async with` binds the
    session itself."""
    assert _outbound(
        tmp_path,
        libraries,
        "import aiohttp\n"
        "async def run() -> None:\n"
        "    async with aiohttp.ClientSession(base_url='https://api.example/v1/') as s:\n"
        "        await s.get('orders')\n"
        "        await s.get('/health')\n"
        "        await s.get('https://other.example/x')\n",
    ) == [
        ("GET", "api.example", "/health", "app/main#run", "resolved", None),
        ("GET", "api.example", "/v1/orders", "app/main#run", "resolved", None),
        ("GET", "other.example", "/x", "app/main#run", "resolved", None),
    ]


def test_aiohttp_relative_address_without_a_base_names_no_peer(tmp_path, libraries):
    """Probe "Without `base_url`": aiohttp raises `InvalidURL` on a relative address, from a
    session with no base and from `aiohttp.request` (which has no base). The row keeps its path,
    names no peer and stays unresolved."""
    assert _outbound(
        tmp_path,
        libraries,
        "import aiohttp\n"
        "async def run() -> None:\n"
        "    async with aiohttp.ClientSession() as s:\n"
        "        await s.get('/health')\n"
        "    await aiohttp.request('GET', '/ping')\n",
    ) == [
        ("GET", None, "/health", "app/main#run", "unresolved", None),
        ("GET", None, "/ping", "app/main#run", "unresolved", None),
    ]


def test_aiohttp_verb_in_a_variable_is_null_and_text_is_upper_cased(tmp_path, libraries):
    """Probe "Verb case": `request(method, url)` upper-cases the string; a variable claims no
    verb."""
    assert _outbound(
        tmp_path,
        libraries,
        "import aiohttp\n"
        "async def send(method: str) -> None:\n"
        "    async with aiohttp.ClientSession() as s:\n"
        "        await s.request(method, 'https://a.example/x')\n"
        "        await s.request('patch', 'https://a.example/y')\n"
        "    await aiohttp.request('delete', 'https://a.example/z')\n",
    ) == [
        ("DELETE", "a.example", "/z", "app/main#send", "resolved", None),
        ("PATCH", "a.example", "/y", "app/main#send", "resolved", None),
        (None, "a.example", "/x", "app/main#send", "unresolved", None),
    ]


def test_aiohttp_json_body_takes_its_fields_from_the_serialiser(tmp_path, libraries):
    """The body is the pydantic serialiser's wire names (`by_alias=True`); `model_dump()` writes
    the fields' own names, so that body is not described (N4)."""
    assert _outbound(
        tmp_path,
        libraries,
        "import aiohttp\n"
        "from app.models import Order\n"
        "async def send(order: Order) -> None:\n"
        "    async with aiohttp.ClientSession() as s:\n"
        "        await s.post('https://a.example/w', json=order.model_dump(by_alias=True))\n"
        "        await s.post('https://a.example/o', json=order.model_dump())\n",
    ) == [
        ("POST", "a.example", "/o", "app/main#send", "unresolved", None),
        ("POST", "a.example", "/w", "app/main#send", "resolved", "app/models/Order#"),
    ]


@pytest.mark.xfail(
    strict=True,
    reason="`body_arg` has no word for 'these keywords together are rejected'; the call, which "
    "never runs, publishes the `data=` body. Needs new vocabulary, so it is logged, not built.",
)
def test_aiohttp_data_with_json_publishes_no_body(tmp_path, libraries):
    """Probe "aiohttp bodies": `data=` with `json=` raises `ValueError` before anything is sent,
    so no body is claimed for it."""
    assert _outbound(
        tmp_path,
        libraries,
        "import aiohttp\n"
        "from app.models import Order\n"
        "async def send(order: Order, raw: str) -> None:\n"
        "    async with aiohttp.ClientSession() as s:\n"
        "        await s.post('https://a.example/b', data=raw, json=order.model_dump(by_alias=True))\n",
    ) == [("POST", "a.example", "/b", "app/main#send", "unresolved", None)]


# --- urllib3 ---------------------------------------------------------------------------------
# Every rule is urllib3's own, measured in `scripts/probes/aiohttp_urllib3_rules.md`. It has no
# verb helpers and no base URL: every address is absolute.


def test_urllib3_request_reads_the_verb_and_the_absolute_address(tmp_path, libraries):
    """Probe "Verbs and positions": `request(method, url)`, on the module and on a
    `PoolManager` (defined on `RequestMethods`); text is upper-cased, a variable claims no verb."""
    assert _outbound(
        tmp_path,
        libraries,
        "import urllib3\n"
        "def run(method: str) -> None:\n"
        "    urllib3.request('GET', 'https://a.example/x')\n"
        "    urllib3.request(method, 'https://a.example/v')\n"
        "    with urllib3.PoolManager() as pool:\n"
        "        pool.request('delete', 'https://b.example/y')\n"
        "    urllib3.PoolManager().request('POST', 'https://c.example/z')\n",
    ) == [
        ("DELETE", "b.example", "/y", "app/main#run", "resolved", None),
        ("GET", "a.example", "/x", "app/main#run", "resolved", None),
        ("POST", "c.example", "/z", "app/main#run", "resolved", None),
        (None, "a.example", "/v", "app/main#run", "unresolved", None),
    ]


def test_urllib3_body_is_body_or_json_by_keyword(tmp_path, libraries):
    """Probe "urllib3 bodies": `json=` and `body=` are sent on every verb; `fields=` is not a
    model and is not read."""
    assert _outbound(
        tmp_path,
        libraries,
        "import urllib3\n"
        "from app.models import Order\n"
        "def send(order: Order) -> None:\n"
        "    urllib3.request('POST', 'https://a.example/w', json=order.model_dump(by_alias=True))\n"
        "    urllib3.request('PUT', 'https://a.example/o', json=order.model_dump())\n"
        "    urllib3.request('GET', 'https://a.example/q', fields={'a': '1'})\n",
    ) == [
        ("GET", "a.example", "/q", "app/main#send", "resolved", None),
        ("POST", "a.example", "/w", "app/main#send", "resolved", "app/models/Order#"),
        ("PUT", "a.example", "/o", "app/main#send", "unresolved", None),
    ]


@pytest.mark.xfail(
    strict=True,
    reason="`body_arg` has no word for 'these keywords together are rejected'; the call, which "
    "never runs (`TypeError`), publishes the `body=` body. Needs new vocabulary, so it is "
    "logged, not built.",
)
def test_urllib3_body_with_json_publishes_no_body(tmp_path, libraries):
    """Probe "urllib3 bodies": `body=` with `json=` raises `TypeError` on every verb, so no
    body is claimed for it."""
    assert _outbound(
        tmp_path,
        libraries,
        "import urllib3\n"
        "from app.models import Order\n"
        "def send(order: Order, raw: dict[str, str]) -> None:\n"
        "    urllib3.request('POST', 'https://a.example/b', body=order.model_dump(by_alias=True), json=raw)\n",
    ) == [("POST", "a.example", "/b", "app/main#send", "unresolved", None)]


# --- The owner a binding gives ----------------------------------------------------------------


def test_an_unowned_call_is_read_on_its_bound_owner(tmp_path, libraries):
    """Ruling R9: `fetch`'s `client` has no annotation, so its call names no owner; the binding
    reads one per caller. Callers agreeing on one make it a call on that client."""
    fetch = "def fetch(client) -> None:\n    client.get('https://a.example/x')\n"
    assert _outbound(
        tmp_path / "one",
        libraries,
        "import httpx\n"
        + fetch
        + "def b() -> None:\n    fetch(httpx.Client())\n"
        + "def c() -> None:\n    fetch(httpx.Client(timeout=3))\n",
    ) == [("GET", "a.example", "/x", "app/main#fetch", "resolved", None)]


_SEND = "def send(s) -> None:\n    s.get('https://a.example/x')\n"


def test_two_known_owners_give_one_row_each(tmp_path, libraries, monkeypatch):
    """B1 (design 2026-12-03 §4b): two callers hand `send` two known clients, a closed set, so
    each catalog reads the call on its own owner ("enumerable is exact"; ruling R16: each
    caller is its own path, so `resolved`). The two rows have one wire identity (protocol,
    verb, path, caller, peer), so the table keeps one: both catalogs are seen minting theirs."""
    minted: list[tuple[str, str]] = []
    derive = DuckDbWorkspace.derive

    def recording(self, name, **kwargs):
        if name == "call_endpoints":
            minted.extend((row["catalog_id"], row["resolution"]) for row in kwargs["rows"])
        return derive(self, name, **kwargs)

    monkeypatch.setattr(DuckDbWorkspace, "derive", recording)
    assert _outbound(
        tmp_path,
        libraries,
        "import httpx\nimport requests\n"
        + _SEND
        + "def a() -> None:\n    send(requests.Session())\n"
        + "def b() -> None:\n    send(httpx.Client())\n",
    ) == [("GET", "a.example", "/x", "app/main#send", "resolved", None)]
    assert sorted(minted) == [("httpx", "resolved"), ("requests", "resolved")]


def test_a_known_owner_beside_an_open_path_is_partial(tmp_path, libraries):
    """B1: a third caller hands on a parameter no code fills (`c` has no caller), so one path
    names no owner: the rows of the known owners stay, `partial`."""
    assert _outbound(
        tmp_path,
        libraries,
        "import httpx\nimport requests\n"
        + _SEND
        + "def a() -> None:\n    send(requests.Session())\n"
        + "def b() -> None:\n    send(httpx.Client())\n"
        + "def c(x) -> None:\n    send(x)\n",
    ) == [("GET", "a.example", "/x", "app/main#send", "partial", None)]


def test_two_owners_one_catalog_give_one_row_partial_only_where_a_path_is_open(tmp_path, libraries):
    """Review Focus 5: owners `requests.Session` and a module class with a `get` method. One
    `requests` row and no row for the module class; `partial` only where a path is open."""
    api = "class Api:\n    def get(self, url: str) -> None: ...\n"
    callers = "def a() -> None:\n    send(requests.Session())\ndef b() -> None:\n    send(Api())\n"
    assert _outbound(
        tmp_path / "closed", libraries, "import requests\n" + api + _SEND + callers
    ) == [("GET", "a.example", "/x", "app/main#send", "resolved", None)]
    assert _outbound(
        tmp_path / "open",
        libraries,
        "import requests\n" + api + _SEND + callers + "def c(x) -> None:\n    send(x)\n",
    ) == [("GET", "a.example", "/x", "app/main#send", "partial", None)]


_API_AND_SESSION = "import requests\nclass Api:\n    def get(self, url: str) -> None: ...\n"
_GO = "    def go(self) -> None:\n        self.s.get('https://a.example/x')\n"


def test_two_owners_on_one_path_through_a_branch_give_a_narrowed_row(tmp_path, libraries):
    """Ruling R16: `self.s` is a `requests.Session` or an `Api`, chosen by a flag on ONE path
    the walk does not split. The call runs one of them, not known which: the row is
    `narrowed`, never `resolved` (where `flag` is false no request is sent)."""
    assert _outbound(
        tmp_path,
        libraries,
        _API_AND_SESSION
        + "class C:\n    def __init__(self, flag: bool) -> None:\n"
        + "        if flag:\n            self.s = requests.Session()\n"
        + "        else:\n            self.s = Api()\n"
        + _GO
        + "def main(flag: bool) -> None:\n    C(flag).go()\n",
    ) == [("GET", "a.example", "/x", "app/main/C#go", "narrowed", None)]


def test_two_owners_written_by_two_methods_of_one_object_give_a_narrowed_row(tmp_path, libraries):
    """Ruling R16: `__init__` writes a `requests.Session`, `reset` an `Api`; one object's read
    may see either write, on one path: `narrowed`."""
    assert _outbound(
        tmp_path,
        libraries,
        _API_AND_SESSION
        + "class C:\n    def __init__(self) -> None:\n        self.s = requests.Session()\n"
        + "    def reset(self) -> None:\n        self.s = Api()\n"
        + _GO
        + "def main() -> None:\n    c = C()\n    c.reset()\n    c.go()\n",
    ) == [("GET", "a.example", "/x", "app/main/C#go", "narrowed", None)]


# --- The catalog words ------------------------------------------------------------------------


def _catalog(tmp_path: Path, name: str, text: str) -> Path:
    directory = tmp_path / "catalogs"
    directory.mkdir()
    for shipped in catalogs_dir().iterdir():
        if shipped.is_dir():
            (directory / shipped.name).symlink_to(shipped)
    (directory / name).write_text(text, encoding="utf-8")
    return directory


_HEAD = (
    "id: probe\nstyle: single_call\nprotocol: http\ndirection: outbound\n"
    "detect: { coordinates: [] }\nmatches:\n  owner: httpx._client.Client\n"
)


@pytest.mark.parametrize(
    ("text", "refusal"),
    [
        (
            _HEAD + "  client_base:\n    client_arg: receiver\n    ladder:\n"
            "      - { owner: httpx._client.Client, method: <init>, base_arg: { keyword: base_url } }\n"
            "      - { owner: x.Y, method: build, block_arg: 0 }\n"
            "    join: append_to_base\n"
            "  methods:\n    - { name: get, http_method: GET, url_arg: 0 }\n",
            "one ladder is one shape",
        ),
        (
            _HEAD + "  client_base:\n    client_arg: receiver\n    ladder:\n"
            "      - { owner: httpx._client.Client, method: <init>, base_arg: { keyword: base_url } }\n"
            "    join: fill_authority\n"
            "  methods:\n    - { name: get, http_method: GET, url_arg: 0 }\n",
            "`join` is one of",
        ),
        (
            _HEAD
            + "  methods:\n    - { name: get, url_arg: { arg: 0, keyword: url, case: upper } }\n",
            "`url_arg",
        ),
        (
            _HEAD
            + "  methods:\n    - { name: post, http_method: POST, url_arg: 0, body_arg: [] }\n",
            "a list of argument references",
        ),
        (
            _HEAD + "  methods:\n    - { name: send, channel_arg: [{ keyword: 'not id' }] }\n",
            "a list of argument references",
        ),
        (
            _HEAD + "  methods:\n    - { name: send, channel_arg: [] }\n",
            "a list of argument references",
        ),
        (
            _HEAD + "  methods:\n    - { name: send, url_arg: [0, { keyword: u }] }\n",
            "`url_arg` is one argument",
        ),
    ],
)
def test_a_broken_word_is_refused_naming_the_file(tmp_path, text, refusal):
    catalogs = _catalog(tmp_path, "probe.yml", text)
    """Refused at load, or by the engine before it reads a call site (`_validate_*`)."""
    with pytest.raises(CatalogError, match=refusal):
        (probe,) = [one for one in YamlCatalogSource(catalogs).load() if one.id == "probe"]
        run_engine(single_call.run, DuckDbWorkspace(tmp_path / "ws.duckdb"), probe)


def test_a_session_subclass_publishes_only_the_modules_own_calls(tmp_path, libraries):
    """`class Outgoing(requests.Session)`: `Session`'s bodies are read (a module class extends
    it, fact schema 22), and its own `self.request("GET", url)` inside `Session.get` is the
    library's call, never this module's row (F4 §5.2, `drop_borrowed_endpoints.sql`). The
    module's call is its one row."""
    rows = _outbound(
        tmp_path,
        libraries,
        "import requests\n"
        "class Outgoing(requests.Session):\n    pass\n"
        "def send() -> None:\n"
        "    Outgoing().get('https://a.example/w')\n",
    )

    assert rows == [("GET", "a.example", "/w", "app/main#send", "resolved", None)]


_STUB_CLIENT = (
    "import requests\n"
    "class Base:\n"
    "    def fetch(self):\n"
    "        return requests.get('https://a.example/w')\n"
)


_STUB_FETCH = "sextant-python pypi stubclient 1 stubclient/Base#fetch"


def _stub_client(tmp_path: Path) -> LibraryRoot:
    """A distribution `stubclient` whose class `Base` calls `requests.get` in a method."""
    site = tmp_path / "stub-site"
    (site / "stubclient").mkdir(parents=True)
    (site / "stubclient" / "__init__.py").write_text(_STUB_CLIENT, encoding="utf-8")
    info = site / "stubclient-1.dist-info"
    info.mkdir()
    (info / "METADATA").write_text("Name: stubclient\nVersion: 1\n", encoding="utf-8")
    (info / "RECORD").write_text("stubclient/__init__.py,,\n", encoding="utf-8")
    return LibraryRoot("stubclient", "1", site)


@pytest.mark.parametrize("opted_in", [False, True], ids=["not-opted-in", "opted-in"])
def test_an_opted_in_librarys_outbound_call_is_published(tmp_path, libraries, opted_in: bool):
    """`class Mine(Base)`: the library `Base`'s bodies are read because a module class extends
    it, and its `requests.get(...)` is the library's row, not published (F4 §5.2). Where the
    module opts into the library (`extract_libraries`, D04 §2a) the body is also in the
    library's own document, which the person asked for: the row is published, as an opted-in
    JVM library's is (ruled 2026-11-25, R9; OI-560, OI-543)."""
    stub = _stub_client(tmp_path)
    if opted_in:
        PythonScanner().scan(
            ScanRequest(
                module_id="shop",
                coordinates=stub.coordinate,
                version=stub.version,
                classes_dir=stub.archive,
                out_dir=library_fact_root(tmp_path / "facts", stub.coordinate),
                origin=stub.coordinate,
            )
        )
    rows = _outbound(
        tmp_path,
        (*libraries, stub),
        "from stubclient import Base\nclass Mine(Base):\n    pass\n",
    )

    assert rows == ([("GET", "a.example", "/w", _STUB_FETCH, "resolved", None)] if opted_in else [])


def test_a_field_read_on_self_takes_only_the_writes_made_on_that_object(tmp_path, libraries):
    """Rule 6, "a field is read per object": `self.token_url` in a method is what was written
    on an object that runs that method. An override (`Own`, `Fixed`) runs only on its own
    class's objects, so it takes the value each of them was built with, through any number of
    `super().__init__(...)` calls; the base method runs on the classes that do not override
    it. Before, each of the three methods took all four URLs (Home Assistant's `lyric` and
    `toon` `_token_request`: 8 wrong `resolved` rows each, from other integrations)."""
    rows = _outbound(
        tmp_path,
        libraries,
        "import requests\n"
        "class Base:\n"
        "    def __init__(self, token_url: str) -> None:\n"
        "        self.token_url = token_url\n"
        "    def token_request(self) -> None:\n"
        "        requests.post(self.token_url)\n"
        "class Middle(Base):\n"
        "    def __init__(self, url: str) -> None:\n"
        "        super().__init__(url)\n"
        "class Own(Middle):\n"
        "    def token_request(self) -> None:\n"
        "        requests.post(self.token_url)\n"
        "class Fixed(Base):\n"
        "    def __init__(self) -> None:\n"
        "        super().__init__(token_url='https://fixed.example/token')\n"
        "    def token_request(self) -> None:\n"
        "        requests.post(self.token_url)\n"
        "def build() -> list[Base]:\n"
        "    return [\n"
        "        Own('https://own.example/token'),\n"
        "        Middle('https://middle.example/token'),\n"
        "        Base('https://base.example/token'),\n"
        "        Fixed(),\n"
        "    ]\n",
    )

    assert rows == [
        ("POST", "base.example", "/token", "app/main/Base#token_request", "resolved", None),
        ("POST", "fixed.example", "/token", "app/main/Fixed#token_request", "resolved", None),
        ("POST", "middle.example", "/token", "app/main/Base#token_request", "resolved", None),
        ("POST", "own.example", "/token", "app/main/Own#token_request", "resolved", None),
    ]


@pytest.mark.parametrize(
    ("write", "nested", "path"),
    [
        pytest.param("f'{token_url}'", False, "/token", id="a-template-of-the-parameter"),
        pytest.param("token_url + '/x'", False, "/token/x", id="a-concat-of-the-parameter"),
        pytest.param("token_url", True, "/token", id="read-in-a-nested-function"),
    ],
)
def test_a_field_read_on_self_takes_only_its_objects_writes_whatever_the_write_and_reader(
    tmp_path, libraries, write: str, nested: bool, path: str
):
    """The same rule where the constructor writes a value BUILT from its parameter (a template,
    a concat: the write is the expression, not the parameter) and where the read is in a
    function nested in the method (its `self` is the method's own object, closed over). Before,
    `A`'s reader took `B`'s URL too, `resolved`."""
    reader = (
        "        def inner() -> None:\n            requests.post(self.token_url)\n        inner()\n"
        if nested
        else "        requests.post(self.token_url)\n"
    )
    rows = _outbound(
        tmp_path,
        libraries,
        "import requests\n"
        "class Base:\n"
        "    def __init__(self, token_url: str) -> None:\n"
        f"        self.token_url = {write}\n"
        "class A(Base):\n"
        "    def __init__(self) -> None:\n"
        "        super().__init__('https://a.example/token')\n"
        "    def token_request(self) -> None:\n" + reader + "class B(Base):\n"
        "    def __init__(self) -> None:\n"
        "        super().__init__('https://b.example/token')\n"
        "    def token_request(self) -> None:\n"
        "        requests.post(self.token_url)\n"
        "def build() -> list[Base]:\n"
        "    return [A(), B()]\n",
    )

    a_reader = "app/main/A#token_request" + ("$inner" if nested else "")
    assert [
        (peer, row_path, caller, resolution) for _, peer, row_path, caller, resolution, _ in rows
    ] == [
        ("a.example", path, a_reader, "resolved"),
        ("b.example", path, "app/main/B#token_request", "resolved"),
    ]


def test_a_field_read_in_a_constructor_is_read_on_every_subclass_that_calls_it(tmp_path, libraries):
    """A constructor runs on each subclass's objects through `super().__init__(...)`, even
    where the subclass writes its own `__init__`: its read of `self.url` takes both values."""
    rows = _outbound(
        tmp_path,
        libraries,
        "import requests\n"
        "class Base:\n"
        "    def __init__(self, url: str) -> None:\n"
        "        self.url = url\n"
        "        requests.get(self.url)\n"
        "class Sub(Base):\n"
        "    def __init__(self) -> None:\n"
        "        super().__init__('https://sub.example/x')\n"
        "def build() -> list[Base]:\n"
        "    return [Base('https://base.example/x'), Sub()]\n",
    )

    assert [(peer, resolution) for _, peer, _, _, resolution, _ in rows] == [
        ("base.example", "resolved"),
        ("sub.example", "resolved"),
    ]


_CLASS_URL = (
    "import requests\n"
    "class Base:\n"
    "    url = 'https://base.example/x'\n"
    "    def go(self) -> None:\n"
    "        requests.get(self.url)\n"
)


@pytest.mark.parametrize(
    ("program", "expected"),
    [
        pytest.param("", [("base.example", "app/main/Base#go")], id="base-only"),
        pytest.param(
            "class B(Base):\n"
            "    url = 'https://b.example/x'\n"
            "    def go(self) -> None:\n"
            "        requests.get(self.url)\n",
            [("b.example", "app/main/B#go"), ("base.example", "app/main/Base#go")],
            id="subclass-overrides-the-attribute-and-the-method",
        ),
        pytest.param(
            "class B(Base):\n    url = 'https://b.example/x'\n",
            [("b.example", "app/main/Base#go"), ("base.example", "app/main/Base#go")],
            id="subclass-overrides-the-attribute-only",
        ),
        pytest.param(
            "class B(Base):\n"
            "    url = 'https://b.example/x'\n"
            "    def go(self) -> None:\n"
            "        requests.get(self.url)\n"
            "class C(B):\n    pass\n"
            "class D(Base):\n    pass\n",
            [("b.example", "app/main/B#go"), ("base.example", "app/main/Base#go")],
            id="subclasses-that-inherit-the-value",
        ),
        pytest.param(
            "    def __init__(self, url: str) -> None:\n"
            "        self.url = url\n"
            "def make() -> Base:\n"
            "    return Base('https://own.example/x')\n",
            [("own.example", "app/main/Base#go")],
            id="an-instance-write-in-init-shadows-it",
        ),
    ],
)
def test_a_class_attribute_read_on_self_is_the_one_its_objects_class_looks_up(
    tmp_path, libraries, program: str, expected: list[tuple[str, str]]
):
    """`self.url` where class bodies write `url` (ruled 2026-12-03): an object reads the first
    class in its own class's lookup order that writes it, so a method gives one row per class
    that runs it, each with that class's value, never another class's: `Base#go` on a `Base`
    or a `D` is `base.example`, `B#go` on a `B` or a `C` is `b.example`. A constructor that
    writes `self.url` under no test shadows every class attribute. Before, every method took
    every class's value."""
    rows = _outbound(tmp_path, libraries, _CLASS_URL + program)

    assert [(peer, caller) for _, peer, _, caller, resolution, _ in rows] == expected
    assert {resolution for *_, resolution, _ in rows} == {"resolved"}


@pytest.mark.parametrize(
    ("program", "expected"),
    [
        pytest.param(
            "",
            [
                ("GET", "a.example", "/p", "app/main/Base#go"),
                ("POST", "b.example", "/q", "app/main/Base#go"),
            ],
            id="two-classes",
        ),
        pytest.param(
            "class C(B):\n    verb = 'PUT'\nclass D(Base):\n    url = 'https://d.example/r'\n",
            [
                ("GET", "a.example", "/p", "app/main/Base#go"),
                ("GET", "d.example", "/r", "app/main/Base#go"),
                ("POST", "b.example", "/q", "app/main/Base#go"),
                ("PUT", "b.example", "/q", "app/main/Base#go"),
            ],
            id="four-classes-each-with-its-own-pair",
        ),
    ],
)
def test_two_class_attributes_read_in_one_call_are_read_on_one_object(
    tmp_path, libraries, program: str, expected: list[tuple[str, str, str, str]]
):
    """Rule 1, "the unit is the path, never the cross product" (ruled 2026-12-03): `self.verb`
    and `self.url` in one call are read on ONE object, so each row takes both values from the
    class that object is: `GET a/p` on a `Base`, `POST b/q` on a `B`. Before, the two reads
    were narrowed apart and paired across classes: `GET b/q` and `POST a/p`, both `resolved`,
    were calls no object makes."""
    rows = _outbound(
        tmp_path,
        libraries,
        "import requests\n"
        "class Base:\n"
        "    verb = 'GET'\n"
        "    url = 'https://a.example/p'\n"
        "    def go(self) -> None:\n"
        "        requests.request(self.verb, self.url)\n"
        "class B(Base):\n"
        "    verb = 'POST'\n"
        "    url = 'https://b.example/q'\n" + program,
    )

    assert [(method, peer, path, caller) for method, peer, path, caller, _, _ in rows] == expected
    assert {resolution for *_, resolution, _ in rows} == {"resolved"}


def test_a_field_of_an_object_no_read_call_builds_is_from_outside_and_keeps_the_row(
    tmp_path, libraries
):
    """redash's Tinybird runner: `self.configuration` is written by the base constructor, whose
    only callers the walk reads are OTHER runners' `super().__init__(...)`; a Tinybird is built
    by a class held in a registry and called. None of those writes is this object's, so the
    read is `external` (OI-222's answer), never nothing: `timeout=self.configuration.get(...)`
    answering nothing dropped the whole call, and the true `<host>/v0/sql` row with it."""
    rows = _outbound(
        tmp_path,
        libraries,
        "import requests\n"
        "class BaseQueryRunner:\n"
        "    def __init__(self, configuration):\n"
        "        self.configuration = configuration\n"
        "class Other(BaseQueryRunner):\n"
        "    def __init__(self, configuration):\n"
        "        super().__init__(configuration)\n"
        "class Tinybird(BaseQueryRunner):\n"
        "    SQL_ENDPOINT = '/v0/sql'\n"
        "    def _send_query(self, data):\n"
        "        return self._get(self.SQL_ENDPOINT, params={'q': data})\n"
        "    def _get(self, endpoint, params=None):\n"
        "        url = f\"{self.configuration.get('url', 'https://api.tinybird.co')}{endpoint}\"\n"
        "        return requests.get(\n"
        "            url, timeout=self.configuration.get('timeout', 30), params=params\n"
        "        )\n"
        "runners = {}\n"
        "def register(cls):\n"
        "    runners[cls.__name__] = cls\n"
        "register(Tinybird)\n"
        "def get_query_runner(kind, configuration):\n"
        "    return runners[kind](configuration)\n",
    )

    assert rows == [("GET", None, "<host>/v0/sql", "app/main/Tinybird#_get", "partial", None)]


def test_a_field_only_another_class_writes_has_no_writer_on_this_object(tmp_path, libraries):
    """`Base#fetch` runs on a `Base` and an `A`, never on a `B` (which overrides it), and only
    `B.__init__` writes `timeout`. On `Base#fetch`'s objects nothing writes it: `no_writer`,
    never `B`'s value and never nothing, which dropped the call's address read through
    `endpoint` with it."""
    rows = _outbound(
        tmp_path,
        libraries,
        "import requests\n"
        "class Base:\n"
        "    def go(self) -> None:\n"
        "        self.fetch('/x')\n"
        "    def fetch(self, endpoint: str) -> None:\n"
        "        requests.get(f'https://base.example{endpoint}', timeout=self.timeout)\n"
        "class A(Base):\n"
        "    pass\n"
        "class B(Base):\n"
        "    def __init__(self) -> None:\n"
        "        self.timeout = 5\n"
        "    def fetch(self, endpoint: str) -> None:\n"
        "        requests.get(f'https://b.example{endpoint}', timeout=self.timeout)\n",
    )

    assert [(peer, path, caller) for _, peer, path, caller, _, _ in rows] == [
        ("b.example", "/x", "app/main/B#fetch"),
        ("base.example", "/x", "app/main/Base#fetch"),
    ]


def test_a_class_body_value_is_read_on_an_inheriting_class(tmp_path, libraries):
    """`c = C()` with `class C(B)`, `url` written in `B`'s body: `c.url` is `C#url.` (the
    receiver's class, R12), and its value is the one `B`'s body writes."""
    rows = _outbound(
        tmp_path,
        libraries,
        "import requests\n"
        "class B:\n    url = 'https://b.example/q'\n"
        "class C(B):\n    pass\n"
        "def go() -> None:\n    c = C()\n    requests.get(c.url)\n",
    )
    assert [(peer, resolution) for _, peer, _, _, resolution, _ in rows] == [
        ("b.example", "resolved")
    ]


@pytest.mark.parametrize(
    "handed",
    [
        "def setup():\n    Base().go(Hub())\n    l = Left()\n    atexit.register(l.go, None)\n",
        "def setup(l: Left):\n    Base().go(Hub())\n    atexit.register(l.go, None)\n",
        "l = Left()\natexit.register(l.go, None)\ndef setup():\n    Base().go(Hub())\n",
    ],
    ids=["local", "parameter", "module-name"],
)
def test_an_inherited_method_handed_to_a_library_escapes(tmp_path, libraries, handed):
    """`l.go` with `l` a `Left` that only inherits `go` from `Base` is `Base.go` handed to a
    library, which runs it with a value the module does not show (R12): the member is found in
    `Left`'s lookup order, so `Base.go`'s receiver is not read."""
    rows = _outbound(
        tmp_path,
        libraries,
        "import atexit\n"
        + _UNTYPED_HUB
        + "class Base:\n    def go(self, hub):\n        Svc(hub).fetch()\n"
        + "class Left(Base):\n    pass\n"
        + handed,
    )
    assert _FETCHED[0] not in rows


# --- A test in `a or b`, `x if c else y` (design 2026-12-03 §4c.1, A9) ------------------------

_SEND_OR = "import os\nimport requests\ndef send(o=None) -> None:\n    requests.get(o or 'https://d.example/p')\n"


def test_or_with_a_none_caller_gives_the_default(tmp_path, libraries):
    """`o or D` with `send()` leaving `o` at `None`: `None` is false (the language's truth,
    ruling R2), so on that caller's path the value is the default, exactly."""
    rows = _outbound(tmp_path, libraries, _SEND_OR + "def main() -> None:\n    send()\n")
    assert [row[:5] for row in rows] == [("GET", "d.example", "/p", "app/main#send", "resolved")]


def test_or_with_a_literal_caller_gives_the_literal(tmp_path, libraries):
    """A caller passing a written address makes `o` true on its path: the address is `o`'s,
    and the default is not read on that path."""
    rows = _outbound(
        tmp_path,
        libraries,
        _SEND_OR + "def main() -> None:\n    send('https://x.example/q')\n",
    )
    assert [row[:5] for row in rows] == [("GET", "x.example", "/q", "app/main#send", "resolved")]


def test_an_undecided_or_keeps_both_arms(tmp_path, libraries):
    """Review Focus 1: `o` is what an environment read gives, a test no rule decides. Both arms
    stay, each on its own path, never one dropped; each is one of two values, so `narrowed`
    (ruling R17; an outbound row has no condition to state the test)."""
    rows = _outbound(
        tmp_path,
        libraries,
        _SEND_OR + "def main() -> None:\n    send(os.environ.get('U'))\n",
    )
    assert [row[:5] for row in rows] == [
        ("GET", "d.example", "/p", "app/main#send", "narrowed"),
        ("GET", None, "${U}", "app/main#send", "narrowed"),
    ]


def test_ifexp_literal_arms_under_an_undecided_test_give_one_row_each(tmp_path, libraries):
    """`A if c else B` with `c` a parameter no caller fixes: each arm is its own path, one of
    two values, `narrowed` (ruling R17)."""
    rows = _outbound(
        tmp_path,
        libraries,
        "import requests\n"
        "def send(c) -> None:\n"
        "    url = 'https://a.example/p' if c else 'https://b.example/q'\n"
        "    requests.get(url)\n"
        "def main(c) -> None:\n    send(c)\n",
    )
    assert [row[:5] for row in rows] == [
        ("GET", "a.example", "/p", "app/main#send", "narrowed"),
        ("GET", "b.example", "/q", "app/main#send", "narrowed"),
    ]


def test_a_field_or_reads_per_arm(tmp_path, libraries):
    """`self.url = u or D` in the constructor, read in another method: `C()` leaves `u` at
    `None`, so that object's value is the default; `C('https://e.example/q')` gives its own
    address and not the default."""
    rows = _outbound(
        tmp_path,
        libraries,
        "import requests\n"
        "D = 'https://d.example/p'\n"
        "class C:\n"
        "    def __init__(self, u=None) -> None:\n"
        "        self.url = u or D\n"
        "    def go(self) -> None:\n"
        "        requests.get(self.url)\n"
        "def main() -> None:\n"
        "    C().go()\n"
        "    C('https://e.example/q').go()\n",
    )
    assert [row[:5] for row in rows] == [
        ("GET", "d.example", "/p", "app/main/C#go", "resolved"),
        ("GET", "e.example", "/q", "app/main/C#go", "resolved"),
    ]


def test_a_default_beside_a_value_not_read_keeps_both_rows(tmp_path, libraries):
    """Home Assistant `freedns`: `if url is None: url = UPDATE_URL`, `url` from configuration
    the walk does not read. The default is one row, `narrowed` (the test is not decided, R17);
    the configured address is a path of its own, the row with no path, never dropped."""
    rows = _outbound(
        tmp_path,
        libraries,
        "import requests\n"
        "D = 'https://d.example/p'\n"
        "def send(url) -> None:\n"
        "    if url is None:\n"
        "        url = D\n"
        "    requests.get(url)\n"
        "def main(conf: dict) -> None:\n"
        "    send(conf.get('url'))\n",
    )
    assert [row[:5] for row in rows] == [
        ("GET", "d.example", "/p", "app/main#send", "narrowed"),
        ("GET", None, None, "app/main#send", "unresolved"),
    ]


def test_two_values_one_test_chooses_are_read_on_one_arm(tmp_path, libraries):
    """Tecken `GCSStorage.exists`: `method` and `url` are both set in each arm of one `if`.
    Each row takes both from one arm (rule 1): `GET .../storage/v1/b/{bucket}` and `HEAD
    .../{bucket}`, never `GET .../{bucket}` or `HEAD .../storage/v1/b/{bucket}`."""
    rows = _outbound(
        tmp_path,
        libraries,
        "import requests\n"
        "def exists(endpoint: str, bucket: str) -> None:\n"
        "    if endpoint.startswith('http://emu'):\n"
        "        method = 'GET'\n"
        "        url = f'https://g.example/storage/v1/b/{bucket}'\n"
        "    else:\n"
        "        method = 'HEAD'\n"
        "        url = f'https://g.example/{bucket}'\n"
        "    requests.request(method, url)\n",
    )
    assert [row[:3] for row in rows] == [
        ("GET", "g.example", "/storage/v1/b/{bucket}"),
        ("HEAD", "g.example", "/{bucket}"),
    ]


def test_a_name_written_in_each_arm_of_a_test_not_decided_is_narrowed(tmp_path, libraries):
    """Home Assistant `script/languages.py`: `tag = sys.argv[1] if len(sys.argv) > 1 else
    'dev'` writes the module name once per arm. The test is not decided, so the `dev` address
    is one of two values: `narrowed` (ruling R17); the other arm's address is not read."""
    rows = _outbound(
        tmp_path,
        libraries,
        "import sys\nimport requests\n"
        "tag = sys.argv[1] if len(sys.argv) > 1 else 'dev'\n"
        "requests.get(f'https://r.example/{tag}/x')\n",
    )
    assert [row[1:5:] for row in rows] == [
        ("r.example", "/dev/x", "app/main#<clinit>", "narrowed"),
        ("r.example", "/{}/x", "app/main#<clinit>", "partial"),
    ]


def test_a_field_or_under_a_test_not_decided_gives_two_narrowed_rows(tmp_path, libraries):
    """`self.url = u or D` with `u` an environment read: both writes are one of two values
    (ruling R17), the read's and the default's."""
    rows = _outbound(
        tmp_path,
        libraries,
        "import os\nimport requests\n"
        "D = 'https://d.example/p'\n"
        "class C:\n"
        "    def __init__(self, u=None) -> None:\n"
        "        self.url = u or D\n"
        "    def go(self) -> None:\n"
        "        requests.get(self.url)\n"
        "def main() -> None:\n"
        "    C(os.environ.get('U')).go()\n",
    )
    assert [row[1:5] for row in rows] == [
        ("d.example", "/p", "app/main/C#go", "narrowed"),
        (None, "${U}", "app/main/C#go", "narrowed"),
    ]


_PLAIN_THEN_UNDER_A_TEST = (
    "import os\nimport requests\n"
    "API = 'https://prod.example/p'\n"
    "if {test}:\n"
    "    API = 'https://dev.example/p'\n"
    "def go() -> None:\n    requests.get(API)\n"
)


def test_a_plain_write_beside_a_write_under_a_test_not_decided_is_narrowed(tmp_path, libraries):
    """Ruling R17: `API = prod`, then `if os.environ.get('DEV'): API = dev`. Each value is read
    where the test goes its way (the plain write where it is false), the test not decided:
    each is one of two values, `narrowed`."""
    rows = _outbound(
        tmp_path, libraries, _PLAIN_THEN_UNDER_A_TEST.format(test="os.environ.get('DEV')")
    )
    assert [row[1:5] for row in rows] == [
        ("dev.example", "/p", "app/main#go", "narrowed"),
        ("prod.example", "/p", "app/main#go", "narrowed"),
    ]


def test_a_plain_write_beside_a_write_under_a_test_decided_is_resolved(tmp_path, libraries):
    """The same with a test the code fixes (`DEV = False`): decided, so the plain write is the
    one value, `resolved` (ruling R2)."""
    rows = _outbound(
        tmp_path,
        libraries,
        "DEV = False\n" + _PLAIN_THEN_UNDER_A_TEST.format(test="DEV"),
    )
    assert [row[1:5] for row in rows] == [("prod.example", "/p", "app/main#go", "resolved")]


def test_a_class_attribute_beside_a_constructor_write_under_a_test_is_narrowed(tmp_path, libraries):
    """Ruling R17: `url = B` in the class body, `if a: self.url = A` in the constructor, `a`
    not decided: the object holds `A` or `B`, each one of two values, `narrowed` (the owner
    form is R18 (c))."""
    rows = _outbound(
        tmp_path,
        libraries,
        "import requests\n"
        "class C:\n"
        "    url = 'https://b.example/q'\n"
        "    def __init__(self, a) -> None:\n"
        "        if a:\n"
        "            self.url = 'https://a.example/p'\n"
        "    def go(self) -> None:\n"
        "        requests.get(self.url)\n"
        "def main(a) -> None:\n    C(a).go()\n",
    )
    assert [row[1:5] for row in rows] == [
        ("a.example", "/p", "app/main/C#go", "narrowed"),
        ("b.example", "/q", "app/main/C#go", "narrowed"),
    ]


_OVERRIDE = {
    "constructor": (
        "class C:\n"
        "    def __init__(self, url=None) -> None:\n"
        "        self.url = 'https://default.example/p'\n"
        "        if url:\n"
        "            self.url = url\n"
    ),
    "class-attribute": (
        "class C:\n"
        "    url = 'https://default.example/p'\n"
        "    def __init__(self, url=None) -> None:\n"
        "        if url:\n"
        "            self.url = url\n"
    ),
}


@pytest.mark.parametrize("held", list(_OVERRIDE))
def test_an_optional_override_parameter_not_decided_gives_two_narrowed_rows(
    tmp_path, libraries, held
):
    """Ruling R17, a parameter form: a default, then `if url: self.url = url`, called with an
    environment read. The test is not decided: the default and the read are each one of two
    values, `narrowed` (the default is read where `url` is false, `_replaced`)."""
    rows = _outbound(
        tmp_path,
        libraries,
        "import os\nimport requests\n"
        + _OVERRIDE[held]
        + "    def go(self) -> None:\n        requests.get(self.url)\n"
        + "def main() -> None:\n    C(os.environ.get('U')).go()\n",
    )
    assert [row[1:5] for row in rows] == [
        ("default.example", "/p", "app/main/C#go", "narrowed"),
        (None, "${U}", "app/main/C#go", "narrowed"),
    ]


@pytest.mark.parametrize("test", ["url", "url is not None"])
def test_an_object_reads_the_class_attribute_its_own_class_writes(tmp_path, libraries, test: str):
    """`D()` gives no `url`, so its constructor writes none: the object holds `D`'s class
    attribute, never the one of the parent `C`."""
    rows = _outbound(
        tmp_path,
        libraries,
        "import requests\n"
        "class C:\n"
        "    url = 'https://default.example/p'\n"
        "    def __init__(self, url=None) -> None:\n"
        f"        if {test}:\n"
        "            self.url = url\n"
        "    def go(self) -> None:\n        requests.get(self.url)\n"
        "class D(C):\n    url = 'https://own.example/p'\n"
        "def main() -> None:\n    C('https://given.example/p').go()\n    D().go()\n",
    )
    assert [(row[1], row[2], row[4]) for row in rows] == [
        ("given.example", "/p", "resolved"),
        ("own.example", "/p", "resolved"),
    ]


@pytest.mark.parametrize(
    "changed", ["self.changed(self.url)", "changed(self.url)", "self.changed(url)"]
)
def test_an_attribute_written_again_from_its_own_value_keeps_the_new_one(
    tmp_path, libraries, changed: str
):
    """`self.url = self.changed(self.url)`: the value read inside is the one written before."""
    rows = _outbound(
        tmp_path,
        libraries,
        "import requests\n"
        "def changed(u):\n    return u + '/c'\n"
        "class C:\n"
        "    def __init__(self, url) -> None:\n"
        "        self.url = url\n"
        f"        self.url = {changed}\n"
        "    def changed(self, u):\n        return u + '/c'\n"
        "    def go(self) -> None:\n        requests.get(self.url)\n"
        "def main() -> None:\n    C('https://a.example').go()\n",
    )
    assert ("a.example", "/c", "resolved") in [(row[1], row[2], row[4]) for row in rows]


def test_a_plain_parameter_write_beside_a_write_under_a_test_is_narrowed(tmp_path, libraries):
    """Ruling R17, the reverse: `self.url = base` (a plain parameter write) and `if debug:
    self.url = LOCAL`, `debug` not decided: both are one of two values."""
    rows = _outbound(
        tmp_path,
        libraries,
        "import requests\n"
        "class C:\n"
        "    def __init__(self, base, debug) -> None:\n"
        "        self.url = base\n"
        "        if debug:\n"
        "            self.url = 'http://localhost/p'\n"
        "    def go(self) -> None:\n        requests.get(self.url)\n"
        "def main(d) -> None:\n    C('https://prod.example/p', d).go()\n",
    )
    assert [row[1:5] for row in rows] == [
        ("localhost", "/p", "app/main/C#go", "narrowed"),
        ("prod.example", "/p", "app/main/C#go", "narrowed"),
    ]


def test_a_plain_write_replaced_under_a_test_decided_true_gives_no_row(tmp_path, libraries):
    """Ruling R22: `DEV = True`, `API = prod`, `if DEV: API = dev`. The test is decided true,
    so the plain write is replaced on every path: only `dev`, `resolved`."""
    rows = _outbound(
        tmp_path, libraries, "DEV = True\n" + _PLAIN_THEN_UNDER_A_TEST.format(test="DEV")
    )
    assert [row[1:5] for row in rows] == [("dev.example", "/p", "app/main#go", "resolved")]


def test_a_plain_write_beside_a_write_under_a_nested_test_is_narrowed(tmp_path, libraries):
    """`API = a`, `if X: if Y: API = b`, neither decided: `a` is read where `X` or `Y` is
    false (no list of tests names that), and both are one of two values, `narrowed`."""
    rows = _outbound(
        tmp_path,
        libraries,
        "import os\nimport requests\n"
        "API = 'https://a.example/p'\n"
        "if os.environ.get('X'):\n"
        "    if os.environ.get('Y'):\n"
        "        API = 'https://b.example/p'\n"
        "def go() -> None:\n    requests.get(API)\n",
    )
    assert [row[1:5] for row in rows] == [
        ("a.example", "/p", "app/main#go", "narrowed"),
        ("b.example", "/p", "app/main#go", "narrowed"),
    ]
