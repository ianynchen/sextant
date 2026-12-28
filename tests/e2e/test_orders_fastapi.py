"""`fixtures/orders-fastapi` against FastAPI itself.

The expected routes below are written by hand from the fixture's source, then checked against
what FastAPI prints for it (`fastapi_oracle.py`, run in the fixture's own environment). This
pins the fixture to FastAPI, not to Sextant: the tests below compare Sextant's answers to the
same oracle output (plan 2026-11-08-python-fastapi-inbound Task 10). FastAPI is right where the
two differ.
"""

import json
import subprocess
from pathlib import Path

import pytest
from click.testing import CliRunner

from fixture_build import FIXTURES
from reason_guard import outside_the_list, stored_reason_tables, stored_reasons_outside_the_list
from sextant.application.resolve.passes.resolved_peers import resolved_peers
from sextant.application.resolve.rules.config import scope_config_models, with_config_model
from sextant.cli.app import cli
from sextant.ingress.catalogs.yaml_source import YamlCatalogSource
from sextant.resources import catalogs_dir
from sextant.storage.duckdb.workspace import DuckDbWorkspace

ORACLE = Path(__file__).with_name("fastapi_oracle.py")
ROOT = FIXTURES / "orders-fastapi"

AUDIT = ("header", "x-audit-user", True)
REQUEST_ID = ("header", "x-request-id", True)

# (methods, path) -> (endpoint, response model, request parameters, body parameter names).
# A parameter is (kind, wire name, required). Every route reached through `orders.router`
# carries `audit` (its constructor's dependencies); the admin routes carry it from the include.
EXPECTED: dict[
    tuple[tuple[str, ...], str], tuple[str, str | None, set[tuple[str, str, bool]], list[str]]
] = {
    (("GET",), "/health"): ("health", "dict[str, str]", {REQUEST_ID}, []),
    # Included only under `if settings.support_routes:`; the field's default is True, so FastAPI
    # run with it serves the route. Sextant publishes it "not evaluated" (OI-368).
    (("GET",), "/support/ping"): ("ping", "dict[str, str]", {REQUEST_ID}, []),
    (("GET",), "/api/v1/orders/{order_id}"): (
        "get",
        "OrderOut",
        {
            AUDIT,
            ("path", "order_id", True),
            ("query", "verbose", False),
            ("query", "search", False),
            ("header", "x-trace-id", False),
            ("header", "x-api-key", True),
            ("cookie", "session_id", True),
        },
        [],
    ),
    (("POST",), "/api/v1/orders"): ("create", "OrderOut", {AUDIT}, ["body"]),
    (("POST", "PUT"), "/api/v1/orders/{order_id}/cancel"): (
        "cancel",
        "dict[str, str]",
        {AUDIT, ("path", "order_id", True)},
        [],
    ),
    (("GET",), "/api/v1/orders/export"): ("export", "list[str]", {AUDIT}, []),
    (("GET",), "/api/v1/orders/v2/stats"): ("stats", "dict[str, int]", {AUDIT}, []),
    (("GET",), "/api/v1/orders/raw"): ("raw", None, {AUDIT}, []),
    (("GET",), "/api/v1/orders/a"): ("either", "dict[str, str]", {AUDIT}, []),
    (("GET",), "/api/v1/orders/b"): ("either", "dict[str, str]", {AUDIT}, []),
    (("GET",), "/api/v1/orders/paged"): (
        "paged",
        "dict[str, int]",
        {AUDIT, ("query", "limit", False), ("query", "offset", False)},
        [],
    ),
    (("GET",), "/api/v1/admin/users"): ("users", "list[str]", {AUDIT}, []),
    (("DELETE",), "/api/v1/admin/orders/{order_id}"): (
        "purge",
        None,
        {AUDIT, ("path", "order_id", True)},
        [],
    ),
}


def oracle_routes(python: Path) -> list[dict]:
    """FastAPI's route table for the fixture, from a subprocess under the fixture's interpreter."""
    done = subprocess.run(
        [str(python), str(ORACLE), str(ROOT)], check=True, capture_output=True, text=True
    )
    return json.loads(done.stdout)


def parameters_of(route: dict) -> set[tuple[str, str, bool]]:
    kinds = {"query": "query", "header": "header", "cookie": "cookie", "path_params": "path"}
    return {
        (kind, field["alias"], field["required"])
        for key, kind in kinds.items()
        for field in route[key]
    }


@pytest.fixture(scope="module")
def routes(orders_fastapi_env: Path) -> list[dict]:
    return oracle_routes(orders_fastapi_env)


def test_fastapi_serves_the_fixture_routes(routes: list[dict]) -> None:
    served = {(tuple(r["methods"]), r["path"]): r for r in routes}
    assert len(served) == len(routes), "two routes share a method set and path"
    assert set(served) == set(EXPECTED)
    for key, (endpoint, model, parameters, body) in EXPECTED.items():
        route = served[key]
        assert route["endpoint"] == endpoint, key
        assert route["response_model"] == model, key
        assert parameters_of(route) == parameters, key
        assert route["body"] == body, key


# --- Sextant against the same oracle (plan 2 Task 10) -----------------------------------------
#
# The fixture is analysed once, by the real `module analyze` with the fixture's own environment
# as its libraries, and each answer is compared to FastAPI's (the routes, their parameters and
# recipes) or to pydantic's (the wire names of the two models a route reads and writes).

_PREFIX = "sextant-python pypi orders-fastapi 0.1.0 "
STRING = {"nullable": False, "wire_format": None, "wire_type": "string"}
INTEGER = {"nullable": False, "wire_format": None, "wire_type": "integer"}

# FastAPI's response model, as the oracle prints it, in Sextant's wire grammar: a model class is
# its shape, `dict[str, X]` a map of X, `list[X]` an array of X.
RESPONSES: dict[str | None, dict[str, object] | None] = {
    None: None,
    "OrderOut": {"shape_id": "app/schemas/OrderOut#", "wire_type": "object"},
    "dict[str, str]": {"wire_type": "map", "item": STRING},
    "dict[str, int]": {"wire_type": "map", "item": INTEGER},
    "list[str]": {"wire_type": "array", "item": STRING},
}


def _bare(symbol: object) -> str:
    """A symbol without its package prefix and its signature digest."""
    text = str(symbol).removeprefix(_PREFIX)
    return text.split("(sig_")[0]


def _dotted(symbol: object) -> str:
    """A handler symbol as Python names the callable: `app/deps/Paging#<init>` is
    `app.deps.Paging.__init__`."""
    return _bare(symbol).replace("#<init>", "#__init__").replace("/", ".").replace("#", ".")


