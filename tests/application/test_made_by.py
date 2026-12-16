"""`made_by` (D02 §2's `annotation_driven`, Android outbound spec M8): a Retrofit row takes the
server address of the object that made its client.

Facts are hand-built in the shape `fixtures/gradle-android`'s `Orders` compiles to (read off
its scan): `Retrofit.Builder().baseUrl(url).build().create(OrdersApi::class.java)`, the client
held in a field."""

from dataclasses import replace
from pathlib import Path

import pytest

from flow_facts import straight_line
from sextant.application.ports.catalogs import Catalog, CatalogError
from sextant.application.resolve.passes.call_edges import record_call_edges
from sextant.application.resolve.passes.endpoints import derive_endpoints
from sextant.application.resolve.passes.return_flow import record_return_flows
from sextant.application.resolve.shapes.made_by import validated_made_by
from sextant.domain.closed_sets import ConstructKind, OriginTier
from sextant.domain.factfile import write_fact_file
from sextant.domain.facts import (
    AnnotationFact,
    AnnotationUse,
    CallArgument,
    CallSiteFact,
    CallTarget,
    Document,
    FieldWriteFact,
    MethodReturnFact,
    Parameter,
    Signature,
    SymbolFact,
    TypeHeaderFact,
    TypeRef,
)
from sextant.domain.symbols import method_descriptor
from sextant.ingress.catalogs.yaml_source import YamlCatalogSource
from sextant.storage.duckdb.workspace import DuckDbWorkspace

CATALOGS = Path(__file__).parents[2] / "src" / "sextant" / "catalogs"
CAPABILITIES = {"annotation_args", "typed_signatures", "call_site", "string_constants"}
_MODULE = "sextant-jvm maven com.acme/app 1.0.0 "

API = "com/acme/app/OrdersApi#"
STATUS_API = "com/acme/app/StatusApi#"
ORDERS = "com/acme/app/Orders#"
RETROFIT = "retrofit2/Retrofit#"
BUILDER = "retrofit2/Retrofit$Builder#"
_BASE_URL = "(Ljava/lang/String;)Lretrofit2/Retrofit$Builder;"
_BUILD = "()Lretrofit2/Retrofit;"
_CREATE = "(Ljava/lang/Class;)Ljava/lang/Object;"


def _catalog():
    return next(c for c in YamlCatalogSource(CATALOGS).load() if c.id == "retrofit")


def _document() -> Document:
    return Document(
        document_id="doc_1",
        relative_path="com/acme/app/OrdersApi.kt",
        module_id="com.acme:app",
        language="java",
        sextant_version="0.1.0",
        fact_schema_version=2,
        scanner_id="asm",
        content_hash="sha256:a",
        origin_entry="build/classes",
        origin_tier=OriginTier.MODULE_OUTPUT,
        redaction_set_hash="sha256:b",
    )


def _interface(interface: str, path: str) -> list:
    """An interface with one `@GET(path)` method."""
    method = f"{_MODULE}{interface}order(sig_5a5a5a5a)."
    return [
        SymbolFact(
            document_id="doc_1", symbol=_MODULE + interface, construct_kind=ConstructKind.INTERFACE
        ),
        SymbolFact(
            document_id="doc_1",
            symbol=method,
            construct_kind=ConstructKind.METHOD,
            enclosing=_MODULE + interface,
            signature=Signature(parameters=[], returns=TypeRef(symbol="void#", wire_type="")),
        ),
        AnnotationFact(
            document_id="doc_1",
            target=method,
            retention="runtime",
            use=AnnotationUse(annotation="retrofit2/http/GET#", args={"value": path}),
        ),
    ]


def _method(owner: str, name: str) -> str:
    return f"{_MODULE}{owner}{name}()."


def _declared(owner: str, name: str) -> SymbolFact:
    return SymbolFact(
        document_id="doc_1",
        symbol=_method(owner, name),
        construct_kind=ConstructKind.METHOD,
        enclosing=_MODULE + owner,
        signature=Signature(parameters=[], returns=TypeRef(symbol="void#", wire_type="")),
    )


def _call(caller, owner, name, descriptor, ordinal, receiver, result, arguments=None, **more):
    return CallSiteFact(
        document_id="doc_1",
        caller=caller,
        target=CallTarget(owner=owner, name=name, descriptor=descriptor),
        invoke_kind="special" if name == "<init>" else "virtual",
        ordinal=ordinal,
        receiver=receiver,
        result=result,
        arguments=arguments or [],
        **more,
    )