def _response(shape: object) -> dict[str, object] | None:
    """The parts of a response descriptor the oracle states: the shape a model names, or the
    wire type and item of a container."""
    if shape is None:
        return None
    described = json.loads(str(shape))
    if described.get("shape_id"):
        return {"shape_id": described["shape_id"], "wire_type": described["wire_type"]}
    return {"wire_type": described["wire_type"], "item": described["item"]}


@pytest.fixture(scope="module")
def workspace(orders_fastapi_env: Path, tmp_path_factory: pytest.TempPathFactory):
    out = tmp_path_factory.mktemp("orders-fastapi")
    result = CliRunner().invoke(cli, ["module", "analyze", str(ROOT), "--workspace", str(out)])
    assert result.exit_code == 0, result.output
    opened = DuckDbWorkspace(out / "workspace.duckdb")
    yield opened
    opened.close()


@pytest.fixture(scope="module")
def models(orders_fastapi_env: Path) -> dict[str, dict]:
    done = subprocess.run(
        [
            str(orders_fastapi_env),
            str(ORACLE),
            str(ROOT),
            "--models",
            "app.schemas:OrderIn,OrderOut",
        ],
        check=True,
        capture_output=True,
        text=True,
    )
    return json.loads(done.stdout)


def _served(routes: list[dict]) -> dict[tuple[str, str], dict]:
    """The oracle's routes, one per (method, path): a route serving two methods is two rows in
    Sextant, as it is two answers on the wire."""
    return {(method, r["path"]): r for r in routes for method in r["methods"]}


def test_sextant_matches_fastapi_on_the_fixture(workspace, routes, models):
    served = _served(routes)
    endpoints = [r for r in workspace.query("endpoints") if r["catalog_id"] == "fastapi"]

    # Routes: method, path, handler and response model, each one resolved.
    assert {
        (r["method"], r["path"]): (
            _dotted(r["handler"]).rsplit(".", 1)[1],
            _response(r["response_shape"]),
        )
        for r in endpoints
    } == {key: (r["endpoint"], RESPONSES[r["response_model"]]) for key, r in served.items()}
    assert len(endpoints) == len(served)
    assert {r["resolution"] for r in endpoints} == {"resolved"}

    # Parameters: a path variable is the path's own `{name}`, every other one an
    # `endpoint_metadata` row of its kind, wire name and requirement.
    metadata = {
        (r["method"], r["path"], r["kind"], r["name"], r["requirement"] == "required")
        for r in workspace.query("endpoint_metadata")
        if r["direction"] == "inbound"
    }
    expected = set()
    for (method, path), route in served.items():
        for kind, name, required in parameters_of(route):
            if kind == "path":
                assert f"{{{name}}}" in path and required, (method, path, name)
            else:
                expected.add((method, path, kind, name, required))
    assert metadata == expected

    # Request body: the route that reads one takes the model its one body parameter names.
    bodies = {(r["method"], r["path"]): r["request_shape"] for r in endpoints}
    for key, route in served.items():
        if route["body"]:
            assert json.loads(bodies[key])["shape_id"] == "app/schemas/OrderIn#", key
        else:
            assert bodies[key] is None, key

    # Shapes: OrderIn as a request reads it, OrderOut as a response writes it, by wire name.
    fields: dict[str, dict[str, bool]] = {}
    for row in workspace.query("shape_fields"):
        fields.setdefault(row["shape_id"], {})[row["wire_name"]] = row["required"]
    for model, direction in (("OrderIn", "input"), ("OrderOut", "output")):
        wire = fields[f"app/schemas/{model}#"]
        assert sorted(wire) == models[model][direction]["properties"], model
        assert (
            sorted(n for n, required in wire.items() if required)
            == (models[model][direction]["required"])
        ), model

    # Recipes: each callable FastAPI runs for a route is a root at the route's address, beside
    # the handler's own root.
    roots: dict[tuple[str, str], set[str]] = {}
    for r in workspace.query("roots"):
        assert r["root_kind"] == "inbound_endpoint", r
        roots.setdefault((r["method"], r["path"]), set()).add(_dotted(r["handler"]))
    assert roots == {
        key: {f"{r['endpoint_module']}.{r['endpoint']}", *r["recipes"]} for key, r in served.items()
    }

    # `orders.create(...)` in `create` binds to the module's `OrderService()` and reaches it.
    sites = {
        r["ordinal"]
        for r in workspace.query("call_sites")
        if _bare(r["caller"]) == "app/orders#create" and r["name"] == "create"
    }
    bound = [
        (r["owner"], r["resolution"])
        for r in workspace.query("bound_receivers")
        if _bare(r["caller"]) == "app/orders#create" and r["ordinal"] in sites
    ]
    assert bound == [("app/services/OrderService#", "resolved")]
    assert "app/services/OrderService#create" in {
        _bare(r["callee"])
        for r in workspace.query("call_edges")
        if _bare(r["caller"]) == "app/orders#create" and r["callee"] is not None
    }


def test_every_reason_on_the_fixture_is_one_word_of_the_general_list(workspace):
    """The one-reason guard (`tests/application/test_one_reason_list.py`) over this fixture's
    tables, with the guard's own functions; `bound_receivers` carries a reason too."""
    assert stored_reasons_outside_the_list(stored_reason_tables(workspace)) == []
    assert (
        outside_the_list(
            workspace.query("bound_receivers"),
            "bound_receivers",
            "reason",
            found=lambda row: row["owner"] is not None,
            detail="detail",
        )
        == []
    )


# Every row Sextant writes for the fixture, table by table. An extra row fails as a missing one
# does: plan 3 extends this list when it adds the fixture's outbound files. Descriptors are the
# exact JSON the `endpoints` columns store.
MAP_OF_STRING = (
    '{"item":{"nullable":false,"wire_format":null,"wire_type":"string"},'
    '"nullable":false,"wire_format":null,"wire_type":"map"}'
)
MAP_OF_INTEGER = (
    '{"item":{"nullable":false,"wire_format":null,"wire_type":"integer"},'
    '"nullable":false,"wire_format":null,"wire_type":"map"}'
)
ARRAY_OF_STRING = (
    '{"item":{"nullable":false,"wire_format":null,"wire_type":"string"},'
    '"nullable":false,"wire_format":null,"wire_type":"array"}'
)
ORDER_IN = (
    '{"nullable":false,"shape_id":"app/schemas/OrderIn#","wire_format":null,"wire_type":"object"}'
)
ORDER_OUT = (
    '{"nullable":false,"shape_id":"app/schemas/OrderOut#","wire_format":null,"wire_type":"object"}'
)
# `response_model=OrderOut` is read as a class argument, the JVM's class-literal descriptor:
# nullable, with an empty format. FastAPI refuses None there; logged as OI_NULLABLE_KEYWORD.
ORDER_OUT_BY_KEYWORD = (
    '{"nullable":true,"shape_id":"app/schemas/OrderOut#","wire_format":"","wire_type":"object"}'
)

PINNED: dict[str, list[tuple[object, ...]]] = {
    # The one route included under a test (`if settings.support_routes:`), a settings field the
    # deployment sets: FastAPI run with the default serves it, and Sextant says it exists "not
    # evaluated" (OI-368), a property condition on the field's key, the default as evidence.
    "endpoint_existence": [
        (
            "GET",
            "/support/ping",
            0,
            "app/main#<clinit>",
            "property",
            (
                '{"holds": true, "keys": ["ORDERS_SUPPORT_ROUTES"], '
                '"reads": ["settings.support_routes"], "test": "settings.support_routes"}'
            ),
            "default",
            "unresolved",
            "unresolved",
            (
                "`ORDERS_SUPPORT_ROUTES` is set by the deployment; this module's `default` "
                "configuration sets nothing, its default is `True`"
            ),
        ),
    ],
    "endpoints": [
        (
            "inbound",
            "DELETE",
            None,
            "/api/v1/admin/orders/{order_id}",
            "app/admin#purge",
            "resolved",
            None,
            None,
        ),
        (
            "inbound",
            "GET",
            None,
            "/api/v1/admin/users",
            "app/admin#users",
            "resolved",
            None,
            ARRAY_OF_STRING,
        ),
        (
            "inbound",
            "GET",
            None,
            "/api/v1/orders/a",
            "app/orders#either",
            "resolved",
            None,
            MAP_OF_STRING,
        ),
        (
            "inbound",
            "GET",
            None,
            "/api/v1/orders/b",
            "app/orders#either",
            "resolved",
            None,
            MAP_OF_STRING,
        ),
        (
            "inbound",
            "GET",
            None,
            "/api/v1/orders/export",
            "app/orders#export",
            "resolved",
            None,
            ARRAY_OF_STRING,
        ),
        (
            "inbound",
            "GET",
            None,
            "/api/v1/orders/paged",
            "app/orders#paged",
            "resolved",
            None,
            MAP_OF_INTEGER,
        ),
        ("inbound", "GET", None, "/api/v1/orders/raw", "app/orders#raw", "resolved", None, None),
        (
            "inbound",
            "GET",
            None,
            "/api/v1/orders/v2/stats",
            "app/orders#stats",
            "resolved",
            None,
            MAP_OF_INTEGER,
        ),
        (
            "inbound",
            "GET",
            None,
            "/api/v1/orders/{order_id}",
            "app/orders#get",
            "resolved",
            None,
            ORDER_OUT_BY_KEYWORD,
        ),
        ("inbound", "GET", None, "/health", "app/main#health", "resolved", None, MAP_OF_STRING),
        (
            "inbound",
            "GET",
            None,
            "/support/ping",
            "app/support#ping",
            "resolved",
            None,
            MAP_OF_STRING,
        ),
        (
            "inbound",
            "POST",
            None,
            "/api/v1/orders",
            "app/orders#create",
            "resolved",
            ORDER_IN,
            ORDER_OUT,
        ),
        (
            "inbound",
            "POST",
            None,
            "/api/v1/orders/{order_id}/cancel",
            "app/orders#cancel",
            "resolved",
            None,
            MAP_OF_STRING,
        ),
        (
            "inbound",
            "PUT",
            None,
            "/api/v1/orders/{order_id}/cancel",
            "app/orders#cancel",
            "resolved",
            None,
            MAP_OF_STRING,
        ),
        # `app/clients.py`, the outbound calls (plan 3 Task 2): `requests` and `httpx`.
        (
            "outbound",
            "GET",
            "inventory.example",
            "/stock/{sku}",
            "app/clients#stock",
            "resolved",
            None,
            None,
        ),
        # `json=order.model_dump(mode="json", by_alias=True)`: the model's shape (plan 3 N4).
        (
            "outbound",
            "PUT",
            "inventory.example",
            "/reservations/{sku}",
            "app/clients#reserve",
            "resolved",
            ORDER_IN,
            None,
        ),
        (
            "outbound",
            "POST",
            "billing.example",
            "/charges",
            "app/clients/Billing#charge",
            "resolved",
            ORDER_IN,
            None,
        ),
        # A `dict` display as the body is not read: the row says so (`unresolved`), the address
        # stays. The same for `ship` and `notify` below.
        (
            "outbound",
            "POST",
            "billing.example",
            "/refunds",
            "app/clients/Billing#refund",
            "unresolved",
            None,
            None,
        ),
        (
            "outbound",
            "POST",
            "shipping.example",
            "/api/shipments",
            "app/clients#ship",
            "unresolved",
            None,
            None,
        ),
        (
            "outbound",
            "GET",
            "shipping.example",
            "/api/carriers",
            "app/clients#carriers",
            "resolved",
            None,
            None,
        ),
        # The verb is a parameter: NULL, the row unresolved (Review Focus 2).
        (
            "outbound",
            None,
            "shipping.example",
            "/api/shipments/{order_id}",
            "app/clients#track",
            "unresolved",
            None,
            None,
        ),
        # A client built per call (`ledger_client()`, no annotation): the binding gives its
        # owner, and the base is the factory's defaulted parameter.
        (
            "outbound",
            "DELETE",
            "ledger.example",
            "/v2/entries/{order_id}",
            "app/clients#record",
            "resolved",
            None,
            None,
        ),
        # A client a `with` statement opens: `__enter__` returns it (plan 3 R13). Its base is a
        # settings field: the key with its default (plan 3 Task 5, R24/R25), carried and never
        # joined, as every configuration base is (`against_client_base`).
        (
            "outbound",
            "GET",
            None,
            "${ORDERS_RATES_URL:-https://rates.example/v1}/rates/{currency}",
            "app/clients#rates",
            "partial",
            None,
            None,
        ),
        # A client handed in by a caller nothing reads: the path is kept, no peer (Review Focus 3).
        ("outbound", "GET", None, "/status", "app/clients#status", "unresolved", None, None),
        # A deployment-set address read by name: the expression, never the default the call
        # carries as the value (plan 3 Task 3, rulings N1 and R17), which renders inside it
        # (R25); the f-string keeps the whole address.
        (
            "outbound",
            "GET",
            None,
            "http://${AUDIT_HOST:-audit.local}/audit",
            "app/clients#audit",
            "resolved",
            None,
            None,
        ),
        ("outbound", "POST", None, "${WEBHOOK_URL}", "app/clients#webhook", "resolved", None, None),
        # The client a dependency yields (`Depends(notifier)` on `create`), its base joined.
        (
            "outbound",
            "POST",
            "notify.example",
            "/v1/events",
            "app/clients#notify",
            "unresolved",
            None,
            None,
        ),
        # An `aiohttp` session built with `base_url` (it ends in `/`, as aiohttp requires): the
        # relative address appends to it, and the body is `OrderIn` by wire name (aiohttp probe).
        (
            "outbound",
            "POST",
            "labels.example",
            "/v1/print",
            "app/clients#label",
            "resolved",
            ORDER_IN,
            None,
        ),
        # A session with no `base_url`: aiohttp raises on a relative address, so the path is
        # kept and no peer is named.
        (
            "outbound",
            "GET",
            None,
            "/parcels/{parcel_id}",
            "app/clients#parcel",
            "unresolved",
            None,
            None,
        ),
        # `urllib3.request` takes an absolute address (it has no base) and the body keyword
        # `json=` (urllib3 probe).
        (
            "outbound",
            "POST",
            "courier.example",
            "/pickups",
            "app/clients#courier",
            "resolved",
            ORDER_IN,
            None,
        ),
    ],
    "endpoint_metadata": [
        (
            "DELETE",
            "/api/v1/admin/orders/{order_id}",
            "header",
            "x-audit-user",
            "required",
            "resolved",
            "declared",
        ),
        (
            "GET",
            "/api/v1/admin/users",
            "header",
            "x-audit-user",
            "required",
            "resolved",
            "declared",
        ),
        ("GET", "/api/v1/orders/a", "header", "x-audit-user", "required", "resolved", "declared"),
        ("GET", "/api/v1/orders/b", "header", "x-audit-user", "required", "resolved", "declared"),
        (
            "GET",
            "/api/v1/orders/export",
            "header",
            "x-audit-user",
            "required",
            "resolved",
            "declared",
        ),
        (
            "GET",
            "/api/v1/orders/paged",
            "header",
            "x-audit-user",
            "required",
            "resolved",
            "declared",
        ),
        ("GET", "/api/v1/orders/paged", "query", "limit", "optional", "resolved", "declared"),
        ("GET", "/api/v1/orders/paged", "query", "offset", "optional", "resolved", "declared"),
        ("GET", "/api/v1/orders/raw", "header", "x-audit-user", "required", "resolved", "declared"),
        (
            "GET",
            "/api/v1/orders/v2/stats",
            "header",
            "x-audit-user",
            "required",
            "resolved",
            "declared",
        ),
        (
            "GET",
            "/api/v1/orders/{order_id}",
            "cookie",
            "session_id",
            "required",
            "resolved",
            "declared",
        ),
        (
            "GET",
            "/api/v1/orders/{order_id}",
            "header",
            "x-api-key",
            "required",
            "resolved",
            "declared",
        ),
        (
            "GET",
            "/api/v1/orders/{order_id}",
            "header",
            "x-audit-user",
            "required",
            "resolved",
            "declared",
        ),
        (
            "GET",
            "/api/v1/orders/{order_id}",
            "header",
            "x-trace-id",
            "optional",
            "resolved",
            "declared",
        ),
        ("GET", "/api/v1/orders/{order_id}", "query", "search", "optional", "resolved", "declared"),
        (
            "GET",
            "/api/v1/orders/{order_id}",
            "query",
            "verbose",
            "optional",
            "resolved",
            "declared",
        ),
        ("GET", "/health", "header", "x-request-id", "required", "resolved", "declared"),
        ("GET", "/support/ping", "header", "x-request-id", "required", "resolved", "declared"),
        ("POST", "/api/v1/orders", "header", "x-audit-user", "required", "resolved", "declared"),
        (
            "POST",
            "/api/v1/orders/{order_id}/cancel",
            "header",
            "x-audit-user",
            "required",
            "resolved",
            "declared",
        ),
        (
            "PUT",
            "/api/v1/orders/{order_id}/cancel",
            "header",
            "x-audit-user",
            "required",
            "resolved",
            "declared",
        ),
    ],
    "roots": [
        ("DELETE", "/api/v1/admin/orders/{order_id}", "app/admin#purge", "inbound_endpoint"),
        ("DELETE", "/api/v1/admin/orders/{order_id}", "app/deps#audit", "inbound_endpoint"),
        ("GET", "/api/v1/admin/users", "app/admin#users", "inbound_endpoint"),
        ("GET", "/api/v1/admin/users", "app/deps#audit", "inbound_endpoint"),
        ("GET", "/api/v1/orders/a", "app/deps#audit", "inbound_endpoint"),
        ("GET", "/api/v1/orders/a", "app/orders#either", "inbound_endpoint"),
        ("GET", "/api/v1/orders/b", "app/deps#audit", "inbound_endpoint"),
        ("GET", "/api/v1/orders/b", "app/orders#either", "inbound_endpoint"),
        ("GET", "/api/v1/orders/export", "app/deps#audit", "inbound_endpoint"),
        ("GET", "/api/v1/orders/export", "app/orders#export", "inbound_endpoint"),
        ("GET", "/api/v1/orders/paged", "app/deps#audit", "inbound_endpoint"),
        ("GET", "/api/v1/orders/paged", "app/deps/Paging#<init>", "inbound_endpoint"),
        ("GET", "/api/v1/orders/paged", "app/orders#paged", "inbound_endpoint"),
        ("GET", "/api/v1/orders/raw", "app/deps#audit", "inbound_endpoint"),
        ("GET", "/api/v1/orders/raw", "app/orders#raw", "inbound_endpoint"),
        ("GET", "/api/v1/orders/v2/stats", "app/deps#audit", "inbound_endpoint"),
        ("GET", "/api/v1/orders/v2/stats", "app/orders#stats", "inbound_endpoint"),
        ("GET", "/api/v1/orders/{order_id}", "app/deps#audit", "inbound_endpoint"),
        ("GET", "/api/v1/orders/{order_id}", "app/deps#get_db", "inbound_endpoint"),
        ("GET", "/api/v1/orders/{order_id}", "app/deps/Authenticator#__call__", "inbound_endpoint"),
        ("GET", "/api/v1/orders/{order_id}", "app/orders#get", "inbound_endpoint"),
        ("GET", "/health", "app/deps#request_id", "inbound_endpoint"),
        ("GET", "/health", "app/main#health", "inbound_endpoint"),
        ("GET", "/support/ping", "app/deps#request_id", "inbound_endpoint"),
        ("GET", "/support/ping", "app/support#ping", "inbound_endpoint"),
        ("POST", "/api/v1/orders", "app/deps#audit", "inbound_endpoint"),
        ("POST", "/api/v1/orders", "app/orders#create", "inbound_endpoint"),
        ("POST", "/api/v1/orders", "app/clients#notifier", "inbound_endpoint"),
        ("POST", "/api/v1/orders", "app/services#get_service", "inbound_endpoint"),
        ("POST", "/api/v1/orders/{order_id}/cancel", "app/deps#audit", "inbound_endpoint"),
        ("POST", "/api/v1/orders/{order_id}/cancel", "app/orders#cancel", "inbound_endpoint"),
        ("PUT", "/api/v1/orders/{order_id}/cancel", "app/deps#audit", "inbound_endpoint"),
        ("PUT", "/api/v1/orders/{order_id}/cancel", "app/orders#cancel", "inbound_endpoint"),
    ],
    # The module's own call graph, every row (plan 2 final review Minor 2): each call site of
    # `app/` with its target and callee, and each receiver the value walk bound. The library
    # class bodies' rows (OI-409) are facts about the installed libraries, not the fixture.
    "call_edges": [
        # `p.limit` and `p.offset` on the parameter `p: Paging`, whose class declares neither in
        # its body: each read is a call named as the attribute (fact schema 21).
        ("app/orders#paged", 0, "virtual", "app/deps/Paging#limit", None, "resolved"),
        ("app/orders#paged", 1, "virtual", "app/deps/Paging#offset", None, "resolved"),
        (
            "app/clients#<clinit>",
            0,
            "special",
            "app/clients/Billing#<init>",
            "app/clients/Billing#<init>",
            "resolved",
        ),
        ("app/clients#<clinit>", 1, "special", "httpx/_client/Client#<init>", None, "resolved"),
        (
            "app/clients#label",
            0,
            "special",
            "aiohttp/client/ClientSession#<init>",
            None,
            "resolved",
        ),
        (
            "app/clients#label",
            1,
            "virtual",
            "aiohttp/client/ClientSession#__aenter__",
            None,
            "resolved",
        ),
        ("app/clients#label", 2, "virtual", "app/schemas/OrderIn#model_dump", None, "resolved"),
        ("app/clients#label", 3, "virtual", "aiohttp/client/ClientSession#post", None, "resolved"),
        (
            "app/clients#parcel",
            0,
            "special",
            "aiohttp/client/ClientSession#<init>",
            None,
            "resolved",
        ),
        (
            "app/clients#parcel",
            1,
            "virtual",
            "aiohttp/client/ClientSession#__aenter__",
            None,
            "resolved",
        ),
        ("app/clients#parcel", 3, "virtual", "aiohttp/client/ClientSession#get", None, "resolved"),
        ("app/clients#courier", 0, "virtual", "app/schemas/OrderIn#model_dump", None, "resolved"),
        ("app/clients#courier", 1, "static", "urllib3#request", None, "resolved"),
        ("app/clients#audit", 0, "virtual", "os/_Environ#get", None, "resolved"),
        ("app/clients#audit", 2, "static", "requests/api#get", None, "resolved"),
        ("app/clients#carriers", 0, "virtual", "httpx/_client/Client#request", None, "resolved"),
        ("app/clients#webhook", 0, "virtual", "os/_Environ#__getitem__", None, "resolved"),
        ("app/clients#webhook", 1, "static", "requests/api#post", None, "resolved"),
        (
            "app/clients#ledger_client",
            0,
            "special",
            "httpx/_client/Client#<init>",
            None,
            "resolved",
        ),
        (
            "app/clients#notifier",
            0,
            "special",
            "httpx/_client/AsyncClient#<init>",
            None,
            "resolved",
        ),
        (
            "app/clients#notifier",
            1,
            "virtual",
            "httpx/_client/AsyncClient#aclose",
            None,
            "resolved",
        ),
        ("app/clients#notify", 0, "virtual", "httpx/_client/AsyncClient#post", None, "resolved"),
        ("app/clients#rates", 0, "virtual", "app/settings/Settings#rates_url", None, "resolved"),
        ("app/clients#rates", 1, "special", "httpx/_client/Client#<init>", None, "resolved"),
        ("app/clients#rates", 2, "virtual", "httpx/_client/Client#__enter__", None, "resolved"),
        ("app/clients#rates", 4, "virtual", "httpx/_client/Client#get", None, "resolved"),
        (
            "app/clients#record",
            0,
            "static",
            "app/clients#ledger_client",
            "app/clients#ledger_client",
            "resolved",
        ),
        ("app/clients#record", 2, "virtual", "httpx/_client/Client#delete", None, "resolved"),
        ("app/clients#reserve", 1, "virtual", "app/schemas/OrderIn#model_dump", None, "resolved"),
        ("app/clients#reserve", 2, "static", "requests/api#put", None, "resolved"),
        ("app/clients#ship", 0, "virtual", "httpx/_client/Client#post", None, "resolved"),
        ("app/clients#status", 0, "virtual", "httpx/_client/Client#get", None, "resolved"),
        # A read: `status_code` is an attribute the library sets on each object.
        (
            "app/clients#status",
            1,
            "virtual",
            "httpx/_models/Response#status_code",
            None,
            "resolved",
        ),
        ("app/clients#stock", 1, "static", "requests/api#get", None, "resolved"),
        ("app/clients#stock", 2, "virtual", "requests/models/Response#json", None, "resolved"),
        ("app/clients#stock", 3, "virtual", None, None, "unresolved"),
        ("app/clients#track", 1, "virtual", "httpx/_client/Client#request", None, "resolved"),
        (
            "app/clients/Billing#<init>",
            0,
            "special",
            "requests/sessions/Session#<init>",
            None,
            "resolved",
        ),
        (
            "app/clients/Billing#charge",
            0,
            "virtual",
            "app/schemas/OrderIn#model_dump",
            None,
            "resolved",
        ),
        (
            "app/clients/Billing#charge",
            1,
            "virtual",
            "requests/sessions/Session#post",
            None,
            "resolved",
        ),
        (
            "app/clients/Billing#refund",
            0,
            "virtual",
            "requests/sessions/Session#post",
            None,
            "resolved",
        ),
        ("app/deps#<clinit>", 0, "static", "fastapi/param_functions#Depends", None, "resolved"),
        ("app/deps#<clinit>", 1, "static", "typing/Annotated#__class_getitem__", None, "resolved"),
        (
            "app/deps#<clinit>",
            2,
            "special",
            "app/deps/Authenticator#<init>",
            "app/deps/Authenticator#<init>",
            "resolved",
        ),
        ("app/deps#<clinit>", 3, "static", "fastapi/param_functions#Depends", None, "resolved"),
        ("app/deps#<clinit>", 4, "static", "typing/Annotated#__class_getitem__", None, "resolved"),
        ("app/deps#<clinit>", 5, "static", "fastapi/param_functions#Header", None, "resolved"),
        ("app/deps#<clinit>", 6, "static", "typing/Annotated#__class_getitem__", None, "resolved"),
        ("app/deps#<clinit>", 7, "static", "fastapi/param_functions#Header", None, "resolved"),
        ("app/deps#<clinit>", 8, "static", "typing/Annotated#__class_getitem__", None, "resolved"),
        ("app/deps#get_db", 0, "special", "app/deps/Session#<init>", None, "resolved"),
        (
            "app/deps#get_db",
            1,
            "virtual",
            "app/deps/Session#close",
            "app/deps/Session#close",
            "resolved",
        ),
        (
            "app/deps/Authenticator#<clinit>",
            0,
            "static",
            "fastapi/param_functions#Header",
            None,
            "resolved",
        ),
        (
            "app/deps/Authenticator#<clinit>",
            1,
            "static",
            "typing/Annotated#__class_getitem__",
            None,
            "resolved",
        ),
        (
            "app/deps/Authenticator#__call__",
            0,
            "special",
            "app/deps/User#<init>",
            "app/deps/User#<init>",
            "resolved",
        ),
        ("app/main#<clinit>", 0, "static", "fastapi/param_functions#Depends", None, "resolved"),
        (
            "app/main#<clinit>",
            1,
            "special",
            "fastapi/applications/FastAPI#<init>",
            None,
            "resolved",
        ),
        (
            "app/main#<clinit>",
            9,
            "virtual",
            "app/settings/Settings#support_routes",
            None,
            "resolved",
        ),
        ("app/main#<clinit>", 11, "virtual", "fastapi/applications/FastAPI#get", None, "resolved"),
        ("app/main#<clinit>", 12, "virtual", None, None, "unresolved"),
        (
            "app/main#<clinit>",
            2,
            "special",
            "fastapi/applications/FastAPI#<init>",
            None,
            "resolved",
        ),
        ("app/main#<clinit>", 5, "static", "fastapi/param_functions#Depends", None, "resolved"),
        (
            "app/main#<clinit>",
            7,
            "virtual",
            "fastapi/applications/FastAPI#include_router",
            None,
            "resolved",
        ),
        ("app/main#<clinit>", 8, "virtual", "fastapi/applications/FastAPI#mount", None, "resolved"),
        (
            "app/main#<clinit>",
            10,
            "virtual",
            "fastapi/applications/FastAPI#include_router",
            None,
            "resolved",
        ),
        ("app/orders#<clinit>", 0, "static", "fastapi/param_functions#Depends", None, "resolved"),
        ("app/orders#<clinit>", 19, "static", "fastapi/param_functions#Depends", None, "resolved"),
        ("app/orders#<clinit>", 22, "static", "fastapi/param_functions#Query", None, "resolved"),
        ("app/orders#<clinit>", 23, "static", "fastapi/param_functions#Cookie", None, "resolved"),
        (
            "app/orders#<clinit>",
            24,
            "static",
            "typing/Annotated#__class_getitem__",
            None,
            "resolved",
        ),
        ("app/orders#<clinit>", 25, "static", "fastapi/param_functions#Header", None, "resolved"),
        (
            "app/orders#<clinit>",
            26,
            "static",
            "typing/Annotated#__class_getitem__",
            None,
            "resolved",
        ),
        ("app/orders#<clinit>", 3, "static", "fastapi/param_functions#Depends", None, "resolved"),
        ("app/orders#<clinit>", 4, "static", "fastapi/param_functions#Depends", None, "resolved"),
        (
            "app/orders#create",
            2,
            "virtual",
            "app/services/OrderService#create",
            "app/services/OrderService#create",
            "resolved",
        ),
        ("app/orders#create", 0, "virtual", "app/schemas/OrderIn#customer_id", None, "resolved"),
        ("app/orders#create", 1, "virtual", "app/schemas/OrderIn#note", None, "resolved"),
        ("app/orders#create", 3, "special", "builtins/str#<init>", None, "resolved"),
        ("app/orders#create", 4, "static", "app/clients#notify", "app/clients#notify", "resolved"),
        ("app/orders#create", 5, "static", "uuid#uuid4", None, "resolved"),
        (
            "app/orders#create",
            6,
            "virtual",
            "app/schemas/OrderOut#model_construct",
            None,
            "resolved",
        ),
        ("app/orders#get", 0, "virtual", "app/schemas/OrderOut#model_construct", None, "resolved"),
        ("app/orders#raw", 0, "special", "starlette/responses/Response#<init>", None, "resolved"),
        (
            "app/routing#<clinit>",
            0,
            "static",
            "app/routing#router_class",
            "app/routing#router_class",
            "resolved",
        ),
        (
            "app/routing/router_class$Router#<init>",
            0,
            "virtual",
            "builtins/dict#setdefault",
            None,
            "resolved",
        ),
        (
            "app/schemas/Base#<clinit>",
            0,
            "special",
            "pydantic/config/ConfigDict#<init>",
            None,
            "resolved",
        ),
        (
            "app/schemas/Legacy#<clinit>",
            0,
            "special",
            "pydantic/config/ConfigDict#<init>",
            None,
            "resolved",
        ),
        # `settings = get_settings()` under `@lru_cache`: the construction moved into the def.
        ("app/settings#<clinit>", 0, "static", "functools#lru_cache", None, "resolved"),
        (
            "app/settings#<clinit>",
            1,
            "virtual",
            "app/settings#get_settings",
            "app/settings#get_settings",
            "resolved",
        ),
        (
            "app/settings#<clinit>",
            1,
            "virtual",
            "functools/_lru_cache_wrapper#__call__",
            None,
            "resolved",
        ),
        (
            "app/settings#get_settings",
            0,
            "special",
            "app/settings/Settings#<init>",
            None,
            "resolved",
        ),
        (
            "app/settings/Settings#<clinit>",
            0,
            "special",
            "pydantic_settings/main/SettingsConfigDict#<init>",
            None,
            "resolved",
        ),
        ("app/settings/Settings#<clinit>", 1, "static", "pydantic/fields#Field", None, "resolved"),
        ("app/schemas/OrderIn#<clinit>", 0, "static", "pydantic/fields#Field", None, "resolved"),
        ("app/schemas/OrderOut#<clinit>", 0, "static", "pydantic/fields#Field", None, "resolved"),
        (
            "app/schemas/OrderOut#<clinit>",
            1,
            "static",
            "pydantic/fields#PrivateAttr",
            None,
            "resolved",
        ),
        (
            "app/services#<clinit>",
            0,
            "special",
            "app/services/OrderService#<init>",
            None,
            "resolved",
        ),
        ("app/services/OrderService#create", 0, "static", "uuid#uuid4", None, "resolved"),
        (
            "app/admin#<clinit>",
            0,
            "virtual",
            "fastapi/routing/APIRouter#<init>",
            "app/routing/router_class$Router#<init>",
            "narrowed",
        ),
        (
            "app/admin#<clinit>",
            0,
            "virtual",
            "fastapi/routing/APIRouter#<init>",
            "sextant-python pypi fastapi 0.162.0 fastapi/routing/APIRouter#<init>",
            "narrowed",
        ),
        (
            "app/admin#<clinit>",
            1,
            "virtual",
            "fastapi/routing/APIRouter#get",
            "sextant-python pypi fastapi 0.162.0 fastapi/routing/APIRouter#get",
            "resolved",
        ),
        (
            "app/admin#<clinit>",
            2,
            "virtual",
            "fastapi/routing/APIRouter#api_route$decorator",
            "sextant-python pypi fastapi 0.162.0 fastapi/routing/APIRouter#api_route$decorator",
            "resolved",
        ),
        (
            "app/admin#<clinit>",
            3,
            "virtual",
            "fastapi/routing/APIRouter#delete",
            "sextant-python pypi fastapi 0.162.0 fastapi/routing/APIRouter#delete",
            "resolved",
        ),
        (
            "app/admin#<clinit>",
            4,
            "virtual",
            "fastapi/routing/APIRouter#api_route$decorator",
            "sextant-python pypi fastapi 0.162.0 fastapi/routing/APIRouter#api_route$decorator",
            "resolved",
        ),
        (
            "app/main#<clinit>",
            3,
            "special",
            "fastapi/routing/APIRouter#<init>",
            "sextant-python pypi fastapi 0.162.0 fastapi/routing/APIRouter#<init>",
            "resolved",
        ),
        (
            "app/main#<clinit>",
            4,
            "virtual",
            "fastapi/routing/APIRouter#include_router",
            "sextant-python pypi fastapi 0.162.0 fastapi/routing/APIRouter#include_router",
            "resolved",
        ),
        (
            "app/main#<clinit>",
            6,
            "virtual",
            "fastapi/routing/APIRouter#include_router",
            "sextant-python pypi fastapi 0.162.0 fastapi/routing/APIRouter#include_router",
            "resolved",
        ),
        (
            "app/orders#<clinit>",
            1,
            "virtual",
            "fastapi/routing/APIRouter#<init>",
            "app/routing/router_class$Router#<init>",
            "narrowed",
        ),
        (
            "app/orders#<clinit>",
            1,
            "virtual",
            "fastapi/routing/APIRouter#<init>",
            "sextant-python pypi fastapi 0.162.0 fastapi/routing/APIRouter#<init>",
            "narrowed",
        ),
        (
            "app/orders#<clinit>",
            10,
            "virtual",
            "fastapi/routing/APIRouter#get",
            "sextant-python pypi fastapi 0.162.0 fastapi/routing/APIRouter#get",
            "resolved",
        ),
        (
            "app/orders#<clinit>",
            11,
            "virtual",
            "fastapi/routing/APIRouter#api_route$decorator",
            "sextant-python pypi fastapi 0.162.0 fastapi/routing/APIRouter#api_route$decorator",
            "resolved",
        ),
        (
            "app/orders#<clinit>",
            12,
            "virtual",
            "fastapi/routing/APIRouter#get",
            "sextant-python pypi fastapi 0.162.0 fastapi/routing/APIRouter#get",
            "resolved",
        ),
        (
            "app/orders#<clinit>",
            13,
            "virtual",
            "fastapi/routing/APIRouter#api_route$decorator",
            "sextant-python pypi fastapi 0.162.0 fastapi/routing/APIRouter#api_route$decorator",
            "resolved",
        ),
        (
            "app/orders#<clinit>",
            14,
            "virtual",
            "fastapi/routing/APIRouter#get",
            "sextant-python pypi fastapi 0.162.0 fastapi/routing/APIRouter#get",
            "resolved",
        ),
        (
            "app/orders#<clinit>",
            15,
            "virtual",
            "fastapi/routing/APIRouter#get",
            "sextant-python pypi fastapi 0.162.0 fastapi/routing/APIRouter#get",
            "resolved",
        ),
        (
            "app/orders#<clinit>",
            16,
            "virtual",
            "fastapi/routing/APIRouter#api_route$decorator",
            "sextant-python pypi fastapi 0.162.0 fastapi/routing/APIRouter#api_route$decorator",
            "resolved",
        ),
        (
            "app/orders#<clinit>",
            17,
            "virtual",
            "fastapi/routing/APIRouter#api_route$decorator",
            "sextant-python pypi fastapi 0.162.0 fastapi/routing/APIRouter#api_route$decorator",
            "resolved",
        ),
        (
            "app/orders#<clinit>",
            18,
            "virtual",
            "fastapi/routing/APIRouter#get",
            "sextant-python pypi fastapi 0.162.0 fastapi/routing/APIRouter#get",
            "resolved",
        ),
        (
            "app/orders#<clinit>",
            2,
            "virtual",
            "fastapi/routing/APIRouter#post",
            "sextant-python pypi fastapi 0.162.0 fastapi/routing/APIRouter#post",
            "resolved",
        ),
        (
            "app/orders#<clinit>",
            20,
            "virtual",
            "fastapi/routing/APIRouter#api_route$decorator",
            "sextant-python pypi fastapi 0.162.0 fastapi/routing/APIRouter#api_route$decorator",
            "resolved",
        ),
        (
            "app/orders#<clinit>",
            21,
            "virtual",
            "fastapi/routing/APIRouter#get",
            "sextant-python pypi fastapi 0.162.0 fastapi/routing/APIRouter#get",
            "resolved",
        ),
        (
            "app/orders#<clinit>",
            27,
            "virtual",
            "fastapi/routing/APIRouter#api_route$decorator",
            "sextant-python pypi fastapi 0.162.0 fastapi/routing/APIRouter#api_route$decorator",
            "resolved",
        ),
        (
            "app/orders#<clinit>",
            5,
            "virtual",
            "fastapi/routing/APIRouter#api_route$decorator",
            "sextant-python pypi fastapi 0.162.0 fastapi/routing/APIRouter#api_route$decorator",
            "resolved",
        ),
        (
            "app/orders#<clinit>",
            6,
            "virtual",
            "fastapi/routing/APIRouter#api_route",
            "sextant-python pypi fastapi 0.162.0 fastapi/routing/APIRouter#api_route",
            "resolved",
        ),
        (
            "app/orders#<clinit>",
            7,
            "virtual",
            "fastapi/routing/APIRouter#api_route$decorator",
            "sextant-python pypi fastapi 0.162.0 fastapi/routing/APIRouter#api_route$decorator",
            "resolved",
        ),
        (
            "app/orders#<clinit>",
            8,
            "virtual",
            "fastapi/routing/APIRouter#add_api_route",
            "sextant-python pypi fastapi 0.162.0 fastapi/routing/APIRouter#add_api_route",
            "resolved",
        ),
        (
            "app/routing/router_class$Router#<init>",
            1,
            "special",
            "fastapi/routing/APIRouter#<init>",
            "sextant-python pypi fastapi 0.162.0 fastapi/routing/APIRouter#<init>",
            "resolved",
        ),
        (
            "app/support#<clinit>",
            0,
            "special",
            "fastapi/routing/APIRouter#<init>",
            "sextant-python pypi fastapi 0.162.0 fastapi/routing/APIRouter#<init>",
            "resolved",
        ),
        (
            "app/support#<clinit>",
            1,
            "virtual",
            "fastapi/routing/APIRouter#get",
            "sextant-python pypi fastapi 0.162.0 fastapi/routing/APIRouter#get",
            "resolved",
        ),
        (
            "app/support#<clinit>",
            2,
            "virtual",
            "fastapi/routing/APIRouter#api_route$decorator",
            "sextant-python pypi fastapi 0.162.0 fastapi/routing/APIRouter#api_route$decorator",
            "resolved",
        ),
    ],
    "bound_receivers": [
        ("app/orders#paged", 0, "app/deps/Paging#", "resolved", None),
        ("app/orders#paged", 1, "app/deps/Paging#", "resolved", None),
        ("app/clients#record", 2, "httpx/_client/Client#", "resolved", None),
        ("app/clients#stock", 3, None, "unresolved", "external"),
        ("app/clients/Billing#charge", 1, "requests/sessions/Session#", "resolved", None),
        ("app/clients/Billing#refund", 0, "requests/sessions/Session#", "resolved", None),
        ("app/main#<clinit>", 12, None, "unresolved", "external"),
        ("app/orders#create", 2, "app/services/OrderService#", "resolved", None),
        ("app/orders#create", 6, "app/schemas/OrderOut#", "resolved", None),
        ("app/orders#get", 0, "app/schemas/OrderOut#", "resolved", None),
    ],
    # No open question: a new refusal or question on the fixture fails here.
    "open_questions": [],
    # The `.env` the settings class names (plan 3 Task 4), the one environment it gives.
    "resolved_config": [
        ("CARRIER_TOKEN", "dev-token", ".env", "default", None),
        ("ORDERS_RATES_URL", "https://rates.internal/v1", ".env", "default", None),
    ],
    "shapes": [
        ("app/schemas/OrderIn#", False),
        ("app/schemas/OrderOut#", False),
    ],
    "shape_fields": [
        ("app/schemas/OrderIn#", "customerId", "integer", None, True, False, "partial"),
        ("app/schemas/OrderIn#", "grandTotal", "string", None, True, False, "partial"),
        ("app/schemas/OrderIn#", "note", "string", None, False, True, "resolved"),
        ("app/schemas/OrderOut#", "createdAt", "string", "date-time", True, False, "partial"),
        ("app/schemas/OrderOut#", "orderId", "string", "uuid", True, False, "partial"),
        ("app/schemas/OrderOut#", "state", "string", None, True, False, "partial"),
    ],
}