def _made_in_one_method(caller: str, base: CallArgument, interface: str = API) -> list:
    """`Retrofit.Builder().baseUrl(base).build().create(interface)`, in `caller`."""
    return [
        _call(caller, BUILDER, "<init>", "()V", 0, receiver=7, result=None),
        _call(caller, BUILDER, "baseUrl", _BASE_URL, 1, receiver=7, result=13, arguments=[base]),
        _call(caller, BUILDER, "build", _BUILD, 2, receiver=13, result=16),
        _call(
            caller,
            RETROFIT,
            "create",
            _CREATE,
            3,
            receiver=16,
            result=20,
            arguments=[CallArgument(kind="class", symbol=interface)],
        ),
    ]


def _rows(tmp_path: Path, facts: list, catalog: Catalog | None = None) -> set[tuple]:
    """The retrofit rows the resolve derives, with the return flows and call edges the
    pipeline records before it (`test_client_base._resolved`), so a helper's return and a
    parameter's callers are followed as in a real run."""
    write_fact_file(tmp_path / "facts" / "App.jsonl", _document(), straight_line(facts))
    workspace = DuckDbWorkspace(tmp_path / "ws.duckdb")
    workspace.load_facts(tmp_path / "facts")
    record_return_flows(workspace)
    record_call_edges(workspace)
    derive_endpoints(workspace, [catalog or _catalog()], capabilities=CAPABILITIES)
    rows = {
        (r["method"], r["peer"], r["path"], r["resolution"])
        for r in workspace.query("endpoints")
        if r["catalog_id"] == "retrofit"
    }
    workspace.close()
    return rows


def _url(value: str) -> CallArgument:
    return CallArgument(kind="string", value=value)


def test_a_retrofit_row_takes_the_address_of_the_builder_that_made_its_client(tmp_path: Path):
    """The fixture's own shape: the client is made in a static initialiser, and the row is
    the base joined to the interface's relative path."""
    clinit = _method(ORDERS, "<clinit>")
    facts = [
        *_interface(API, "orders/{id}"),
        _declared(ORDERS, "<clinit>"),
        *_made_in_one_method(clinit, _url("https://free.api.example/")),
    ]
    assert _rows(tmp_path, facts) == {("GET", "free.api.example", "/orders/{id}", "resolved")}


_CONVERTER = "(Lretrofit2/Converter$Factory;)Lretrofit2/Retrofit$Builder;"
_CLIENT = "(Lokhttp3/OkHttpClient;)Lretrofit2/Retrofit$Builder;"


def test_calls_the_catalog_does_not_declare_between_base_url_and_build_keep_the_address(
    tmp_path: Path,
):
    """`Retrofit.Builder().baseUrl(u).addConverterFactory(x).client(c).build()`, the common
    shape: the builder calls between `baseUrl` and `build` return the same builder, so the
    address is still the one `baseUrl` was given."""
    clinit = _method(ORDERS, "<clinit>")
    url = _url("https://free.api.example/")
    converter = CallArgument(kind="unresolved", source=40)
    client = CallArgument(kind="unresolved", source=41)
    facts = [
        *_interface(API, "orders/{id}"),
        _declared(ORDERS, "<clinit>"),
        _call(clinit, BUILDER, "<init>", "()V", 0, receiver=7, result=None),
        _call(clinit, BUILDER, "baseUrl", _BASE_URL, 1, receiver=7, result=13, arguments=[url]),
        _call(clinit, BUILDER, "addConverterFactory", _CONVERTER, 2, receiver=13, result=14,
              arguments=[converter]),
        _call(clinit, BUILDER, "client", _CLIENT, 3, receiver=14, result=15, arguments=[client]),
        _call(clinit, BUILDER, "build", _BUILD, 4, receiver=15, result=16),
        _call(clinit, RETROFIT, "create", _CREATE, 5, receiver=16, result=20,
              arguments=[CallArgument(kind="class", symbol=API)]),
    ]  # fmt: skip
    assert _rows(tmp_path, facts) == {("GET", "free.api.example", "/orders/{id}", "resolved")}


def test_a_path_with_a_leading_slash_replaces_the_base_path(tmp_path: Path):
    """`baseUrl.resolve(relativeUrl)`: `/orders` is from the root, `orders` from the base's
    own path."""
    clinit = _method(ORDERS, "<clinit>")
    facts = [
        *_interface(API, "/orders"),
        *_interface(STATUS_API, "status"),
        _declared(ORDERS, "<clinit>"),
        *_made_in_one_method(clinit, _url("https://api.example/v2/")),
        *[
            site.model_copy(update={"ordinal": site.ordinal + 10})
            for site in _made_in_one_method(clinit, _url("https://api.example/v2/"), STATUS_API)
        ],
    ]
    assert _rows(tmp_path, facts) == {
        ("GET", "api.example", "/orders", "resolved"),
        ("GET", "api.example", "/v2/status", "resolved"),
    }


def test_each_client_made_for_one_interface_gives_its_own_row(tmp_path: Path):
    """Two objects made with two addresses: both are called, so both rows, each exact."""
    first, second = _method(ORDERS, "free"), _method(ORDERS, "paid")
    facts = [
        *_interface(API, "orders/{id}"),
        _declared(ORDERS, "free"),
        _declared(ORDERS, "paid"),
        *_made_in_one_method(first, _url("https://free.api.example/")),
        *_made_in_one_method(second, _url("https://paid.api.example/")),
    ]
    assert _rows(tmp_path, facts) == {
        ("GET", "free.api.example", "/orders/{id}", "resolved"),
        ("GET", "paid.api.example", "/orders/{id}", "resolved"),
    }


def test_the_object_is_followed_through_a_field_to_the_method_that_made_it(tmp_path: Path):
    """`retrofit = Retrofit.Builder().baseUrl(u).build()` in the constructor, and
    `retrofit.create(OrdersApi::class.java)` in another method: the object walk follows the
    field back to the `build()` that made it, and the fold reads `baseUrl` there."""
    init, client = _method(ORDERS, "<init>"), _method(ORDERS, "api")
    field = ORDERS + "retrofit."
    facts = [
        *_interface(API, "orders/{id}"),
        _declared(ORDERS, "<init>"),
        _declared(ORDERS, "api"),
        _call(init, BUILDER, "<init>", "()V", 0, receiver=7, result=None),
        _call(init, BUILDER, "baseUrl", _BASE_URL, 1, receiver=7, result=13,
              arguments=[_url("https://field.api.example/")]),
        _call(init, BUILDER, "build", _BUILD, 2, receiver=13, result=16),
        FieldWriteFact(
            document_id="doc_1",
            field=field,
            value=CallArgument(kind="unresolved", source=16),
            written_by=init,
        ),
        _call(client, RETROFIT, "create", _CREATE, 0, receiver=3, result=5,
              receiver_field=field, arguments=[CallArgument(kind="class", symbol=API)]),
    ]  # fmt: skip
    assert _rows(tmp_path, facts) == {("GET", "field.api.example", "/orders/{id}", "resolved")}


def test_a_client_no_call_makes_is_partial_with_no_server_address(tmp_path: Path):
    """No `create` names the interface (a container makes it, or nothing does): the path is
    the interface's own, no peer, and `partial` — the server address is not read. It was
    `resolved` before, which claimed a complete address the row did not have."""
    assert _rows(tmp_path, _interface(API, "orders/{id}")) == {
        ("GET", None, "orders/{id}", "partial")
    }


def test_a_base_handed_in_from_code_we_do_not_have_is_partial(tmp_path: Path):
    """The builder's address is a parameter of a method nothing in the module calls: the
    address is not read, so the row is `partial` with no peer."""
    maker = f"{_MODULE}{ORDERS}make(Ljava/lang/String;)."
    facts = [
        *_interface(API, "orders/{id}"),
        SymbolFact(
            document_id="doc_1",
            symbol=maker,
            construct_kind=ConstructKind.METHOD,
            enclosing=_MODULE + ORDERS,
            signature=Signature(
                parameters=[],
                returns=TypeRef(symbol="void#", wire_type=""),
            ),
        ),
        *_made_in_one_method(maker, CallArgument(kind="parameter", value=0)),
    ]
    assert _rows(tmp_path, facts) == {("GET", None, "orders/{id}", "partial")}