def _pinned_rows(workspace) -> dict[str, list[tuple[object, ...]]]:
    """Each table's rows as `PINNED` states them, sorted."""
    columns = {
        "endpoint_existence": lambda r: (
            r["method"],
            r["path"],
            r["route"],
            _bare(r["via"]),
            r["kind"],
            r["expression"],
            r["environment"],
            r["holds"],
            r["resolution"],
            r["evidence"],
        ),
        "endpoints": lambda r: (
            r["direction"],
            r["method"],
            r["peer"],
            r["path"],
            _bare(r["handler"] or r["caller"]),
            r["resolution"],
            r["request_shape"],
            r["response_shape"],
        ),
        "endpoint_metadata": lambda r: (
            r["method"],
            r["path"],
            r["kind"],
            r["name"],
            r["requirement"],
            r["resolution"],
            r["evidence"],
        ),
        "roots": lambda r: (r["method"], r["path"], _bare(r["handler"]), r["root_kind"]),
        "call_edges": lambda r: (
            _bare(r["caller"]),
            r["ordinal"],
            r["invoke_kind"],
            None if r["target"] is None else r["target"].split("(sig_")[0],
            None if r["callee"] is None else _bare(r["callee"]),
            r["resolution"],
        ),
        "bound_receivers": lambda r: (
            _bare(r["caller"]),
            r["ordinal"],
            r["owner"],
            r["resolution"],
            r["reason"],
        ),
        "open_questions": lambda r: (r["method"], r["path"], r["question"], r["evidence"]),
        "resolved_config": lambda r: (
            r["key"],
            r["value"],
            r["source"],
            r["environment"],
            r["unresolved_reason"],
        ),
        "shapes": lambda r: (r["shape_id"], r["open"]),
        "shape_fields": lambda r: (
            r["shape_id"],
            r["wire_name"],
            r["wire_type"],
            r["wire_format"],
            r["required"],
            r["nullable"],
            r["resolution"],
        ),
    }
    own = {"call_edges", "bound_receivers"}
    return {
        table: sorted(
            (
                row_of(r)
                for r in workspace.query(table)
                if table not in own or str(r["caller"]).startswith(_PREFIX)
            ),
            key=repr,
        )
        for table, row_of in columns.items()
    }