def test_a_base_retrofit_refuses_makes_no_client_and_is_not_read(tmp_path: Path):
    """DR-6, measured: `baseUrl` throws where the base's path does not end in `/`, so no
    client is made with it and no address is published."""
    clinit = _method(ORDERS, "<clinit>")
    facts = [
        *_interface(API, "orders/{id}"),
        _declared(ORDERS, "<clinit>"),
        *_made_in_one_method(clinit, _url("https://api.example/v2")),
    ]
    assert _rows(tmp_path, facts) == {("GET", None, "orders/{id}", "partial")}


def test_a_made_by_step_that_captures_anything_but_base_is_refused():
    """The word itself and its keys are checked when the catalog loads
    (`test_yaml_source`); a step is checked where it is read. A step that captures anything
    but `base` would load and be read by nothing."""
    catalog = _catalog()
    with pytest.raises(CatalogError, match="capture `base`"):
        steps = [{"method": "baseUrl", "owner": "a.B", "captures": {"url": "arg0"}}]
        validated_made_by(
            replace(
                catalog,
                matches={
                    **catalog.matches,
                    "made_by": {**catalog.matches["made_by"], "steps": steps},
                },
            )
        )


def test_an_absolute_url_on_the_annotation_is_the_address_whatever_the_base(tmp_path: Path):
    """`@GET("https://status.example/health")` replaces the base entirely (RFC 3986 §5.2), so
    the row's address is read even where no client is made in the module."""
    assert _rows(tmp_path, _interface(API, "https://status.example/health")) == {
        ("GET", "status.example", "/health", "resolved")
    }


_MAKE = "(Ljava/lang/String;)Lretrofit2/Retrofit;"


def _helper_made(maker: str) -> list:
    """`fun retrofit(base: String) = Retrofit.Builder().baseUrl(base).build()`."""
    return [
        SymbolFact(
            document_id="doc_1",
            symbol=_MODULE + ORDERS,
            construct_kind=ConstructKind.CLASS,
        ),
        SymbolFact(
            document_id="doc_1",
            symbol=maker,
            construct_kind=ConstructKind.METHOD,
            enclosing=_MODULE + ORDERS,
        ),
        _call(maker, BUILDER, "<init>", "()V", 0, receiver=7, result=None),
        _call(maker, BUILDER, "baseUrl", _BASE_URL, 1, receiver=7, result=13,
              arguments=[CallArgument(kind="parameter", value=0)]),
        _call(maker, BUILDER, "build", _BUILD, 2, receiver=13, result=16),
        MethodReturnFact(
            document_id="doc_1",
            method=maker,
            ordinal=0,
            value=CallArgument(kind="unresolved", source=16),
        ),
    ]  # fmt: skip


def _created_through(caller: str, base: str, interface: str) -> list:
    """`retrofit(base).create(interface)` in `caller`."""
    return [
        _call(caller, ORDERS, "retrofit", _MAKE, 0, receiver=None, result=5,
              arguments=[_url(base)]).model_copy(update={"invoke_kind": "static"}),
        _call(caller, RETROFIT, "create", _CREATE, 1, receiver=5, result=6,
              arguments=[CallArgument(kind="class", symbol=interface)]),
    ]  # fmt: skip


def test_a_helper_called_twice_gives_each_client_its_own_callers_base(tmp_path: Path):
    """Review fix round 1, Critical 1. A helper takes the base as a parameter and is called
    twice, once per interface. The object walk keeps the path through the helper, and the
    base is read on that path, so each interface gets its own caller's base and never the
    other's. Before the fix both interfaces took both bases, all `resolved`."""
    maker = _MODULE + method_descriptor(ORDERS, "retrofit", _MAKE)
    auth, public = _method(ORDERS, "auth"), _method(ORDERS, "pub")
    facts = [
        *_interface(API, "orders"),
        *_interface(STATUS_API, "status"),
        *_helper_made(maker),
        _declared(ORDERS, "auth"),
        _declared(ORDERS, "pub"),
        *_created_through(auth, "https://auth.example/", API),
        *_created_through(public, "https://public.example/", STATUS_API),
    ]
    assert _rows(tmp_path, facts) == {
        ("GET", "auth.example", "/orders", "resolved"),
        ("GET", "public.example", "/status", "resolved"),
    }


def test_an_inherited_candidate_takes_only_its_own_interfaces_address(tmp_path: Path):
    """Review fix round 1, Important 2. One inherited method is one candidate per interface
    that serves it (`served_by`), with the same handler, verb and path. Each takes the
    address named for its own interface and never the other's, because `served_by` is part
    of the key the addresses are joined on.

    Pinned at the statement: no shipped catalog derives such a pair today. Retrofit has no
    type gate, so its rows are served by the interface that declares them, and the SEI fence
    drops a base interface another interface extends (logged in the fix report)."""
    workspace = DuckDbWorkspace(tmp_path / "ws.duckdb")
    workspace._connection.execute(
        """
        CREATE TEMP TABLE endpoint_candidates AS
        SELECT * FROM (VALUES
            ('retrofit', 'h#health().', 'a/AuthApi#', NULL, 'GET', 'health', NULL, 'resolved'),
            ('retrofit', 'h#health().', 'a/PublicApi#', NULL, 'GET', 'health', NULL, 'resolved'),
            ('other', 'h#health().', 'a/AuthApi#', NULL, 'GET', 'health', NULL, 'resolved')
        ) t(catalog_id, handler, served_by, caller, method, path, peer, resolution)
        """
    )
    workspace.derive(
        "endpoint_candidates_address",
        catalog_id="retrofit",
        rows=[
            {"handler": "h#health().", "served_by": served, "caller": None, "method": "GET",
             "was": "health", "serving": served, "peer": peer, "path": "/health",
             "resolution": "resolved"}
            for served, peer in (("a/AuthApi#", "auth.example"), ("a/PublicApi#", "public"))
        ],
    )  # fmt: skip
    rows = workspace._connection.execute(
        "SELECT catalog_id, served_by, peer, path FROM endpoint_candidates ORDER BY ALL"
    ).fetchall()
    workspace.close()
    assert rows == [
        ("other", "a/AuthApi#", None, "health"),
        ("retrofit", "a/AuthApi#", "auth.example", "/health"),
        ("retrofit", "a/PublicApi#", "public", "/health"),
    ]


_BASE_API, _AUTH_API = "com/acme/app/BaseApi#", "com/acme/app/AuthApi#"


def _extending(sub: str, base: str, kind: ConstructKind = ConstructKind.INTERFACE) -> SymbolFact:
    """`interface sub : base` (or, with `kind`, a class implementing `base`)."""
    return SymbolFact(
        document_id="doc_1", symbol=_MODULE + sub, construct_kind=kind, interfaces=[base]
    )


def _served_rows(tmp_path: Path, facts: list) -> set[tuple]:
    write_fact_file(tmp_path / "facts" / "App.jsonl", _document(), straight_line(facts))
    workspace = DuckDbWorkspace(tmp_path / "ws.duckdb")
    workspace.load_facts(tmp_path / "facts")
    record_return_flows(workspace)
    record_call_edges(workspace)
    derive_endpoints(workspace, [_catalog()], capabilities=CAPABILITIES)
    rows = {
        (r["served_by"], r["peer"], r["path"], r["resolution"])
        for r in workspace.query("endpoints")
        if r["catalog_id"] == "retrofit"
    }
    workspace.close()
    return rows


def test_an_extending_interface_gets_the_inherited_calls_with_its_own_address(tmp_path: Path):
    """Fix round 2 (controller's ruling 2026-11-05). `interface AuthApi : BaseApi` and
    `create(AuthApi::class.java)`: `BaseApi`'s `@GET("health")` is called through `AuthApi`,
    so its row is served by `AuthApi` with `AuthApi`'s address. Before, the SEI fence counted
    `AuthApi` as implementing `BaseApi` and the call had no row at all. Nothing makes
    `BaseApi` itself, so it keeps no row of its own."""
    clinit = _method(ORDERS, "<clinit>")
    facts = [
        *_interface(_BASE_API, "health"),
        _extending(_AUTH_API, _BASE_API),
        _declared(ORDERS, "<clinit>"),
        *_made_in_one_method(clinit, _url("https://auth.example/"), _AUTH_API),
    ]
    assert _served_rows(tmp_path, facts) == {
        (_MODULE + _AUTH_API, "auth.example", "/health", "resolved")
    }


def test_a_base_interface_nothing_makes_keeps_its_partial_row(tmp_path: Path):
    """No client is made for `BaseApi` or anything below it: the declaration is the only
    evidence of the call, so its row stays, `partial`, with no server."""
    facts = [*_interface(_BASE_API, "health"), _extending(_AUTH_API, _BASE_API)]
    assert _served_rows(tmp_path, facts) == {(_MODULE + _BASE_API, None, "health", "partial")}