def test_every_fixture_row_is_pinned(workspace):
    assert _pinned_rows(workspace) == {
        table: sorted(rows, key=repr) for table, rows in PINNED.items()
    }


def test_a_settings_base_is_filled_per_environment_from_the_named_file(workspace):
    """`resolved_peers` fills the rates client's key from the `.env` the class names, over the
    default the class writes (pydantic-settings' precedence, plan 3 Task 5)."""
    catalogs = with_config_model(
        scope_config_models(workspace, YamlCatalogSource(catalogs_dir()).load())
    )
    answers = [
        (row["environment"], row["resolved_path"], row["unresolved_reason"])
        for row in resolved_peers(workspace, catalogs)
        if _bare(row["caller"]).startswith("app/clients#rates")
    ]
    assert answers == [("default", "https://rates.internal/v1/rates/{currency}", None)]


def test_the_document_says_the_conditional_route_is_not_evaluated(
    orders_fastapi_env: Path, tmp_path: Path
):
    """`module render` reads the route's `endpoint_existence` rows back off the workspace and
    states the test under the route (OI-368). Its own analysis, so no other test holds the
    workspace open."""
    out = tmp_path / "ws"
    for command in ("analyze", "render"):
        result = CliRunner().invoke(cli, ["module", command, str(ROOT), "--workspace", str(out)])
        assert result.exit_code == 0, result.output
    document = (out / "render" / "architecture.md").read_text(encoding="utf-8")
    block = document[document.index("- `GET /support/ping`") :].split("\n- ", 1)[0]
    assert (
        "Exists only when: the code's test `settings.support_routes` is true, not evaluated"
        in block
    )
    assert "not evaluated by this analysis in any of the 1 environments" in block