def test_a_class_implementing_the_interface_still_fences_it(tmp_path: Path):
    """The fence's own case, unchanged: a CLASS implementing the interface means the module
    answers it, so no outbound row derives."""
    facts = [
        *_interface(_BASE_API, "health"),
        _extending("com/acme/app/LocalBase#", _BASE_API, ConstructKind.CLASS),
    ]
    assert _served_rows(tmp_path, facts) == set()


def test_a_class_implementing_an_extending_interface_fences_the_base_too(tmp_path: Path):
    """Fix round 3. `class LocalAuth : AuthApi`, `interface AuthApi : BaseApi`: the class
    implements `BaseApi` as well (JLS 8.1.5), so the module answers `BaseApi`'s calls and no
    outbound row derives for them. Round 2 read only the interfaces a class names directly,
    and published `BaseApi`'s call as outbound."""
    facts = [
        *_interface(_BASE_API, "health"),
        _extending(_AUTH_API, _BASE_API),
        _extending("com/acme/app/LocalAuth#", _AUTH_API, ConstructKind.CLASS),
    ]
    assert _served_rows(tmp_path, facts) == set()


def test_an_activity_served_through_an_extending_interface_flips_to_inbound(tmp_path: Path):
    """Fix round 3, the direction half. A Temporal `@ActivityImpl` class implements
    `SubActivities`, which extends the `@ActivityInterface` `BaseActivities`: the class serves
    `BaseActivities#post`, so the row is the INBOUND activity it handles, never an outbound
    call. Round 2's direct read missed the implementation, and the base row stayed outbound."""
    base, sub, impl = (
        "com/acme/app/BaseActivities#",
        "com/acme/app/SubActivities#",
        "com/acme/app/LocalActivities#",
    )

    def post(owner: str) -> SymbolFact:
        return SymbolFact(
            document_id="doc_1",
            symbol=f"{_MODULE}{owner}post(sig_5a5a5a5a).",
            construct_kind=ConstructKind.METHOD,
            enclosing=_MODULE + owner,
            signature=Signature(parameters=[], returns=TypeRef(symbol="void#", wire_type="")),
        )

    facts = [
        SymbolFact(document_id="doc_1", symbol=_MODULE + base, construct_kind=ConstructKind.INTERFACE),
        AnnotationFact(
            document_id="doc_1",
            target=_MODULE + base,
            retention="runtime",
            use=AnnotationUse(annotation="io/temporal/activity/ActivityInterface#",
                              args={"namePrefix": "ledger_"}),
        ),
        post(base),
        _extending(sub, base),
        _extending(impl, sub, ConstructKind.CLASS),
        AnnotationFact(
            document_id="doc_1",
            target=_MODULE + impl,
            retention="runtime",
            use=AnnotationUse(annotation="io/temporal/spring/boot/ActivityImpl#", args={}),
        ),
        post(impl),
    ]  # fmt: skip
    write_fact_file(tmp_path / "facts" / "App.jsonl", _document(), straight_line(facts))
    workspace = DuckDbWorkspace(tmp_path / "ws.duckdb")
    workspace.load_facts(tmp_path / "facts")
    temporal = next(c for c in YamlCatalogSource(CATALOGS).load() if c.id == "temporal-activity")
    derive_endpoints(workspace, [temporal], capabilities=CAPABILITIES)
    rows = {(r["direction"], r["path"], r["handler"]) for r in workspace.query("endpoints")}
    workspace.close()
    assert rows == {("inbound", "ledger_Post", f"{_MODULE}{impl}post(sig_5a5a5a5a).")}


# --- a client made through a dependency-injection recipe (spec 2026-11-05 di-recipe-hop) ---
#
# The shape the OI-304 kapt probe compiles to: `@Provides fun api(retrofit: Retrofit): OrdersApi
# = retrofit.create(OrdersApi::class.java)`, and `@Provides fun retrofit(): Retrofit = Retrofit
# .Builder().baseUrl(...).build()`. The only callers of `api` are Dagger's generated factories,
# so before the hop every such row was `partial`. The parameter now receives the recipe's value.

NETWORK = "com/acme/app/NetworkModule#"
_PROVIDES = AnnotationUse(annotation="dagger/Provides#")
_NAMED = "javax/inject/Named#"


def _named(value: str) -> AnnotationUse:
    return AnnotationUse(annotation=_NAMED, args={"value": value})


def _recipe(name: str, returns: str, *on_method: AnnotationUse, parameters=()) -> list:
    """A `@Provides` method of the module, with its signature and its annotations."""
    symbol = f"{_MODULE}{NETWORK}{name}(sig_{len(name):08x})."
    return [
        SymbolFact(
            document_id="doc_1",
            symbol=symbol,
            construct_kind=ConstructKind.METHOD,
            enclosing=_MODULE + NETWORK,
            signature=Signature(parameters=list(parameters), returns=TypeRef(symbol=returns)),
        ),
        *(
            AnnotationFact(document_id="doc_1", target=symbol, retention="runtime", use=use)
            for use in (_PROVIDES, *on_method)
        ),
    ]


def _symbol(facts: list) -> str:
    return facts[0].symbol


def _named_is_a_qualifier() -> TypeHeaderFact:
    return TypeHeaderFact(
        document_id="doc_1",
        symbol="sextant-jvm maven javax.inject/javax.inject 1 " + _NAMED,
        construct_kind=ConstructKind.ANNOTATION,
        annotations=[AnnotationUse(annotation="javax/inject/Qualifier#")],
        origin="javax.inject:javax.inject",
        version="1",
    )


def _retrofit_recipe(name: str, base: CallArgument, *on_method: AnnotationUse, parameters=()):
    """`@Provides fun <name>(...): Retrofit = Retrofit.Builder().baseUrl(base).build()`."""
    declared = _recipe(name, RETROFIT, *on_method, parameters=parameters)
    maker = _symbol(declared)
    return declared + [
        _call(maker, BUILDER, "<init>", "()V", 0, receiver=7, result=None),
        _call(maker, BUILDER, "baseUrl", _BASE_URL, 1, receiver=7, result=13, arguments=[base]),
        _call(maker, BUILDER, "build", _BUILD, 2, receiver=13, result=16),
        MethodReturnFact(
            document_id="doc_1", method=maker, ordinal=0,
            value=CallArgument(kind="unresolved", source=16),
        ),
    ]  # fmt: skip


def _api_recipe(*on_parameter: AnnotationUse) -> list:
    """`@Provides fun api(retrofit: Retrofit): OrdersApi = retrofit.create(OrdersApi::class.java)`."""
    declared = _recipe(
        "api",
        API,
        parameters=(
            Parameter(
                name="retrofit",
                type=TypeRef(symbol=RETROFIT),
                erased_symbol=RETROFIT,
                annotations=list(on_parameter),
            ),
        ),
    )
    maker = _symbol(declared)
    return declared + [
        _call(maker, RETROFIT, "create", _CREATE, 0, receiver=None, result=5,
              receiver_parameter=0, arguments=[CallArgument(kind="class", symbol=API)]),
    ]  # fmt: skip


@pytest.mark.pins("values.a-CONTAINER-FILLED-parameter-receives-its-RECIPE")
def test_a_client_made_from_a_recipe_s_parameter_takes_the_recipe_s_address(tmp_path: Path):
    """One hop: the container fills `api`'s `Retrofit` parameter with what `retrofit()` makes,
    so the row takes `retrofit()`'s base."""
    facts = [
        *_interface(API, "orders/{id}"),
        _named_is_a_qualifier(),
        *_retrofit_recipe("retrofit", _url("https://orders.example/")),
        *_api_recipe(),
    ]
    assert _rows(tmp_path, facts) == {("GET", "orders.example", "/orders/{id}", "resolved")}


@pytest.mark.pins("values.a-CONTAINER-FILLED-parameter-receives-its-RECIPE")
def test_a_recipe_s_own_parameter_is_filled_again_by_its_qualified_recipe(tmp_path: Path):
    """Two hops, and a qualified base `String`: `retrofit(@Named("base") url: String)` builds
    with its own parameter, which the container fills from `@Named("base") baseUrl()`. An
    unqualified `String` recipe beside it is not a candidate."""
    base = _recipe("baseUrl", "java/lang/String#", _named("base"))
    other = _recipe("userAgent", "java/lang/String#")
    facts = [
        *_interface(API, "orders/{id}"),
        _named_is_a_qualifier(),
        *base,
        MethodReturnFact(document_id="doc_1", method=_symbol(base), ordinal=0,
                         value=_url("https://named.example/")),
        *other,
        MethodReturnFact(document_id="doc_1", method=_symbol(other), ordinal=0,
                         value=_url("agent/1.0")),
        *_retrofit_recipe(
            "retrofit",
            CallArgument(kind="parameter", value=0),
            parameters=(
                Parameter(name="url", type=TypeRef(symbol="java/lang/String#"),
                          erased_symbol="java/lang/String#", annotations=[_named("base")]),
            ),
        ),
        *_api_recipe(),
    ]  # fmt: skip
    assert _rows(tmp_path, facts) == {("GET", "named.example", "/orders/{id}", "resolved")}


def test_two_recipes_of_one_key_leave_the_address_unread(tmp_path: Path):
    """Two unqualified `Retrofit` recipes in the module (two components, or two flavours):
    which one the container uses is not in the module, so the row is `partial` with no
    server address, never one of the two picked."""
    facts = [
        *_interface(API, "orders/{id}"),
        _named_is_a_qualifier(),
        *_retrofit_recipe("retrofit", _url("https://one.example/")),
        *_retrofit_recipe("otherRetrofit", _url("https://two.example/")),
        *_api_recipe(),
    ]
    assert _rows(tmp_path, facts) == {("GET", None, "orders/{id}", "partial")}


def test_a_parameter_no_recipe_provides_reads_as_it_did_before(tmp_path: Path):
    """No `Retrofit` recipe in the module (it is in another Gradle module): the parameter is
    not the table's, so the walk answers as before the hop, `partial` with no address."""
    facts = [*_interface(API, "orders/{id}"), _named_is_a_qualifier(), *_api_recipe()]
    assert _rows(tmp_path, facts) == {("GET", None, "orders/{id}", "partial")}


@pytest.mark.pins("values.TWO-RECIPES-of-one-key-are-NON-ENUMERABLE")
def test_two_recipes_of_one_key_are_not_read_even_when_a_caller_hands_a_value(tmp_path: Path):
    """Task 3 review m1. `retrofit(url: String)` is a recipe whose `String` the container fills,
    and the module has two unqualified `String` recipes. A test also calls `retrofit(...)` by
    hand with its own address. The container's choice is not in the module, so the walk stops
    at the parameter (`non_enumerable`) and never reads the hand-written caller's address in
    its place: the row stays `partial`."""
    string = "java/lang/String#"
    descriptor = "(Ljava/lang/String;)Lretrofit2/Retrofit;"
    maker = _MODULE + method_descriptor(NETWORK, "retrofit", descriptor)
    by_hand = _method(ORDERS, "byHand")
    first = _recipe("baseUrl", string)
    second = _recipe("mirrorUrl", string)
    facts = [
        *_interface(API, "orders/{id}"),
        _named_is_a_qualifier(),
        *first,
        MethodReturnFact(document_id="doc_1", method=_symbol(first), ordinal=0,
                         value=_url("https://one.example/")),
        *second,
        MethodReturnFact(document_id="doc_1", method=_symbol(second), ordinal=0,
                         value=_url("https://two.example/")),
        SymbolFact(
            document_id="doc_1", symbol=maker, construct_kind=ConstructKind.METHOD,
            enclosing=_MODULE + NETWORK,
            signature=Signature(
                parameters=[Parameter(name="url", type=TypeRef(symbol=string),
                                      erased_symbol=string)],
                returns=TypeRef(symbol=RETROFIT),
            ),
        ),
        AnnotationFact(document_id="doc_1", target=maker, retention="runtime", use=_PROVIDES),
        _call(maker, BUILDER, "<init>", "()V", 0, receiver=7, result=None),
        _call(maker, BUILDER, "baseUrl", _BASE_URL, 1, receiver=7, result=13,
              arguments=[CallArgument(kind="parameter", value=0)]),
        _call(maker, BUILDER, "build", _BUILD, 2, receiver=13, result=16),
        MethodReturnFact(document_id="doc_1", method=maker, ordinal=0,
                         value=CallArgument(kind="unresolved", source=16)),
        _declared(ORDERS, "byHand"),
        _call(by_hand, NETWORK, "retrofit", descriptor, 0, receiver=None, result=5,
              arguments=[_url("https://by-hand.example/")]
              ).model_copy(update={"invoke_kind": "static"}),
        *_api_recipe(),
    ]  # fmt: skip
    assert _rows(tmp_path, facts) == {("GET", None, "orders/{id}", "partial")}
