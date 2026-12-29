"""Tests for the `single_call` engine (D02 §2's `single_call` style) and the
shared call-payload helpers it and Task 11's `fluent` engine both use.

Facts are hand-built to mirror the *real* emitted grammar exactly — verified
against a live scan of `fixtures/orders-service`'s `BillingRestTemplate`
during this task's checkpoint — rather than compiling and scanning real
bytecode, so each behaviour is isolated and fast."""

import json
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from fixture_module import declared_parameters
from resolving import chain_ends, derive_endpoint_shapes, derive_endpoints

from flow_facts import straight_line
from sextant.application.ports.catalogs import Catalog, CatalogError
from sextant.application.resolve.base.value_index import EXPRESSION, LITERAL, STRING, Answer
from sextant.application.resolve.engines.single_call import destination as sc_destination
from sextant.application.resolve.engines.single_call import engine as sc_engine
from sextant.application.resolve.engines.single_call import word_checks as sc_word_checks
from sextant.application.resolve.engines.single_call import words as sc_words
from sextant.application.resolve.passes.call_edges import record_call_edges
from sextant.application.resolve.passes.return_flow import record_return_flows
from sextant.application.resolve.shapes import chains as chains_module
from sextant.application.resolve.shapes.call_urls import split_url, url_of, url_of_answer
from sextant.application.resolve.shapes.chain_captures import resolve_captures
from sextant.application.resolve.shapes.chain_entries import chain_words
from sextant.application.resolve.shapes.chains import configuring_calls
from sextant.application.resolve.shapes.client_base_key import CLIENT_IS_RECEIVER
from sextant.domain.closed_sets import OriginTier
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
    TypeRef,
)
from sextant.domain.redaction import REDACTED
from sextant.domain.symbols import method_descriptor
from sextant.ingress.catalogs.entry_identities import hoisted
from sextant.ingress.catalogs.yaml_source import YamlCatalogSource
from sextant.storage.duckdb.workspace import DuckDbWorkspace

CATALOGS_DIR = Path(__file__).parents[2] / "src" / "sextant" / "catalogs"
# `array_arguments` (capability 9.15) is granted because the real scanner declares it and
# these sets are a real SUBSET of that. *It was added when four catalogs briefly declared
# it in `requires:`; that declaration is reverted (W46's review — it turned a graceful
# degradation into a total skip), so nothing here depends on it now. Kept because the
# varargs reads it feeds are real and a harness that withheld it would be measuring a
# scanner nobody ships.*
CAPABILITIES = {"call_site", "string_constants", "array_arguments"}
# The module-coordinates prefix a real symbol fact's own `symbol` carries
# (D00 §5a) — only `single_call`'s `supertypes` lookup and the shape pass's
# own `fields`/`enum_types` queries ever read it; every call-argument symbol
# stays bare, exactly as the real fixture emits it.
_MODULE = "sextant-jvm maven com.acme/orders-service 1.0.0 "

RESTTEMPLATE = "org/springframework/web/client/RestTemplate#"
ORDER_VIEW = "com/acme/orders/contracts/OrderView#"
ORDER_REQUEST = "com/acme/orders/contracts/OrderRequest#"


def _catalog() -> Catalog:
    return next(c for c in YamlCatalogSource(CATALOGS_DIR).load() if c.id == "spring-resttemplate")


def _document(
    document_id: str = "doc_1", relative_path: str = "com/acme/http/Client.java"
) -> Document:
    return Document(
        document_id=document_id,
        relative_path=relative_path,
        module_id="com.acme:orders-service",
        language="java",
        sextant_version="0.1.0",
        fact_schema_version=2,
        scanner_id="asm",
        content_hash="sha256:a",
        origin_entry="target/classes",
        origin_tier=OriginTier.MODULE_OUTPUT,
        redaction_set_hash="sha256:b",
    )


def _resolve(tmp_path: Path, facts: list, catalog: Catalog | None = None):
    write_fact_file(tmp_path / "facts" / "Client.jsonl", _document(), straight_line(facts))
    workspace = DuckDbWorkspace(tmp_path / "ws.duckdb")
    workspace.load_facts(tmp_path / "facts")
    skipped = derive_endpoints(workspace, [catalog or _catalog()], capabilities=CAPABILITIES)
    assert skipped == []
    return workspace


# --- 1. getForObject, a string url and a class-literal response -----------


def test_a_string_url_and_a_class_literal_response_derive_a_resolved_endpoint(
    tmp_path: Path,
):
    caller = "com/acme/http/Client#getBalance()."
    facts = [
        CallSiteFact(
            document_id="doc_1",
            caller=caller,
            target=CallTarget(
                owner=RESTTEMPLATE,
                name="getForObject",
                descriptor="(Ljava/lang/String;Ljava/lang/Class;[Ljava/lang/Object;)Ljava/lang/Object;",
            ),
            invoke_kind="virtual",
            ordinal=0,
            receiver=3,
            result=12,
            arguments=[
                CallArgument(kind="string", value="/billing/balances/{id}"),
                CallArgument(kind="class", symbol=ORDER_VIEW),
                CallArgument(kind="unresolved"),
            ],
        ),
    ]
    workspace = _resolve(tmp_path, facts)
    [endpoint] = [e for e in workspace.query("endpoints") if e["caller"] == caller]
    workspace.close()

    assert (endpoint["method"], endpoint["path"]) == ("GET", "/billing/balances/{id}")
    assert endpoint["direction"] == "outbound"
    assert endpoint["resolution"] == "resolved"
    assert endpoint["handler"] is None
    assert endpoint["peer"] is None
    # D02D-prep spec §1a, Task 1: every row is stamped with the id of the
    # catalog that derived it.
    assert endpoint["catalog_id"] == "spring-resttemplate"
    assert json.loads(endpoint["response_shape"]) == {
        "wire_type": "object",
        "wire_format": "",
        "nullable": True,
        "shape_id": ORDER_VIEW,
    }
    assert endpoint["request_shape"] is None


def test_an_assembled_url_publishes_the_path_half_it_states(tmp_path: Path):
    """`OI-143`, end to end through the engine (spec 2026-10-18 §2, §5).

    `restTemplate.getForObject(parseHost(service) + "/health", …)` — javac emits ONE
    `invokedynamic` whose recipe holds `/health` and one hole, and the hole is a call on a
    parameter that nothing can read. Two separate refusals used to meet here and the row
    derived with `path` NULL:

    * this engine consulted the walk only where a row declared `channel_via`, a HOP, and
      an assembled address is not one — the catalog already named this position. The
      identical miss was found and fixed in `fluent` on 2026-10-17 and never carried here.
    * `url_of` read a `string` argument and nothing else, so a template was unpublishable
      even once the walk had assembled it.

    `partial` and not `resolved`: the host was never read, and `{}` says so in the text.
    """
    caller = "com/acme/http/Client#checkHealth()."
    facts = [
        # The concat itself: one operand, a value no reader can settle (`parseHost(...)`).
        CallSiteFact(
            document_id="doc_1",
            caller=caller,
            target=CallTarget(
                owner="java/lang/invoke/StringConcatFactory#",
                name="makeConcatWithConstants",
                descriptor="(Ljava/lang/String;)Ljava/lang/String;",
            ),
            invoke_kind="static",
            ordinal=0,
            receiver=None,
            result=88,
            arguments=[CallArgument(kind="unresolved", source=86)],
        ),
        CallSiteFact(
            document_id="doc_1",
            caller=caller,
            target=CallTarget(
                owner=RESTTEMPLATE,
                name="getForObject",
                descriptor="(Ljava/lang/String;Ljava/lang/Class;[Ljava/lang/Object;)Ljava/lang/Object;",
            ),
            invoke_kind="virtual",
            ordinal=1,
            receiver=3,
            result=12,
            arguments=[
                CallArgument(kind="concat", source=88, value="{}/health"),
                CallArgument(kind="class", symbol=ORDER_VIEW),
                CallArgument(kind="unresolved"),
            ],
        ),
    ]
    workspace = _resolve(tmp_path, facts)
    [endpoint] = [e for e in workspace.query("endpoints") if e["caller"] == caller]
    workspace.close()

    assert (endpoint["method"], endpoint["path"]) == ("GET", "<host>/health")
    # The authority was never read, so the peer column stays empty rather than carrying a
    # hole dressed as a hostname (§5).
    assert endpoint["peer"] is None
    assert endpoint["resolution"] == "partial"


def _resolve_walked(tmp_path: Path, facts: list):
    """`_resolve`, with the two derived tables the walk's crossing edges read built first —
    `bound_to_parameter` is derived from `call_edges`, and a test whose address lives in a
    CALLER's literal needs it (the pipeline builds both before any engine runs)."""
    write_fact_file(tmp_path / "facts" / "Client.jsonl", _document(), straight_line(facts))
    workspace = DuckDbWorkspace(tmp_path / "ws.duckdb")
    workspace.load_facts(tmp_path / "facts")
    record_return_flows(workspace)
    record_call_edges(workspace)
    skipped = derive_endpoints(workspace, [_catalog()], capabilities=CAPABILITIES)
    assert skipped == []
    return workspace


_WRAPPER = "com/acme/http/Wrapper#"
_SEND_JVM = "(Lorg/springframework/http/HttpMethod;Ljava/lang/String;)V"
_EXCHANGE_JVM = (
    "(Ljava/lang/String;Lorg/springframework/http/HttpMethod;"
    "Lorg/springframework/http/HttpEntity;Ljava/lang/Class;"
    "[Ljava/lang/Object;)Lorg/springframework/http/ResponseEntity;"
)


def _declared_method(owner: str, name: str, jvm: str) -> SymbolFact:
    return SymbolFact(
        document_id="doc_1",
        symbol=_MODULE + method_descriptor(owner, name, jvm),
        construct_kind="method",
        enclosing=_MODULE + owner,
        signature=Signature(parameters=declared_parameters(jvm), returns=TypeRef(symbol="void#")),
    )


@pytest.mark.pins("single_call.the-VERB-rides-the-same-binding-as-the-path")
def test_a_wrapper_handing_both_verb_and_path_through_publishes_each_callers_pair(
    tmp_path: Path, monkeypatch
):
    """`OI-143`'s shape through the engine (spec 2026-10-21 merged values, §3b and its last
    paragraph). `Wrapper#send(method, path)` does `if (path.startsWith("/")) path =
    path.substring(1); exchange(base + path, method, null, OrderView.class)`: the url operand
    is a MERGE of the parameter and `substring`'s result, and the VERB is a parameter too.
    Two callers: `send(GET, "/a")` and `send(POST, "b")`.

    The merge has a root (the parameter — `substring`'s site says its receiver is that
    parameter), so the path resolves to each caller's literal, inexactly; the verb is read
    from the SAME binding as the path, so each row carries its own caller's verb. Measured
    on `apollo-portal` before this read existed: 51 of the wrapper's 61 rows had a path and
    no verb. Both rows `partial` — the host is an unread field and the rendering of the path
    was never read — and nothing here knows what `substring` does.
    """
    send = _MODULE + method_descriptor(_WRAPPER, "send", _SEND_JVM)
    facts = [
        SymbolFact(document_id="doc_1", symbol=_MODULE + _WRAPPER, construct_kind="class"),
        _declared_method(_WRAPPER, "send", _SEND_JVM),
        _declared_method(_WRAPPER, "get", "()V"),
        _declared_method(_WRAPPER, "post", "()V"),
        MethodReturnFact(document_id="doc_1", method=send, ordinal=0, value=None),
        # path.substring(1) — a call ON parameter 1, its result value 10
        CallSiteFact(
            document_id="doc_1",
            caller=send,
            target=CallTarget(
                owner="java/lang/String#", name="substring", descriptor="(I)Ljava/lang/String;"
            ),
            invoke_kind="virtual",
            ordinal=0,
            receiver=None,
            receiver_parameter=1,
            result=10,
            arguments=[CallArgument(kind="number", value=1)],
        ),
        # base + path — the concat whose second operand is the MERGE
        CallSiteFact(
            document_id="doc_1",
            caller=send,
            target=CallTarget(
                owner="java/lang/invoke/StringConcatFactory#",
                name="makeConcatWithConstants",
                descriptor="(Ljava/lang/String;Ljava/lang/String;)Ljava/lang/String;",
            ),
            invoke_kind="static",
            ordinal=1,
            receiver=None,
            result=19,
            arguments=[
                CallArgument(kind="field", symbol=_WRAPPER + "base."),
                CallArgument(
                    kind="merge",
                    candidates=[
                        CallArgument(kind="parameter", value=1),
                        CallArgument(kind="unresolved", source=10),
                    ],
                ),
            ],
        ),
        # exchange(base + path, method, null, OrderView.class)
        CallSiteFact(
            document_id="doc_1",
            caller=send,
            target=CallTarget(owner=RESTTEMPLATE, name="exchange", descriptor=_EXCHANGE_JVM),
            invoke_kind="virtual",
            ordinal=2,
            receiver=3,
            result=12,
            arguments=[
                CallArgument(kind="concat", source=19, value="{}{}"),
                CallArgument(kind="parameter", value=0),
                CallArgument(kind="null"),
                CallArgument(kind="class", symbol=ORDER_VIEW),
                CallArgument(kind="array", elements=[]),
            ],
        ),
        # the two callers
        CallSiteFact(
            document_id="doc_1",
            caller=_MODULE + method_descriptor(_WRAPPER, "get", "()V"),
            target=CallTarget(owner=_WRAPPER, name="send", descriptor=_SEND_JVM),
            invoke_kind="virtual",
            ordinal=0,
            receiver=None,
            result=None,
            arguments=[
                CallArgument(kind="enum", symbol="org/springframework/http/HttpMethod#GET."),
                CallArgument(kind="string", value="/a"),
            ],
        ),
        CallSiteFact(
            document_id="doc_1",
            caller=_MODULE + method_descriptor(_WRAPPER, "post", "()V"),
            target=CallTarget(owner=_WRAPPER, name="send", descriptor=_SEND_JVM),
            invoke_kind="virtual",
            ordinal=0,
            receiver=None,
            result=None,
            arguments=[
                CallArgument(kind="enum", symbol="org/springframework/http/HttpMethod#POST."),
                CallArgument(kind="string", value="b"),
            ],
        ),
    ]
    # Force the client-base join to run so the per-binding `inexact` flag reaches `sent_to`.
    flags = []

    def _record(destination, *args):
        flags.append(args[-1])
        return destination

    monkeypatch.setattr(sc_words, "client_base_of", lambda *args: {})
    monkeypatch.setattr(sc_words, "refuse_options_rung", lambda *args: None)
    monkeypatch.setattr(sc_words, "validate_client_rows", lambda *args: None)
    monkeypatch.setattr(sc_engine, "sent_to", _record)
    # The decision itself is `_inexact_but_whole`'s (these `<host>` rows would say False); the
    # flag the walk answers is what must reach `sent_to`, per binding.
    monkeypatch.setattr(sc_destination, "_inexact_but_whole", lambda answer, read: True)
    workspace = _resolve_walked(tmp_path, facts)
    rows = sorted(
        (e["method"], e["path"], e["resolution"])
        for e in workspace.query("endpoints")
        if e["caller"] == send
    )
    workspace.close()
    assert rows == [("GET", "<host>/a", "partial"), ("POST", "<host>b", "partial")]
    assert flags == [True, True]


def _branched_exchange(url_operand: CallArgument, verb: CallArgument) -> tuple[str, list]:
    """`exchange("http://h" + operand, verb, null, OrderView.class)` in one method, the url
    a concat so the engine reads it through the walk."""
    caller = _MODULE + method_descriptor(_WRAPPER, "branch", "(Z)V")
    facts = [
        SymbolFact(document_id="doc_1", symbol=_MODULE + _WRAPPER, construct_kind="class"),
        _declared_method(_WRAPPER, "branch", "(Z)V"),
        MethodReturnFact(document_id="doc_1", method=caller, ordinal=0, value=None),
        CallSiteFact(
            document_id="doc_1",
            caller=caller,
            target=CallTarget(
                owner="java/lang/invoke/StringConcatFactory#",
                name="makeConcatWithConstants",
                descriptor="(Ljava/lang/String;)Ljava/lang/String;",
            ),
            invoke_kind="static",
            ordinal=0,
            receiver=None,
            result=19,
            arguments=[url_operand],
        ),
        CallSiteFact(
            document_id="doc_1",
            caller=caller,
            target=CallTarget(owner=RESTTEMPLATE, name="exchange", descriptor=_EXCHANGE_JVM),
            invoke_kind="virtual",
            ordinal=1,
            receiver=3,
            result=12,
            arguments=[
                CallArgument(kind="concat", source=19, value="http://h{}"),
                verb,
                CallArgument(kind="null"),
                CallArgument(kind="class", symbol=ORDER_VIEW),
                CallArgument(kind="array", elements=[]),
            ],
        ),
    ]
    return caller, facts


_GET = CallArgument(kind="enum", symbol="org/springframework/http/HttpMethod#GET.")
_POST = CallArgument(kind="enum", symbol="org/springframework/http/HttpMethod#POST.")


@pytest.mark.pins("single_call.a-NARROWED-slot-makes-the-row-narrowed")
def test_a_branch_between_two_verbs_publishes_each_at_narrowed(tmp_path: Path):
    """Ruling 7 through the engine: `exchange(url, c ? GET : POST, …)`. The walk lists both
    verbs, each `narrowed`, and the row for each is `narrowed` — one of the two is sent —
    where the address alone, read whole, would have said `resolved`."""
    caller, facts = _branched_exchange(
        CallArgument(kind="string", value="/x"),
        CallArgument(kind="merge", candidates=[_GET, _POST]),
    )
    workspace = _resolve_walked(tmp_path, facts)
    rows = sorted(
        (e["method"], e["peer"], e["path"], e["resolution"])
        for e in workspace.query("endpoints")
        if e["caller"] == caller
    )
    workspace.close()
    assert rows == [("GET", "h", "/x", "narrowed"), ("POST", "h", "/x", "narrowed")]


def test_a_branch_between_two_paths_publishes_each_at_narrowed(tmp_path: Path):
    """Ruling 7 through `_joined`: `"http://h" + (c ? "/a" : "/b")` fills its hole with each
    candidate and both templates are `narrowed`."""
    caller, facts = _branched_exchange(
        CallArgument(
            kind="merge",
            candidates=[
                CallArgument(kind="string", value="/a"),
                CallArgument(kind="string", value="/b"),
            ],
        ),
        _GET,
    )
    workspace = _resolve_walked(tmp_path, facts)
    rows = sorted(
        (e["method"], e["peer"], e["path"], e["resolution"])
        for e in workspace.query("endpoints")
        if e["caller"] == caller
    )
    workspace.close()
    assert rows == [("GET", "h", "/a", "narrowed"), ("GET", "h", "/b", "narrowed")]


# --- 2. exchange: an enum verb, the HttpEntity hop, and the PTR response --


def _batch_facts(caller: str) -> list:
    return [
        # new OrderRequest()
        CallSiteFact(
            document_id="doc_1",
            caller=caller,
            target=CallTarget(owner=ORDER_REQUEST, name="<init>", descriptor="()V"),
            invoke_kind="special",
            ordinal=0,
            receiver=8,
            result=None,
            arguments=[],
        ),
        # new HttpEntity<>(orderRequest)
        CallSiteFact(
            document_id="doc_1",
            caller=caller,
            target=CallTarget(
                owner="org/springframework/http/HttpEntity#",
                name="<init>",
                descriptor="(Ljava/lang/Object;)V",
            ),
            invoke_kind="special",
            ordinal=1,
            receiver=6,
            result=None,
            arguments=[CallArgument(kind="instance", source=8, symbol=ORDER_REQUEST)],
        ),
        # new ParameterizedTypeReference<List<OrderView>>() {}
        CallSiteFact(
            document_id="doc_1",
            caller=caller,
            target=CallTarget(
                owner="com/acme/http/Client$1#",
                name="<init>",
                descriptor="(Lcom/acme/http/Client;)V",
            ),
            invoke_kind="special",
            ordinal=2,
            receiver=12,
            result=None,
            arguments=[CallArgument(kind="unresolved")],
        ),
        # restTemplate.exchange(url, HttpMethod.POST, entity, ptr)
        CallSiteFact(
            document_id="doc_1",
            caller=caller,
            target=CallTarget(
                owner=RESTTEMPLATE,
                name="exchange",
                descriptor=(
                    "(Ljava/lang/String;Lorg/springframework/http/HttpMethod;"
                    "Lorg/springframework/http/HttpEntity;"
                    "Lorg/springframework/core/ParameterizedTypeReference;"
                    "[Ljava/lang/Object;)Lorg/springframework/http/ResponseEntity;"
                ),
            ),
            invoke_kind="virtual",
            ordinal=3,
            receiver=3,
            result=18,
            arguments=[
                CallArgument(kind="string", value="/billing/batch"),
                CallArgument(kind="enum", symbol="org/springframework/http/HttpMethod#POST."),
                CallArgument(
                    kind="instance", source=6, symbol="org/springframework/http/HttpEntity#"
                ),
                CallArgument(kind="instance", source=12, symbol="com/acme/http/Client$1#"),
                CallArgument(kind="unresolved"),
            ],
        ),
    ]


def _ptr_symbol_fact(document_id: str = "doc_1") -> SymbolFact:
    """The anonymous PTR subclass's own symbol fact: its declared generic
    supertype names the payload (D00 §5a; D02 §2h)."""
    return SymbolFact(
        document_id=document_id,
        symbol="com/acme/http/Client$1#",
        construct_kind="class",
        supertype=TypeRef(
            symbol="org/springframework/core/ParameterizedTypeReference#",
            nullable=True,
            nullable_resolution="resolved",
            wire_type="object",
            wire_format="",
            arguments=[
                TypeRef(
                    symbol="java/util/List#",
                    nullable=True,
                    nullable_resolution="resolved",
                    wire_type="array",
                    wire_format="",
                    arguments=[
                        TypeRef(
                            symbol=ORDER_VIEW,
                            nullable=True,
                            nullable_resolution="resolved",
                            wire_type="object",
                            wire_format="",
                        )
                    ],
                )
            ],
        ),
    )


def test_exchange_resolves_the_enum_verb_the_http_entity_hop_and_the_ptr_response(
    tmp_path: Path,
):
    caller = "com/acme/http/Client#batchSettlements()."
    facts = [*_batch_facts(caller), _ptr_symbol_fact()]
    workspace = _resolve(tmp_path, facts)
    [endpoint] = [e for e in workspace.query("endpoints") if e["caller"] == caller]
    workspace.close()

    assert (endpoint["method"], endpoint["path"]) == ("POST", "/billing/batch")
    assert endpoint["resolution"] == "resolved"
    # The HttpEntity one-hop: the linked constructor's own payload_ctor_arg
    # (0) is the OrderRequest instance built inline.
    assert json.loads(endpoint["request_shape"]) == {
        "wire_type": "object",
        "wire_format": "",
        "nullable": True,
        "shape_id": ORDER_REQUEST,
    }
    # The PTR follow: the anonymous subclass's own declared supertype names
    # List<OrderView>, fed to shape_rows.wire_descriptor_of exactly as a field
    # reference — the array-ness survives, and the item roots OrderView.
    assert json.loads(endpoint["response_shape"]) == {
        "wire_type": "array",
        "wire_format": "",
        "nullable": True,
        "item": {
            "wire_type": "object",
            "wire_format": "",
            "nullable": True,
            "shape_id": ORDER_VIEW,
        },
    }


# --- Task 10 hardening: PTR/supertype resolution -------------------------
#
# Task 9 delivered the `supertypes` named query and the carrier walk inside
# `argument_descriptor`'s `type_carrier` path (`contracts.py`). These three
# tests gate that delivery from a reviewer's seat rather than the
# implementer's: a bare (non-collection) carrier payload, the honest-`None`
# answer for an `instance` this catalog's carrier/wrapper rules cannot open,
# and the workspace-wide reach of the `supertypes` join across documents.


def test_a_bare_ptr_carrier_resolves_an_object_descriptor_and_the_shape_expands(
    tmp_path: Path,
):
    """D02 §2h's PTR follow for the non-collection case: `new
    ParameterizedTypeReference<OrderView>() {}` — no `List` around the
    payload — must still root at `OrderView` itself as an object descriptor.
    `test_exchange_resolves_...` above already proves the carrier walk for a
    `List<OrderView>` supertype; this proves `_reference_of`'s `carried[0]`
    feeds `wire_descriptor_of` a bare (non-array) reference just as directly, since
    nothing about the one-hop follow is collection-specific. `OrderView`
    carries a real field fact here, unlike the class-literal tests above, so
    the shape assertions also prove this call-only root genuinely expands —
    `shapes`/`shape_fields` rows behind the `shape_id`, not a dangling
    reference (Task 9 review, Finding C1, mutation-caught again here: a
    broken `carried[0]` index, or a carrier walk that forgot to feed
    `wire_descriptor_of`, would either raise, describe the wrong symbol, or leave
    `OrderView` absent from `shapes` entirely — any of which fails this
    test)."""
    caller = "com/acme/http/Client#getSingleObject()."
    anonymous = "com/acme/http/Client$2#"
    facts = [
        SymbolFact(document_id="doc_1", symbol=_MODULE + ORDER_VIEW, construct_kind="class"),
        SymbolFact(
            document_id="doc_1",
            symbol=_MODULE + ORDER_VIEW + "id.",
            construct_kind="field",
            enclosing=_MODULE + ORDER_VIEW,
            signature=Signature(
                returns=TypeRef(
                    symbol="java/lang/String#",
                    wire_type="string",
                    wire_format="",
                    nullable=True,
                    nullable_resolution="resolved",
                )
            ),
        ),
        # new ParameterizedTypeReference<OrderView>() {}
        CallSiteFact(
            document_id="doc_1",
            caller=caller,
            target=CallTarget(
                owner=anonymous, name="<init>", descriptor="(Lcom/acme/http/Client;)V"
            ),
            invoke_kind="special",
            ordinal=0,
            receiver=12,
            result=None,
            arguments=[CallArgument(kind="unresolved")],
        ),
        # restTemplate.postForEntity(url, orderRequest.class, ptr)
        CallSiteFact(
            document_id="doc_1",
            caller=caller,
            target=CallTarget(
                owner=RESTTEMPLATE,
                name="postForEntity",
                descriptor=(
                    "(Ljava/lang/String;Ljava/lang/Object;"
                    "Ljava/lang/Class;[Ljava/lang/Object;)"
                    "Lorg/springframework/http/ResponseEntity;"
                ),
            ),
            invoke_kind="virtual",
            ordinal=1,
            receiver=3,
            result=18,
            arguments=[
                CallArgument(kind="string", value="/billing/single-object"),
                CallArgument(kind="class", symbol=ORDER_REQUEST),
                CallArgument(kind="instance", source=12, symbol=anonymous),
                CallArgument(kind="unresolved"),
            ],
        ),
        SymbolFact(
            document_id="doc_1",
            symbol=anonymous,
            construct_kind="class",
            supertype=TypeRef(
                symbol="org/springframework/core/ParameterizedTypeReference#",
                nullable=True,
                nullable_resolution="resolved",
                wire_type="object",
                wire_format="",
                arguments=[
                    TypeRef(
                        symbol=ORDER_VIEW,
                        nullable=True,
                        nullable_resolution="resolved",
                        wire_type="object",
                        wire_format="",
                    )
                ],
            ),
        ),
    ]
    write_fact_file(tmp_path / "facts" / "Client.jsonl", _document(), straight_line(facts))
    workspace = DuckDbWorkspace(tmp_path / "ws.duckdb")
    workspace.load_facts(tmp_path / "facts")
    catalog = _catalog()
    skipped = derive_endpoints(workspace, [catalog], capabilities=CAPABILITIES)
    assert skipped == []
    expanded = derive_endpoint_shapes(workspace, [catalog], capabilities=CAPABILITIES)
    [endpoint] = [e for e in workspace.query("endpoints") if e["caller"] == caller]
    shape_ids = {s["shape_id"] for s in workspace.query("shapes")}
    order_view_fields = {
        f["wire_name"] for f in workspace.query("shape_fields") if f["shape_id"] == ORDER_VIEW
    }
    workspace.close()

    assert endpoint["resolution"] == "resolved"
    assert json.loads(endpoint["response_shape"]) == {
        "wire_type": "object",
        "wire_format": "",
        "nullable": True,
        "shape_id": ORDER_VIEW,
    }
    assert ORDER_VIEW in shape_ids
    assert order_view_fields == {"id"}
    assert ORDER_VIEW not in expanded.unexpanded_types


def test_an_instance_of_a_type_with_no_supertype_fact_honestly_resolves_no_payload(
    tmp_path: Path,
):
    """`argument_descriptor` must stay honest, never guess, when an
    `instance` argument's own type carries no `supertype` fact at all — the
    ordinary case for a JDK/framework type this catalog never scanned, such
    as a `ResponseEntity` built inline and passed on rather than returned.
    `workspace_types.supertypes.get(symbol)` misses; the type is not a
    declared `call_wrappers` entry either; `_reference_of` falls to
    `bare_reference`, which `root_type` then finds *is* one of the
    catalog's own declared `wrappers` (`ResponseEntity`) with nothing
    visible at its payload position — the same "declared envelope, nothing
    inside it" answer `payload_descriptor_under` already gives an erased
    `ResponseEntity` return type (D02 §2a). `None`, not a crash and not a
    shape describing `ResponseEntity` itself.

    This capture succeeds as a *capture* (`kind` is `instance`, never
    `unresolved`) — I1 governs a capture the scanner could not read, not one
    that was read and honestly names no payload — so it alone would not
    drop the row. To also exercise I1's row-level drop on the very same
    row, `body_arg` is a genuinely unresolved capture here (a passed-through
    parameter, mirroring `test_an_unresolved_body_capture_drops_...` above);
    the two assertions below are independent proofs on the same row: the
    `response_shape` column reads `None` because of the wrapper-envelope
    rule, while `resolution` reads `unresolved` because of `body_arg`'s
    separate failure — proving `argument_descriptor`'s honest-`None` answer
    for this instance neither masks nor depends on a different capture's
    own failure on the same call site."""
    caller = "com/acme/http/Client#submitWrapped()."
    facts = [
        CallSiteFact(
            document_id="doc_1",
            caller=caller,
            target=CallTarget(
                owner=RESTTEMPLATE,
                name="postForObject",
                descriptor=(
                    "(Ljava/lang/String;Ljava/lang/Object;"
                    "Ljava/lang/Class;[Ljava/lang/Object;)Ljava/lang/Object;"
                ),
            ),
            invoke_kind="virtual",
            ordinal=0,
            receiver=3,
            result=9,
            arguments=[
                CallArgument(kind="string", value="/billing/wrapped-response"),
                CallArgument(kind="unresolved"),
                CallArgument(
                    kind="instance",
                    source=9,
                    symbol="org/springframework/http/ResponseEntity#",
                ),
                CallArgument(kind="unresolved"),
            ],
        ),
    ]
    workspace = _resolve(tmp_path, facts)
    [endpoint] = [e for e in workspace.query("endpoints") if e["caller"] == caller]
    workspace.close()

    assert (endpoint["method"], endpoint["path"]) == ("POST", "/billing/wrapped-response")
    assert endpoint["resolution"] == "unresolved"
    assert endpoint["response_shape"] is None


def test_a_carrier_subtype_declared_in_a_different_document_still_resolves(
    tmp_path: Path,
):
    """The `supertypes` named query (`storage/duckdb/fact_queries.py`) reads
    `raw_facts` across the whole workspace, never scoped to one document —
    proved by moving the anonymous PTR subclass's own symbol fact (which
    `_batch_facts`' `exchange` call references by symbol alone) into a
    SEPARATE document from the call site itself. A query accidentally
    scoped to the call site's own `document_id` — a plausible mistake a
    per-document join invites, and one `test_exchange_resolves_...` above
    cannot catch, since its symbol fact and call site already share
    `doc_1` — would silently miss this join and describe the same
    `List<OrderView>` payload as unresolved instead; this test is the one
    that would fail if that regressed."""
    caller = "com/acme/http/Client#batchSettlementsAcrossDocuments()."
    write_fact_file(
        tmp_path / "facts" / "Client.jsonl", _document("doc_1"), straight_line(_batch_facts(caller))
    )
    write_fact_file(
        tmp_path / "facts" / "Types.jsonl",
        _document("doc_2", relative_path="com/acme/http/Types.java"),
        [_ptr_symbol_fact(document_id="doc_2")],
    )
    workspace = DuckDbWorkspace(tmp_path / "ws.duckdb")
    workspace.load_facts(tmp_path / "facts")
    skipped = derive_endpoints(workspace, [_catalog()], capabilities=CAPABILITIES)
    assert skipped == []
    [endpoint] = [e for e in workspace.query("endpoints") if e["caller"] == caller]
    workspace.close()

    assert endpoint["resolution"] == "resolved"
    assert json.loads(endpoint["response_shape"]) == {
        "wire_type": "array",
        "wire_format": "",
        "nullable": True,
        "item": {
            "wire_type": "object",
            "wire_format": "",
            "nullable": True,
            "shape_id": ORDER_VIEW,
        },
    }


# --- 3. a variable url: the row still derives, unresolved -----------------


def test_a_variable_url_still_derives_the_row_unresolved(tmp_path: Path):
    caller = "com/acme/http/Client#removeSomething()."
    facts = [
        CallSiteFact(
            document_id="doc_1",
            caller=caller,
            target=CallTarget(
                owner=RESTTEMPLATE,
                name="delete",
                descriptor="(Ljava/lang/String;[Ljava/lang/Object;)V",
            ),
            invoke_kind="virtual",
            ordinal=0,
            receiver=3,
            result=None,
            # TWO arguments, matching the descriptor above: `delete(url)` is a
            # VARARGS call, so `javac` passes an empty `Object[]` and the call
            # site records it as its own `array` argument (capability 9.15).
            # The list used to carry one, which no real call site does — the
            # arity-less row it was written against matched it anyway
            # (descriptor sweep R4).
            arguments=[CallArgument(kind="unresolved"), CallArgument(kind="array", elements=[])],
        ),
    ]
    workspace = _resolve(tmp_path, facts)
    [endpoint] = [e for e in workspace.query("endpoints") if e["caller"] == caller]
    workspace.close()

    # "This method calls something over HTTP" is true and useful on its own
    # (D02 §2): the row derives even though the template could not be read.
    assert endpoint["method"] == "DELETE"
    assert endpoint["path"] is None
    assert endpoint["resolution"] == "unresolved"


# --- 4. two identical calls in one method dedup to one row ----------------


def test_two_identical_calls_in_one_method_dedup_to_one_row(tmp_path: Path):
    caller = "com/acme/http/Client#getBalanceTwice()."

    def _call(ordinal: int, receiver: int, result: int) -> CallSiteFact:
        return CallSiteFact(
            document_id="doc_1",
            caller=caller,
            target=CallTarget(
                owner=RESTTEMPLATE,
                name="getForObject",
                descriptor="(Ljava/lang/String;Ljava/lang/Class;[Ljava/lang/Object;)Ljava/lang/Object;",
            ),
            invoke_kind="virtual",
            ordinal=ordinal,
            receiver=receiver,
            result=result,
            arguments=[
                CallArgument(kind="string", value="/billing/duplicate"),
                CallArgument(kind="class", symbol=ORDER_VIEW),
                CallArgument(kind="unresolved"),
            ],
        )

    facts = [_call(0, 3, 12), _call(1, 3, 15)]
    workspace = _resolve(tmp_path, facts)
    rows = [e for e in workspace.query("endpoints") if e["path"] == "/billing/duplicate"]
    workspace.close()

    assert len(rows) == 1


# --- I1: a declared capture that fails to resolve drops the row's own
# resolution (checkpoint ruling I1) — the url stays independently correct,
# and a different, successfully-resolved column on the very same row keeps
# its real value. ------------------------------------------------------


def test_an_unresolved_body_capture_drops_the_rows_resolution_but_keeps_the_url(
    tmp_path: Path,
):
    """Mirrors the real fixture's `postForObject` exactly: `settlement` is a
    passed-through method parameter, not a literal or a `NEW`, so the
    scanner records it as `unresolved` (D00 §5) even though the url is a
    plain string. Before I1, this NULLed `request_shape` while leaving
    `resolution` at `resolved` — indistinguishable from a call that
    genuinely declares no body, violating D01's one-meaning-per-NULL rule.
    After I1: the row's own `resolution` drops to `unresolved`; `path`
    still carries the known template (the url's own answer is untouched by
    a *different* capture's failure); and `response_shape` — a separately
    resolved capture on the same row — still carries its real descriptor,
    proving the two columns stay independently meaningful even once the row
    itself reads `unresolved`."""
    caller = "com/acme/http/Client#submitSettlement()."
    facts = [
        CallSiteFact(
            document_id="doc_1",
            caller=caller,
            target=CallTarget(
                owner=RESTTEMPLATE,
                name="postForObject",
                descriptor=(
                    "(Ljava/lang/String;Ljava/lang/Object;"
                    "Ljava/lang/Class;[Ljava/lang/Object;)Ljava/lang/Object;"
                ),
            ),
            invoke_kind="virtual",
            ordinal=0,
            receiver=3,
            result=9,
            arguments=[
                CallArgument(kind="string", value="/billing/settlements"),
                CallArgument(kind="unresolved"),
                CallArgument(kind="class", symbol=ORDER_VIEW),
                CallArgument(kind="unresolved"),
            ],
        ),
    ]
    workspace = _resolve(tmp_path, facts)
    [endpoint] = [e for e in workspace.query("endpoints") if e["caller"] == caller]
    workspace.close()

    assert (endpoint["method"], endpoint["path"]) == ("POST", "/billing/settlements")
    assert endpoint["resolution"] == "unresolved"
    assert endpoint["request_shape"] is None
    assert json.loads(endpoint["response_shape"]) == {
        "wire_type": "object",
        "wire_format": "",
        "nullable": True,
        "shape_id": ORDER_VIEW,
    }


# --- C1: a payload type reached only through a call site's own arguments
# still gets expanded — never a shape_id with nothing behind it. -----------


def test_a_call_only_payload_type_still_reaches_shape_expansion(tmp_path: Path):
    """Reviewer-proved gap (Task 9 review, Finding C1): a response type
    reached only through a call site's own arguments (D02 §2h) — never
    through any handler's declared signature — must still get expanded.

    Before the fix, `derive_endpoint_shapes`'s per-resolve `shapes_reset`
    (which runs *after* `derive_endpoints`, and therefore after
    `single_call.run`, unconditionally) wiped whatever `single_call`'s own
    `referenced` accumulator reached — that accumulator was built and
    threaded through `CallFacts`, and then never read by anything that ran
    after the reset. The endpoint row still named a `shape_id`; the
    `shapes`/`shape_fields` rows behind it simply did not exist. This test
    proves both halves: a field-bearing call-only type gets real
    `shapes`/`shape_fields` rows, and a call-only type with no field facts
    at all still gets an open `shapes` row and is named in
    `unexpanded_types` — reported as a gap, never silently dropped."""
    call_only = "com/acme/http/CallOnly#"
    unexpandable = "com/acme/http/Unexpandable#"
    only_caller = "com/acme/http/Client#getOnly()."
    gone_caller = "com/acme/http/Client#getUnexpandable()."
    facts = [
        SymbolFact(document_id="doc_1", symbol=_MODULE + call_only, construct_kind="class"),
        SymbolFact(
            document_id="doc_1",
            symbol=_MODULE + call_only + "note.",
            construct_kind="field",
            enclosing=_MODULE + call_only,
            signature=Signature(
                returns=TypeRef(
                    symbol="java/lang/String#",
                    wire_type="string",
                    wire_format="",
                    nullable=True,
                    nullable_resolution="resolved",
                )
            ),
        ),
        CallSiteFact(
            document_id="doc_1",
            caller=only_caller,
            target=CallTarget(
                owner=RESTTEMPLATE,
                name="getForObject",
                descriptor="(Ljava/lang/String;Ljava/lang/Class;[Ljava/lang/Object;)Ljava/lang/Object;",
            ),
            invoke_kind="virtual",
            ordinal=0,
            receiver=3,
            result=12,
            arguments=[
                CallArgument(kind="string", value="/only/thing"),
                CallArgument(kind="class", symbol=call_only),
                CallArgument(kind="unresolved"),
            ],
        ),
        # A second call-only response type with no symbol fact at all — no
        # field list, no class fact — the real "third-party type nobody
        # described" case D02 §2g and D2 already name for a signature-rooted
        # payload, now proven for a call-site-rooted one too.
        CallSiteFact(
            document_id="doc_1",
            caller=gone_caller,
            target=CallTarget(
                owner=RESTTEMPLATE,
                name="getForObject",
                descriptor="(Ljava/lang/String;Ljava/lang/Class;[Ljava/lang/Object;)Ljava/lang/Object;",
            ),
            invoke_kind="virtual",
            ordinal=0,
            receiver=3,
            result=13,
            arguments=[
                CallArgument(kind="string", value="/unexpandable/thing"),
                CallArgument(kind="class", symbol=unexpandable),
                CallArgument(kind="unresolved"),
            ],
        ),
    ]
    write_fact_file(tmp_path / "facts" / "Client.jsonl", _document(), straight_line(facts))
    workspace = DuckDbWorkspace(tmp_path / "ws.duckdb")
    workspace.load_facts(tmp_path / "facts")
    catalog = _catalog()
    skipped = derive_endpoints(workspace, [catalog], capabilities=CAPABILITIES)
    assert skipped == []
    expanded = derive_endpoint_shapes(workspace, [catalog], capabilities=CAPABILITIES)
    shape_ids = {s["shape_id"] for s in workspace.query("shapes")}
    call_only_fields = {
        f["wire_name"] for f in workspace.query("shape_fields") if f["shape_id"] == call_only
    }
    workspace.close()

    assert call_only in shape_ids
    assert call_only_fields == {"note"}
    assert unexpandable in shape_ids
    assert unexpandable in expanded.unexpanded_types


# --- I2: a verb nobody could read is a NULL column, never a dropped row ----


def test_an_unreadable_verb_derives_the_row_with_a_null_method(tmp_path: Path):
    """Reviewer-proved gap (final review, I2): `exchange` states its verb in
    an argument, and a caller that passes its own `HttpMethod` parameter
    through gives the scanner nothing to read — the compiler's honest
    `unresolved`. The row was silently dropped, so a method that demonstrably
    calls something over HTTP disappeared from the answer on the strength of
    the one column nobody could fill.

    Everything else here is readable — the url, the body's own instance, the
    class-literal response — so `resolution: unresolved` can only be the
    verb's doing, and `method` NULL is where that failure is recorded. The
    same discipline the url already had (D02 §2, and CP-2's NULL path):
    unresolved is an answer, never an omission."""
    caller = "com/acme/http/Client#callWithPassedVerb()."
    facts = [
        CallSiteFact(
            document_id="doc_1",
            caller=caller,
            target=CallTarget(
                owner=RESTTEMPLATE,
                name="exchange",
                descriptor=(
                    "(Ljava/lang/String;Lorg/springframework/http/HttpMethod;"
                    "Lorg/springframework/http/HttpEntity;"
                    "Ljava/lang/Class;[Ljava/lang/Object;)"
                    "Lorg/springframework/http/ResponseEntity;"
                ),
            ),
            invoke_kind="virtual",
            ordinal=0,
            receiver=3,
            result=12,
            arguments=[
                CallArgument(kind="string", value="/billing/passed-verb"),
                # The verb, arriving as this method's own parameter.
                CallArgument(kind="unresolved"),
                CallArgument(kind="instance", source=6, symbol=ORDER_REQUEST),
                CallArgument(kind="class", symbol=ORDER_VIEW),
                CallArgument(kind="unresolved"),
            ],
        ),
    ]
    workspace = _resolve(tmp_path, facts)
    [endpoint] = [e for e in workspace.query("endpoints") if e["caller"] == caller]
    workspace.close()

    assert endpoint["method"] is None
    assert endpoint["path"] == "/billing/passed-verb"
    assert endpoint["resolution"] == "unresolved"
    assert endpoint["direction"] == "outbound"
    # The payloads were readable and are still recorded: a NULL verb is one
    # column's answer, not a reason to discard the rest of the row.
    assert json.loads(str(endpoint["request_shape"]))["shape_id"] == ORDER_REQUEST
    assert json.loads(str(endpoint["response_shape"]))["shape_id"] == ORDER_VIEW


# --- C1 + I5: what a bare call argument projects to ------------------------
#
# A `class` literal and a constructed `instance` reach payload rooting as a
# bare symbol, because the extractor's wire projection rides on a type
# reference (D00 §5a) and a call argument carries none. Before the fix every
# one of them was described as `wire_type: object` — a shape claim about
# `String`, about `Void`, and about an array — and a literal argument was
# described as no payload at all. Both halves must now answer exactly what a
# scanned field of the same type answers.

_URL_ARGUMENT = CallArgument(kind="string", value="/billing/payload-case")
_STRING_SCALAR = {"wire_type": "string", "wire_format": "", "nullable": True}
_ORDER_VIEW_OBJECT = {
    "wire_type": "object",
    "wire_format": "",
    "nullable": True,
    "shape_id": ORDER_VIEW,
}

# (case, catalog method, the arguments after the url, request, response).
_PAYLOAD_CASES = [
    (
        "a String class literal is the string it names, never an object shape",
        "getForObject",
        [CallArgument(kind="class", symbol="java/lang/String#")],
        None,
        _STRING_SCALAR,
    ),
    (
        "a boxed primitive keeps the width the wire cares about",
        "getForObject",
        [CallArgument(kind="class", symbol="java/lang/Integer#")],
        None,
        {"wire_type": "integer", "wire_format": "int32", "nullable": True},
    ),
    (
        "a Void response is no payload, not a type nobody can expand",
        "getForObject",
        [CallArgument(kind="class", symbol="java/lang/Void#")],
        None,
        None,
    ),
    (
        "an array literal is an array of what it holds",
        "getForObject",
        [CallArgument(kind="class", symbol="java/lang/String#[]")],
        None,
        {"wire_type": "array", "wire_format": "", "nullable": True, "item": _STRING_SCALAR},
    ),
    (
        "an array of a payload type still roots the shape it holds",
        "getForObject",
        [CallArgument(kind="class", symbol=ORDER_VIEW + "[]")],
        None,
        {
            "wire_type": "array",
            "wire_format": "",
            "nullable": True,
            "item": _ORDER_VIEW_OBJECT,
        },
    ),
    (
        "a known type still resolves through the catalog's own entry",
        "getForObject",
        [CallArgument(kind="class", symbol="java/time/Instant#")],
        None,
        {"wire_type": "string", "wire_format": "date-time", "nullable": True},
    ),
    (
        "a bare String body is a string on a resolved row, never NULL",
        "postForObject",
        [
            CallArgument(kind="string", value="{}"),
            CallArgument(kind="class", symbol=ORDER_VIEW),
        ],
        # `nullable: False`, unlike the class literal above: a literal is a
        # value the call site passes, and an absent one is D00 §5's own
        # `null` kind instead.
        {"wire_type": "string", "wire_format": "", "nullable": False},
        _ORDER_VIEW_OBJECT,
    ),
]

# The erased descriptor of the overload each case above actually calls (javap
# -p -s, spring-web 6.1.6). One descriptor served every case until the sweep
# (R4), which was wrong for the `postForObject` row — it named `getForObject`'s
# parameter list beside a four-argument `postForObject` call — and invisible
# while the rows carried no `arity` and no `descriptor` to check it against.
_PAYLOAD_DESCRIPTORS = {
    "getForObject": "(Ljava/lang/String;Ljava/lang/Class;[Ljava/lang/Object;)Ljava/lang/Object;",
    "postForObject": (
        "(Ljava/lang/String;Ljava/lang/Object;Ljava/lang/Class;[Ljava/lang/Object;)"
        "Ljava/lang/Object;"
    ),
}


@pytest.mark.parametrize(
    ("case", "name", "arguments", "request_shape", "response_shape"),
    _PAYLOAD_CASES,
    ids=[case[0] for case in _PAYLOAD_CASES],
)
def test_a_bare_call_argument_projects_to_what_a_scanned_field_of_that_type_would(
    tmp_path: Path,
    case: str,
    name: str,
    arguments: list,
    request_shape: dict | None,
    response_shape: dict | None,
):
    """Reviewer-proved gap (final review, C1 and I5). Every row here is a
    payload a real call site states outright, and each was answered wrongly
    before: `String.class` and `Integer.class` claimed an object shape (and
    were then reported as types nobody could expand); `Void.class` claimed a
    payload for a call that returns none; `String[].class` claimed an object
    rather than an array, losing the element entirely; and a literal body
    resolved to no payload at all, which made NULL mean two things at once
    on a `resolved` row.

    The answers come from the two places that already own them: the
    catalog's own `known_types`, which is where the serialiser's scalar
    knowledge lives (D02 §2g) and which now declares the same wire types and
    formats the extractor's projection emits, and D00 §5's argument kinds,
    which name a literal's type on their own. `Instant` is in the table to
    prove the pre-existing `known_types` path is untouched by either."""
    caller = f"com/acme/http/Client#case{abs(hash(case))}()."
    facts = [
        CallSiteFact(
            document_id="doc_1",
            caller=caller,
            target=CallTarget(
                owner=RESTTEMPLATE,
                name=name,
                descriptor=_PAYLOAD_DESCRIPTORS[name],
            ),
            invoke_kind="virtual",
            ordinal=0,
            receiver=3,
            result=12,
            arguments=[_URL_ARGUMENT, *arguments, CallArgument(kind="unresolved")],
        ),
    ]
    catalog = _catalog()
    workspace = _resolve(tmp_path, facts, catalog)
    expanded = derive_endpoint_shapes(workspace, [catalog], capabilities=CAPABILITIES)
    [endpoint] = [e for e in workspace.query("endpoints") if e["caller"] == caller]
    workspace.close()

    assert endpoint["resolution"] == "resolved"
    assert _descriptor(endpoint["request_shape"]) == request_shape
    assert _descriptor(endpoint["response_shape"]) == response_shape
    # The other half of C1: a type that is a scalar on the wire is never
    # rooted as a shape, so the report stops naming it as a payload type
    # nobody could expand. (`OrderView` itself has no field facts here and is
    # reported, correctly, exactly as it always was.)
    assert [name for name in expanded.unexpanded_types if str(name).startswith("java/")] == []


def _descriptor(column: object) -> dict | None:
    return None if column is None else json.loads(str(column))


# --- The shared url split (CP-2), unit-tested directly ---------------------


def test_split_url_reads_an_absolute_url_as_peer_and_path():
    assert split_url("http://billing.internal/v1/invoices") == (
        "billing.internal",
        "/v1/invoices",
    )


def test_split_url_leaves_a_relative_url_path_only_with_no_peer():
    assert split_url("/billing/settlements/{id}") == (None, "/billing/settlements/{id}")


def test_split_url_reads_an_absolute_url_with_no_path_as_an_empty_path():
    assert split_url("https://billing.internal") == ("billing.internal", "")


@pytest.mark.pins("redaction.a-PEER-never-carries-url-userinfo")
def test_split_url_drops_userinfo_from_the_peer():
    """RFC 3986 §3.2: an authority is `[userinfo "@"] host [":" port]`, and the peer is the
    service the call reaches — the host and port. A credential written into the URL
    (`https://svc:s3cret@billing.internal/…`) is never part of WHICH service is called, and
    keeping it put the password into `endpoints.peer`, from where every exit published it:
    the redactor strips userinfo only after a `scheme://`, and the split had removed the
    scheme (found 2026-10-23). The path keeps nothing of the authority either way."""
    assert split_url("https://svc:s3cret@billing.internal/invoices") == (
        "billing.internal",
        "/invoices",
    )
    assert split_url("http://token@billing.internal:8443") == ("billing.internal:8443", "")
    assert split_url("//svc:s3cret@billing/x") == ("billing", "/x")
    # A templated host or port is still host and port (review, 2026-10-23): a shape test on
    # the remainder kept the credential of `http://svc:s3cret@billing:{port}/x`.
    assert split_url("http://svc:s3cret@billing:{port}/x") == ("billing:{port}", "/x")
    assert split_url("http://svc:s3cret@${billing.host:localhost}/x") == (
        "${billing.host:localhost}",
        "/x",
    )


def test_a_hole_in_the_userinfo_leaves_the_peer_read():
    """`"http://" + credentials + "@billing/x"`: the hole is in the userinfo, which is never
    part of the peer, so the host WAS read and the address is resolved. Before 2026-10-23
    the userinfo stayed in the authority and its hole made the whole authority unread
    (`partial`, peer NULL) — an address the code states fully, reported as half-known."""
    assert url_of({"kind": EXPRESSION, "value": "http://{}@billing/x"}) == (
        "billing",
        "/x",
        "resolved",
    )
    assert url_of({"kind": EXPRESSION, "value": "http://{}:{}@billing/x"}) == (
        "billing",
        "/x",
        "resolved",
    )


# --- Spec 2026-10-18: a partly-known address publishes at `partial` --------


@pytest.mark.pins("arguments.an-unreadable-HOST-is-NAMED-not-a-bare-hole")
def test_a_template_with_a_hole_and_read_text_publishes_at_partial():
    """`OI-143`'s whole point. `parseHost(service) + "/health"` assembles an address whose
    host nobody can read and whose PATH the source states, and until 2026-10-18 the row
    carried `path` NULL — "this method calls something over HTTP", and nothing more. The
    path was in the bytecode the entire time.

    **The hole is NAMED `<host>`, not left as `{}`** (ruled by the user 2026-10-18). A bare
    `{}` can mean anything — a host, a path segment, a query value — so a reader cannot act
    on it and cannot tell it from a bug in this reader. `<host>` says which half was not
    read. Angle brackets rather than braces because `{name}` is URI-template syntax in every
    framework here: `{petId}` is a variable the FRAMEWORK substitutes per request, and a
    `{host}` would be indistinguishable from a path variable called host — to a reader and
    to `derive_endpoints`, which reads variable names out of `{…}`.
    """
    assert url_of({"kind": "expression", "value": "{}/health"}) == (
        None,
        "<host>/health",
        "partial",
    )


def test_a_template_whose_authority_was_read_keeps_its_peer():
    """`"http://host/" + path` knows exactly where the authority ends, so the peer column
    is not in doubt and only the path half is partly known."""
    assert url_of({"kind": "expression", "value": "http://host/{}/orders"}) == (
        "host",
        # The INTERIOR hole stays `{}`: it is a runtime value in a path segment, which is
        # what `{}` honestly says. Only a LEADING hole is the host, because that is the only
        # position where the authority can have gone unread.
        "/{}/orders",
        "partial",
    )


@pytest.mark.pins("arguments.an-authority-holding-a-hole-is-not-a-peer")
def test_a_template_whose_authority_holds_a_hole_publishes_no_peer():
    """Spec §5: an authority half-read is not an authority. The scheme-relative form says
    where the authority ENDS (`OI-142`, ruling 2), which is what makes this decidable at
    all — the path is published and the peer column stays empty rather than carrying
    `{}` as if it were a hostname."""
    assert url_of({"kind": "expression", "value": "//{}/orders"}) == (
        None,
        "/orders",
        "partial",
    )


@pytest.mark.pins("arguments.a-template-with-no-read-text-is-not-partly-known")
def test_a_template_that_states_no_text_at_all_stays_unresolved():
    """Spec §3, added from the first measurement of this change rather than predicted:
    Apollo's `parseHost(service) + path` assembles `{}{}` — two runtime values and nothing
    the code states — and the first run published it as a partly-known address. It is not
    one. There is no read half to report, so the row reads as it always has."""
    assert url_of({"kind": "expression", "value": "{}{}"}) == (None, None, "unresolved")


def test_a_configuration_expression_is_not_a_partly_known_address():
    """`${billing.host}/orders` carries no hole, and `carries_expression` is already the
    rule for it: a deployment placeholder is resolved per environment by the config join,
    not published as a half-read address."""
    assert url_of({"kind": "expression", "value": "${billing.host}/orders"}) == (
        None,
        None,
        "unresolved",
    )


def test_a_hole_is_spelled_the_way_the_walk_spells_it():
    """Two modules name the same character pair — the walk writes a hole and this reader
    recognises one — and a drift between them would silently stop every partly-known
    address publishing. Compared rather than imported so the two layers stay separable
    (`call_urls.py`'s own note at `HOLE`)."""
    from sextant.application.resolve.shapes import call_urls
    from sextant.application.resolve.values import terms

    assert call_urls.HOLE == terms.HOLE


def test_url_of_answer_reads_the_walk_s_two_url_kinds_and_refuses_the_rest():
    """`channel_of_answer`'s sibling (spec §2). A whole `string` literal is the address; an
    `expression` is §3's partly-filled template. A `symbol` is a DECLARATION reference and
    writing it into `path` would publish a symbol as an address, which is the one failure
    the value work risks; `absent` is the code stating there is no value; and no answer at
    all is a position the site does not have."""
    assert url_of_answer(Answer(kind=LITERAL, value="/orders", literal_kind=STRING)) == (
        None,
        "/orders",
        "resolved",
    )
    assert url_of_answer(Answer(kind=EXPRESSION, value="{}/orders")) == (
        None,
        "<host>/orders",
        "partial",
    )
    assert url_of_answer(Answer(kind=LITERAL, value="com/acme/Worker#", literal_kind="symbol")) == (
        None,
        None,
        "unresolved",
    )
    assert url_of_answer(None) == (None, None, "unresolved")


# --- Task 6: `single_call` learns arity, channel_arg, per-row direction and
# verbless rows (D02 §2's `single_call` style, amended). No shipped catalog
# declares any of these yet — invented catalogs, exactly as the fluent
# section below invents its own (`ports/catalogs.py`'s own note that the
# invented catalogs tests construct by hand are a documented case).

PRODUCER = "com/acme/messaging/Producer#"
CONSUMER = "com/acme/messaging/Consumer#"


_HOP_KEYS_HERE = ("channel_via", "url_via", "call_wrappers", "record_wrappers")


def _listified(node: Any) -> Any:
    """`matches`, with every hop-key value a list — a COPY, never a mutation, because the
    `_MATCHES` constants below are shared between tests and one run must not edit what the
    next one reads."""
    if isinstance(node, list):
        return [_listified(entry) for entry in node]
    if not isinstance(node, dict):
        return node
    return {
        key: ([value] if key in _HOP_KEYS_HERE and isinstance(value, dict) else _listified(value))
        for key, value in node.items()
    }


def _single_call_catalog(
    matches: dict,
    catalog_id: str = "invented-single-call",
    direction: str = "outbound",
    protocol: str = "kafka",
) -> Catalog:
    # **The hoisted identity table, because the engine now resolves through it** (Task 8).
    # `YamlCatalogSource.load` hands every real catalog the table its hop declarations
    # hoist into (spec §2a step 1), and `Catalog.value_model` defaults to empty — so a
    # hand-built catalog carrying `channel_via` in `matches` and nothing in `value_model`
    # would resolve NOTHING here while resolving in production, and the tests would be
    # measuring the absence of the table rather than the engine. Built by PRODUCTION's own
    # `hoisted` rather than a test-local copy of it, so the two spellings cannot drift
    # (§0a) and Task 10's narrowing of the hoist reaches these tests automatically.
    #
    # Two normalisations happen first, and both record something real:
    #
    # 1. **A hop key is listified.** `_channel_via_entries` documents the engine's grammar
    #    as `{owner, method, arg}` OR `[{...}]` and accepts both, while the loader's
    #    `hoisted` refuses a bare mapping outright. MEASURED: all 75 `channel_via`/
    #    `url_via` declarations in the 101 shipped catalogs use the LIST form and none uses
    #    the bare one — so the engine's grammar is wider than anything that can actually be
    #    loaded, and these tests had been exercising the unreachable half. Listifying here
    #    puts them on the shape production has; the divergence itself is logged rather than
    #    fixed in passing, because narrowing the engine's grammar is not Task 8's business.
    # 2. **A catalog the hoist REFUSES keeps an empty table.** Several tests below hand the
    #    engine deliberately malformed hop declarations to prove its own validators fire.
    #    In production the loader refuses such a catalog and no engine ever sees it, so
    #    those tests exercise a second line of defence that is reached only here — and an
    #    empty `value_model` is the honest table for a catalog that would never load.
    source = Path(f"tests/{catalog_id}.yml")
    model: list[dict[str, Any]] = []
    try:
        hoisted(_listified(matches), source, model)
    except CatalogError:
        model = []
    return Catalog(
        id=catalog_id,
        style="single_call",
        protocol=protocol,
        direction=direction,
        requires=("call_site", "string_constants"),
        matches=matches,
        source=source,
        value_model=model,
    )


def _send_call(
    caller: str,
    ordinal: int,
    arguments: list,
    name: str = "send",
    descriptor: str = "()V",
) -> CallSiteFact:
    return CallSiteFact(
        document_id="doc_1",
        caller=caller,
        target=CallTarget(owner=PRODUCER, name=name, descriptor=descriptor),
        invoke_kind="virtual",
        ordinal=ordinal,
        receiver=3,
        result=None,
        arguments=arguments,
    )


def test_two_arities_of_the_same_name_route_the_body_capture_to_their_own_position(
    tmp_path: Path,
):
    """D02 §2's `arity`: a row without it matches every overload (the
    shipped 2C catalogs' own case, unchanged), but `send(topic, payload)`
    and `send(topic, key, payload)` need telling apart, one row per arity —
    and each row's own `body_arg` must route to its own declared position.
    Before Task 6, `methods` was a dict keyed by name (`:40`), so the second
    `send` row would have silently overwritten the first: this proves both
    arities survive and each keeps its own `body_arg`."""
    matches = {
        "owner": "com.acme.messaging.Producer",
        "methods": [
            {"name": "send", "arity": 2, "http_method": "SEND", "channel_arg": 0, "body_arg": 1},
            {"name": "send", "arity": 3, "http_method": "SEND", "channel_arg": 0, "body_arg": 2},
        ],
    }
    caller_two = "com/acme/messaging/Producer#sendTwoArg()."
    caller_three = "com/acme/messaging/Producer#sendThreeArg()."
    facts = [
        _send_call(
            caller_two,
            0,
            [
                CallArgument(kind="string", value="orders.created"),
                CallArgument(kind="class", symbol=ORDER_VIEW),
            ],
        ),
        _send_call(
            caller_three,
            0,
            [
                CallArgument(kind="string", value="orders.updated"),
                CallArgument(kind="string", value="order-42"),
                CallArgument(kind="class", symbol=ORDER_REQUEST),
            ],
        ),
    ]
    catalog = _single_call_catalog(matches, "invented-arity")
    workspace = _resolve(tmp_path, facts, catalog)
    [two_arg] = [e for e in workspace.query("endpoints") if e["caller"] == caller_two]
    [three_arg] = [e for e in workspace.query("endpoints") if e["caller"] == caller_three]
    workspace.close()

    assert json.loads(two_arg["request_shape"])["shape_id"] == ORDER_VIEW
    assert json.loads(three_arg["request_shape"])["shape_id"] == ORDER_REQUEST


# --- 2O Task 7 review, Critical 1: `descriptor`, the overload discriminator.
# Arity cannot separate `send(String topic, Object body)` from
# `send(Object body, Callback after)`, and where a catalog reads an ADDRESS out
# of a position, guessing wrong publishes a payload as a destination.

_STRING_THEN_BODY = "(Ljava/lang/String;Ljava/lang/Object;)V"
_BODY_THEN_CALLBACK = "(Ljava/lang/Object;Lcom/acme/messaging/Callback;)V"


def test_a_row_declaring_a_descriptor_matches_only_the_overload_it_names(tmp_path: Path):
    """The positive half: `descriptor`'s parameter portion is compared against the call
    site's own `target.descriptor` (`storage/duckdb/tables/call_sites.py`, read at
    `single_call.words.matching_method`), so the row fires for the overload it names and the
    address it reads is that overload's own address argument."""
    matches = {
        "owner": "com.acme.messaging.Producer",
        "methods": [
            {
                "name": "send",
                "arity": 2,
                "descriptor": _STRING_THEN_BODY,
                "http_method": "SEND",
                "channel_arg": 0,
                "body_arg": 1,
            }
        ],
    }
    caller = "com/acme/messaging/Producer#publish()."
    facts = [
        _send_call(
            caller,
            0,
            [
                CallArgument(kind="string", value="orders.created"),
                CallArgument(kind="class", symbol=ORDER_VIEW),
            ],
            descriptor=_STRING_THEN_BODY,
        )
    ]
    catalog = _single_call_catalog(matches, "invented-descriptor")
    workspace = _resolve(tmp_path, facts, catalog)
    [endpoint] = [e for e in workspace.query("endpoints") if e["caller"] == caller]
    workspace.close()

    assert (endpoint["path"], endpoint["resolution"]) == ("orders.created", "resolved")


def test_a_claimed_arity_never_falls_through_to_a_descriptorless_sibling_row(tmp_path: Path):
    """§10 near-miss, and the whole design constraint of `descriptor` in one
    assertion. Every conjunct of the descriptor row is satisfied — same owner,
    same name, same arity, a string literal at position 0 — and ONLY the
    descriptor differs: this is `send(Object body, Callback after)`, whose
    position 0 is the PAYLOAD.

    A descriptor-less sibling row sits in the same `methods` list, so
    first-match-wins would happily fall through to it and read the payload at
    an address position — publishing a message body as a destination at
    `resolved`/`compiler`, which is exactly the live fabrication this key
    exists to stop (§8). So once ANY candidate row for a name and arity
    declares a descriptor, that arity is CLAIMED and an unmatched call derives
    NOTHING.

    Delete the `if any(... ) : return None` guard in `matching_method` and
    this test derives one endpoint at `path == 'SECRET PAYLOAD BODY'`,
    `resolution == 'resolved'` — verified by reverting the guard, not
    assumed."""
    matches = {
        "owner": "com.acme.messaging.Producer",
        "methods": [
            {
                "name": "send",
                "arity": 2,
                "descriptor": _STRING_THEN_BODY,
                "http_method": "SEND",
                "channel_arg": 0,
                "body_arg": 1,
            },
            # The fall-through target, and the reason the guard is not merely
            # "no row matched": a catalog may legitimately carry a
            # descriptor-less row for another arity of the same name.
            {"name": "send", "http_method": "SEND", "channel_arg": 0},
        ],
    }
    caller = "com/acme/messaging/Producer#publish()."
    facts = [
        _send_call(
            caller,
            0,
            [
                CallArgument(kind="string", value="SECRET PAYLOAD BODY"),
                CallArgument(kind="class", symbol=ORDER_VIEW),
            ],
            descriptor=_BODY_THEN_CALLBACK,
        )
    ]
    catalog = _single_call_catalog(matches, "invented-claimed-arity")
    workspace = _resolve(tmp_path, facts, catalog)
    rows = workspace.query("endpoints")
    workspace.close()

    assert rows == []


def test_an_arity_no_row_claims_still_matches_every_overload(tmp_path: Path):
    """The claim is scoped to the (name, arity) some row declared a descriptor
    FOR, never to the name. The shipped `spring-rabbit-template.yml` needs
    exactly this: its arity-1 row declares no descriptor because
    `convertAndSend(Object)` has no sibling (javap, spring-rabbit 3.1.4), and
    it must keep matching even though its arity-2 and arity-3 siblings are
    claimed. Without this, adding one descriptor anywhere would silence a
    whole name."""
    matches = {
        "owner": "com.acme.messaging.Producer",
        "methods": [
            {
                "name": "send",
                "arity": 2,
                "descriptor": _STRING_THEN_BODY,
                "http_method": "SEND",
                "channel_arg": 0,
                "body_arg": 1,
            },
            {"name": "send", "arity": 1, "http_method": "SEND", "channel_arg": 0},
        ],
    }
    caller = "com/acme/messaging/Producer#publishDefault()."
    facts = [
        _send_call(
            caller,
            0,
            [CallArgument(kind="string", value="orders.created")],
            descriptor="(Ljava/lang/String;)V",
        )
    ]
    catalog = _single_call_catalog(matches, "invented-unclaimed-arity")
    workspace = _resolve(tmp_path, facts, catalog)
    [endpoint] = [e for e in workspace.query("endpoints") if e["caller"] == caller]
    workspace.close()

    assert endpoint["path"] == "orders.created"


@pytest.mark.parametrize(
    "declared",
    [
        pytest.param("convertAndSend(String, Object)", id="a source-level signature"),
        pytest.param("Ljava/lang/String;Ljava/lang/Object;", id="no parameter list"),
        pytest.param(2, id="not a string"),
    ],
)
def test_a_descriptor_that_is_not_a_jvm_descriptor_is_refused_at_load(
    tmp_path: Path, declared: object
):
    """Checked rather than trusted, because the failure is INVISIBLE: a
    descriptor no call site can ever equal still CLAIMS its arity, so the whole
    overload set would derive nothing at all — silence indistinguishable from a
    framework nobody uses, which is what `ports/catalogs.py`'s discipline
    refuses."""
    matches = {
        "owner": "com.acme.messaging.Producer",
        "methods": [
            {"name": "send", "arity": 2, "descriptor": declared, "channel_arg": 0, "body_arg": 1}
        ],
    }
    with pytest.raises(CatalogError):
        _resolve(tmp_path, [], _single_call_catalog(matches, "invented-bad-descriptor"))


def test_a_channel_arg_list_beside_channel_via_is_refused(tmp_path: Path):
    """A list reads one destination from the first slot the call writes; `channel_via` reads
    it from a linked call. Two readers for one destination is a broken catalog."""
    via = [{"owner": "com.acme.Q", "method": "queue", "arg": 0}]
    matches = {
        "owner": "com.acme.messaging.Producer",
        "methods": [{"name": "send", "channel_arg": [0, {"keyword": "q"}], "channel_via": via}],
    }
    with pytest.raises(CatalogError):
        _resolve(tmp_path, [], _single_call_catalog(matches, "invented-list-via"))


def test_a_channel_arg_list_beside_address_parts_is_refused(tmp_path: Path):
    """`address_parts` reads the path from the text at the row's one `channel_arg` position;
    a list names no one position, so the row would fail where it runs. Refused at load."""
    matches = {
        "owner": "com.acme.messaging.Producer",
        "methods": [{"name": "send", "channel_arg": [0, {"keyword": "q"}], "address_parts": [1]}],
    }
    with pytest.raises(CatalogError, match="address_parts"):
        _resolve(tmp_path, [], _single_call_catalog(matches, "invented-list-parts"))


def test_channel_arg_fills_path_exactly_as_url_arg_would(tmp_path: Path):
    """D02 §2: `channel_arg` is an alias of `url_arg` for protocols whose
    identity is a destination rather than a URL — a topic name behaves
    exactly like a path template, string literal in, `path` out unchanged."""
    matches = {
        "owner": "com.acme.messaging.Producer",
        "methods": [{"name": "send", "http_method": "SEND", "channel_arg": 0}],
    }
    caller = "com/acme/messaging/Producer#publish()."
    facts = [_send_call(caller, 0, [CallArgument(kind="string", value="orders.created")])]
    catalog = _single_call_catalog(matches, "invented-channel-arg")
    workspace = _resolve(tmp_path, facts, catalog)
    [endpoint] = [e for e in workspace.query("endpoints") if e["caller"] == caller]
    workspace.close()

    assert endpoint["path"] == "orders.created"
    assert endpoint["resolution"] == "resolved"


def test_a_channel_arg_holding_a_queue_url_keeps_the_whole_url_as_the_destination(
    tmp_path: Path,
):
    """Final review, IMPORTANT: `channel_arg` is an *alias* of `url_arg` in
    the catalog grammar, but the two are not the same READER. A queue URL is
    the canonical SQS destination — `SqsTemplate.send` takes exactly this —
    and it is a destination expression, not a URL to be parsed: routing it
    through `url_of` split it into a fabricated `peer`
    (`sqs.us-east-1.amazonaws.com`) plus a truncated `path`
    (`/123456789012/my-queue`), so the destination nobody could send to was
    the one recorded, and a peer no messaging fact ever asserted appeared
    from nowhere. Both halves of the discipline are pinned here: destination
    expressions verbatim, never evaluated, and messaging peers stay NULL."""
    queue_url = "https://sqs.us-east-1.amazonaws.com/123456789012/my-queue"
    matches = {
        "owner": "com.acme.messaging.Producer",
        "methods": [{"name": "send", "channel_arg": 0}],
    }
    caller = "com/acme/messaging/Producer#publishToQueue()."
    facts = [_send_call(caller, 0, [CallArgument(kind="string", value=queue_url)])]
    catalog = _single_call_catalog(matches, "invented-queue-url")
    workspace = _resolve(tmp_path, facts, catalog)
    [endpoint] = [e for e in workspace.query("endpoints") if e["caller"] == caller]
    workspace.close()

    assert endpoint["path"] == queue_url
    assert endpoint["peer"] is None
    assert endpoint["resolution"] == "resolved"


def test_a_row_declaring_both_url_arg_and_channel_arg_is_refused_at_run_start(
    tmp_path: Path,
):
    """`url_arg` and `channel_arg` name the same capture (D02 §2); a row
    declaring both is a broken catalog, not two pieces of evidence.
    `ports/catalogs.py`'s own discipline: an unchecked value does not stay
    in the file. The facts here are empty — no call site could ever reach
    this row by name — proving the check runs once at `run` start rather
    than lazily on first match."""
    matches = {
        "owner": "com.acme.messaging.Producer",
        "methods": [{"name": "send", "http_method": "SEND", "url_arg": 0, "channel_arg": 0}],
    }
    catalog = _single_call_catalog(matches, "invented-both-args")
    write_fact_file(tmp_path / "facts" / "Client.jsonl", _document(), straight_line([]))
    workspace = DuckDbWorkspace(tmp_path / "ws.duckdb")
    workspace.load_facts(tmp_path / "facts")

    with pytest.raises(CatalogError) as raised:
        derive_endpoints(workspace, [catalog], capabilities=CAPABILITIES)
    workspace.close()

    assert "invented-both-args.yml" in str(raised.value)


def test_an_invalid_row_level_direction_is_refused_at_run_start(tmp_path: Path):
    """A row's own `direction` override is still D00's closed Direction set
    (`inbound`/`outbound`/`both`) — a typo here is exactly the mistake
    `catalog_fields.py`'s own catalog-level `closed` check exists to catch,
    only this one is a row inside `matches`, invisible to that loader-level
    check, so `single_call` must refuse it itself, at `run` start, naming
    the file."""
    matches = {
        "owner": "com.acme.messaging.Consumer",
        "methods": [
            {
                "name": "onMessage",
                "direction": "sideways",
                "http_method": "RECEIVE",
                "channel_arg": 0,
            }
        ],
    }
    catalog = _single_call_catalog(matches, "invented-bad-direction")
    write_fact_file(tmp_path / "facts" / "Client.jsonl", _document(), straight_line([]))
    workspace = DuckDbWorkspace(tmp_path / "ws.duckdb")
    workspace.load_facts(tmp_path / "facts")

    with pytest.raises(CatalogError) as raised:
        derive_endpoints(workspace, [catalog], capabilities=CAPABILITIES)
    workspace.close()

    assert "invented-bad-direction.yml" in str(raised.value)
    assert "sideways" in str(raised.value)


def test_a_row_level_inbound_direction_overrides_the_catalogs_own_direction(
    tmp_path: Path,
):
    """D02 §2: `direction` on a row overrides the catalog's declared
    direction — Pub/Sub's `subscribe` is inbound even inside an otherwise
    outbound file. The deriving method (the call site's own `caller`) lands
    in `handler`, not `caller`, on that row: it is the consumer, not the
    caller (D01 §3's rule, applied per row's own direction)."""
    matches = {
        "owner": "com.acme.messaging.Consumer",
        "methods": [
            {
                "name": "onMessage",
                "direction": "inbound",
                "http_method": "RECEIVE",
                "channel_arg": 0,
            }
        ],
    }
    caller = "com/acme/messaging/Consumer#onMessage(Ljava/lang/String;)."
    facts = [
        CallSiteFact(
            document_id="doc_1",
            caller=caller,
            target=CallTarget(owner=CONSUMER, name="onMessage", descriptor="()V"),
            invoke_kind="virtual",
            ordinal=0,
            receiver=3,
            result=None,
            arguments=[CallArgument(kind="string", value="orders.created")],
        )
    ]
    catalog = _single_call_catalog(matches, "invented-inbound-row", direction="outbound")
    workspace = _resolve(tmp_path, facts, catalog)
    [endpoint] = [e for e in workspace.query("endpoints") if e["path"] == "orders.created"]
    workspace.close()

    assert endpoint["direction"] == "inbound"
    assert endpoint["handler"] == caller
    assert endpoint["caller"] is None


def test_the_path_seam_reads_the_ROWS_direction_not_the_catalogs(tmp_path: Path):
    """Ruling R8 meets D02 §2's per-row direction override.

    A `methods` row may override its catalog's direction, and that override is
    live vocabulary rather than a hypothetical: `jakarta-jms.yml` declares both
    directions in one outbound file and `spring-pubsub.yml` makes `subscribe`
    inbound inside an outbound catalog. The row's `direction` column and its
    dedup key are both built from `row_direction`, so the canonical-address
    gate must read the same value — a gate reading `catalog.direction` would be
    answering about a different row than the one being minted, and would be
    wrong in BOTH directions at once.

    One catalog, declared outbound, two rows, the same slashless address. The
    row that overrides to INBOUND is a route this module serves and becomes
    `/orders`; the row that keeps the catalog's outbound direction is a client
    call and keeps `orders` exactly as written.
    """
    matches = {
        "owner": "com.acme.http.Client",
        "methods": [
            {"name": "call", "http_method": "GET", "url_arg": 0},
            {"name": "serve", "direction": "inbound", "http_method": "GET", "url_arg": 0},
        ],
    }
    caller = "com/acme/http/Client#both()."
    facts = [
        CallSiteFact(
            document_id="doc_1",
            caller=caller,
            target=CallTarget(owner="com/acme/http/Client#", name=name, descriptor="()V"),
            invoke_kind="virtual",
            ordinal=ordinal,
            receiver=3,
            result=None,
            arguments=[CallArgument(kind="string", value="orders")],
        )
        for ordinal, name in enumerate(("call", "serve"))
    ]
    catalog = _single_call_catalog(
        matches, "invented-http-both-directions", direction="outbound", protocol="http"
    )
    workspace = _resolve(tmp_path, facts, catalog)
    paths = {e["direction"]: e["path"] for e in workspace.query("endpoints")}
    workspace.close()

    assert paths == {"inbound": "/orders", "outbound": "orders"}


def test_a_verbless_row_with_a_resolved_channel_derives_a_null_method_without_penalising_resolution(
    tmp_path: Path,
):
    """D02 §2: a row declaring neither `http_method` nor `method_arg` is
    verbless by declaration — a topic has no verb. `method` is NULL, but
    `resolution` is not penalised for the missing verb (`this method calls
    something over a channel` is still true and useful on its own); two
    identical verbless resolved identities collapse to one row, deduped on
    `(protocol, direction, path)` since there is no method to distinguish
    them by."""
    matches = {
        "owner": "com.acme.messaging.Producer",
        "methods": [{"name": "publish", "channel_arg": 0}],
    }
    caller = "com/acme/messaging/Producer#publishTwice()."
    facts = [
        _send_call(
            caller, 0, [CallArgument(kind="string", value="orders.deleted")], name="publish"
        ),
        _send_call(
            caller, 1, [CallArgument(kind="string", value="orders.deleted")], name="publish"
        ),
    ]
    catalog = _single_call_catalog(matches, "invented-verbless")
    workspace = _resolve(tmp_path, facts, catalog)
    rows = [e for e in workspace.query("endpoints") if e["path"] == "orders.deleted"]
    workspace.close()

    assert len(rows) == 1
    assert rows[0]["method"] is None
    assert rows[0]["resolution"] == "resolved"


def test_a_verbless_row_whose_channel_is_a_parameter_derives_unresolved_and_never_dedups(
    tmp_path: Path,
):
    """The other half of the verbless rule: a channel the scanner could not
    read still derives the row — `path` NULL, `resolution: unresolved` —
    and, because SQL's `NULL = NULL` is unknown rather than true (D02 §2's
    unresolved-is-an-answer), two such calls never collapse into one; each
    is its own real 'this method calls something' fact."""
    matches = {
        "owner": "com.acme.messaging.Producer",
        "methods": [{"name": "publish", "channel_arg": 0}],
    }
    caller = "com/acme/messaging/Producer#publishDynamic()."
    facts = [
        _send_call(caller, 0, [CallArgument(kind="unresolved")], name="publish"),
        _send_call(caller, 1, [CallArgument(kind="unresolved")], name="publish"),
    ]
    catalog = _single_call_catalog(matches, "invented-verbless-unresolved")
    workspace = _resolve(tmp_path, facts, catalog)
    rows = [e for e in workspace.query("endpoints") if e["caller"] == caller]
    workspace.close()

    assert len(rows) == 2
    assert all(row["path"] is None and row["resolution"] == "unresolved" for row in rows)


# --- Task 7: `record_arg` / `record_wrappers` (D02 §2's `single_call`,
# amended) — `send(ProducerRecord)`'s one argument names neither the topic
# nor the payload directly: both live on the record's own linked
# constructor, found by the same `<init>` one-hop `call_wrappers` already
# uses (`call_facts.linked_constructor`), read at the catalog's declared
# `channel_ctor_arg`/`payload_ctor_arg` positions. Real fixture shapes
# (`com/acme/orders/messaging/EventProducers`, checkpoint-verified at BASE):
# `new ProducerRecord<>("order-audit", event)` (2-arg) and `new
# ProducerRecord<>("order-raw", key, event)` (3-arg).

PRODUCER_RECORD = "org/apache/kafka/clients/producer/ProducerRecord#"
ORDER_EVENT = "com/acme/orders/contracts/OrderEvent#"


def _record_wrappers_catalog(catalog_id: str = "invented-record-wrappers") -> Catalog:
    matches = {
        "owner": "com.acme.messaging.Producer",
        "methods": [{"name": "send", "record_arg": 0}],
        # The shipped shape since CP-34: two overloads named by `descriptor` with the
        # value's own measured index, then the undiscriminated `last` row for the rest.
        "record_wrappers": [
            {
                "type": "org.apache.kafka.clients.producer.ProducerRecord",
                "descriptor": HEADERS_CTOR,
                "channel_ctor_arg": 0,
                "payload_ctor_arg": 3,
            },
            {
                "type": "org.apache.kafka.clients.producer.ProducerRecord",
                "channel_ctor_arg": 0,
                "payload_ctor_arg": "last",
            },
        ],
    }
    return _single_call_catalog(matches, catalog_id)


# `ProducerRecord(String, Integer, K, V, Iterable<Header>)` as the JVM spells it — the
# five-argument overload whose LAST argument is the record's headers, measured in
# `scripts/probes/cp34_producer_record_ctors.md`.
HEADERS_CTOR = (
    "(Ljava/lang/String;Ljava/lang/Integer;Ljava/lang/Object;"
    "Ljava/lang/Object;Ljava/lang/Iterable;)V"
)
RECORD_HEADERS = "org/apache/kafka/common/header/internals/RecordHeaders#"


def _record_ctor(
    caller: str, ordinal: int, receiver: int, arguments: list, descriptor: str = "()V"
) -> CallSiteFact:
    return CallSiteFact(
        document_id="doc_1",
        caller=caller,
        target=CallTarget(owner=PRODUCER_RECORD, name="<init>", descriptor=descriptor),
        invoke_kind="special",
        ordinal=ordinal,
        receiver=receiver,
        result=None,
        arguments=arguments,
    )


def test_a_two_arg_producer_record_derives_the_topic_and_the_payload(tmp_path: Path):
    """D02 §2's `record_arg`: `new ProducerRecord<>("order-audit", event)`
    linked into `send(record)` resolves the topic and the payload off the
    record's own constructor, never off `send`'s own (single) argument —
    `channel_ctor_arg: 0` is the topic, `payload_ctor_arg: "last"` is the
    2-arg constructor's own last slot, the event."""
    caller = "com/acme/orders/messaging/EventProducers#publishAudit()."
    facts = [
        _record_ctor(
            caller,
            0,
            10,
            [
                CallArgument(kind="string", value="order-audit"),
                CallArgument(kind="instance", symbol=ORDER_EVENT),
            ],
        ),
        _send_call(caller, 1, [CallArgument(kind="instance", source=10, symbol=PRODUCER_RECORD)]),
    ]
    workspace = _resolve(tmp_path, facts, _record_wrappers_catalog())
    [endpoint] = [e for e in workspace.query("endpoints") if e["caller"] == caller]
    workspace.close()

    assert (endpoint["protocol"], endpoint["direction"]) == ("kafka", "outbound")
    assert endpoint["method"] is None
    assert endpoint["path"] == "order-audit"
    assert endpoint["resolution"] == "resolved"
    assert json.loads(endpoint["request_shape"]) == {
        "wire_type": "object",
        "wire_format": "",
        "nullable": True,
        "shape_id": ORDER_EVENT,
    }


def test_a_three_arg_producer_record_still_lands_the_payload_on_last(tmp_path: Path):
    """The 3-arg overload (`topic, key, value`) proves `payload_ctor_arg:
    "last"` is a rule about the constructor's own shape, not a fixed index —
    landing on the value even though the value has moved from position 1 to
    position 2.

    *This docstring used to add "it holds across every `ProducerRecord` overload (design
    doc)". It does not, and nothing had measured it: CP-34 reads all six constructors and
    two of them put `Iterable<Header>` last. The overloads it DOES hold for are the four
    that probe enumerates, this one among them; the two it does not are discriminated by
    `descriptor` in the catalog and pinned in
    `test_a_record_built_with_headers_reads_the_value_and_not_the_headers`.*"""
    caller = "com/acme/orders/messaging/EventProducers#publishRaw()."
    facts = [
        _record_ctor(
            caller,
            0,
            11,
            [
                CallArgument(kind="string", value="order-raw"),
                CallArgument(kind="string", value="order-42"),
                CallArgument(kind="instance", symbol=ORDER_EVENT),
            ],
        ),
        _send_call(caller, 1, [CallArgument(kind="instance", source=11, symbol=PRODUCER_RECORD)]),
    ]
    workspace = _resolve(tmp_path, facts, _record_wrappers_catalog())
    [endpoint] = [e for e in workspace.query("endpoints") if e["caller"] == caller]
    workspace.close()

    assert endpoint["path"] == "order-raw"
    assert endpoint["resolution"] == "resolved"
    assert json.loads(endpoint["request_shape"])["shape_id"] == ORDER_EVENT


def test_a_record_built_with_headers_reads_the_value_and_not_the_headers(tmp_path: Path):
    """CP-34, measured at kafka-clients 3.6.2. `new ProducerRecord<>(topic, partition,
    key, value, headers)` puts the record's HEADERS last, so `payload_ctor_arg: "last"`
    published a `RecordHeaders` as the request payload — a fabricated payload on ordinary
    input, the documented way to send a record with headers.

    The catalog now names that overload by `descriptor` with the value's own measured
    index (3), and the undiscriminated `last` row behind it still answers the four
    overloads where `last` IS the value. Arity cannot separate them: `(String, Integer,
    Long, K, V)` and `(String, Integer, K, V, Iterable)` both take five arguments and
    disagree, which is why the discriminator is the descriptor."""
    caller = "com/acme/orders/messaging/EventProducers#publishWithHeaders()."
    facts = [
        _record_ctor(
            caller,
            0,
            14,
            [
                CallArgument(kind="string", value="order-audit"),
                CallArgument(kind="unresolved"),
                CallArgument(kind="string", value="order-42"),
                CallArgument(kind="instance", symbol=ORDER_EVENT),
                CallArgument(kind="instance", symbol=RECORD_HEADERS),
            ],
            descriptor=HEADERS_CTOR,
        ),
        _send_call(caller, 1, [CallArgument(kind="instance", source=14, symbol=PRODUCER_RECORD)]),
    ]
    workspace = _resolve(tmp_path, facts, _record_wrappers_catalog())
    [endpoint] = [e for e in workspace.query("endpoints") if e["caller"] == caller]
    workspace.close()

    assert endpoint["path"] == "order-audit"
    assert json.loads(endpoint["request_shape"])["shape_id"] == ORDER_EVENT


def test_a_record_ctor_no_declared_overload_reaches_derives_no_payload(tmp_path: Path):
    """An entry is chosen by descriptor AFTER the constructor is found, and a catalog may
    declare only discriminated entries. A linked constructor none of them matches derives
    the honest `(None, None)` a type naming no entry at all derives — an overload nobody
    measured is not read through a rule written for a different one (§8.1)."""
    matches = {
        "owner": "com.acme.messaging.Producer",
        "methods": [{"name": "send", "record_arg": 0}],
        "record_wrappers": [
            {
                "type": "org.apache.kafka.clients.producer.ProducerRecord",
                "descriptor": HEADERS_CTOR,
                "channel_ctor_arg": 0,
                "payload_ctor_arg": 3,
            }
        ],
    }
    caller = "com/acme/orders/messaging/EventProducers#publishUnmeasured()."
    facts = [
        _record_ctor(
            caller,
            0,
            15,
            [
                CallArgument(kind="string", value="order-audit"),
                CallArgument(kind="instance", symbol=ORDER_EVENT),
            ],
            descriptor="(Ljava/lang/String;Ljava/lang/Object;)V",
        ),
        _send_call(caller, 1, [CallArgument(kind="instance", source=15, symbol=PRODUCER_RECORD)]),
    ]
    workspace = _resolve(
        tmp_path, facts, _single_call_catalog(matches, "invented-record-descriptors")
    )
    [endpoint] = [e for e in workspace.query("endpoints") if e["caller"] == caller]
    workspace.close()

    assert endpoint["path"] is None
    assert endpoint["request_shape"] is None
    assert endpoint["resolution"] == "unresolved"


def test_an_unlinked_record_argument_derives_unresolved_with_a_null_path(tmp_path: Path):
    """A `record_arg` the scanner could not resolve at all — a `ProducerRecord`
    built elsewhere and passed in as a parameter, `kind: unresolved` — still
    derives the row (D02 §2's unresolved-is-an-answer): there is no
    constructor to link, so neither the topic nor the payload can be read,
    and per I1 that drops the row's own `resolution`, `path` NULL."""
    caller = "com/acme/orders/messaging/EventProducers#publishDynamic()."
    facts = [_send_call(caller, 0, [CallArgument(kind="unresolved")])]
    workspace = _resolve(tmp_path, facts, _record_wrappers_catalog())
    [endpoint] = [e for e in workspace.query("endpoints") if e["caller"] == caller]
    workspace.close()

    assert endpoint["path"] is None
    assert endpoint["resolution"] == "unresolved"
    assert endpoint["request_shape"] is None


def test_a_one_arg_producer_record_never_reports_the_topic_as_the_payload(tmp_path: Path):
    """Review round 1, MAJOR: a linked constructor whose only argument IS the
    channel slot (`channel_ctor_arg: 0` on a 1-arg ctor) must not also let
    `payload_ctor_arg: "last"` resolve to that same slot — doing so would
    report the topic string back as the payload (`{"wire_type": "string",
    ...}`), a confidently wrong body for a message with none. The payload
    capture fails instead, honestly (I1): `request_shape` is None and the
    row's own `resolution` drops to `unresolved`, exactly as a `body_arg`
    row's failed capture would — but `path` is untouched, because the
    channel argument itself read fine; a resolved url already survives a
    failed body capture the same way."""
    caller = "com/acme/orders/messaging/EventProducers#publishTombstone()."
    facts = [
        _record_ctor(caller, 0, 12, [CallArgument(kind="string", value="order-audit")]),
        _send_call(caller, 1, [CallArgument(kind="instance", source=12, symbol=PRODUCER_RECORD)]),
    ]
    workspace = _resolve(tmp_path, facts, _record_wrappers_catalog())
    [endpoint] = [e for e in workspace.query("endpoints") if e["caller"] == caller]
    workspace.close()

    assert endpoint["path"] == "order-audit"
    assert endpoint["request_shape"] is None
    assert endpoint["resolution"] == "unresolved"


def test_a_record_whose_payload_slot_is_unresolved_still_carries_the_channel(tmp_path: Path):
    """Review round 1, MINOR (coverage gap the implementer's own report
    flagged): the channel resolves cleanly off the linked constructor, but
    the ctor's own payload-position argument is the compiler's `unresolved`
    (a value passed through as a parameter). Per I1 the declared payload
    capture still fails and drops the row's `resolution`, but `path` again
    survives untouched — this is the "capture found something unreadable"
    half of the guard, distinct from the MAJOR fix's "capture found the
    wrong thing" half above."""
    caller = "com/acme/orders/messaging/EventProducers#publishUnknownPayload()."
    facts = [
        _record_ctor(
            caller,
            0,
            13,
            [
                CallArgument(kind="string", value="order-audit"),
                CallArgument(kind="unresolved"),
            ],
        ),
        _send_call(caller, 1, [CallArgument(kind="instance", source=13, symbol=PRODUCER_RECORD)]),
    ]
    workspace = _resolve(tmp_path, facts, _record_wrappers_catalog())
    [endpoint] = [e for e in workspace.query("endpoints") if e["caller"] == caller]
    workspace.close()

    assert endpoint["path"] == "order-audit"
    assert endpoint["request_shape"] is None
    assert endpoint["resolution"] == "unresolved"


def test_a_row_declaring_record_arg_with_body_arg_is_refused_at_run_start(tmp_path: Path):
    """`record_arg` IS the channel+payload source (D02 §2) — a row also
    declaring `body_arg` (or `url_arg`/`channel_arg`/`response_arg`) is
    contradictory evidence, not a richer row, and is refused before any call
    site is matched, the same `validate_methods` discipline as the
    `url_arg`+`channel_arg` conflict."""
    matches = {
        "owner": "com.acme.messaging.Producer",
        "methods": [{"name": "send", "record_arg": 0, "body_arg": 1}],
    }
    catalog = _single_call_catalog(matches, "invented-record-body-conflict")
    write_fact_file(tmp_path / "facts" / "Client.jsonl", _document(), straight_line([]))
    workspace = DuckDbWorkspace(tmp_path / "ws.duckdb")
    workspace.load_facts(tmp_path / "facts")

    with pytest.raises(CatalogError) as raised:
        derive_endpoints(workspace, [catalog], capabilities=CAPABILITIES)
    workspace.close()

    assert "invented-record-body-conflict.yml" in str(raised.value)


@pytest.mark.parametrize(
    "wrapper",
    [
        {"channel_ctor_arg": 0, "payload_ctor_arg": "last"},  # missing type
        {"type": "org.apache.kafka.clients.producer.ProducerRecord", "payload_ctor_arg": "last"},
        {
            "type": "org.apache.kafka.clients.producer.ProducerRecord",
            "channel_ctor_arg": "0",  # not an int
            "payload_ctor_arg": "last",
        },
        {
            "type": "org.apache.kafka.clients.producer.ProducerRecord",
            "channel_ctor_arg": 0,
            "payload_ctor_arg": "middle",  # neither an int nor "last"
        },
    ],
)
def test_a_malformed_record_wrappers_entry_is_refused_at_run_start(tmp_path: Path, wrapper: dict):
    """The `record_wrappers` block shape (`{type, channel_ctor_arg: int,
    payload_ctor_arg: int|"last"}`) is checked once, at `run` start, exactly
    as a broken `methods` row is — a missing field, a non-int
    `channel_ctor_arg`, or a `payload_ctor_arg` that is neither an int nor
    the literal `"last"` is a broken catalog, never a silent no-op at
    resolve time."""
    matches = {
        "owner": "com.acme.messaging.Producer",
        "methods": [{"name": "send", "record_arg": 0}],
        "record_wrappers": [wrapper],
    }
    catalog = _single_call_catalog(matches, "invented-bad-record-wrapper")
    write_fact_file(tmp_path / "facts" / "Client.jsonl", _document(), straight_line([]))
    workspace = DuckDbWorkspace(tmp_path / "ws.duckdb")
    workspace.load_facts(tmp_path / "facts")

    with pytest.raises(CatalogError) as raised:
        derive_endpoints(workspace, [catalog], capabilities=CAPABILITIES)
    workspace.close()

    assert "invented-bad-record-wrapper.yml" in str(raised.value)


# --- Task 7 (2E-prep): `channel_via` — the linked-call follow (D02 §2h,
# amended). An instance argument's own channel is not the literal captured
# at its position but read off the call that PRODUCED it —
# `session.createProducer(session.createQueue("raw-audit"))` reads the topic
# off `createQueue`'s own argument, never `createProducer`'s. Real fixture
# shapes (`com/acme/orders/messaging/raw/RawJmsBridge`,
# `RawKafkaConsumers`, checkpoint-verified at BASE): `session.createQueue
# ("raw-audit")` (`(String)Queue`, `invokeinterface`) and
# `KafkaConsumer#subscribe(List.of("raw-t1", "raw-t2"))`
# (`List.of(Object,Object)`, `invokestatic`). The checkpoint's own probe
# against the real scanner (not assumed): the linked call's return value
# reaches its consumer as the compiler's `unresolved` kind, never
# `instance` — only a `NEW` names a concrete type, and `createQueue`/
# `List.of` are a method result, not a constructor — but it still carries
# `source`, which is all `linked_channels` ever reads.

SESSION = "jakarta/jms/Session#"
JAVA_LIST = "java/util/List#"
JAVA_ARRAYS = "java/util/Arrays#"
KAFKA_CONSUMER = "org/apache/kafka/clients/consumer/KafkaConsumer#"


def _channel_via_catalog(matches: dict, catalog_id: str, protocol: str) -> Catalog:
    return _single_call_catalog(matches, catalog_id, protocol=protocol)


def _create_queue_form(arg: int | str = 0) -> dict:
    return {"owner": "jakarta.jms.Session", "method": "createQueue", "arg": arg}


def _list_of_form(arg: int | str = "all_strings") -> dict:
    return {"owner": "java.util.List", "method": "of", "arg": arg}


def _as_list_form(arg: int | str = "all_strings") -> dict:
    return {"owner": "java.util.Arrays", "method": "asList", "arg": arg}


def _create_queue_call(caller: str, ordinal: int, result: int, topic: str) -> CallSiteFact:
    return CallSiteFact(
        document_id="doc_1",
        caller=caller,
        target=CallTarget(
            owner=SESSION, name="createQueue", descriptor="(Ljava/lang/String;)Ljakarta/jms/Queue;"
        ),
        invoke_kind="interface",
        ordinal=ordinal,
        receiver=5,
        result=result,
        arguments=[CallArgument(kind="string", value=topic)],
    )


def _create_producer_call(caller: str, ordinal: int, source: int | None) -> CallSiteFact:
    return CallSiteFact(
        document_id="doc_1",
        caller=caller,
        target=CallTarget(
            owner=SESSION,
            name="createProducer",
            descriptor="(Ljakarta/jms/Destination;)Ljakarta/jms/MessageProducer;",
        ),
        invoke_kind="interface",
        ordinal=ordinal,
        receiver=3,
        result=8,
        arguments=[CallArgument(kind="unresolved", source=source)],
    )


def _list_of_call(caller: str, ordinal: int, result: int, values: list) -> CallSiteFact:
    return CallSiteFact(
        document_id="doc_1",
        caller=caller,
        target=CallTarget(
            owner=JAVA_LIST,
            name="of",
            descriptor="(Ljava/lang/Object;Ljava/lang/Object;)Ljava/util/List;",
        ),
        invoke_kind="static",
        ordinal=ordinal,
        receiver=None,
        result=result,
        arguments=values,
    )


def _as_list_call(caller: str, ordinal: int, result: int, elements: list) -> CallSiteFact:
    """`Arrays.asList("a", "b")` — a GENUINE varargs call, and the shape that
    tells it apart from `List.of` above: javac builds ONE array and hands it
    over in ONE slot, so the erased descriptor takes `Object[]` and the topics
    live in that slot's own `elements` (extractor capability 9.15)."""
    return CallSiteFact(
        document_id="doc_1",
        caller=caller,
        target=CallTarget(
            owner=JAVA_ARRAYS,
            name="asList",
            descriptor="([Ljava/lang/Object;)Ljava/util/List;",
        ),
        invoke_kind="static",
        ordinal=ordinal,
        receiver=None,
        result=result,
        arguments=[CallArgument(kind="array", elements=elements)],
    )


def _subscribe_call(caller: str, ordinal: int, source: int | None) -> CallSiteFact:
    return CallSiteFact(
        document_id="doc_1",
        caller=caller,
        target=CallTarget(
            owner=KAFKA_CONSUMER, name="subscribe", descriptor="(Ljava/util/Collection;)V"
        ),
        invoke_kind="virtual",
        ordinal=ordinal,
        receiver=3,
        result=None,
        arguments=[CallArgument(kind="unresolved", source=source)],
    )


_CREATE_PRODUCER_MATCHES = {
    "owner": "jakarta.jms.Session",
    "methods": [
        {"name": "createProducer", "channel_arg": 0, "channel_via": _create_queue_form()},
    ],
}

_SUBSCRIBE_LIST_MATCHES = {
    "owner": "org.apache.kafka.clients.consumer.KafkaConsumer",
    "methods": [
        {"name": "subscribe", "channel_arg": 0, "channel_via": _list_of_form()},
    ],
}

_SUBSCRIBE_ASLIST_MATCHES = {
    "owner": "org.apache.kafka.clients.consumer.KafkaConsumer",
    "methods": [
        {"name": "subscribe", "channel_arg": 0, "channel_via": _as_list_form()},
    ],
}


def test_a_linked_createqueue_call_derives_the_topic_off_its_own_argument(tmp_path: Path):
    """`createProducer(instance -> createQueue("raw-audit"))`: `arg: 0` reads
    `createQueue`'s own single argument, never `createProducer`'s (which the
    scanner never resolved beyond `unresolved` + `source` in the first
    place) — one row, `path` the topic, `resolution: resolved`, `peer`
    always None (a destination is opaque, D02 §3)."""
    caller = "com/acme/orders/messaging/raw/RawJmsBridge#createAuditProducer()."
    facts = [
        _create_queue_call(caller, 0, 7, "raw-audit"),
        _create_producer_call(caller, 1, 7),
    ]
    catalog = _channel_via_catalog(
        _CREATE_PRODUCER_MATCHES, "invented-channel-via-createqueue", "jms"
    )
    workspace = _resolve(tmp_path, facts, catalog)
    [endpoint] = [e for e in workspace.query("endpoints") if e["caller"] == caller]
    workspace.close()

    assert (endpoint["protocol"], endpoint["direction"]) == ("jms", "outbound")
    assert endpoint["peer"] is None
    assert endpoint["path"] == "raw-audit"
    assert endpoint["resolution"] == "resolved"


@pytest.mark.parametrize(
    ("written", "path"),
    [("${orders.topic}", "${orders.topic}"), ("orders", "orders"), ("#{names.orders}", None)],
    ids=["a key", "a text", "a value the container computes"],
)
def test_a_linked_createqueue_call_given_a_configured_field_is_its_key(
    tmp_path: Path, written: str, path: str | None
):
    """`@Value("${orders.topic}") String topic`, `createProducer(createQueue(topic))`: the name
    is the key, as a listener's own `${key}` is."""
    caller = "com/acme/orders/messaging/raw/RawJmsBridge#createAuditProducer()."
    field = "com/acme/orders/messaging/raw/RawJmsBridge#topic."
    made = _create_queue_call(caller, 0, 7, "raw-audit").model_copy(
        update={"arguments": [CallArgument(kind="field", symbol=field)]}
    )
    facts = [
        made,
        _create_producer_call(caller, 1, 7),
        *_annotated_field(field, written),
    ]
    # The loader states every catalog's `field_sources.value_annotation` on each catalog.
    catalog = replace(
        _channel_via_catalog(_CREATE_PRODUCER_MATCHES, "invented-channel-via-configured", "jms"),
        value_annotations=(FIELD_SOURCES["value_annotation"],),
    )
    workspace = _resolve(tmp_path, facts, catalog)
    [endpoint] = [e for e in workspace.query("endpoints") if e["caller"] == caller]
    workspace.close()

    assert (endpoint["path"], endpoint["resolution"]) == (
        path,
        "unresolved" if path is None else "resolved",
    )


def _queue_send_call(caller: str, ordinal: int, receiver: int | None) -> CallSiteFact:
    return CallSiteFact(
        document_id="doc_1",
        caller=caller,
        target=CallTarget(
            owner="com/acme/mq/Queue#", name="send", descriptor="(Ljava/lang/Object;)V"
        ),
        invoke_kind="interface",
        ordinal=ordinal,
        receiver=receiver,
        result=None,
        arguments=[CallArgument(kind="unresolved")],
    )


@pytest.mark.parametrize(
    ("receiver", "expected"),
    [(7, ("orders", "resolved")), (4, (None, "unresolved"))],
    ids=["made by its name", "from elsewhere"],
)
def test_a_send_on_the_queue_itself_reads_the_call_that_made_it(
    tmp_path: Path, receiver: int, expected: tuple[str | None, str]
):
    """`Queue q = session.createQueue("orders"); q.send(m)`: the object the call is made on
    holds the destination (`channel_arg: receiver`)."""
    caller = "com/acme/orders/messaging/raw/RawJmsBridge#push()."
    catalog = _channel_via_catalog(
        {
            "owner": "com.acme.mq.Queue",
            "methods": [
                {"name": "send", "channel_arg": "receiver", "channel_via": _create_queue_form()}
            ],
        },
        "invented-channel-on-receiver",
        "jms",
    )
    facts = [_create_queue_call(caller, 0, 7, "orders"), _queue_send_call(caller, 1, receiver)]
    workspace = _resolve(tmp_path, facts, catalog)
    [endpoint] = [e for e in workspace.query("endpoints") if e["caller"] == caller]
    workspace.close()

    assert (endpoint["path"], endpoint["resolution"]) == expected


@pytest.mark.parametrize(
    ("names", "expected"),
    [(["a", "b"], [("a", "resolved"), ("b", "resolved")]), ([], [])],
    ids=["two names", "no name"],
)
def test_a_varargs_call_of_names_is_one_row_for_each(
    tmp_path: Path, names: list[str], expected: list[tuple[str, str]]
):
    """`subscribe(String... topics)`: one `array` argument, each member a destination of its own
    (`channel_arg: all_strings`), and none for a call that names none."""
    caller = "com/acme/orders/messaging/raw/RawKafkaConsumers#listen()."
    call = _subscribe_call(caller, 0, None).model_copy(
        update={
            "target": CallTarget(
                owner=KAFKA_CONSUMER, name="subscribe", descriptor="([Ljava/lang/String;)V"
            ),
            "arguments": [
                CallArgument(
                    kind="array", elements=[CallArgument(kind="string", value=n) for n in names]
                )
            ],
        }
    )
    catalog = _channel_via_catalog(
        {
            "owner": "org.apache.kafka.clients.consumer.KafkaConsumer",
            "methods": [{"name": "subscribe", "channel_arg": "all_strings"}],
        },
        "invented-varargs-names",
        "kafka",
    )
    workspace = _resolve(tmp_path, [call], catalog)
    rows = [(e["path"], e["resolution"]) for e in workspace.query("endpoints")]
    workspace.close()

    assert sorted(rows) == expected


def test_a_channel_via_declaring_row_still_resolves_a_literal_argument_first(tmp_path: Path):
    """Fix round 1 ruling: `single_call`'s own `channel_via` branch is now
    the SAME literal-first, linked-call-fallback LADDER `fluent`/
    `interface_implementation` already read a destination through, not an
    either/or that always follows the link once `channel_via` is declared.
    `createProducer`'s own arg0 here is a plain string literal — no
    `createQueue` call anywhere in this caller for it to link to — so the
    ladder's first rung (`channel_of`, the SAME reader the non-`channel_via`
    branch uses) answers directly, `channel_via`'s own linked-call form
    never even tried. Fixture-neutral for every catalog shipped so far
    (`jakarta-jms.yml`/`kafka-consumer.yml`'s real `channel_arg` positions
    are never themselves literals — verified live, every frozen pipeline
    row unchanged), but the ladder's own first rung has to exist and be
    provably reachable on its own."""
    caller = "com/acme/orders/messaging/raw/RawJmsBridge#createLiteralProducer()."
    facts = [
        CallSiteFact(
            document_id="doc_1",
            caller=caller,
            target=CallTarget(
                owner=SESSION,
                name="createProducer",
                descriptor="(Ljakarta/jms/Destination;)Ljakarta/jms/MessageProducer;",
            ),
            invoke_kind="interface",
            ordinal=0,
            receiver=3,
            result=8,
            arguments=[CallArgument(kind="string", value="raw-literal")],
        ),
    ]
    catalog = _channel_via_catalog(
        _CREATE_PRODUCER_MATCHES, "invented-channel-via-literal-first", "jms"
    )
    workspace = _resolve(tmp_path, facts, catalog)
    [endpoint] = [e for e in workspace.query("endpoints") if e["caller"] == caller]
    workspace.close()

    assert endpoint["path"] == "raw-literal"
    assert endpoint["peer"] is None
    assert endpoint["resolution"] == "resolved"


def test_all_strings_derives_one_row_per_element_of_a_linked_list_of_call(tmp_path: Path):
    """`subscribe(instance -> List.of("raw-t1", "raw-t2"))` with
    `arg: "all_strings"`: `List.of` with <=2 elements binds the FIXED-ARITY
    overload (checkpoint ruling), so both elements are their own positional
    string literals — `linked_channels` reads each as its own tuple, and the
    engine derives ONE ROW PER TUPLE (the same multi-topic precedent
    `annotation_driven.engine._derive_replies` keeps for a listener's declared
    reply destinations)."""
    caller = "com/acme/orders/messaging/raw/RawKafkaConsumers#subscribeToTopics()."
    facts = [
        _list_of_call(
            caller,
            0,
            6,
            [
                CallArgument(kind="string", value="raw-t1"),
                CallArgument(kind="string", value="raw-t2"),
            ],
        ),
        _subscribe_call(caller, 1, 6),
    ]
    catalog = _channel_via_catalog(_SUBSCRIBE_LIST_MATCHES, "invented-channel-via-list-of", "kafka")
    workspace = _resolve(tmp_path, facts, catalog)
    endpoints = [e for e in workspace.query("endpoints") if e["caller"] == caller]
    workspace.close()

    assert sorted(e["path"] for e in endpoints) == ["raw-t1", "raw-t2"]
    assert all(e["resolution"] == "resolved" for e in endpoints)
    assert all(e["peer"] is None for e in endpoints)


def test_all_strings_reads_a_genuine_varargs_factorys_array_elements(tmp_path: Path):
    """`subscribe(instance -> Arrays.asList("raw-t1", "raw-t2"))` — the OTHER
    spelling of the same topic list, and the one `all_strings` could not read.

    `List.of` with <=10 elements binds a FIXED-ARITY overload, so its elements
    are positional literals; `Arrays.asList` is genuinely varargs — ONE
    `anewarray` argument in bytecode, disassembled from a real probe in Task
    7's own review round — so before this it contributed a single unreadable
    slot and the whole call degraded to one trailing unresolved row. Extractor
    capability 9.15 put the array's contents in `elements`; 2O Task 13 reads
    them. The two spellings of one subscription now answer alike, which is the
    point: a topic list is not more or less knowable for how the author spelt
    it (`kafka-consumer.yml` declares both forms against the same row)."""
    caller = "com/acme/orders/messaging/raw/RawKafkaConsumers#subscribeToVarargs()."
    facts = [
        _as_list_call(
            caller,
            0,
            6,
            [
                CallArgument(kind="string", value="raw-t1"),
                CallArgument(kind="string", value="raw-t2"),
            ],
        ),
        _subscribe_call(caller, 1, 6),
    ]
    catalog = _channel_via_catalog(
        _SUBSCRIBE_ASLIST_MATCHES, "invented-channel-via-as-list", "kafka"
    )
    workspace = _resolve(tmp_path, facts, catalog)
    endpoints = [e for e in workspace.query("endpoints") if e["caller"] == caller]
    workspace.close()

    assert sorted(e["path"] for e in endpoints) == ["raw-t1", "raw-t2"]
    assert all(e["resolution"] == "resolved" for e in endpoints)


def test_a_partially_resolved_list_derives_its_resolved_elements_plus_one_unresolved_row(
    tmp_path: Path,
):
    """One element of the linked `List.of` call reads as a literal, the
    other as the compiler's own `unresolved` (a variable, not a constant):
    the resolved element still derives its own row, and the one that failed
    derives a SINGLE trailing `(None, None, unresolved)` row rather than
    being silently dropped — D02 §2's unresolved-is-an-answer, applied per
    element."""
    caller = "com/acme/orders/messaging/raw/RawKafkaConsumers#subscribeToPartial()."
    facts = [
        _list_of_call(
            caller,
            0,
            6,
            [CallArgument(kind="string", value="raw-t1"), CallArgument(kind="unresolved")],
        ),
        _subscribe_call(caller, 1, 6),
    ]
    catalog = _channel_via_catalog(
        _SUBSCRIBE_LIST_MATCHES, "invented-channel-via-list-partial", "kafka"
    )
    workspace = _resolve(tmp_path, facts, catalog)
    endpoints = [e for e in workspace.query("endpoints") if e["caller"] == caller]
    workspace.close()

    rows = sorted((e["path"] or "", e["resolution"]) for e in endpoints)
    assert rows == [("", "unresolved"), ("raw-t1", "resolved")]


def test_an_unlinked_argument_derives_one_null_path_unresolved_row(tmp_path: Path):
    """The `createProducer` argument never resolved to a call at all — the
    scanner's `unresolved` kind with no `source` (a `Queue` built elsewhere
    and passed in as a parameter). There is nothing to follow, so
    `linked_channels` gives the same honest answer an unreadable url would:
    one row, `path` NULL, `resolution: unresolved` — never a dropped row."""
    caller = "com/acme/orders/messaging/raw/RawJmsBridge#createDynamicProducer()."
    facts = [_create_producer_call(caller, 0, None)]
    catalog = _channel_via_catalog(_CREATE_PRODUCER_MATCHES, "invented-channel-via-unlinked", "jms")
    workspace = _resolve(tmp_path, facts, catalog)
    [endpoint] = [e for e in workspace.query("endpoints") if e["caller"] == caller]
    workspace.close()

    assert endpoint["path"] is None
    assert endpoint["peer"] is None
    assert endpoint["resolution"] == "unresolved"


def test_a_linked_call_matching_no_declared_form_derives_one_null_path_unresolved_row(
    tmp_path: Path,
):
    """The argument IS linked to a real call site — `Session#
    createTemporaryQueue()` — but the catalog's only declared `channel_via`
    form names `createQueue`, a different method. "Matches at most one
    form" (D02 §2h) means none of them ever reach this site, so the row
    derives exactly as an unlinked argument would: `path` NULL,
    `resolution: unresolved` — never a guess at the wrong method's own
    identity."""
    caller = "com/acme/orders/messaging/raw/RawJmsBridge#createTempProducer()."
    facts = [
        CallSiteFact(
            document_id="doc_1",
            caller=caller,
            target=CallTarget(
                owner=SESSION,
                name="createTemporaryQueue",
                descriptor="()Ljakarta/jms/TemporaryQueue;",
            ),
            invoke_kind="interface",
            ordinal=0,
            receiver=5,
            result=7,
            arguments=[],
        ),
        _create_producer_call(caller, 1, 7),
    ]
    catalog = _channel_via_catalog(
        _CREATE_PRODUCER_MATCHES, "invented-channel-via-no-form-match", "jms"
    )
    workspace = _resolve(tmp_path, facts, catalog)
    [endpoint] = [e for e in workspace.query("endpoints") if e["caller"] == caller]
    workspace.close()

    assert endpoint["path"] is None
    assert endpoint["resolution"] == "unresolved"


def test_a_row_declaring_channel_via_without_channel_arg_or_url_arg_is_refused_at_run_start(
    tmp_path: Path,
):
    """`channel_via` says HOW to read an instance already named by
    `channel_arg`/`url_arg` — it is not itself a position. A row declaring
    it alone is missing the position it describes, refused before any call
    site is matched, the same `validate_methods` discipline as the
    `url_arg`+`channel_arg` conflict."""
    matches = {
        "owner": "jakarta.jms.Session",
        "methods": [{"name": "createProducer", "channel_via": _create_queue_form()}],
    }
    catalog = _channel_via_catalog(matches, "invented-channel-via-no-position", "jms")
    write_fact_file(tmp_path / "facts" / "Client.jsonl", _document(), straight_line([]))
    workspace = DuckDbWorkspace(tmp_path / "ws.duckdb")
    workspace.load_facts(tmp_path / "facts")

    with pytest.raises(CatalogError) as raised:
        derive_endpoints(workspace, [catalog], capabilities=CAPABILITIES)
    workspace.close()

    assert "invented-channel-via-no-position.yml" in str(raised.value)


def test_a_row_declaring_channel_via_together_with_url_arg_is_refused_at_run_start(
    tmp_path: Path,
):
    """Final review, minor 10: `channel_via` pairs with `channel_arg`'s
    reader, not `url_arg`'s. `linked_channels` reads a linked call's own
    argument through `channel_of` — verbatim, `peer` unconditionally NULL —
    while `url_arg` asks for CP-2's peer/path split, so a row declaring both
    would have ONE destination read two incompatible ways depending on which
    rung of the ladder answered: split when the literal read succeeded,
    verbatim when the linked call did. That is a contradiction in the file,
    refused before any call site is matched rather than resolved silently at
    derive time by whichever rung happened to win."""
    matches = {
        "owner": "jakarta.jms.Session",
        "methods": [{"name": "createProducer", "url_arg": 0, "channel_via": _create_queue_form()}],
    }
    catalog = _channel_via_catalog(matches, "invented-channel-via-with-url-arg", "jms")
    write_fact_file(tmp_path / "facts" / "Client.jsonl", _document(), straight_line([]))
    workspace = DuckDbWorkspace(tmp_path / "ws.duckdb")
    workspace.load_facts(tmp_path / "facts")

    with pytest.raises(CatalogError) as raised:
        derive_endpoints(workspace, [catalog], capabilities=CAPABILITIES)
    workspace.close()

    assert "invented-channel-via-with-url-arg.yml" in str(raised.value)
    assert "url_arg" in str(raised.value)


@pytest.mark.parametrize(
    "entry",
    [
        {"method": "createQueue", "arg": 0},  # missing owner
        {"owner": "jakarta.jms.Session", "arg": 0},  # missing method
        {"owner": "jakarta.jms.Session", "method": "createQueue", "arg": "first"},  # bad arg
        "jakarta.jms.Session",  # not even a dict
        # `arity`, when declared, is an int (A2 Task 8 fix round 2): a string would
        # compare equal to no argument count and the form would silently match nothing.
        {"owner": "jakarta.jms.Session", "method": "createQueue", "arg": 0, "arity": "1"},
    ],
)
def test_a_malformed_channel_via_entry_is_refused_at_run_start(tmp_path: Path, entry):
    """Each declared `channel_via` entry must be `{owner, method, arg:
    int|"all_strings", arity?: int}` — the same shape discipline `record_wrappers`
    entries keep, checked once at `run` start rather than a crash the first
    time a call site reaches it."""
    matches = {
        "owner": "jakarta.jms.Session",
        "methods": [{"name": "createProducer", "channel_arg": 0, "channel_via": entry}],
    }
    catalog = _channel_via_catalog(matches, "invented-bad-channel-via", "jms")
    write_fact_file(tmp_path / "facts" / "Client.jsonl", _document(), straight_line([]))
    workspace = DuckDbWorkspace(tmp_path / "ws.duckdb")
    workspace.load_facts(tmp_path / "facts")

    with pytest.raises(CatalogError) as raised:
        derive_endpoints(workspace, [catalog], capabilities=CAPABILITIES)
    workspace.close()

    assert "invented-bad-channel-via.yml" in str(raised.value)


# --- 2O Task 7: `address_arg_2` — the PAIRED destination (D02 §2's
# single_call style). Some protocols name a destination with two values at
# the call, neither of which is the identity on its own: AMQP routes on the
# exchange AND the routing key, so a row publishing either alone names a
# different destination from the one the call reaches. `single_call`'s
# one-address contract refuses that pair, which is what this word adds.

_PAIRED_MATCHES = {
    "owner": "com.acme.messaging.Producer",
    "address_separator": "/",
    "methods": [
        # The pair, and the overload that carries only the second half — a
        # default first half is not declared at the call, so the row names one
        # capture and the identity is that capture alone.
        {"name": "publish", "arity": 3, "channel_arg": 0, "address_arg_2": 1, "body_arg": 2},
        {"name": "publish", "arity": 2, "channel_arg": 0, "body_arg": 1},
    ],
}


def _paired_catalog(matches: dict | None = None, catalog_id: str = "invented-paired") -> Catalog:
    return _single_call_catalog(matches or _PAIRED_MATCHES, catalog_id, protocol="amqp")


def _publish_call(caller: str, arguments: list) -> CallSiteFact:
    return _send_call(caller, 0, arguments, name="publish")


def test_a_paired_destination_renders_both_captures_joined_by_the_declared_separator(
    tmp_path: Path,
):
    """The whole reason the word exists: the wire identity of this protocol is
    the PAIR, and the one-address contract could only publish half of it.
    `exchange/routingKey` is one destination; `exchange` alone names
    everything bound to it, and `routingKey` alone names whatever the default
    routing sends it to — two different destinations, either of which would be
    published at `resolved`/`compiler` where nothing downstream could tell it
    from an observation."""
    caller = "com/acme/messaging/Producer#publishBoth()."
    facts = [
        _publish_call(
            caller,
            [
                CallArgument(kind="string", value="orders.exchange"),
                CallArgument(kind="string", value="order.created"),
                CallArgument(kind="class", symbol=ORDER_VIEW),
            ],
        )
    ]
    workspace = _resolve(tmp_path, facts, _paired_catalog())
    [endpoint] = [e for e in workspace.query("endpoints") if e["caller"] == caller]
    workspace.close()

    assert endpoint["path"] == "orders.exchange/order.created"
    assert endpoint["resolution"] == "resolved"
    # A destination is opaque, never a URL with an authority to split off
    # (`channel_of`'s contract, which both halves are read through).
    assert endpoint["peer"] is None


def test_an_overload_declaring_only_one_capture_publishes_that_capture_alone(tmp_path: Path):
    """The overload that names no first half at all. The framework supplies a
    default for it, and the default is not written at the call site — so the
    honest identity is the one capture the call DID make, never that capture
    joined to a first half this pass invented."""
    caller = "com/acme/messaging/Producer#publishDefault()."
    facts = [
        _publish_call(
            caller,
            [
                CallArgument(kind="string", value="order.created"),
                CallArgument(kind="class", symbol=ORDER_VIEW),
            ],
        )
    ]
    workspace = _resolve(tmp_path, facts, _paired_catalog())
    [endpoint] = [e for e in workspace.query("endpoints") if e["caller"] == caller]
    workspace.close()

    assert endpoint["path"] == "order.created"
    assert endpoint["resolution"] == "resolved"


def test_an_explicitly_empty_first_half_names_the_same_destination_as_the_shorter_overload(
    tmp_path: Path,
):
    """§8.1 rule 1 — mirror the framework's rule, not an approximation that
    fits the examples. `publish("", key, body)` and `publish(key, body)` reach
    the SAME destination: an empty first half IS the default routing spelled
    out. Composing `"" + "/" + key` would mint a second identity for one
    wire destination, splitting dedup and every path-keyed join downstream."""
    caller = "com/acme/messaging/Producer#publishEmptyExchange()."
    facts = [
        _publish_call(
            caller,
            [
                CallArgument(kind="string", value=""),
                CallArgument(kind="string", value="order.created"),
                CallArgument(kind="class", symbol=ORDER_VIEW),
            ],
        )
    ]
    workspace = _resolve(tmp_path, facts, _paired_catalog())
    [endpoint] = [e for e in workspace.query("endpoints") if e["caller"] == caller]
    workspace.close()

    assert endpoint["path"] == "order.created"
    assert endpoint["resolution"] == "resolved"


@pytest.mark.parametrize(
    ("head", "tail"),
    [
        # The second half unreadable — a routing key handed in as a parameter.
        (CallArgument(kind="string", value="orders.exchange"), CallArgument(kind="parameter")),
        # The first half unreadable, the second a literal.
        (CallArgument(kind="parameter"), CallArgument(kind="string", value="order.created")),
    ],
)
def test_half_a_paired_destination_publishes_no_path_at_all(
    tmp_path: Path, head: CallArgument, tail: CallArgument
):
    """Half of a composite identity is not a partial answer — it is a
    DIFFERENT destination. So an unread half drops the whole address rather
    than publishing the half that read, which is exactly D02 §2's
    unresolved-is-an-answer: the row still records that this method publishes
    over this protocol, and says plainly that nobody read where."""
    caller = "com/acme/messaging/Producer#publishHalfRead()."
    facts = [_publish_call(caller, [head, tail, CallArgument(kind="class", symbol=ORDER_VIEW)])]
    workspace = _resolve(tmp_path, facts, _paired_catalog())
    [endpoint] = [e for e in workspace.query("endpoints") if e["caller"] == caller]
    workspace.close()

    assert endpoint["path"] is None
    assert endpoint["resolution"] == "unresolved"


@pytest.mark.parametrize(
    ("matches_edit", "expected"),
    [
        # The second half with no first half: read as "no pair", it would
        # publish the first capture alone as the whole identity.
        ({"methods": [{"name": "publish", "address_arg_2": 1, "body_arg": 2}]}, "address_arg_2"),
        # `url_arg` asks for CP-2's peer/path split, which has no answer for
        # half of a pair.
        (
            {
                "methods": [
                    {"name": "publish", "url_arg": 0, "address_arg_2": 1, "body_arg": 2},
                ]
            },
            "address_arg_2",
        ),
        # A separator this catalog never composes with.
        ({"methods": [{"name": "publish", "channel_arg": 0, "body_arg": 1}]}, "address_separator"),
    ],
)
def test_a_paired_destination_declared_in_a_shape_that_cannot_be_honoured_is_refused(
    tmp_path: Path, matches_edit: dict, expected: str
):
    """Every check here catches a file that would derive a quietly WRONG
    destination rather than fail — the `validate_methods` discipline, and the
    same stakes `annotation_driven/words.py::_check_naming` names. A separator
    declared with no paired row is the mirror case: the author believed they
    had asked for a composite identity and would silently get half of one."""
    catalog = _paired_catalog({**_PAIRED_MATCHES, **matches_edit}, "invented-paired-broken")
    write_fact_file(tmp_path / "facts" / "Client.jsonl", _document(), straight_line([]))
    workspace = DuckDbWorkspace(tmp_path / "ws.duckdb")
    workspace.load_facts(tmp_path / "facts")

    with pytest.raises(CatalogError) as raised:
        derive_endpoints(workspace, [catalog], capabilities=CAPABILITIES)
    workspace.close()

    assert expected in str(raised.value)
    assert "invented-paired-broken.yml" in str(raised.value)


@pytest.mark.parametrize("separator", [5, True, "", "::"])
def test_a_non_single_character_address_separator_is_refused_by_type_and_length(
    tmp_path: Path, separator: object
):
    """`path_separator`'s check, for `path_separator`'s reason: a YAML int or
    bool coerces to text and would pass a naive length test, joining two
    halves with a character nobody wrote; an empty one declares a composition
    with nothing between the halves, which makes `exchange` + `key` read as
    one opaque name."""
    catalog = _paired_catalog(
        {**_PAIRED_MATCHES, "address_separator": separator}, "invented-paired-broken"
    )
    write_fact_file(tmp_path / "facts" / "Client.jsonl", _document(), straight_line([]))
    workspace = DuckDbWorkspace(tmp_path / "ws.duckdb")
    workspace.load_facts(tmp_path / "facts")

    with pytest.raises(CatalogError) as raised:
        derive_endpoints(workspace, [catalog], capabilities=CAPABILITIES)
    workspace.close()

    assert "address_separator" in str(raised.value)


# --- 2H Task 5: `spring-websocket.yml`'s own `WebSocketHandlerRegistry.
# addHandler` entry (D02 §2's `single_call` style). No live fixture surface
# exists for it — Task 1 built none, the 2H Task 5 brief's own explicit
# COVERAGE boundary — so it is proved here, over synthetic call facts, the
# same way every invented catalog earlier in this file already is, but
# against the REAL shipped file rather than one this test builds by hand.

WEBSOCKET_HANDLER_REGISTRY = (
    "org/springframework/web/socket/config/annotation/WebSocketHandlerRegistry#"
)


def _spring_websocket_catalog() -> Catalog:
    return next(c for c in YamlCatalogSource(CATALOGS_DIR).load() if c.id == "spring-websocket")


# Measured, not assumed (descriptor sweep R6): `addHandler(WebSocketHandler,
# String...)` is VARARGS, so a one-path and a two-path call both record exactly
# TWO arguments and argument 1 is always an `array` carrying its own
# `elements` — verified by compiling both calls against spring-websocket 6.1.6
# and running the shipped extractor over the class file. The descriptor is that
# jar's own, recorded in `scripts/probes/cp10_catalog_descriptors.md`.
_ADD_HANDLER = (
    "(Lorg/springframework/web/socket/WebSocketHandler;[Ljava/lang/String;)"
    "Lorg/springframework/web/socket/config/annotation/WebSocketHandlerRegistration;"
)
_WS_PATHS_ONE = CallArgument(kind="array", elements=[CallArgument(kind="string", value="/ws")])
_WS_PATHS_TWO = CallArgument(
    kind="array",
    elements=[
        CallArgument(kind="string", value="/ws"),
        CallArgument(kind="string", value="/ws2"),
    ],
)


def _add_handler(caller: str, tail: list, descriptor: str = _ADD_HANDLER) -> CallSiteFact:
    return CallSiteFact(
        document_id="doc_1",
        caller=caller,
        target=CallTarget(
            owner=WEBSOCKET_HANDLER_REGISTRY, name="addHandler", descriptor=descriptor
        ),
        invoke_kind="interface",
        ordinal=0,
        receiver=1,
        result=None,
        arguments=[CallArgument(kind="instance", symbol="com/acme/ws/LiveHandler#"), *tail],
    )


def test_addhandler_derives_a_verbless_inbound_row_off_its_registration(tmp_path: Path):
    """`WebSocketConfigurer#registerWebSocketHandlers`'s own
    `registry.addHandler(handler, "/ws")` — a `channel_arg` destination
    identity (D02 §2), never a `url_arg` for CP-2 to split: a dispatch path
    here is a registration target the same way a topic name is, not a
    peer+path URL (`spring-websocket.yml`'s own catalog comment).

    **The path travelled NULL -> `/ws` -> NULL -> `/ws` across three tasks,
    and only the last two moves were about this row's own correctness.** The
    original assertion was `/ws` over a hand-built bare `string` at position
    1 — a shape `javac` never emits for this call, since
    `addHandler(WebSocketHandler, String...)` is VARARGS and argument 1 is
    always `{kind: "array", elements: [...]}` (measured, descriptor sweep R6,
    by compiling the call against spring-websocket 6.1.6 and running the
    shipped extractor over it). Fixing the FACT made the row honestly empty,
    because `channel_of` resolves only a `kind: "string"` argument. 2O Task 13
    fixes the READER: `channels_of` reads the array's own `elements`, and the
    dispatch path is resolved again — this time off the shape the extractor
    actually emits."""
    caller = "com/acme/ws/WebSocketConfig#registerWebSocketHandlers()."
    facts = [_add_handler(caller, [_WS_PATHS_ONE])]
    workspace = _resolve(tmp_path, facts, _spring_websocket_catalog())
    [endpoint] = [e for e in workspace.query("endpoints") if e["handler"] == caller]
    workspace.close()

    assert endpoint["protocol"] == "websocket"
    assert endpoint["direction"] == "inbound"
    assert endpoint["method"] is None
    assert (endpoint["path"], endpoint["resolution"]) == ("/ws", "resolved")
    # `peer` stays NULL: a dispatch path is a destination identity, and
    # `channels_of` keeps `channel_of`'s own rule that a destination is never
    # split into an authority and a path (D02 §3).
    assert endpoint["peer"] is None
    # Inbound (D02 §2, D01 §3, amended): the registering method lands in
    # `handler`, not `caller` — the row's own `direction: inbound` (the
    # catalog's declared direction, unoverridden) means the deriving method
    # is treated as the consumer of the registration, the same rule
    # `single_call/engine.py::_mint` already applies to every other inbound row a
    # `single_call` catalog derives.
    assert endpoint["handler"] == caller
    assert endpoint["caller"] is None


def test_addhandler_with_a_non_literal_path_derives_an_unresolved_row(tmp_path: Path):
    """The brief's own boundary case: a non-literal path still derives the
    row — I1's "unresolved is an answer" discipline — path NULL,
    `unresolved`, never a guess and never a dropped row."""
    caller = "com/acme/ws/WebSocketConfig#registerDynamicHandler()."
    facts = [_add_handler(caller, [CallArgument(kind="unresolved")])]
    workspace = _resolve(tmp_path, facts, _spring_websocket_catalog())
    [endpoint] = [e for e in workspace.query("endpoints") if e["handler"] == caller]
    workspace.close()

    assert endpoint["path"] is None
    assert endpoint["resolution"] == "unresolved"


def test_addhandler_with_a_second_path_derives_one_row_per_registered_path(tmp_path: Path):
    """**This test used to assert the opposite, and the catalog's comment used
    to promise it** (descriptor sweep R6): a multi-path
    `.addHandler(handler, "/ws", "/ws2")` was said to be "a THREE-argument call
    this row's own `arity: 2` does not match at all". Varargs collapse into ONE
    argument, so it is a TWO-argument call and always was — measured against
    spring-websocket 6.1.6 with the shipped extractor, where the one-path and
    two-path forms differ only in how many `elements` the array at position 1
    carries.

    Spring registers the ONE handler at BOTH paths, so both are served and
    both are rows (2O Task 13) — the multi-destination precedent
    `annotation_driven` already keeps for a listener's declared reply
    destinations, and the same rule that makes each `urlPatterns` entry its
    own row. Reporting one of the two, or one row for both, would under-report
    a live dispatch path; the whole reason the intermediate state derived
    NEITHER is that `channel_of` could not tell one path from two."""
    caller = "com/acme/ws/WebSocketConfig#registerMultiPathHandler()."
    facts = [_add_handler(caller, [_WS_PATHS_TWO])]
    workspace = _resolve(tmp_path, facts, _spring_websocket_catalog())
    endpoints = [e for e in workspace.query("endpoints") if e["handler"] == caller]
    workspace.close()

    assert sorted((e["path"], e["resolution"]) for e in endpoints) == [
        ("/ws", "resolved"),
        ("/ws2", "resolved"),
    ]


def test_addhandler_with_one_unreadable_path_keeps_the_readable_one(tmp_path: Path):
    """The partially-readable array, and the one place `channels_of` has to
    choose how to degrade: it keeps `all_strings`' rule rather than inventing
    a second one — a row per readable element, plus ONE trailing unresolved
    row standing for whatever could not be read, never one per failure.

    Both halves matter. Dropping the readable path would under-report a
    dispatch path that is plainly declared; dropping the unresolved row would
    claim the registration serves exactly one path when the bytecode says it
    serves two."""
    caller = "com/acme/ws/WebSocketConfig#registerPartlyDynamicHandler()."
    paths = CallArgument(
        kind="array",
        elements=[
            CallArgument(kind="string", value="/ws"),
            # An element javac could not fold to a constant — a field read,
            # exactly as 9.15 emits it inside an array it DID read end to end.
            CallArgument(kind="field", symbol="com/acme/ws/Paths#DYNAMIC."),
        ],
    )
    facts = [_add_handler(caller, [paths])]
    workspace = _resolve(tmp_path, facts, _spring_websocket_catalog())
    endpoints = [e for e in workspace.query("endpoints") if e["handler"] == caller]
    workspace.close()

    assert sorted((e["path"] or "", e["resolution"]) for e in endpoints) == [
        ("", "unresolved"),
        ("/ws", "resolved"),
    ]


@pytest.mark.pins("arguments.elements-are-an-array-kinds-own")
def test_a_string_kind_channel_argument_is_read_as_itself_never_as_an_array(tmp_path: Path):
    """§10 near-miss for Task 13's `elements` read, and the assertion is that
    the expansion produces NOTHING: a destination that is a plain string
    literal — every shipped `channel_arg` row but the WebSocket one — is read
    as itself, one row, verbatim. No element list exists to read, and none is
    invented from a slot that never claimed to be an array.

    The conjunct measured is `array_elements`' `kind == "array"` test, which
    is what an `elements` read is ALLOWED by: 9.15 emits that kind only for an
    array it read end to end, so `elements` is always the complete contents.
    Read off anything else, the expansion would be asserting a completeness
    the extractor never claimed — and here specifically it would turn a
    destination the compiler wrote down into `unresolved`, silently, on every
    messaging catalog that ships.

    The near-miss is written against an invented catalog rather than
    `spring-websocket.yml`, deliberately: that row's argument 1 is `String...`
    and can only ever BE an array, so a bare string there is a shape javac
    never emits — the false premise descriptor sweep R6 deleted."""
    matches = {
        "owner": "com.acme.messaging.Producer",
        "methods": [{"name": "send", "channel_arg": 0}],
    }
    caller = "com/acme/messaging/Producer#publishLiteral()."
    facts = [_send_call(caller, 0, [CallArgument(kind="string", value="orders.created")])]
    catalog = _single_call_catalog(matches, "invented-non-array-channel")
    workspace = _resolve(tmp_path, facts, catalog)
    endpoints = [e for e in workspace.query("endpoints") if e["caller"] == caller]
    workspace.close()

    assert [(e["path"], e["resolution"]) for e in endpoints] == [("orders.created", "resolved")]


@pytest.mark.declines("spring-websocket")
@pytest.mark.pins("single_call.claimed-arity")
def test_an_addhandler_overload_the_registry_does_not_declare_derives_nothing(tmp_path: Path):
    """§10 near-miss, replacing one whose premise was false. Every conjunct of
    the row holds — the owner, the name, two arguments, a handler instance and
    a path array — and only `target.descriptor` differs.

    `WebSocketHandlerRegistry` declares exactly ONE method today (javap -p -s,
    spring-websocket 6.1.6), so this sibling is hypothetical by construction,
    and that is precisely the claim the descriptor makes: the day the interface
    gains a second two-argument `addHandler`, it derives nothing rather than
    having its own argument 1 read as a dispatch path."""
    caller = "com/acme/ws/WebSocketConfig#registerFutureOverload()."
    facts = [
        _add_handler(
            caller,
            [_WS_PATHS_ONE],
            descriptor="(Lorg/springframework/web/socket/WebSocketHandler;"
            "Lorg/springframework/web/socket/config/annotation/SockJsServiceRegistration;)"
            "Lorg/springframework/web/socket/config/annotation/WebSocketHandlerRegistration;",
        )
    ]
    workspace = _resolve(tmp_path, facts, _spring_websocket_catalog())
    rows = workspace.query("endpoints")
    workspace.close()

    assert rows == []


_WS_CONTAINER = "jakarta/websocket/WebSocketContainer#"
_URI = "java/net/URI#"
_STOMP_CLIENT = "org/springframework/web/socket/messaging/WebSocketStompClient#"
# The jars' own, recorded in `scripts/probes/cp10_catalog_descriptors.md`.
_CONNECT_TO_SERVER = "(Ljava/lang/Object;Ljava/net/URI;)Ljakarta/websocket/Session;"
_CONNECT_ASYNC = (
    "(Ljava/lang/String;Lorg/springframework/messaging/simp/stomp/StompSessionHandler;"
    "[Ljava/lang/Object;)Ljava/util/concurrent/CompletableFuture;"
)


_SQS_TEMPLATE_OWNER = "io/awspring/cloud/sqs/operations/SqsTemplate#"
_SQS_SEND_CONSUMER = "(Ljava/util/function/Consumer;)Lio/awspring/cloud/sqs/operations/SendResult;"
_SQS_OPTIONS = "io/awspring/cloud/sqs/operations/SqsSendOptions#"


def _sqs_builder_lambda(
    body: list[tuple[str, list]], owners: list[str] | None = None
) -> list[CallSiteFact]:
    """`sqsTemplate.send(to -> …)` plus whatever the lambda's own body calls.

    The body's sites are recorded under the SYNTHETIC method the lambda compiled
    to, exactly as the fact stream records any other method's — that symbol is
    what the `lambda` argument names, and it carries no module coordinates, which
    is why the engine looks it up by bare descriptor.
    """
    caller = "com/acme/msg/Producer#send()."
    lambda_symbol = "com/acme/msg/Producer#lambda$send$0(sig_x)."
    return [
        CallSiteFact(
            document_id="doc_1",
            caller=caller,
            target=CallTarget(
                owner=_SQS_TEMPLATE_OWNER, name="send", descriptor=_SQS_SEND_CONSUMER
            ),
            invoke_kind="virtual",
            ordinal=0,
            receiver=1,
            result=2,
            arguments=[CallArgument(kind="lambda", symbol=lambda_symbol)],
        ),
        *[
            CallSiteFact(
                document_id="doc_1",
                caller=lambda_symbol,
                # The builder's own erased descriptor. Every `SqsSendOptions` method
                # returns the options object, which is what makes it a builder;
                # `lambda_steps` matches on the NAME, so this is shape rather than
                # a conjunct — but a fact carries one, so the fixture does too.
                target=CallTarget(
                    owner=(owners[index] if owners else _SQS_OPTIONS),
                    name=name,
                    descriptor=f"({'Ljava/lang/Object;' * len(arguments)})L{_SQS_OPTIONS[:-1]};",
                ),
                invoke_kind="interface",
                ordinal=index,
                receiver=10 + index,
                result=11 + index,
                arguments=arguments,
            )
            for index, (name, arguments) in enumerate(body)
        ],
    ]


def test_a_payload_read_inside_a_lambda_uses_the_LAMBDAS_frame_not_the_callers(
    tmp_path: Path,
):
    """W57 review, Critical 1. A value read out of the lambda body belongs to the
    SYNTHETIC METHOD's frame, and resolving it against the enclosing method's is
    how a send publishes a contract it never carries.

    `payload(event)` compiles to a `parameter`-kind argument on the lambda's own
    method, and `parameter` resolves through `caller_parameters[index]`. Built
    from the OUTER caller, index 0 is the outer method's first parameter — which
    in the fixture happens to BE the captured value, so the fixture cannot see
    the bug. javac makes the mismatch ordinary: captured locals become the
    synthetic method's leading parameters, so the two frames line up only by
    luck.

    Here they deliberately do not. The lambda's parameter 0 is an `OrderEvent`;
    the enclosing method's is an `AuditRecord`. Before the fix this published
    `AuditRecord` at `resolved` — a type this send never carries, at the tier
    where nothing downstream can tell it from an observation."""
    caller = "com/acme/msg/Producer#send()."
    lambda_symbol = "com/acme/msg/Producer#lambda$send$0(sig_x)."
    facts = [
        # The ENCLOSING method, whose parameter 0 is a different type entirely.
        SymbolFact(
            document_id="doc_1",
            symbol=caller,
            construct_kind="method",
            signature=Signature(
                parameters=[
                    Parameter(type=TypeRef(symbol="com/acme/msg/AuditRecord#", wire_type="object"))
                ],
                returns=TypeRef(symbol="void#", wire_type=""),
            ),
        ),
        # The lambda's own synthetic method: parameter 0 is what `payload` gets.
        SymbolFact(
            document_id="doc_1",
            symbol=lambda_symbol,
            construct_kind="method",
            signature=Signature(
                parameters=[
                    Parameter(type=TypeRef(symbol="com/acme/msg/OrderEvent#", wire_type="object"))
                ],
                returns=TypeRef(symbol="void#", wire_type=""),
            ),
        ),
        *_sqs_builder_lambda(
            [
                ("queue", [CallArgument(kind="string", value="shipments")]),
                ("payload", [CallArgument(kind="parameter", value=0)]),
            ]
        ),
    ]
    workspace = _resolve(tmp_path, facts, _catalog_by_id("spring-sqs-template"))
    rows = workspace.query("endpoints")
    workspace.close()

    [row] = rows
    assert row["path"] == "shipments"
    assert "AuditRecord" not in str(row["request_shape"]), (
        "the payload was resolved against the ENCLOSING method's parameters — "
        f"got {row['request_shape']!r}"
    )


def test_a_queue_named_inside_a_builder_lambda_is_read(tmp_path: Path):
    """`OI-74`, closed in W57 — the positive, on the shipped catalog.

    Every position `send(Consumer<SqsSendOptions<T>>)` could name at the call site
    IS the lambda, so `lambda_steps` names the builder methods called inside it
    instead. Measured with `javap` on `SqsSendOptions` at spring-cloud-aws-sqs
    3.1.1 and 4.1.1, the two versions the catalog records: `queue(String)` and
    `payload(T)` at both."""
    workspace = _resolve(
        tmp_path,
        _sqs_builder_lambda(
            [
                ("queue", [CallArgument(kind="string", value="shipments")]),
                ("payload", [CallArgument(kind="instance", symbol="com/acme/msg/Event#")]),
            ]
        ),
        _catalog_by_id("spring-sqs-template"),
    )
    rows = workspace.query("endpoints")
    workspace.close()

    assert [(r["protocol"], r["path"], r["peer"], r["resolution"]) for r in rows] == [
        ("sqs", "shipments", None, "resolved")
    ]


@pytest.mark.declines("spring-sqs-template")
@pytest.mark.pins("single_call.lambda-step-owner-is-the-declared-type")
def test_a_declared_step_name_on_another_type_inside_the_lambda_is_not_read(tmp_path: Path):
    """§10 near-miss for `OI-74`'s reader (W57 review), and it measures the OWNER.

    The first version of this reader matched a step on its NAME alone, and the
    review measured what that publishes: a body calling
    `metricsRecorder.queue("internal-metrics")` beside `to.payload(event)` put
    `internal-metrics` on the row as this module's SQS queue, at
    `resolved`/`compiler`.

    Every other conjunct holds here — the right outer call, a real lambda, a body
    the facts carry, a call literally named `queue` carrying a string. Only the
    TYPE it is called on differs, and a lambda body is ordinary code that touches
    whatever it likes: a metrics recorder with a `queue` method is not a
    contrivance, it is one word two libraries both wanted.

    The `payload` call is on the real builder, so the row still derives — the
    destination alone is withheld, which is the honest shape."""
    workspace = _resolve(
        tmp_path,
        _sqs_builder_lambda(
            [
                ("queue", [CallArgument(kind="string", value="internal-metrics")]),
                ("payload", [CallArgument(kind="instance", symbol="com/acme/msg/Event#")]),
            ],
            owners=["com/acme/metrics/MetricsRecorder#", _SQS_OPTIONS],
        ),
        _catalog_by_id("spring-sqs-template"),
    )
    rows = workspace.query("endpoints")
    workspace.close()

    assert [(r["path"], r["resolution"]) for r in rows] == [(None, "unresolved")], (
        "a `queue` call on an unrelated type was read as this row's destination"
    )


@pytest.mark.declines("spring-sqs-template")
@pytest.mark.pins("single_call.lambda-step-is-the-declared-method")
def test_a_builder_lambda_naming_no_declared_step_derives_no_destination(tmp_path: Path):
    """§10 near-miss for `OI-74`'s reader (W57), and it measures the STEP NAME.

    Every other conjunct holds: the right owner, the right descriptor, argument 0
    a real lambda, a body the facts carry, and string literals sitting in it. Only
    the method NAMES differ — this body sets a header and a delay, and never calls
    `queue`. A reader that took the first literal it found in the body would
    publish `trace-id` as an SQS queue, at `resolved`/`compiler`, where nothing
    downstream can tell it from an observation.

    That is not a contrived body. `header`, `messageGroupId` and
    `messageDeduplicationId` are three of the seven methods `SqsSendOptions`
    declares — measured at spring-cloud-aws-sqs 3.1.1 and 4.1.1 in
    `scripts/probes/w57_sqs_send_options.md` — and a send that sets a header and
    takes its queue from a constant elsewhere is ordinary. The row stays
    destination-less, which is the honest answer and the one the catalog gave
    before W57 for a different reason.

    *With the guard disabled the published value is `abc123`, the header's own
    second argument, not `trace-id`: the weakening defaults every unmatched name
    to the FIRST declared step and last-wins picks the later site. An earlier
    version of this docstring named `trace-id`, which is what a "first literal in
    the body" reader would publish and not what this mutation does.*"""
    workspace = _resolve(
        tmp_path,
        _sqs_builder_lambda(
            [
                (
                    "header",
                    [
                        CallArgument(kind="string", value="trace-id"),
                        CallArgument(kind="string", value="abc123"),
                    ],
                ),
                # `messageGroupId(String)`, not `delaySeconds(Integer)`: the first
                # version of this handed a string to a method the framework
                # declares as taking an `Integer`, in a docstring arguing the body
                # is realistic.
                ("messageGroupId", [CallArgument(kind="string", value="orders-group")]),
            ]
        ),
        _catalog_by_id("spring-sqs-template"),
    )
    rows = workspace.query("endpoints")
    workspace.close()

    assert [(r["path"], r["resolution"]) for r in rows] == [(None, "unresolved")]


_SQS_RECEIVE_CONSUMER_CLASS = "(Ljava/util/function/Consumer;Ljava/lang/Class;)Ljava/util/Optional;"
_SQS_RECEIVE_OPTIONS = "io/awspring/cloud/sqs/operations/SqsReceiveOptions#"


def _sqs_receive_lambda(body: list[tuple[str, list]], owners: list[str]) -> list[CallSiteFact]:
    """`template.receive(opts -> …, Order.class)` plus whatever the lambda's own body
    calls — `_sqs_builder_lambda`'s receive twin, with the measured arity-2 descriptor
    (spring-cloud-aws-sqs 3.1.1 and 4.1.1, identical) and the `Class` at argument 1."""
    caller = "com/acme/msg/Poller#poll()."
    lambda_symbol = "com/acme/msg/Poller#lambda$poll$0(sig_x)."
    return [
        CallSiteFact(
            document_id="doc_1",
            caller=caller,
            target=CallTarget(
                owner=_SQS_TEMPLATE_OWNER, name="receive", descriptor=_SQS_RECEIVE_CONSUMER_CLASS
            ),
            invoke_kind="virtual",
            ordinal=0,
            receiver=1,
            result=2,
            arguments=[
                CallArgument(kind="lambda", symbol=lambda_symbol),
                CallArgument(kind="class", symbol="com/acme/msg/Order#"),
            ],
        ),
        *[
            CallSiteFact(
                document_id="doc_1",
                caller=lambda_symbol,
                target=CallTarget(
                    owner=owners[index],
                    name=name,
                    descriptor=f"({'Ljava/lang/Object;' * len(arguments)})L{_SQS_RECEIVE_OPTIONS[:-1]};",
                ),
                invoke_kind="interface",
                ordinal=index,
                receiver=10 + index,
                result=11 + index,
                arguments=arguments,
            )
            for index, (name, arguments) in enumerate(body)
        ],
    ]


@pytest.mark.declines("spring-sqs-template-receive")
@pytest.mark.pins("single_call.lambda-step-owner-is-the-declared-type")
def test_a_receive_lambda_naming_a_queue_on_another_type_derives_no_queue(tmp_path: Path):
    """§10 near-miss for `sqs-template-receive` (A2 Task 2, spec §12), and it measures the
    OWNER — the receive twin of the send near-miss above, on the shipped receive catalog.

    Every other conjunct holds: the right outer call on `SqsTemplate` with the measured
    `(Consumer, Class)` descriptor, a real lambda at argument 0, a body the facts carry, a
    call literally named `queue` carrying a string. Only the TYPE it is called on differs —
    `com.example.Metrics#queue`, not `SqsReceiveOptions#queue` — and a poll that records a
    metric inside its options lambda is ordinary code. A reader matching the step on its
    name alone would publish `internal-metrics` as this module's inbound SQS queue at
    `resolved`/`compiler`.

    The row still derives, path-less and `unresolved` — the same honest shape as the send
    twin's, and the shape the A2 plan requires (never a wrong row, never silence): the call
    on `SqsTemplate` IS a receive, and the one capture the row declares was withheld. What
    the test refuses is the queue being FILLED from the wrong type. Measured before writing
    the assertion: exactly one row comes back."""
    workspace = _resolve(
        tmp_path,
        _sqs_receive_lambda(
            [("queue", [CallArgument(kind="string", value="internal-metrics")])],
            owners=["com/example/Metrics#"],
        ),
        _catalog_by_id("spring-sqs-template-receive"),
    )
    rows = workspace.query("endpoints")
    workspace.close()

    assert [(r["path"], r["resolution"]) for r in rows] == [(None, "unresolved")], (
        "a `queue` call on an unrelated type was read as this row's inbound queue"
    )


_GW_BUILDER = "org/springframework/cloud/gateway/route/builder/RouteLocatorBuilder$Builder#"
_GW_BOOLEAN_SPEC = "org/springframework/cloud/gateway/route/builder/BooleanSpec#"
_GW_URI_SPEC = "org/springframework/cloud/gateway/route/builder/UriSpec#"
_GW_ROUTE_NAMED = (
    "(Ljava/lang/String;Ljava/util/function/Function;)"
    "Lorg/springframework/cloud/gateway/route/builder/RouteLocatorBuilder$Builder;"
)


def _gateway_route_lambda(uri_owner: str, target: str) -> list[CallSiteFact]:
    """`builder.route("orders", r -> r.path("/orders/**").uri(<target>))` plus the lambda's
    own body — the shape `fixtures/orders-gateway`'s `routes()` compiles to (`javap -c`,
    spring-cloud-gateway-server-webflux 5.0.0): the lambda at argument 1 with the measured
    `(String, Function)` descriptor, and inside it `path` on the body's parameter then
    `uri` on that result, under the receiver's STATIC type — `uri_owner`, the one cell
    the near-miss below varies."""
    caller = "com/acme/gw/GatewayRoutes#routes()."
    lambda_symbol = "com/acme/gw/GatewayRoutes#lambda$routes$0(sig_x)."
    return [
        CallSiteFact(
            document_id="doc_1",
            caller=caller,
            target=CallTarget(owner=_GW_BUILDER, name="route", descriptor=_GW_ROUTE_NAMED),
            invoke_kind="virtual",
            ordinal=0,
            receiver=1,
            result=2,
            arguments=[
                CallArgument(kind="string", value="orders"),
                CallArgument(kind="lambda", symbol=lambda_symbol, captures=0),
            ],
        ),
        CallSiteFact(
            document_id="doc_1",
            caller=lambda_symbol,
            target=CallTarget(
                owner="org/springframework/cloud/gateway/route/builder/PredicateSpec#",
                name="path",
                descriptor=f"([Ljava/lang/String;)L{_GW_BOOLEAN_SPEC[:-1]};",
            ),
            invoke_kind="virtual",
            ordinal=0,
            receiver=None,
            receiver_parameter=0,
            result=10,
            arguments=[
                CallArgument(
                    kind="array", elements=[CallArgument(kind="string", value="/orders/**")]
                )
            ],
        ),
        CallSiteFact(
            document_id="doc_1",
            caller=lambda_symbol,
            target=CallTarget(
                owner=uri_owner,
                name="uri",
                descriptor="(Ljava/lang/String;)Lorg/springframework/cloud/gateway/route/builder/Buildable;",
            ),
            invoke_kind="virtual",
            ordinal=1,
            receiver=10,
            result=11,
            arguments=[CallArgument(kind="string", value=target)],
        ),
    ]


def test_a_gateway_route_target_named_inside_the_lambda_is_read_on_both_static_owners(
    tmp_path: Path,
):
    """`G-30-outbound` (A2 Task 7, spec §12) — the paired positive, on the shipped catalog.
    The target is the `uri(…)` a route's lambda ends in, read through `lambda_steps` and
    kept WHOLE (`lb://orders-service` is a routing destination the gateway resolves, not a
    host with a path — `peer` NULL). `uri` is declared once, on `UriSpec`, and reaches the
    facts as `BooleanSpec.uri` straight after a predicate or `UriSpec.uri` after
    `filters(…)` (javac writes the receiver's static type): one step names both."""
    for owner in (_GW_BOOLEAN_SPEC, _GW_URI_SPEC):
        workspace = _resolve(
            tmp_path / owner.split("/")[-1].rstrip("#"),
            _gateway_route_lambda(owner, "lb://orders-service"),
            _catalog_by_id("spring-cloud-gateway-outbound"),
        )
        rows = workspace.query("endpoints")
        workspace.close()

        assert [
            (r["direction"], r["path"], r["peer"], r["method"], r["resolution"]) for r in rows
        ] == [("outbound", "lb://orders-service", None, None, "resolved")], owner


@pytest.mark.declines("spring-cloud-gateway-outbound")
@pytest.mark.pins("single_call.lambda-step-owner-is-the-declared-type")
def test_a_gateway_lambda_naming_a_uri_on_another_type_derives_no_target(tmp_path: Path):
    """§10 near-miss for `G-30-outbound`, and it measures the OWNER of the step.

    Every other conjunct holds: the right `route` on `RouteLocatorBuilder$Builder` with the
    measured `(String, Function)` descriptor, a real lambda at argument 1, a body the facts
    carry, a call literally named `uri` carrying a string on a value the body produced.
    Only the TYPE it is called on differs — `com.example.Target#uri`, neither `BooleanSpec`
    nor `UriSpec` — and a route body that builds some other object's `uri(…)` beside its
    predicates is ordinary code. A reader matching the step on its name alone would
    publish `http://elsewhere` as this gateway's forwarding target at `resolved`.

    The row still derives, path-less and `unresolved` — the same shape as the SQS twins:
    the call on the builder IS a route, and the one capture the row declares was
    withheld. What the test refuses is the target being FILLED from the wrong type."""
    workspace = _resolve(
        tmp_path,
        _gateway_route_lambda("com/example/Target#", "http://elsewhere"),
        _catalog_by_id("spring-cloud-gateway-outbound"),
    )
    rows = workspace.query("endpoints")
    workspace.close()

    assert [(r["path"], r["resolution"]) for r in rows] == [(None, "unresolved")], (
        "a `uri` call on an unrelated type was read as this route's target"
    )


def _catalog_by_id(catalog_id: str) -> Catalog:
    return next(c for c in YamlCatalogSource(CATALOGS_DIR).load() if c.id == catalog_id)


def _uri_hop(caller: str, method: str, url: str, result: int) -> CallSiteFact:
    """`URI.create("ws://…")` or `new URI("ws://…")` — the call that PRODUCES the URI a
    `connectToServer` then takes. Compiled against jakarta.websocket-client-api 2.2.0 and
    read back: both emit `ldc` then the call, and the literal is one hop from the connect.
    """
    return CallSiteFact(
        document_id="doc_1",
        caller=caller,
        target=CallTarget(owner=_URI, name=method, descriptor="(Ljava/lang/String;)Ljava/net/URI;"),
        invoke_kind="static",
        ordinal=0,
        receiver=None,
        result=result,
        arguments=[CallArgument(kind="string", value=url)],
    )


def _connect_to_server(caller: str, source: int) -> CallSiteFact:
    return CallSiteFact(
        document_id="doc_1",
        caller=caller,
        target=CallTarget(
            owner=_WS_CONTAINER, name="connectToServer", descriptor=_CONNECT_TO_SERVER
        ),
        invoke_kind="interface",
        ordinal=1,
        receiver=1,
        result=None,
        arguments=[
            CallArgument(kind="instance", symbol="com/acme/ws/FeedEndpoint#"),
            CallArgument(kind="unresolved", source=source),
        ],
    )


@pytest.mark.parametrize(
    ("catalog_id", "owner", "name", "descriptor", "arguments", "expected"),
    [
        pytest.param(
            "spring-websocket-client",
            "org/springframework/web/socket/client/WebSocketClient#",
            "execute",
            "(Lorg/springframework/web/socket/WebSocketHandler;Ljava/lang/String;"
            "[Ljava/lang/Object;)Ljava/util/concurrent/CompletableFuture;",
            [
                CallArgument(kind="instance", symbol="com/acme/ws/Handler#"),
                CallArgument(kind="string", value="ws://feeds.example.com/raw"),
                CallArgument(kind="array", elements=[]),
            ],
            "ws://feeds.example.com/raw",
            id="WebSocketClient.execute — String url",
        ),
        pytest.param(
            "spring-stomp-client",
            _STOMP_CLIENT,
            "connectAsync",
            "(Ljava/lang/String;Lorg/springframework/web/socket/WebSocketHttpHeaders;"
            "Lorg/springframework/messaging/simp/stomp/StompHeaders;"
            "Lorg/springframework/messaging/simp/stomp/StompSessionHandler;"
            "[Ljava/lang/Object;)Ljava/util/concurrent/CompletableFuture;",
            [
                CallArgument(kind="string", value="ws://feeds.example.com/stomp-headers"),
                CallArgument(kind="instance", symbol="com/acme/ws/Headers#"),
                CallArgument(kind="instance", symbol="com/acme/ws/StompHeaders#"),
                CallArgument(kind="instance", symbol="com/acme/ws/Handler#"),
                CallArgument(kind="array", elements=[]),
            ],
            "ws://feeds.example.com/stomp-headers",
            id="WebSocketStompClient.connectAsync — the StompHeaders shape",
        ),
    ],
)
def test_every_client_catalog_reads_the_url_its_row_declares(
    tmp_path: Path,
    catalog_id: str,
    owner: str,
    name: str,
    descriptor: str,
    arguments: list,
    expected: str,
):
    """The PAIRED POSITIVE for the client catalogs, and W46's review is why it exists:
    `spring-websocket-client` shipped appearing in negative assertions only, which is the
    hazard this file's own near-miss docstring names — a near-miss passes against a catalog
    that matches nothing at all. CP-10 pins the descriptors and nothing pinned the
    `channel_arg` POSITIONS, so a wrong one would have shipped green.

    The `StompHeaders` shape is here because it was one of four overloads that file
    declared out of the eight `WebSocketStompClient` has: readable, and unread."""
    call = CallSiteFact(
        document_id="doc_1",
        caller="com/acme/ws/FeedClient#open().",
        target=CallTarget(owner=owner, name=name, descriptor=descriptor),
        invoke_kind="virtual",
        ordinal=0,
        receiver=1,
        result=None,
        arguments=arguments,
    )
    workspace = _resolve(tmp_path, [call], _catalog_by_id(catalog_id))
    rows = [e for e in workspace.query("endpoints") if e["caller"] is not None]
    workspace.close()

    assert [(e["peer"], e["path"], e["resolution"]) for e in rows] == [(None, expected, "resolved")]


def test_a_websocket_client_connect_reads_the_url_one_hop_away(tmp_path: Path):
    """W46, `G-32`. This module served WebSocket endpoints and opened none, so §5.5 had
    three inbound Java rows and zero outbound with nothing saying the direction derives
    nothing.

    **`@ClientEndpoint` is not where the address is** — measured, it declares
    `subprotocols`, `decoders`, `encoders` and `configurator` and no address at all — so
    this is a `single_call` on the connect, and the URL is one hop away behind
    `URI.create`. `channel_via` joins by owner and method NAME, which is what lets one
    entry cover the static factory and another the constructor."""
    caller = "com/acme/ws/FeedClient#open()."
    facts = [
        _uri_hop(caller, "create", "ws://feeds.example.com/orders", 7),
        _connect_to_server(caller, 7),
    ]
    workspace = _resolve(tmp_path, facts, _catalog_by_id("jakarta-websocket-client"))
    rows = [e for e in workspace.query("endpoints") if e["caller"] is not None]
    workspace.close()

    assert [
        (e["protocol"], e["direction"], e["peer"], e["path"], e["resolution"]) for e in rows
    ] == [("websocket", "outbound", None, "ws://feeds.example.com/orders", "resolved")]


def test_a_connect_whose_uri_came_from_an_undeclared_producer_reads_no_address(tmp_path: Path):
    """§10 near-miss for the `channel_via` half. Every conjunct of the row holds — owner,
    name, descriptor, an argument linked to a producing call carrying a string literal —
    and only the PRODUCER differs: `URLDecoder.decode` is not `java.net.URI`.

    The required answer is a row with NO address rather than nothing at all: the call was
    made and it IS an outbound boundary, so `path` NULL at `unresolved` is the honest
    answer and dropping the row would hide the connection. What must not happen is reading
    a literal off a call this catalog never named.

    NOT marked `declines`: that marker requires naming a guard whose loss the input would
    notice, and `channel_via`'s owner+method join has none in `scripts/guard_check.py`.
    Naming one it does not pin is worse than naming none — the owner near-miss below is
    where this catalog's `declines` obligation is met."""
    caller = "com/acme/ws/FeedClient#open()."
    hop = CallSiteFact(
        document_id="doc_1",
        caller=caller,
        target=CallTarget(
            owner="java/net/URLDecoder#",
            name="decode",
            descriptor="(Ljava/lang/String;)Ljava/net/URI;",
        ),
        invoke_kind="static",
        ordinal=0,
        receiver=None,
        result=7,
        arguments=[CallArgument(kind="string", value="ws://feeds.example.com/orders")],
    )
    workspace = _resolve(
        tmp_path, [hop, _connect_to_server(caller, 7)], _catalog_by_id("jakarta-websocket-client")
    )
    rows = [e for e in workspace.query("endpoints") if e["caller"] is not None]
    workspace.close()

    assert [(e["path"], e["resolution"]) for e in rows] == [(None, "unresolved")]


@pytest.mark.declines("spring-stomp-client")
@pytest.mark.declines("spring-websocket-client")
@pytest.mark.declines("jakarta-websocket-client")
@pytest.mark.pins("single_call.call-site-owner")
@pytest.mark.parametrize(
    ("catalog_id", "owner", "name", "descriptor", "arguments"),
    [
        pytest.param(
            "spring-stomp-client",
            _STOMP_CLIENT,
            "connectAsync",
            _CONNECT_ASYNC,
            [
                CallArgument(kind="string", value="ws://feeds.example.com/stomp"),
                CallArgument(kind="instance", symbol="com/acme/ws/Handler#"),
                CallArgument(kind="array", elements=[]),
            ],
            id="WebSocketStompClient.connectAsync",
        ),
        pytest.param(
            "jakarta-websocket-client",
            _WS_CONTAINER,
            "connectToServer",
            _CONNECT_TO_SERVER,
            [
                CallArgument(kind="instance", symbol="com/acme/ws/FeedEndpoint#"),
                CallArgument(kind="string", value="ws://feeds.example.com/orders"),
            ],
            id="WebSocketContainer.connectToServer",
        ),
        pytest.param(
            "spring-websocket-client",
            "org/springframework/web/socket/client/WebSocketClient#",
            "execute",
            "(Lorg/springframework/web/socket/WebSocketHandler;Ljava/lang/String;"
            "[Ljava/lang/Object;)Ljava/util/concurrent/CompletableFuture;",
            [
                CallArgument(kind="instance", symbol="com/acme/ws/Handler#"),
                CallArgument(kind="string", value="ws://feeds.example.com/raw"),
                CallArgument(kind="array", elements=[]),
            ],
            id="WebSocketClient.execute",
        ),
    ],
)
def test_a_client_connect_on_somebody_elses_type_derives_nothing(
    tmp_path: Path,
    catalog_id: str,
    owner: str,
    name: str,
    descriptor: str,
    arguments: list,
):
    """§10 near-miss for all three client catalogs, and it measures the OWNER alone.

    Every other conjunct holds — the method name, the erased descriptor, the argument kinds
    and a real URL in the position the catalog reads — and only the type the call is made
    ON differs. `connectAsync` and `execute` are ordinary English words; without the owner
    conjunct an application's own method of that name would publish a WebSocket boundary at
    `resolved`/`compiler`, where nothing downstream can tell it from an observation.

    Parametrised over the three because the finding is about the SET: each file names one
    owner, and a per-catalog test passes while another file's owner list is still wrong."""
    call = CallSiteFact(
        document_id="doc_1",
        caller="com/acme/app/Service#run().",
        target=CallTarget(owner="com/acme/app/OwnFeedClient#", name=name, descriptor=descriptor),
        invoke_kind="virtual",
        ordinal=0,
        receiver=1,
        result=None,
        arguments=arguments,
    )
    workspace = _resolve(tmp_path, [call], _catalog_by_id(catalog_id))
    rows = workspace.query("endpoints")
    workspace.close()

    assert rows == [], f"{catalog_id} matched a call on {owner!r}'s method made on another type"
    del owner


def test_the_two_spring_websocket_clients_decline_each_others_calls(tmp_path: Path):
    """§10 near-miss, and it is the mistake the split corrected.

    These two shipped as ONE catalog with a two-entry `owner` list for one draft, and
    CP-10 refused it: the probe checks every declared descriptor against every listed
    owner, so the file claimed `execute` on `WebSocketStompClient` and `connectAsync` on
    `WebSocketClient` — neither of which declares the other's method. Each file names one
    owner now, and this is what holds that: a real `connectAsync` call, offered to the raw
    client's catalog, derives nothing."""
    caller = "com/acme/ws/StompFeed#open()."
    call = CallSiteFact(
        document_id="doc_1",
        caller=caller,
        target=CallTarget(owner=_STOMP_CLIENT, name="connectAsync", descriptor=_CONNECT_ASYNC),
        invoke_kind="virtual",
        ordinal=0,
        receiver=1,
        result=None,
        arguments=[
            CallArgument(kind="string", value="ws://feeds.example.com/stomp"),
            CallArgument(kind="instance", symbol="com/acme/ws/Handler#"),
            CallArgument(kind="array", elements=[]),
        ],
    )
    raw = _resolve(tmp_path / "raw", [call], _catalog_by_id("spring-websocket-client"))
    assert raw.query("endpoints") == []
    raw.close()

    # And the STOMP client's own catalog DOES read it — the paired positive, without which
    # the near-miss above passes against a catalog that matches nothing at all.
    stomp = _resolve(tmp_path / "stomp", [call], _catalog_by_id("spring-stomp-client"))
    rows = [e for e in stomp.query("endpoints") if e["caller"] is not None]
    stomp.close()
    assert [(e["path"], e["resolution"]) for e in rows] == [
        ("ws://feeds.example.com/stomp", "resolved")
    ]


_STOMP_REGISTRY = "org/springframework/web/socket/config/annotation/StompEndpointRegistry#"
# The jar's own, recorded in `scripts/probes/cp10_catalog_descriptors.md`. ONE overload at
# spring-websocket 6.1.6, and varargs — so a one-path and a two-path registration both
# record exactly one argument, an `array` carrying its own `elements`. Compiled against the
# jar and read back rather than assumed: `addEndpoint("/ws")` emits `anewarray String` then
# `invokeinterface addEndpoint([Ljava/lang/String;)…`.
_ADD_ENDPOINT = (
    "([Ljava/lang/String;)"
    "Lorg/springframework/web/socket/config/annotation/StompWebSocketEndpointRegistration;"
)


def _spring_stomp_endpoint_catalog() -> Catalog:
    return next(
        c for c in YamlCatalogSource(CATALOGS_DIR).load() if c.id == "spring-stomp-endpoint"
    )


def _add_endpoint(caller: str, paths: list[str], descriptor: str = _ADD_ENDPOINT) -> CallSiteFact:
    return CallSiteFact(
        document_id="doc_1",
        caller=caller,
        target=CallTarget(owner=_STOMP_REGISTRY, name="addEndpoint", descriptor=descriptor),
        invoke_kind="interface",
        ordinal=0,
        receiver=1,
        result=None,
        arguments=[
            CallArgument(
                kind="array",
                elements=[CallArgument(kind="string", value=path) for path in paths],
            )
        ],
    )


def test_addendpoint_derives_the_url_a_stomp_client_opens(tmp_path: Path):
    """W45, `G-42`. A STOMP module's `@MessageMapping` destinations have derived since 2H
    while the transport endpoint they arrive on existed nowhere in the export — so an agent
    could see `/orders/place` and had no way to learn that a client reaches it by opening
    `/ws`.

    Two rows from ONE call, because the registration really does register two URLs: varargs
    collapse into a single array argument, and `channels_of` answers one destination per
    element — the same shape `addHandler`'s own multi-path call already takes."""
    caller = "com/acme/ws/StompConfig#registerStompEndpoints()."
    facts = [_add_endpoint(caller, ["/ws-alt", "/ws-legacy"])]
    workspace = _resolve(tmp_path, facts, _spring_stomp_endpoint_catalog())
    rows = [e for e in workspace.query("endpoints") if e["caller"] is None]
    workspace.close()

    assert [
        (e["protocol"], e["direction"], e["method"], e["path"], e["resolution"]) for e in rows
    ] == [
        ("websocket", "inbound", None, "/ws-alt", "resolved"),
        ("websocket", "inbound", None, "/ws-legacy", "resolved"),
    ]


@pytest.mark.declines("spring-stomp-endpoint")
# The OWNER guard, not the arity one. This near-miss holds the descriptor and the name
# fixed and varies the owner, so `single_call.call-site-owner` is the guard it exercises;
# marked `claimed-arity` first, which `scripts/guard_check.py` reported SURVIVED — a marker
# naming a guard a test does not pin is exactly what `test_guard_pins.py` exists to catch.
@pytest.mark.pins("single_call.call-site-owner")
def test_the_raw_handler_registry_is_not_the_stomp_endpoint_registry(tmp_path: Path):
    """§10 near-miss, and it is the confusion this catalog exists to end.

    `spring-websocket.yml` names `WebSocketHandlerRegistry.addHandler` — the RAW, non-STOMP
    registration form — and `G-42` is that it was mistaken for the STOMP one for four
    phases. A catalog reading the wrong registry would publish a STOMP connect URL for a
    plain WebSocket handler, or the reverse.

    **Every conjunct holds except the OWNER**, which is what makes this measure the owner
    and nothing else: same method NAME, same descriptor, same single array argument with a
    path in it, on `WebSocketHandlerRegistry`. That interface declares no `addEndpoint`, so
    the input is hypothetical by construction — the same shape every `claimed-arity`
    near-miss beside it takes, and the same claim: the owner is load-bearing, not decorative.

    *A first version put the raw registry's own `addHandler` call here, which differs in the
    name AS WELL as the owner — so swapping the catalog's owner left it passing, and it was
    measuring the name.*"""
    facts = [
        CallSiteFact(
            document_id="doc_1",
            caller="com/acme/ws/WebSocketConfig#registerWebSocketHandlers().",
            target=CallTarget(
                owner=WEBSOCKET_HANDLER_REGISTRY, name="addEndpoint", descriptor=_ADD_ENDPOINT
            ),
            invoke_kind="interface",
            ordinal=0,
            receiver=1,
            result=None,
            arguments=[_WS_PATHS_ONE],
        )
    ]
    workspace = _resolve(tmp_path, facts, _spring_stomp_endpoint_catalog())
    rows = workspace.query("endpoints")
    workspace.close()

    assert rows == []


# --- The `fluent` engine (Task 11): chains reassembled from value links ----
#
# No catalog ships with this task (Task 12 writes the real spring-webclient/
# spring-restclient/okhttp files) — these are the "invented catalogs tests
# construct by hand" `Catalog` itself already documents (`ports/catalogs.py`).
# Facts mirror the real emitted grammar the checkpoint verified live: a
# WebClient chain links result -> receiver directly; an OkHttp constructor
# root chains by its own receiver (CP-3, its result is void); OkHttp's
# `build()` -> `newCall()` split joins through an argument `source`, never
# through receiver/result (`terminal_via_argument`).

FLUENT_CAPABILITIES = {"call_site", "string_constants", "chain_reconstruction"}

WEBCLIENT = "com/acme/http/WebClient#"
URI_SPEC = "com/acme/http/WebClient$UriSpec#"
RESPONSE_SPEC = "com/acme/http/WebClient$ResponseSpec#"

_WEBCLIENT_MATCHES = {
    "roots": [
        {"owner": "com.acme.http.WebClient", "method": "get", "captures": {"http_method": "GET"}},
        {
            "owner": "com.acme.http.WebClient",
            "method": "post",
            "captures": {"http_method": "POST"},
        },
    ],
    "steps": [
        {"method": "uri", "captures": {"url": "arg0"}},
        {"method": "bodyValue", "captures": {"body": "arg0"}},
        {"method": "bodyToMono", "captures": {"response": "arg0"}},
        {"method": "bodyToFlux", "captures": {"response": "arg0", "response_is": "array"}},
    ],
    "terminal": ["retrieve", "exchange"],
}

BUILDER = "com/acme/http/Request$Builder#"
OKHTTP_CLIENT = "com/acme/http/OkHttpClient#"
REQUEST = "com/acme/http/Request#"

_OKHTTP_MATCHES = {
    "roots": [
        {
            "owner": "com.acme.http.Request$Builder",
            "method": "<init>",
            "captures": {"http_method": "GET"},
        }
    ],
    "steps": [
        {"method": "url", "captures": {"url": "arg0"}},
        {"method": "post", "captures": {"http_method": "POST", "body": "arg0"}},
    ],
    "terminal": [{"method": "build", "terminal_via_argument": True}],
}


def _fluent_catalog(matches: dict, catalog_id: str = "invented-fluent") -> Catalog:
    # The hoisted identity table, for the reason `_single_call_catalog` above states and
    # now for `fluent` too (Task 9): the engine resolves its `channel_via`/`url_via` hop
    # through `Catalog.value_model`, which defaults to empty on a hand-built catalog.
    source = Path(f"tests/{catalog_id}.yml")
    model: list[dict[str, Any]] = []
    try:
        hoisted(_listified(matches), source, model)
    except CatalogError:
        model = []
    return Catalog(
        id=catalog_id,
        style="fluent",
        protocol="http",
        direction="outbound",
        requires=("call_site", "string_constants", "chain_reconstruction"),
        matches=matches,
        source=source,
        value_model=model,
    )


def _resolve_fluent(tmp_path: Path, facts: list, catalog: Catalog):
    write_fact_file(tmp_path / "facts" / "Client.jsonl", _document(), straight_line(facts))
    workspace = DuckDbWorkspace(tmp_path / "ws.duckdb")
    workspace.load_facts(tmp_path / "facts")
    skipped = derive_endpoints(workspace, [catalog], capabilities=FLUENT_CAPABILITIES)
    assert skipped == []
    return workspace


def _call(
    caller: str,
    owner: str,
    name: str,
    ordinal: int,
    receiver: int | None,
    result: int | None,
    arguments: list | None = None,
    invoke_kind: str = "virtual",
) -> CallSiteFact:
    return CallSiteFact(
        document_id="doc_1",
        caller=caller,
        target=CallTarget(owner=owner, name=name, descriptor="()V"),
        invoke_kind=invoke_kind,
        ordinal=ordinal,
        receiver=receiver,
        result=result,
        arguments=arguments or [],
    )


_COLLECTING_MATCHES = {
    **_WEBCLIENT_MATCHES,
    "steps": [
        *_WEBCLIENT_MATCHES["steps"],
        {"method": "header", "collects": {"kind": "header", "name": "arg0", "value": "arg1"}},
    ],
}


def _headed_chain(caller: str, headers: list[tuple[str, list]]) -> list:
    """A WebClient-shaped chain carrying `headers`, each as the varargs pair the real API
    produces: `header(String name, String... values)` compiles the values to an ARRAY, so
    a call site's second argument is an array construction and never a bare string."""
    facts = [_call(caller, WEBCLIENT, "get", 0, receiver=3, result=4)]
    facts.append(
        _call(
            caller,
            URI_SPEC,
            "uri",
            1,
            receiver=4,
            result=10,
            arguments=[CallArgument(kind="string", value="/orders")],
        )
    )
    link = 10
    for index, (name, values) in enumerate(headers):
        facts.append(
            _call(
                caller,
                URI_SPEC,
                "header",
                2 + index,
                receiver=link,
                result=link + 1,
                arguments=[
                    CallArgument(kind="string", value=name),
                    CallArgument(kind="array", elements=values),
                ],
            )
        )
        link += 1
    facts.append(_call(caller, URI_SPEC, "retrieve", 90, receiver=link, result=link + 1))
    return facts


def _entries(workspace) -> list[dict]:
    return [dict(row) for row in workspace.query("endpoint_metadata")]


def test_every_repeated_collecting_step_contributes_its_own_entry(tmp_path: Path):
    """The positive half (§10), and the reason `collects` exists at all rather than
    another `captures` key.

    A capture is LAST-WINS (D02 §4) — a repeated step overwrites its own earlier value.
    Applied to headers that would keep the third of three and say nothing about the other
    two, which is not a smaller answer but a wrong one: the request carries all three.
    """
    caller = "com/acme/http/Client#tagged()."
    facts = _headed_chain(
        caller,
        [
            ("X-Tenant", [CallArgument(kind="string", value="acme")]),
            ("X-Region", [CallArgument(kind="string", value="eu")]),
            ("X-Trace", [CallArgument(kind="parameter", value=0)]),
        ],
    )
    workspace = _resolve_fluent(tmp_path, facts, _fluent_catalog(_COLLECTING_MATCHES))
    entries = _entries(workspace)
    workspace.close()

    # Sorted, because the table is a SET of entries and the query orders it for
    # determinism (NFR-1) rather than preserving chain order. Asserting the chain's own
    # order here would be asserting the sort.
    assert [(e["name"], e["value"], e["resolution"]) for e in entries] == [
        ("X-Region", "eu", "resolved"),
        ("X-Tenant", "acme", "resolved"),
        # Present and unreadable, which is a different answer from absent — the
        # distinction the per-entry trust columns exist for.
        ("X-Trace", None, "unresolved"),
    ]
    assert {e["kind"] for e in entries} == {"header"}
    assert {e["path"] for e in entries} == {"/orders"}
    assert {e["caller"] for e in entries} == {caller}


def test_a_varargs_position_contributes_one_entry_per_value(tmp_path: Path):
    """`header(String, String...)` is varargs, so the value position holds an ARRAY and
    `header("Accept", "a", "b")` sends two values under one name.

    One entry per element rather than one joined entry, because that is the wire. Reading
    the array itself resolves to no literal, which is what the first version of this did:
    every header came out `unresolved`, including the ones written as literals in plain
    sight.
    """
    caller = "com/acme/http/Client#accepts()."
    facts = _headed_chain(
        caller,
        [
            (
                "Accept",
                [
                    CallArgument(kind="string", value="application/json"),
                    CallArgument(kind="string", value="application/xml"),
                ],
            )
        ],
    )
    workspace = _resolve_fluent(tmp_path, facts, _fluent_catalog(_COLLECTING_MATCHES))
    entries = _entries(workspace)
    workspace.close()

    assert sorted((e["name"], e["value"]) for e in entries) == [
        ("Accept", "application/json"),
        ("Accept", "application/xml"),
    ]


def test_a_credential_named_entry_is_masked_where_it_is_read(tmp_path: Path):
    """F5 §6.2: redacted at the ORIGIN, not at export.

    Nothing in this system reads a metadata value — no pass substitutes one into an
    address the way `resolved_config.value` is substituted into a peer — so the masked
    string is the only one ever written down. There is no export query to add and nothing
    to forget, and a compiled-in `Authorization: Bearer …` is realistic.

    `X-Tenant` beside it is the control: the redactor keys on the entry's NAME, so an
    ordinary header is untouched and a masked table is not simply an empty one.
    """
    caller = "com/acme/http/Client#authorised()."
    facts = _headed_chain(
        caller,
        [
            ("Authorization", [CallArgument(kind="string", value="Bearer sk-live-abcdef")]),
            ("X-Tenant", [CallArgument(kind="string", value="acme")]),
        ],
    )
    workspace = _resolve_fluent(tmp_path, facts, _fluent_catalog(_COLLECTING_MATCHES))
    entries = {e["name"]: e["value"] for e in _entries(workspace)}
    workspace.close()

    assert entries["Authorization"] == REDACTED
    assert "Bearer" not in str(entries["Authorization"])
    assert entries["X-Tenant"] == "acme"


def test_an_outbound_entry_carries_no_requirement(tmp_path: Path):
    """Spec 2026-09-19 §5a: `requirement` states what a framework ENFORCES about an
    inbound entry, and an entry a call sends has no requirement — so every row this
    engine writes carries NULL there, stated on the row rather than left to the
    statement's default (a row missing a declared struct key takes the per-value retry
    `test_pipeline.py` asserts nobody takes)."""
    caller = "com/acme/http/Client#tagged()."
    facts = _headed_chain(
        caller,
        [
            ("X-Tenant", [CallArgument(kind="string", value="acme")]),
            ("X-Trace", [CallArgument(kind="parameter", value=0)]),
        ],
    )
    workspace = _resolve_fluent(tmp_path, facts, _fluent_catalog(_COLLECTING_MATCHES))
    entries = _entries(workspace)
    retries = list(workspace._per_value_retries)
    workspace.close()

    assert [(e["name"], e["requirement"]) for e in entries] == [
        ("X-Tenant", None),
        ("X-Trace", None),
    ]
    assert retries == []


_LAMBDA_MATCHES = {
    **_COLLECTING_MATCHES,
    "steps": [
        *_COLLECTING_MATCHES["steps"],
        {"method": "path", "owner": "com.acme.http.UriBuilder", "captures": {"url": "arg0"}},
        {
            "method": "queryParam",
            "owner": "com.acme.http.UriBuilder",
            "collects": {"kind": "query", "name": "arg0", "value": "arg1"},
        },
    ],
}

URI_BUILDER = "com/acme/http/UriBuilder#"


def test_a_url_built_inside_a_uri_lambda_is_read(tmp_path: Path):
    """`OI-73`. `uri(b -> b.path("/orders").queryParam("q", term).build())` is the
    idiomatic way to build a URL with query parameters, and the whole address used to go
    unread: the row derived with `path` NULL and `resolution: unresolved`.

    That is not a small loss. The address IS the row's identity — DR-5 matches on the wire
    contract — so a pathless outbound row links to nothing and tells a reader only that
    this method calls out over HTTP.

    **Reading it is reading, not guessing**, which is the objection the earlier behaviour
    was written against: the lambda is one argument of one call, the fact stream names the
    synthetic method it compiled to, and that method's own call sites are a chain. Nothing
    here reaches for a literal it cannot attribute.
    """
    # Module-prefixed callers and a BARE lambda symbol, which is what the extractor
    # actually writes (D00 §5a: a call argument never repeats the module coordinates).
    # The two spellings are why the lookup is by bare descriptor — keyed on the raw
    # strings it misses every time, silently, which is what a first version did.
    caller = _MODULE + "com/acme/http/Client#search()."
    body = "com/acme/http/Client#lambda$search$0()."
    facts = [
        _call(caller, WEBCLIENT, "get", 0, receiver=3, result=4),
        _call(
            caller,
            URI_SPEC,
            "uri",
            1,
            receiver=4,
            result=10,
            arguments=[CallArgument(kind="lambda", source=6, symbol=body)],
        ),
        _call(caller, URI_SPEC, "retrieve", 2, receiver=10, result=13),
        # The lambda's own body, recorded under its own synthetic method exactly as the
        # extractor writes it — module-prefixed, like every other caller.
        _call(
            _MODULE + body,
            URI_BUILDER,
            "path",
            0,
            receiver=None,
            result=40,
            arguments=[CallArgument(kind="string", value="/orders")],
        ),
        _call(
            _MODULE + body,
            URI_BUILDER,
            "queryParam",
            1,
            receiver=40,
            result=41,
            arguments=[
                CallArgument(kind="string", value="status"),
                CallArgument(kind="array", elements=[CallArgument(kind="string", value="OPEN")]),
            ],
        ),
        _call(_MODULE + body, URI_BUILDER, "build", 2, receiver=41, result=42),
    ]
    workspace = _resolve_fluent(tmp_path, facts, _fluent_catalog(_LAMBDA_MATCHES))
    [endpoint] = [e for e in workspace.query("endpoints") if e["caller"] == caller]
    entries = _entries(workspace)
    workspace.close()

    assert (endpoint["path"], endpoint["resolution"]) == ("/orders", "resolved")
    assert [(e["kind"], e["name"], e["value"]) for e in entries] == [("query", "status", "OPEN")]


_LIFTED_MATCHES = {
    **_LAMBDA_MATCHES,
    "steps": [
        *_LAMBDA_MATCHES["steps"],
        {"method": "body", "owner": "com.acme.http.UriBuilder", "captures": {"body": "arg0"}},
    ],
    "field_sources": {
        "value_annotation": "com.acme.config.Value",
        "properties_annotation": "com.acme.config.ConfigurationProperties",
        "prefix_from": "prefix",
        "getter_prefixes": ["get", "is"],
    },
}


def _lambda_chain(caller: str, body: str, inside: list) -> list:
    """`get().uri(b -> ...).retrieve()` over an enclosing method `caller`, whose lambda
    `body` holds the `inside` calls. The enclosing method also holds a zero-argument
    `BillingProperties#getUrl()` whose result is value 20 - the id the lambda reuses for
    a different call, which is the whole point."""
    return [
        _call(caller, PROPERTIES, "getUrl", 0, receiver=5, result=20),
        _call(caller, WEBCLIENT, "get", 1, receiver=3, result=4),
        _call(
            caller,
            URI_SPEC,
            "uri",
            2,
            receiver=4,
            result=10,
            arguments=[CallArgument(kind="lambda", source=6, symbol=body)],
        ),
        _call(caller, URI_SPEC, "retrieve", 3, receiver=10, result=13),
        *inside,
        AnnotationFact(
            document_id="doc_1",
            target=_MODULE + PROPERTIES,
            retention="runtime",
            use=AnnotationUse(annotation=PROPERTIES_ANNOTATION, args={"prefix": "billing"}),
        ),
        SymbolFact(
            document_id="doc_1", symbol=_MODULE + PROPERTIES + "url.", construct_kind="field"
        ),
    ]


@pytest.mark.pins("chains.a-LIFTED-argument-carries-its-own-method")
def test_a_value_read_in_a_lambda_is_never_looked_up_in_the_enclosing_method(tmp_path: Path):
    """Ruling 2 of the object-identity design. A value id is the id the METHOD numbered, and
    the lambda body is its own method. `b.path(other.compute("k"))` inside the lambda reads
    value 20 - the lambda's own `compute` call. The enclosing method also has a value 20: a
    `BillingProperties#getUrl()` whose type is bound to the prefix `billing`. Looked up in
    the enclosing method's sites, the path became `${billing.url}`, a configuration key this
    destination never reads, at `resolved`."""
    caller = _MODULE + "com/acme/http/Client#search()."
    body = "com/acme/http/Client#lambda$search$0()."
    facts = _lambda_chain(
        caller,
        body,
        [
            _call(
                _MODULE + body,
                "com/acme/http/Other#",
                "compute",
                0,
                receiver=None,
                result=20,
                arguments=[CallArgument(kind="string", value="k")],
            ),
            _call(
                _MODULE + body,
                URI_BUILDER,
                "path",
                1,
                receiver=None,
                result=40,
                arguments=[CallArgument(kind="unresolved", source=20)],
            ),
            _call(_MODULE + body, URI_BUILDER, "build", 2, receiver=40, result=42),
        ],
    )
    workspace = _resolve_fluent(tmp_path, facts, _fluent_catalog(_LIFTED_MATCHES))
    [endpoint] = [e for e in workspace.query("endpoints") if e["caller"] == caller]
    workspace.close()

    assert "${billing.url}" not in str(endpoint["path"])
    assert endpoint["resolution"] != "resolved"


@pytest.mark.pins("chains.a-LIFTED-argument-carries-its-own-method")
def test_a_value_read_in_a_lambda_is_found_in_the_lambdas_own_method(tmp_path: Path):
    """The positive half: the same id read where it was numbered. The lambda's own value 20
    IS `BillingProperties#getUrl()`, so the path is the configuration key - the id has to be
    followed in the lambda's sites, not merely refused in the enclosing method's."""
    caller = _MODULE + "com/acme/http/Client#search()."
    body = "com/acme/http/Client#lambda$search$0()."
    facts = _lambda_chain(
        caller,
        body,
        [
            _call(_MODULE + body, PROPERTIES, "getUrl", 0, receiver=7, result=20),
            _call(
                _MODULE + body,
                URI_BUILDER,
                "path",
                1,
                receiver=None,
                result=40,
                arguments=[CallArgument(kind="unresolved", source=20)],
            ),
            _call(_MODULE + body, URI_BUILDER, "build", 2, receiver=40, result=42),
        ],
    )
    # The enclosing method's value 20 is a different call, so a lookup there cannot be
    # what makes this pass.
    facts[0] = _call(
        caller,
        "com/acme/http/Other#",
        "compute",
        0,
        receiver=5,
        result=20,
        arguments=[CallArgument(kind="string", value="k")],
    )
    workspace = _resolve_fluent(tmp_path, facts, _fluent_catalog(_LIFTED_MATCHES))
    [endpoint] = [e for e in workspace.query("endpoints") if e["caller"] == caller]
    workspace.close()

    assert (endpoint["path"], endpoint["resolution"]) == ("${billing.url}", "resolved")


@pytest.mark.pins("arguments.a-lifted-parameter-is-typed-by-its-own-signature")
def test_a_lambda_parameter_used_as_a_body_is_typed_by_the_lambdas_signature(tmp_path: Path):
    """The second reader of the same defect: `body(arg0)` inside the lambda is the LAMBDA's
    parameter 0 (an `OrderEvent`), and the enclosing method's parameter 0 is an
    `AuditRecord`. Typed against the enclosing signature the row published `AuditRecord`."""
    caller = _MODULE + "com/acme/http/Client#search()."
    body = "com/acme/http/Client#lambda$search$0()."
    # `bodyValue(<lambda>)`: the lambda is the BODY capture, so its own `body` step is what
    # folds up into the row.
    facts = [
        _call(caller, WEBCLIENT, "get", 0, receiver=3, result=4),
        _call(
            caller,
            URI_SPEC,
            "uri",
            1,
            receiver=4,
            result=10,
            arguments=[CallArgument(kind="string", value="/orders")],
        ),
        _call(
            caller,
            URI_SPEC,
            "bodyValue",
            2,
            receiver=10,
            result=11,
            arguments=[CallArgument(kind="lambda", source=6, symbol=body)],
        ),
        _call(caller, URI_SPEC, "retrieve", 3, receiver=11, result=13),
        _call(
            _MODULE + body,
            URI_BUILDER,
            "body",
            0,
            receiver=None,
            result=40,
            arguments=[CallArgument(kind="parameter", value=0)],
        ),
    ]
    facts += [
        SymbolFact(
            document_id="doc_1",
            symbol=caller,
            construct_kind="method",
            signature=Signature(
                parameters=[
                    Parameter(type=TypeRef(symbol="com/acme/http/AuditRecord#", wire_type="object"))
                ],
                returns=TypeRef(symbol="void#", wire_type=""),
            ),
        ),
        SymbolFact(
            document_id="doc_1",
            symbol=_MODULE + body,
            construct_kind="method",
            signature=Signature(
                parameters=[
                    Parameter(type=TypeRef(symbol="com/acme/http/OrderEvent#", wire_type="object"))
                ],
                returns=TypeRef(symbol="void#", wire_type=""),
            ),
        ),
    ]
    workspace = _resolve_fluent(tmp_path, facts, _fluent_catalog(_LIFTED_MATCHES))
    [endpoint] = [e for e in workspace.query("endpoints") if e["caller"] == caller]
    workspace.close()

    assert "AuditRecord" not in str(endpoint["request_shape"])
    assert "OrderEvent" in str(endpoint["request_shape"])


@pytest.mark.pins("chains.a-LIFTED-argument-carries-its-own-method")
def test_every_captured_argument_carries_its_own_method():
    """Every argument `resolve_captures` builds, nested elements and candidates included,
    names the method of the site it was read at - the stamp the readers look sources and
    parameters up by."""
    site = {
        "caller": _MODULE + "com/acme/http/Client#lambda$x$0().",
        "ordinal": 3,
        "arguments": [
            {"kind": "string", "value": "/a"},
            {"kind": "unresolved", "source": 20},
            {"kind": "array", "elements": [{"kind": "parameter", "value": 0}]},
            {
                "kind": "merge",
                "candidates": [
                    {"kind": "string", "value": "x"},
                    {"kind": "unresolved", "source": 7},
                ],
            },
            {"kind": "instance", "symbol": "com/acme/Order#"},
        ],
    }
    declared = {
        "url": "arg0",
        "base": "arg1",
        "body": "arg2",
        "response": "arg3",
        "channel": "arg4",
    }
    captured = resolve_captures(declared, site)

    def stamped(argument: dict) -> list:
        nested = [*argument.get("elements", []), *argument.get("candidates", [])]
        return [argument.get("caller"), *[c for n in nested for c in stamped(n)]]

    assert all(
        caller == site["caller"] for value in captured.values() for caller in stamped(value)
    ), captured


def test_a_lambda_body_the_catalog_declares_no_step_for_folds_nothing(tmp_path: Path):
    """The near-miss (§10). The same chain under a catalog declaring no `UriBuilder`
    steps derives the pathless row it always did — so what comes back from a lambda is
    what the catalog named, never everything the body happened to call."""
    caller = "com/acme/http/Client#search()."
    body = "com/acme/http/Client#lambda$search$0()."
    facts = [
        _call(caller, WEBCLIENT, "get", 0, receiver=3, result=4),
        _call(
            caller,
            URI_SPEC,
            "uri",
            1,
            receiver=4,
            result=10,
            arguments=[CallArgument(kind="lambda", source=6, symbol=body)],
        ),
        _call(caller, URI_SPEC, "retrieve", 2, receiver=10, result=13),
        _call(
            body,
            URI_BUILDER,
            "path",
            0,
            receiver=None,
            result=40,
            arguments=[CallArgument(kind="string", value="/orders")],
        ),
    ]
    workspace = _resolve_fluent(tmp_path, facts, _fluent_catalog(_COLLECTING_MATCHES))
    [endpoint] = [e for e in workspace.query("endpoints") if e["caller"] == caller]
    workspace.close()

    assert endpoint["path"] is None
    assert endpoint["resolution"] == "unresolved"


def test_a_chain_with_no_collecting_step_writes_no_entry(tmp_path: Path):
    """The near-miss (§10). The same chain under the catalog that declares no `collects`
    contributes nothing — so the table's rows come from the declaration, not from every
    call that happens to take two string arguments."""
    caller = "com/acme/http/Client#tagged()."
    facts = _headed_chain(caller, [("X-Tenant", [CallArgument(kind="string", value="acme")])])
    workspace = _resolve_fluent(tmp_path, facts, _fluent_catalog(_WEBCLIENT_MATCHES))
    entries = _entries(workspace)
    workspace.close()

    assert entries == []


def test_a_webclient_shaped_chain_derives_get_with_url_and_bodytomono_response(
    tmp_path: Path,
):
    """The plain case: root seeds the verb, `uri` captures the url, the
    chain runs past `retrieve` (executability, not the walk's end) to
    `bodyToMono`, which captures the response — exactly D02 §4's example."""
    caller = "com/acme/http/Client#getOrder()."
    facts = [
        _call(caller, WEBCLIENT, "get", 0, receiver=3, result=4),
        _call(
            caller,
            URI_SPEC,
            "uri",
            1,
            receiver=4,
            result=10,
            arguments=[CallArgument(kind="string", value="/orders/{id}")],
        ),
        _call(caller, URI_SPEC, "retrieve", 2, receiver=10, result=13),
        _call(
            caller,
            RESPONSE_SPEC,
            "bodyToMono",
            3,
            receiver=13,
            result=16,
            arguments=[CallArgument(kind="class", symbol=ORDER_VIEW)],
        ),
    ]
    workspace = _resolve_fluent(tmp_path, facts, _fluent_catalog(_WEBCLIENT_MATCHES))
    [endpoint] = [e for e in workspace.query("endpoints") if e["caller"] == caller]
    workspace.close()

    assert (endpoint["method"], endpoint["path"]) == ("GET", "/orders/{id}")
    assert endpoint["direction"] == "outbound"
    assert endpoint["resolution"] == "resolved"
    assert endpoint["handler"] is None
    assert endpoint["peer"] is None
    assert json.loads(endpoint["response_shape"]) == {
        "wire_type": "object",
        "wire_format": "",
        "nullable": True,
        "shape_id": ORDER_VIEW,
    }
    assert endpoint["request_shape"] is None


def test_a_repeated_step_captures_last_wins(tmp_path: Path):
    """Two `uri` calls chained one after the other — the second overwrites
    the first's own `url` capture, in visitation order, with no special
    bookkeeping beyond folding captures as the walk reaches each row."""
    caller = "com/acme/http/Client#getOrderTwice()."
    facts = [
        _call(caller, WEBCLIENT, "get", 0, receiver=3, result=4),
        _call(
            caller,
            URI_SPEC,
            "uri",
            1,
            receiver=4,
            result=10,
            arguments=[CallArgument(kind="string", value="/first")],
        ),
        _call(
            caller,
            URI_SPEC,
            "uri",
            2,
            receiver=10,
            result=11,
            arguments=[CallArgument(kind="string", value="/second")],
        ),
        _call(caller, URI_SPEC, "retrieve", 3, receiver=11, result=13),
    ]
    workspace = _resolve_fluent(tmp_path, facts, _fluent_catalog(_WEBCLIENT_MATCHES))
    [endpoint] = [e for e in workspace.query("endpoints") if e["caller"] == caller]
    workspace.close()

    assert endpoint["path"] == "/second"


def test_a_later_empty_capture_overwrites_the_good_one_and_drops_the_resolution(
    tmp_path: Path,
):
    """Reviewer-proved gap (final review, I4): last-wins is what a repeated
    step is *for* (the test above), but a later step that carries nothing at
    the position it declares used to overwrite a good capture with `None` and
    leave the row reading `resolved` — the exact NULL-means-two-things
    failure D01 §3 forbids. Reading the row, the body was absent; reading
    the chain, the body was there and then lost.

    Probed here with the shape that produces it in real code: a zero-argument
    `bodyValue()` overload reached after `bodyValue(request)`. The capture
    was declared by a step this chain genuinely reached, so it is a declared
    capture that failed to read — single_call's `capture_resolved` has said
    exactly that about a declared positional slot since ruling I1, and this
    is the same answer for a declared step capture."""
    caller = "com/acme/http/Client#reserveTwice()."
    facts = [
        _call(caller, WEBCLIENT, "post", 0, receiver=3, result=4),
        _call(
            caller,
            URI_SPEC,
            "uri",
            1,
            receiver=4,
            result=10,
            arguments=[CallArgument(kind="string", value="/v2/inventory/reserve")],
        ),
        _call(
            caller,
            URI_SPEC,
            "bodyValue",
            2,
            receiver=10,
            result=11,
            arguments=[CallArgument(kind="instance", source=8, symbol=ORDER_REQUEST)],
        ),
        # The same step name again, this time with nothing at arg0.
        _call(caller, URI_SPEC, "bodyValue", 3, receiver=11, result=12, arguments=[]),
        _call(caller, URI_SPEC, "retrieve", 4, receiver=12, result=13),
    ]
    workspace = _resolve_fluent(tmp_path, facts, _fluent_catalog(_WEBCLIENT_MATCHES))
    [endpoint] = [e for e in workspace.query("endpoints") if e["caller"] == caller]
    workspace.close()

    assert (endpoint["method"], endpoint["path"]) == ("POST", "/v2/inventory/reserve")
    assert endpoint["request_shape"] is None
    assert endpoint["resolution"] == "unresolved"


def test_two_interleaved_chains_in_one_caller_derive_two_correct_endpoints(
    tmp_path: Path,
):
    """Value ids, not adjacency, keep two builders apart even when their own
    call sites are interleaved ordinal by ordinal within one caller — the
    exact case adjacency heuristics would fabricate a link across."""
    caller = "com/acme/http/Client#getBoth()."
    facts = [
        _call(caller, WEBCLIENT, "get", 0, receiver=3, result=4),
        _call(caller, WEBCLIENT, "post", 1, receiver=5, result=6),
        _call(
            caller,
            URI_SPEC,
            "uri",
            2,
            receiver=4,
            result=10,
            arguments=[CallArgument(kind="string", value="/a")],
        ),
        _call(
            caller,
            URI_SPEC,
            "uri",
            3,
            receiver=6,
            result=11,
            arguments=[CallArgument(kind="string", value="/b")],
        ),
        _call(caller, URI_SPEC, "retrieve", 4, receiver=10, result=13),
        _call(caller, URI_SPEC, "retrieve", 5, receiver=11, result=14),
        _call(
            caller,
            RESPONSE_SPEC,
            "bodyToMono",
            6,
            receiver=13,
            result=16,
            arguments=[CallArgument(kind="class", symbol=ORDER_VIEW)],
        ),
        _call(
            caller,
            RESPONSE_SPEC,
            "bodyToMono",
            7,
            receiver=14,
            result=17,
            arguments=[CallArgument(kind="class", symbol=ORDER_REQUEST)],
        ),
    ]
    workspace = _resolve_fluent(tmp_path, facts, _fluent_catalog(_WEBCLIENT_MATCHES))
    endpoints = {e["path"]: e for e in workspace.query("endpoints") if e["caller"] == caller}
    workspace.close()

    assert set(endpoints) == {"/a", "/b"}
    assert endpoints["/a"]["method"] == "GET"
    assert json.loads(endpoints["/a"]["response_shape"])["shape_id"] == ORDER_VIEW
    assert endpoints["/b"]["method"] == "POST"
    assert json.loads(endpoints["/b"]["response_shape"])["shape_id"] == ORDER_REQUEST


def test_a_rootless_fragment_derives_nothing(tmp_path: Path):
    """`uri`/`retrieve`/`bodyToMono` calls with no `get`/`post` root anywhere
    in the caller: nothing ever starts a walk, so nothing derives — a
    builder fragment reached by nothing this catalog calls a root is not a
    chain at all."""
    caller = "com/acme/http/Client#orphanSteps()."
    facts = [
        _call(
            caller,
            URI_SPEC,
            "uri",
            0,
            receiver=4,
            result=10,
            arguments=[CallArgument(kind="string", value="/x")],
        ),
        _call(caller, URI_SPEC, "retrieve", 1, receiver=10, result=13),
        _call(
            caller,
            RESPONSE_SPEC,
            "bodyToMono",
            2,
            receiver=13,
            result=16,
            arguments=[CallArgument(kind="class", symbol=ORDER_VIEW)],
        ),
    ]
    workspace = _resolve_fluent(tmp_path, facts, _fluent_catalog(_WEBCLIENT_MATCHES))
    endpoints = [e for e in workspace.query("endpoints") if e["caller"] == caller]
    workspace.close()

    assert endpoints == []


def test_a_root_without_a_terminal_derives_nothing(tmp_path: Path):
    """A `Request.Builder` built and never executed made no call (D02 §4):
    the root and its `uri` step are real rows, but the chain never reaches
    `retrieve`/`exchange`, so nothing derives."""
    caller = "com/acme/http/Client#abandonedBuilder()."
    facts = [
        _call(caller, WEBCLIENT, "get", 0, receiver=3, result=4),
        _call(
            caller,
            URI_SPEC,
            "uri",
            1,
            receiver=4,
            result=10,
            arguments=[CallArgument(kind="string", value="/y")],
        ),
    ]
    workspace = _resolve_fluent(tmp_path, facts, _fluent_catalog(_WEBCLIENT_MATCHES))
    endpoints = [e for e in workspace.query("endpoints") if e["caller"] == caller]
    workspace.close()

    assert endpoints == []


def test_bodytoflux_wraps_the_response_in_an_array_descriptor(tmp_path: Path):
    caller = "com/acme/http/Client#listOrders()."
    facts = [
        _call(caller, WEBCLIENT, "get", 0, receiver=3, result=4),
        _call(
            caller,
            URI_SPEC,
            "uri",
            1,
            receiver=4,
            result=10,
            arguments=[CallArgument(kind="string", value="/orders")],
        ),
        _call(caller, URI_SPEC, "retrieve", 2, receiver=10, result=13),
        _call(
            caller,
            RESPONSE_SPEC,
            "bodyToFlux",
            3,
            receiver=13,
            result=16,
            arguments=[CallArgument(kind="class", symbol=ORDER_VIEW)],
        ),
    ]
    workspace = _resolve_fluent(tmp_path, facts, _fluent_catalog(_WEBCLIENT_MATCHES))
    [endpoint] = [e for e in workspace.query("endpoints") if e["caller"] == caller]
    workspace.close()

    assert json.loads(endpoint["response_shape"]) == {
        "wire_type": "array",
        "wire_format": "",
        "nullable": True,
        "item": {
            "wire_type": "object",
            "wire_format": "",
            "nullable": True,
            "shape_id": ORDER_VIEW,
        },
    }


def test_a_uri_lambda_argument_derives_the_row_unresolved(tmp_path: Path):
    """`uri(uriBuilder -> …)` records a real `lambda`-kind argument (D00 §5),
    never a `string` — the url capture fails honestly, and per I1 that drops
    the row's own `resolution`, even though `bodyToMono`'s own response
    capture, a completely different step, still resolves fine on the same
    row."""
    caller = "com/acme/http/Client#getWithBuilder()."
    facts = [
        _call(caller, WEBCLIENT, "get", 0, receiver=3, result=4),
        _call(
            caller,
            URI_SPEC,
            "uri",
            1,
            receiver=4,
            result=10,
            arguments=[CallArgument(kind="lambda", symbol="com/acme/http/Client$$Lambda$1#")],
        ),
        _call(caller, URI_SPEC, "retrieve", 2, receiver=10, result=13),
        _call(
            caller,
            RESPONSE_SPEC,
            "bodyToMono",
            3,
            receiver=13,
            result=16,
            arguments=[CallArgument(kind="class", symbol=ORDER_VIEW)],
        ),
    ]
    workspace = _resolve_fluent(tmp_path, facts, _fluent_catalog(_WEBCLIENT_MATCHES))
    [endpoint] = [e for e in workspace.query("endpoints") if e["caller"] == caller]
    workspace.close()

    assert endpoint["resolution"] == "unresolved"
    assert endpoint["path"] is None
    assert json.loads(endpoint["response_shape"]) == {
        "wire_type": "object",
        "wire_format": "",
        "nullable": True,
        "shape_id": ORDER_VIEW,
    }


def test_okhttp_build_joins_newcall_through_the_argument_source(tmp_path: Path):
    """OkHttp's split: the builder chain's own last row is `build` — nothing
    in this caller has a `receiver` matching `build`'s own `result`, so the
    walk would otherwise end right there, unresolved. `terminal_via_argument`
    is the second, argument-`source` join the checkpoint verified live
    (`build`'s `result` == `newCall`'s own argument `source`) — found among
    ALL of this caller's call sites, never through receiver/result chaining,
    because `newCall`'s own receiver is the client, not the builder. Also
    proves the negative: the same builder chain with no `newCall` row at all
    derives nothing, so `build` alone — reached but never joined — is not
    itself enough."""
    catalog = _fluent_catalog(_OKHTTP_MATCHES, catalog_id="invented-okhttp")
    executed = "com/acme/http/Client#legacyExport()."
    abandoned = "com/acme/http/Client#unusedBuilder()."

    def _builder_chain(caller: str) -> list:
        return [
            _call(caller, BUILDER, "<init>", 0, receiver=2, result=None, invoke_kind="special"),
            _call(
                caller,
                BUILDER,
                "url",
                1,
                receiver=2,
                result=8,
                arguments=[
                    CallArgument(kind="string", value="https://legacy.acme.internal/legacy/exports")
                ],
            ),
            _call(caller, BUILDER, "build", 2, receiver=8, result=14),
        ]

    facts = [
        *_builder_chain(executed),
        _call(
            executed,
            OKHTTP_CLIENT,
            "newCall",
            3,
            receiver=99,
            result=20,
            arguments=[CallArgument(kind="instance", source=14, symbol=REQUEST)],
        ),
        *_builder_chain(abandoned),
    ]
    workspace = _resolve_fluent(tmp_path, facts, catalog)
    endpoints = [e for e in workspace.query("endpoints") if e["caller"] == executed]
    abandoned_endpoints = [e for e in workspace.query("endpoints") if e["caller"] == abandoned]
    workspace.close()

    [endpoint] = endpoints
    assert (endpoint["method"], endpoint["peer"], endpoint["path"]) == (
        "GET",
        "legacy.acme.internal",
        "/legacy/exports",
    )
    assert endpoint["resolution"] == "resolved"
    assert abandoned_endpoints == []


# --- Fix round 1: owner-gated steps, the terminal_via_argument mapping, and
# the void-mid-chain guard's own covering test. -----------------------------

REQUEST_BODY_SPEC = "com/acme/http/RestClient$RequestBodySpec#"
RESTCLIENT_RESPONSE_SPEC = "com/acme/http/RestClient$ResponseSpec#"
RESTCLIENT = "com/acme/http/RestClient#"

# RestClient's own `body` reused for two different roles on two different
# types — a request-setter on `RequestBodySpec`, a response-extractor on
# `ResponseSpec` — distinguishable only by `owner`, never by method name
# alone (D02 §4, amended).
_RESTCLIENT_MATCHES = {
    "roots": [
        {"owner": "com.acme.http.RestClient", "method": "post", "captures": {"http_method": "POST"}}
    ],
    "steps": [
        {"method": "uri", "captures": {"url": "arg0"}},
        {
            "method": "body",
            "owner": "com.acme.http.RestClient$RequestBodySpec",
            "captures": {"body": "arg0"},
        },
        {
            "method": "body",
            "owner": "com.acme.http.RestClient$ResponseSpec",
            "captures": {"response": "arg0"},
        },
    ],
    "terminal": ["retrieve"],
}


def test_an_owner_scoped_step_disambiguates_a_reused_method_name(tmp_path: Path):
    """Two `body` steps, same method name, correctly captured into two
    different fields — `body` (the request) and `response` — purely because
    each declares a different `owner` and the walk matches each row's own
    owner against it, not the method name alone."""
    caller = "com/acme/http/Client#createOrder()."
    facts = [
        _call(caller, RESTCLIENT, "post", 0, receiver=3, result=4),
        _call(
            caller,
            REQUEST_BODY_SPEC,
            "uri",
            1,
            receiver=4,
            result=10,
            arguments=[CallArgument(kind="string", value="/orders")],
        ),
        _call(
            caller,
            REQUEST_BODY_SPEC,
            "body",
            2,
            receiver=10,
            result=13,
            arguments=[CallArgument(kind="instance", symbol=ORDER_REQUEST)],
        ),
        _call(caller, REQUEST_BODY_SPEC, "retrieve", 3, receiver=13, result=16),
        _call(
            caller,
            RESTCLIENT_RESPONSE_SPEC,
            "body",
            4,
            receiver=16,
            result=19,
            arguments=[CallArgument(kind="class", symbol=ORDER_VIEW)],
        ),
    ]
    workspace = _resolve_fluent(
        tmp_path, facts, _fluent_catalog(_RESTCLIENT_MATCHES, "invented-restclient")
    )
    [endpoint] = [e for e in workspace.query("endpoints") if e["caller"] == caller]
    workspace.close()

    assert (endpoint["method"], endpoint["path"]) == ("POST", "/orders")
    assert json.loads(endpoint["request_shape"]) == {
        "wire_type": "object",
        "wire_format": "",
        "nullable": True,
        "shape_id": ORDER_REQUEST,
    }
    assert json.loads(endpoint["response_shape"]) == {
        "wire_type": "object",
        "wire_format": "",
        "nullable": True,
        "shape_id": ORDER_VIEW,
    }


def test_two_same_named_steps_with_no_distinguishing_owner_is_refused(tmp_path: Path):
    """Silent last-wins on two `body` steps that never declare — or share —
    an `owner` would hide the exact catalog bug §4's owner filter exists to
    surface. Refused loudly, naming the file, per `ports/catalogs.py`'s own
    discipline: an unchecked value never stays in the file."""
    matches = {
        "roots": [
            {
                "owner": "com.acme.http.RestClient",
                "method": "post",
                "captures": {"http_method": "POST"},
            }
        ],
        "steps": [
            {"method": "body", "captures": {"body": "arg0"}},
            {"method": "body", "captures": {"response": "arg0"}},
        ],
        "terminal": ["retrieve"],
    }
    catalog = _fluent_catalog(matches, "invented-ambiguous")
    write_fact_file(tmp_path / "facts" / "Client.jsonl", _document(), straight_line([]))
    workspace = DuckDbWorkspace(tmp_path / "ws.duckdb")
    workspace.load_facts(tmp_path / "facts")

    with pytest.raises(CatalogError) as raised:
        derive_endpoints(workspace, [catalog], capabilities=FLUENT_CAPABILITIES)
    workspace.close()

    assert "invented-ambiguous.yml" in str(raised.value)
    assert "body" in str(raised.value)


@pytest.mark.parametrize(
    ("case", "captures"),
    [
        ("a misspelled position", {"url": "argX"}),
        ("a bare number, not a position", {"url": 0}),
        ("a field name where a position belongs", {"body": "request"}),
    ],
    ids=["argX", "a bare number", "a field name"],
)
def test_a_capture_that_does_not_name_a_call_site_position_is_refused(
    tmp_path: Path, case: str, captures: dict
):
    """Reviewer-proved gap (final review, I6). `url`, `body` and `response`
    address an argument by position, and anything that is not `argN`
    captured nothing at all — silently. The row still derived, with the url
    unresolved and the payload NULL, which reads exactly like a call site
    that genuinely carries neither: a catalog typo disguised as an
    observation, which is the one thing `ports/catalogs.py`'s discipline
    exists to prevent.

    Refused loudly instead, naming the file, the entry and the value. A
    capture that is well-formed but out of *range* is a different question —
    the range belongs to the matched call site, not to the catalog — and
    ruling I1 already answers it at derive time by dropping the row's
    resolution."""
    matches = {
        "roots": [
            {
                "owner": "com.acme.http.WebClient",
                "method": "get",
                "captures": {"http_method": "GET"},
            }
        ],
        "steps": [{"method": "uri", "captures": captures}],
        "terminal": ["retrieve"],
    }
    catalog = _fluent_catalog(matches, "invented-bad-capture")
    write_fact_file(tmp_path / "facts" / "Client.jsonl", _document(), straight_line([]))
    workspace = DuckDbWorkspace(tmp_path / "ws.duckdb")
    workspace.load_facts(tmp_path / "facts")

    with pytest.raises(CatalogError) as raised:
        derive_endpoints(workspace, [catalog], capabilities=FLUENT_CAPABILITIES)
    workspace.close()

    assert "invented-bad-capture.yml" in str(raised.value)
    assert "uri" in str(raised.value)
    assert str(next(iter(captures.values()))) in str(raised.value)


def test_every_shipped_catalog_still_loads_and_derives(tmp_path: Path):
    """The other half of the check above: the refusal must be a rule the
    shipped files already keep, not a rule that breaks them. Every catalog
    Sextant ships is run against a workspace with no facts at all, so what is
    being proved is loading and validation — including `_validate_steps` and
    the capture check — rather than any derivation. Every capability any
    catalog declares is granted, because a catalog gated out never reaches
    its engine and so would never be validated at all.

    **Six catalogs ARE skipped here, and that is the behaviour rather than a
    hole in it** (2O design §2a, ruling R9; `A-C5`; F2 §3.6): the two
    dependency-gated STYLES derive from evidence that names no framework —
    `spring-data-rest` from an interface that names no HTTP, the four
    `config_join` files from a method's return type, a configuration key, an
    annotation argument and an indexed configuration list — so all five are gated
    on the module's build declaring the framework.

    `spring-rsocket`, `spring-stomp` and `spring-stomp-advice` are the fifth,
    sixth and seventh, and they are gated per-CATALOG rather than by style
    (`detect.required`). Their evidence names a framework — `@MessageMapping`,
    `@MessageExceptionHandler` — but names TWO of them: those are Spring RSocket's
    annotations and Spring STOMP's alike, and Spring's own handlers scan for them
    with the same `@Controller` predicate, byte for byte
    (`scripts/probes/w16_rsocket_versus_stomp.md`). Evidence that names two
    frameworks names neither, which is the same unanswerable shape the four above
    are in and the reason ruling R9's style list needed a per-catalog escape.

    `spring-stomp-advice` joined them in W47's review: `@ControllerAdvice` is wired
    into messaging ONLY by spring-websocket's `initControllerAdviceCache`, so on an
    RSocket-only module an ungated catalog would publish an error contract Spring
    never registers.

    This workspace has no module fact at all, which is the unanswerable case, and
    the skip carried into the manifest with its reason is exactly the visible
    degradation the gate exists to produce. Every other catalog reaches its
    engine, which is what makes this a validation check rather than a gating
    one."""
    catalogs = YamlCatalogSource(CATALOGS_DIR).load()
    granted = {capability for catalog in catalogs for capability in catalog.requires}
    write_fact_file(tmp_path / "facts" / "Client.jsonl", _document(), straight_line([]))
    workspace = DuckDbWorkspace(tmp_path / "ws.duckdb")
    workspace.load_facts(tmp_path / "facts")

    skipped = derive_endpoints(workspace, catalogs, capabilities=granted)
    endpoints = workspace.query("endpoints")
    workspace.close()

    assert [catalog.id for catalog in catalogs] != []
    assert sorted(entry.catalog_id for entry in skipped) == [
        # The fifth `config_join` file (spec 2026-10-24 §3a), gated by its style like the
        # others: an `@Incoming` names its framework, but a configuration key does not.
        "smallrye-reactive-messaging",
        # The fourth `config_join` file (spec 2026-09-21 §7b), gated by its style like
        # the other three: a configuration key names no framework on its own.
        "spring-cloud-gateway-properties",
        "spring-cloud-stream",
        "spring-data-rest",
        "spring-integration",
        "spring-kafka-media",
        "spring-rsocket",
        "spring-stomp",
        "spring-stomp-advice",
    ]
    assert all(
        "recorded no dependency coordinates" in entry.missing_capabilities[0] for entry in skipped
    )
    assert endpoints == []


LOGGER = "com/acme/http/Logger#"

_OKHTTP_FILTERED_MATCHES = {
    "roots": [
        {
            "owner": "com.acme.http.Request$Builder",
            "method": "<init>",
            "captures": {"http_method": "GET"},
        }
    ],
    "steps": [{"method": "url", "captures": {"url": "arg0"}}],
    "terminal": [
        {
            "method": "build",
            "terminal_via_argument": {"owner": "com.acme.http.OkHttpClient", "method": "newCall"},
        }
    ],
}


def test_terminal_via_argument_mapping_excludes_a_non_executing_use(tmp_path: Path):
    """The reviewer's fabrication channel: a bare `terminal_via_argument:
    true` completes the chain for ANY row consuming the built value, so a
    `log.debug("…", request)` alongside a genuine, never-called
    `client.newCall(request)` would derive an endpoint for a request that
    was built and logged but never sent. An `{owner, method}` mapping closes
    it — narrowing the join to the one declared executing call — proved here
    both ways: `logged_only` (debug, no `newCall`) derives nothing;
    `logged_then_sent` (debug AND the real `newCall`) derives correctly, so
    the mapping discriminates rather than simply disabling the join."""
    catalog = _fluent_catalog(_OKHTTP_FILTERED_MATCHES, "invented-okhttp-filtered")
    logged_only = "com/acme/http/Client#loggedButNeverSent()."
    logged_then_sent = "com/acme/http/Client#loggedThenSent()."

    def _builder_chain(caller: str) -> list:
        return [
            _call(caller, BUILDER, "<init>", 0, receiver=2, result=None, invoke_kind="special"),
            _call(
                caller,
                BUILDER,
                "url",
                1,
                receiver=2,
                result=8,
                arguments=[
                    CallArgument(kind="string", value="https://legacy.acme.internal/legacy/exports")
                ],
            ),
            _call(caller, BUILDER, "build", 2, receiver=8, result=14),
        ]

    def _debug_log(caller: str) -> CallSiteFact:
        return _call(
            caller,
            LOGGER,
            "debug",
            3,
            receiver=None,
            result=None,
            arguments=[CallArgument(kind="instance", source=14, symbol=REQUEST)],
        )

    facts = [
        *_builder_chain(logged_only),
        _debug_log(logged_only),
        *_builder_chain(logged_then_sent),
        _debug_log(logged_then_sent),
        _call(
            logged_then_sent,
            OKHTTP_CLIENT,
            "newCall",
            4,
            receiver=99,
            result=20,
            arguments=[CallArgument(kind="instance", source=14, symbol=REQUEST)],
        ),
    ]
    workspace = _resolve_fluent(tmp_path, facts, catalog)
    logged_only_endpoints = [e for e in workspace.query("endpoints") if e["caller"] == logged_only]
    sent_endpoints = [e for e in workspace.query("endpoints") if e["caller"] == logged_then_sent]
    workspace.close()

    assert logged_only_endpoints == []
    [endpoint] = sent_endpoints
    assert (endpoint["method"], endpoint["peer"], endpoint["path"]) == (
        "GET",
        "legacy.acme.internal",
        "/legacy/exports",
    )


def test_a_void_step_past_the_terminal_never_chains_into_an_unrelated_static_call(
    tmp_path: Path,
):
    """A void, non-constructor row's own chain key is `None` (D00 §5: no
    `result` for a `void` method) — the identical bucket a static call's own
    `receiver` sits in. Without the guard, `subscribe()`'s own dead end would
    fan out into every unrelated static call sharing that bucket in this
    caller (here, an unrelated logging call), each a spurious extra
    continuation of the SAME chain. Exactly one endpoint must derive."""
    caller = "com/acme/http/Client#getOrderAndLog()."
    facts = [
        _call(caller, WEBCLIENT, "get", 0, receiver=3, result=4),
        _call(
            caller,
            URI_SPEC,
            "uri",
            1,
            receiver=4,
            result=10,
            arguments=[CallArgument(kind="string", value="/orders/{id}")],
        ),
        _call(caller, URI_SPEC, "retrieve", 2, receiver=10, result=13),
        _call(
            caller,
            RESPONSE_SPEC,
            "bodyToMono",
            3,
            receiver=13,
            result=16,
            arguments=[CallArgument(kind="class", symbol=ORDER_VIEW)],
        ),
        # A void step chained off the post-terminal `bodyToMono` — its own
        # chain key is None.
        _call(caller, "reactor/core/publisher/Mono#", "subscribe", 4, receiver=16, result=None),
        # Two unrelated, void static calls elsewhere in this same caller —
        # `receiver` is None for both (D00 §5: null for statics), the same
        # bucket `subscribe`'s own chain key falls into. Two of them, not
        # one: without the guard, each would also look itself up by that
        # same `None` key and find the other, so the fabricated detour does
        # not merely revisit `subscribe` (whose own `receiver` is 16, not
        # None, so it is not even a member of that bucket) — it cycles
        # between the two statics forever, which is what actually makes this
        # case a *regression* test rather than one dedup alone would mask.
        _call(
            caller,
            LOGGER,
            "info",
            5,
            receiver=None,
            result=None,
            arguments=[CallArgument(kind="string", value="done")],
        ),
        _call(
            caller,
            LOGGER,
            "flush",
            6,
            receiver=None,
            result=None,
        ),
    ]
    workspace = _resolve_fluent(tmp_path, facts, _fluent_catalog(_WEBCLIENT_MATCHES))
    endpoints = [e for e in workspace.query("endpoints") if e["caller"] == caller]
    workspace.close()

    assert len(endpoints) == 1
    assert (endpoints[0]["method"], endpoints[0]["path"]) == ("GET", "/orders/{id}")


SELF_RETURNING = "com/acme/http/SelfBuilder#"


def test_a_self_returning_step_roots_its_own_type_and_the_walk_still_ends(
    tmp_path: Path,
):
    """The self-reference the walk and the payload rooting each have to
    survive, pinned (final review, residual 6) because nothing else covers
    it and both halves fail silently if it breaks.

    The chain: a builder step called on the very type it returns, so each
    row's own `result` feeds the next row's `receiver` between two sites of
    one type — the shape a `by_receiver` walk would loop on if a row could
    ever match itself. It ends exactly where the facts end, deriving one row.

    The payload: the captured argument is an `instance` whose declared
    supertype is generic and names the argument's own type
    (`SelfBuilder extends AbstractBuilder<SelfBuilder>`) — the D02 §2h PTR
    follow is offered a carrier and declines, because this catalog declares
    no `type_carriers` matching it. Falling through to the type's own bare
    reference is the right answer, and it is the reason the fall-through must
    not read the supertype's argument: that argument is the type itself, and
    following it would describe a payload the code never states."""
    caller = "com/acme/http/Client#selfBuilt()."
    facts = [
        SymbolFact(
            document_id="doc_1",
            symbol=_MODULE + SELF_RETURNING,
            construct_kind="class",
            supertype=TypeRef(
                symbol="com/acme/http/AbstractBuilder#",
                wire_type="object",
                wire_format="",
                nullable=True,
                nullable_resolution="resolved",
                arguments=[
                    TypeRef(
                        symbol=SELF_RETURNING,
                        wire_type="object",
                        wire_format="",
                        nullable=True,
                        nullable_resolution="resolved",
                    )
                ],
            ),
        ),
        _call(caller, WEBCLIENT, "post", 0, receiver=3, result=4),
        _call(
            caller,
            URI_SPEC,
            "uri",
            1,
            receiver=4,
            result=10,
            arguments=[CallArgument(kind="string", value="/v2/self")],
        ),
        _call(
            caller,
            URI_SPEC,
            "bodyValue",
            2,
            receiver=10,
            result=11,
            arguments=[CallArgument(kind="instance", source=8, symbol=SELF_RETURNING)],
        ),
        _call(caller, URI_SPEC, "retrieve", 3, receiver=11, result=13),
    ]
    workspace = _resolve_fluent(tmp_path, facts, _fluent_catalog(_WEBCLIENT_MATCHES))
    endpoints = [e for e in workspace.query("endpoints") if e["caller"] == caller]
    workspace.close()

    assert len(endpoints) == 1
    assert (endpoints[0]["method"], endpoints[0]["path"]) == ("POST", "/v2/self")
    assert endpoints[0]["resolution"] == "resolved"
    assert json.loads(str(endpoints[0]["request_shape"])) == {
        "wire_type": "object",
        "wire_format": "",
        "nullable": True,
        "shape_id": SELF_RETURNING,
    }


# --- Task 12 fix round 1 (coordinator review): okhttp's own verb steps -----


def test_okhttp_put_patch_delete_head_steps_derive_their_own_verb_not_the_roots_default(
    tmp_path: Path,
):
    """MAJOR: the root always seeds `http_method: GET` (OkHttp's own real
    default for a bare `Request.Builder`); before this fix `okhttp.yml`'s own
    `steps` matched only `url`/`get`/`post`, so a `.put(body)`/`.delete()`/
    `.head()` chain's own verb-setting call was an unmatched step (D02 §4:
    "unmatched steps pass through uncaptured") and the root's GET default
    stood uncorrected — a confidently WRONG verb derived, not an honest gap.
    Uses the real, shipped `okhttp` catalog rather than an invented
    stand-in, since the bug was in that file's own step list, not in the
    engine. `patch` is exercised alongside `put` (both capture a body
    argument the same way); `delete` and `head` both capture no body,
    proving the catalog's per-verb `captures` are correct in both shapes."""
    catalogs = YamlCatalogSource(CATALOGS_DIR).load()
    okhttp = next(c for c in catalogs if c.id == "okhttp")
    # The real owners `okhttp.yml` matches on — distinct from `BUILDER`/
    # `OKHTTP_CLIENT`/`REQUEST` above, which belong to the *invented*
    # `_OKHTTP_MATCHES` catalog's own made-up `com.acme.http` package.
    real_builder = "okhttp3/Request$Builder#"
    real_client = "okhttp3/OkHttpClient#"
    real_request = "okhttp3/Request#"

    def _builder_chain(caller: str, verb_call: str, has_body: bool) -> list:
        return [
            _call(
                caller, real_builder, "<init>", 0, receiver=2, result=None, invoke_kind="special"
            ),
            _call(
                caller,
                real_builder,
                "url",
                1,
                receiver=2,
                result=8,
                arguments=[CallArgument(kind="string", value="/orders/{id}")],
            ),
            _call(
                caller,
                real_builder,
                verb_call,
                2,
                receiver=8,
                result=11,
                arguments=[CallArgument(kind="unresolved")] if has_body else [],
            ),
            _call(caller, real_builder, "build", 3, receiver=11, result=14),
        ]

    def _newcall(caller: str) -> CallSiteFact:
        return _call(
            caller,
            real_client,
            "newCall",
            4,
            receiver=99,
            result=20,
            arguments=[CallArgument(kind="instance", source=14, symbol=real_request)],
        )

    callers = {
        "put": "com/acme/http/Client#replace().",
        "patch": "com/acme/http/Client#amend().",
        "delete": "com/acme/http/Client#remove().",
        "head": "com/acme/http/Client#probe().",
    }
    facts = [
        fact
        for verb, caller in callers.items()
        for fact in (
            *_builder_chain(caller, verb, has_body=verb in ("put", "patch")),
            _newcall(caller),
        )
    ]
    workspace = _resolve_fluent(tmp_path, facts, okhttp)
    by_caller = {e["caller"]: e for e in workspace.query("endpoints")}
    workspace.close()

    assert by_caller[callers["put"]]["method"] == "PUT"
    assert by_caller[callers["patch"]]["method"] == "PATCH"
    assert by_caller[callers["delete"]]["method"] == "DELETE"
    assert by_caller[callers["head"]]["method"] == "HEAD"


# --- `A-C2` (principles sweep §3.2): the generic verb setter -----------------


def _okhttp_generic_method_chain(caller: str, verb_argument: CallArgument) -> list:
    """`new Request.Builder().url(…).method(<verb>, body).build()`, then
    `client.newCall(request)` — the shape `okhttp.yml` did not model, spelled
    once so the positive and the near-miss differ ONLY in the verb argument."""
    builder = "okhttp3/Request$Builder#"
    return [
        _call(caller, builder, "<init>", 0, receiver=2, result=None, invoke_kind="special"),
        _call(
            caller,
            builder,
            "url",
            1,
            receiver=2,
            result=8,
            arguments=[CallArgument(kind="string", value="/orders/1")],
        ),
        _call(
            caller,
            builder,
            "method",
            2,
            receiver=8,
            result=11,
            # A readable body on BOTH sides, so the only thing separating the
            # positive from the near-miss below is the verb argument: an
            # unreadable body would demote the row on its own (ruling I1) and
            # the near-miss would then prove nothing about the verb.
            arguments=[
                verb_argument,
                CallArgument(kind="instance", source=5, symbol="okhttp3/RequestBody#"),
            ],
        ),
        _call(caller, builder, "build", 3, receiver=11, result=14),
        _call(
            caller,
            "okhttp3/OkHttpClient#",
            "newCall",
            4,
            receiver=99,
            result=20,
            arguments=[CallArgument(kind="instance", source=14, symbol="okhttp3/Request#")],
        ),
    ]


@pytest.mark.declines("okhttp")
@pytest.mark.pins("fluent.a-built-request-is-not-an-issued-one")
def test_an_okhttp_request_built_and_never_issued_derives_nothing(tmp_path: Path):
    """§10 near-miss for the SHIPPED `okhttp` catalog (W54).

    The abandoned-builder negative already existed against an INVENTED catalog
    (`test_okhttp_build_joins_newcall_through_the_argument_source`), which is the
    right place to pin the engine and the wrong place to claim catalog coverage:
    a `declines` marker names a shipped catalog, and an invented one proves
    nothing about the file that ships.

    Every conjunct of the real rule holds — `okhttp3.Request$Builder` constructed,
    a real URL, a real verb, `build()` reached — and only the execution join is
    missing: nothing hands the built `Request` to `OkHttpClient.newCall`. A
    request assembled and dropped is not a call anyone makes, and OkHttp splits
    construction from execution, so this shape occurs in any codebase that builds
    a request conditionally.

    Paired with `test_okhttps_generic_verb_setter_derives_the_verb_it_was_handed`
    below, which differs from it in exactly the `newCall` row — the shared chain
    helper is what sits above."""
    catalogs = YamlCatalogSource(CATALOGS_DIR).load()
    okhttp = next(c for c in catalogs if c.id == "okhttp")
    caller = "com/acme/http/Client#abandoned()."
    facts = [
        site
        for site in _okhttp_generic_method_chain(
            caller, CallArgument(kind="string", value="DELETE")
        )
        if site.target.name != "newCall"
    ]

    workspace = _resolve_fluent(tmp_path, facts, okhttp)
    rows = workspace.query("endpoints")
    workspace.close()

    assert rows == []


def test_okhttps_generic_verb_setter_derives_the_verb_it_was_handed(tmp_path: Path):
    """`A-C2`, the positive half. `Request.Builder.method("DELETE", body)` is
    OkHttp's fully generic verb setter, and until this fix it was an unmatched
    step: it passed through uncaptured and the ROOT's `http_method: GET`
    default stood, so a module issuing DELETE was published as issuing GET at
    `resolved`/`compiler` — a verb no evidence supports, at the top tier.

    The paired near-miss below is what makes this assertion worth making: a
    rule that read the verb off argument 0 and then failed to read it at all
    would still pass every "declares nothing" test in the file."""
    catalogs = YamlCatalogSource(CATALOGS_DIR).load()
    okhttp = next(c for c in catalogs if c.id == "okhttp")
    caller = "com/acme/http/Client#cancel()."
    facts = _okhttp_generic_method_chain(caller, CallArgument(kind="string", value="DELETE"))

    workspace = _resolve_fluent(tmp_path, facts, okhttp)
    rows = workspace.query("endpoints")
    workspace.close()

    assert [(r["method"], r["path"], r["resolution"], r["evidence"]) for r in rows] == [
        ("DELETE", "/orders/1", "resolved", "compiler")
    ]


def test_a_verb_argument_nothing_can_read_derives_no_verb_rather_than_the_roots_default(
    tmp_path: Path,
):
    """`A-C2`, the near-miss, and the whole point of the mechanism (sweep §4):
    a value that comes from a catalog DEFAULT rather than from evidence is
    `unresolved`, never `resolved`.

    Same chain as the positive, one argument different — a verb held in a
    variable the scanner cannot read. The honest answer is `method: NULL` at
    `unresolved`; the answer this replaces was `GET` at `resolved`/`compiler`,
    which `okhttp.yml:26-31` itself called "a known gap, not silently guessed"
    while four lines above describing the mechanism that made it a guess.

    Asserting the whole tuple rather than `method is None` on purpose: the row
    must still SHIP (the module does call `/orders/1`, and dropping it would
    trade a fabrication for a silent under-report), and it must be demoted off
    `resolved` — a NULL verb beside `resolved` would claim the call has no verb
    at all, which is a different and equally wrong statement."""
    catalogs = YamlCatalogSource(CATALOGS_DIR).load()
    okhttp = next(c for c in catalogs if c.id == "okhttp")
    caller = "com/acme/http/Client#dynamic()."
    facts = _okhttp_generic_method_chain(caller, CallArgument(kind="unresolved"))

    workspace = _resolve_fluent(tmp_path, facts, okhttp)
    rows = workspace.query("endpoints")
    workspace.close()

    assert [(r["method"], r["path"], r["resolution"]) for r in rows] == [
        (None, "/orders/1", "unresolved")
    ]


# --- `verb_values.fields` (spec 2026-10-26 §3a): a verb read from a static field ---

_KTOR_VERB_MATCHES = {
    "verb_values": {"fields": {"io.ktor.http.HttpMethod#Put": "PUT"}},
    "roots": [
        {
            "owner": "okhttp3.Request$Builder",
            "method": "<init>",
            "captures": {"http_method": "GET"},
        }
    ],
    "steps": [
        {"method": "url", "captures": {"url": "arg0"}},
        {"method": "method", "captures": {"http_method": "arg0"}},
    ],
    "terminal": [{"method": "build", "terminal_via_argument": True}],
}


def _verb_rows(tmp_path: Path, verb_argument: CallArgument) -> list:
    facts = _okhttp_generic_method_chain("com/acme/http/Client#put().", verb_argument)
    workspace = _resolve_fluent(tmp_path, facts, _fluent_catalog(_KTOR_VERB_MATCHES))
    rows = workspace.query("endpoints")
    workspace.close()
    return [(r["method"], r["path"], r["resolution"]) for r in rows]


@pytest.mark.pins("ktor.a-VERB-read-from-a-static-field")
def test_a_fluent_verb_capture_reads_a_static_field(tmp_path: Path):
    """Ktor 3.6.0 passes `HttpMethod.Put` to `setMethod` as a `getstatic` — a `field`-kind
    argument with the field's symbol. Under a catalog declaring `verb_values.fields` the
    `http_method: arg0` capture reads it, the same table `combinator` reads, where it read
    `unresolved` (and `method` NULL) before."""
    assert _verb_rows(
        tmp_path, CallArgument(kind="field", symbol="io/ktor/http/HttpMethod#Put.")
    ) == [("PUT", "/orders/1", "resolved")]


def test_a_fluent_static_field_the_table_does_not_name_is_no_verb(tmp_path: Path):
    """The near-miss: any other static field handed as the verb stays today's honest
    answer, `method` NULL at `unresolved`, never the root's `GET` default."""
    assert _verb_rows(
        tmp_path, CallArgument(kind="field", symbol="io/ktor/http/HttpMethod#Post.")
    ) == [(None, "/orders/1", "unresolved")]


def test_a_fluent_verb_fields_table_of_the_wrong_shape_is_refused(tmp_path: Path):
    """A `fluent` catalog's `verb_values` holds `fields` alone, each key `<owner>#<field>`;
    anything else is a broken file, refused at load."""
    for broken in (
        {"fields": {"io.ktor.http.HttpMethod.Put": "PUT"}},
        {"getters": {"io.ktor.http.HttpMethod$Companion#getPut": "PUT"}},
    ):
        catalog = _fluent_catalog({**_KTOR_VERB_MATCHES, "verb_values": broken})
        with pytest.raises(CatalogError, match="verb_values"):
            _resolve_fluent(tmp_path, [], catalog)


@pytest.mark.pins("ktor.a-VERB-read-from-a-static-field")
def test_a_fluent_verb_capture_reads_a_static_field_the_extractor_reads_as_an_enum(
    tmp_path: Path,
):
    """The shape the extractor really emits for `setMethod(HttpMethod.Put)`: a static field
    typed as its own owner is an `enum`-kind argument (D00 §5, `ArgumentJson.java`; measured
    on the CP-54 probe module), not a `field`-kind one. The same table reads it."""
    assert _verb_rows(
        tmp_path, CallArgument(kind="enum", symbol="io/ktor/http/HttpMethod#Put.")
    ) == [("PUT", "/orders/1", "resolved")]


# --- `receiver_arg` (spec 2026-10-26 §3c): a step that is an extension function ---
#
# A Kotlin extension function compiles to a STATIC method whose argument 0 is the
# receiver, so the call's own `receiver` is null and the value it extends arrives as an
# argument. `receiver_arg: N` says which argument that is.

_EXTENSION_MATCHES = {
    "roots": [
        {
            "owner": "com.acme.http.Request$Builder",
            "method": "<init>",
            "captures": {"http_method": "GET"},
        }
    ],
    "steps": [
        {
            "owner": "com.acme.http.RequestKt",
            "method": "url",
            "receiver_arg": 0,
            "captures": {"url": "arg1"},
        },
    ],
    "terminal": [
        {
            "method": "<init>",
            "terminal_via_argument": {"owner": "com.acme.http.Statement", "method": "<init>"},
        }
    ],
}


def _extension_chain(caller: str, extended: int) -> list:
    """`new Request.Builder()`, then the static `RequestKt.url(<value extended>, "…")`, then
    `new Statement(builder)`: the builder's value id is 2, and `extended` is the value id
    the extension call is handed as its argument 0."""
    return [
        _call(caller, BUILDER, "<init>", 0, receiver=2, result=None, invoke_kind="special"),
        _call(
            caller,
            "com/acme/http/RequestKt#",
            "url",
            1,
            receiver=None,
            result=None,
            arguments=[
                CallArgument(kind="instance", source=extended, symbol=BUILDER),
                CallArgument(kind="string", value="https://orders.example.com/orders"),
            ],
            invoke_kind="static",
        ),
        _call(
            caller,
            "com/acme/http/Statement#",
            "<init>",
            2,
            receiver=7,
            result=None,
            arguments=[CallArgument(kind="instance", source=2, symbol=BUILDER)],
            invoke_kind="special",
        ),
    ]


def _extension_rows(tmp_path: Path, extended: int) -> list:
    facts = _extension_chain("com/acme/http/Client#get().", extended)
    workspace = _resolve_fluent(tmp_path, facts, _fluent_catalog(_EXTENSION_MATCHES))
    rows = workspace.query("endpoints")
    workspace.close()
    return [(r["method"], r["peer"], r["path"], r["resolution"]) for r in rows]


@pytest.mark.pins("fluent.an-EXTENSION-step-joins-through-its-receiver-argument")
def test_a_receiver_arg_step_joins_the_chain_through_that_argument(tmp_path: Path):
    """The static extension call's own `receiver` is null, so before `receiver_arg` the walk
    never reached it: the chain derived with `path` NULL at `unresolved`. Joined through
    argument 0's value id, its `url` capture is the row's address."""
    assert _extension_rows(tmp_path, extended=2) == [
        ("GET", "orders.example.com", "/orders", "resolved")
    ]


def test_an_extension_call_on_another_value_is_not_folded(tmp_path: Path):
    """The near-miss: the same extension call handed a DIFFERENT value (id 99, some other
    builder) belongs to that value's chain, not this one. The row still derives — the
    builder was handed to `Statement` — with the address it never captured: `path` NULL
    at `unresolved`, never the other builder's address."""
    assert _extension_rows(tmp_path, extended=99) == [("GET", None, None, "unresolved")]


def test_a_receiver_arg_that_is_not_an_argument_position_is_refused(tmp_path: Path):
    """`receiver_arg` is an argument index, a non-negative integer, and a step's word: a
    root starts the chain and joins nothing. Anything else is a broken file, refused at
    load rather than read as a step that silently never joins."""
    step = _EXTENSION_MATCHES["steps"][0]
    for broken_step in (
        {**step, "receiver_arg": "0"},
        {**step, "receiver_arg": -1},
        {**step, "receiver_arg": True},
    ):
        catalog = _fluent_catalog({**_EXTENSION_MATCHES, "steps": [broken_step]})
        with pytest.raises(CatalogError, match="receiver_arg"):
            _resolve_fluent(tmp_path, [], catalog)
    root = {**_EXTENSION_MATCHES["roots"][0], "receiver_arg": 0}
    catalog = _fluent_catalog({**_EXTENSION_MATCHES, "roots": [root]})
    with pytest.raises(CatalogError, match="receiver_arg"):
        _resolve_fluent(tmp_path, [], catalog)


def test_the_retired_relative_to_client_base_word_is_refused(tmp_path: Path):
    """`relative_to_client_base` was Task 4's interim word, folded into `client_base` (spec
    2026-10-26 §3c): declaring where the base is set says a relative address is relative to
    it. A catalog still spelling the old word is refused at load, never read as a catalog
    whose relative rows are `resolved`. `client_base`'s own refusals are in
    `test_client_base.py`."""
    for declared in (True, "yes"):
        catalog = _fluent_catalog({**_EXTENSION_MATCHES, "relative_to_client_base": declared})
        with pytest.raises(CatalogError, match="relative_to_client_base"):
            _resolve_fluent(tmp_path, [], catalog)


# --- `A-M3`/`A-M4` (principles sweep §3.3): the two Spring HTTP clients ------
#
# Both catalogs were built from the five verbs the fixture happened to use.
# CP-12 Q1/Q3 give the framework's whole request-starting surface at
# spring-webflux and spring-web 6.1.6 and 7.0.2 — EIGHT methods on each client
# — and Q2/Q4 give the response-obtaining set, which is where `A-M4` lives:
# `exchange()` is declared and does not exist at 7.0.2, while
# `exchangeToMono`/`exchangeToFlux` are in the list at no version at all.
#
# The facts use the frameworks' real symbols, unlike the invented catalog
# above: these run against the SHIPPED files, so the owner a root matches on
# has to be the one the catalog names.

_WEBCLIENT_FQN = "org/springframework/web/reactive/function/client/WebClient#"
_WEBCLIENT_SPEC = (
    "org/springframework/web/reactive/function/client/WebClient$RequestHeadersUriSpec#"
)
_RESTCLIENT_FQN = "org/springframework/web/client/RestClient#"
_RESTCLIENT_SPEC = "org/springframework/web/client/RestClient$RequestHeadersUriSpec#"


def _spring_client_chain(
    caller: str,
    client: str,
    spec: str,
    starter: str,
    terminal: str,
    starter_arguments: list | None = None,
) -> list:
    """`client.<starter>().uri("/health").<terminal>()` — the shape both Spring
    HTTP clients share, spelled once so a positive and its near-miss differ in
    exactly one cell."""
    return [
        _call(caller, client, starter, 0, receiver=3, result=4, arguments=starter_arguments),
        _call(
            caller,
            spec,
            "uri",
            1,
            receiver=4,
            result=10,
            arguments=[CallArgument(kind="string", value="/health")],
        ),
        _call(caller, spec, terminal, 2, receiver=10, result=13),
    ]


def _shipped(catalog_id: str) -> Catalog:
    return next(c for c in YamlCatalogSource(CATALOGS_DIR).load() if c.id == catalog_id)


def test_a_webclient_uri_handed_the_methods_own_value_parameter_reads_its_expression(
    tmp_path: Path,
):
    """The field ladder's parameter rung (2F design §4, rung 2a) in THIS engine, on a
    shipped catalog (Task 6 fix round 1, 2026-09-21): `webClient.get().uri(url)` where
    `url` is the calling method's own `@Value("${svc.url}")` parameter derives the
    expression — where it derived `unresolved`, because `fluent` never handed the ladder
    the caller the index is an index into. Every shipped fluent catalog sees this: more
    resolution, in the direction `single_call` already took."""
    # Module-prefixed on both sides: the site's `caller` and the declaration's `symbol`
    # are what the rung joins (D00 §5a), and the join is on the full spelling.
    caller = _MODULE + "com/acme/http/Client#parameterFed(Ljava/lang/String;)."
    facts = [
        *_spring_client_chain(caller, _WEBCLIENT_FQN, _WEBCLIENT_SPEC, "get", "retrieve"),
        SymbolFact(
            document_id="doc_1",
            symbol=caller,
            construct_kind="method",
            enclosing=_MODULE + "com/acme/http/Client#",
            signature=Signature(
                parameters=[
                    Parameter(
                        name="url",
                        type=TypeRef(symbol="java/lang/String#"),
                        erased_symbol="java/lang/String#",
                        annotations=[
                            AnnotationUse(
                                annotation="org/springframework/beans/factory/annotation/Value#",
                                args={"value": "${svc.url}"},
                            )
                        ],
                    )
                ]
            ),
        ),
    ]
    facts[1] = facts[1].model_copy(update={"arguments": [CallArgument(kind="parameter", value=0)]})
    workspace = _resolve_fluent(tmp_path, facts, _shipped("spring-webclient"))
    rows = workspace.query("endpoints")
    workspace.close()

    assert [(r["method"], r["path"], r["resolution"]) for r in rows] == [
        ("GET", "${svc.url}", "resolved")
    ]


@pytest.mark.parametrize("catalog_id", ["spring-webclient", "spring-restclient"])
@pytest.mark.parametrize(
    ("template", "peer", "path"),
    [
        ("{}/orders", None, "${svc.url}/orders"),
        ("https://api.example.com/{}/orders", "api.example.com", "/${svc.url}/orders"),
    ],
    ids=["the host", "a piece of the path"],
)
def test_a_uri_joined_from_a_configured_field_is_its_key_and_its_text(
    tmp_path: Path, catalog_id: str, template: str, peer: str | None, path: str
):
    """`web.get().uri(base + "/orders")` with `@Value("${svc.url}") String base`: every part
    was read, so the address is whole. It lost its path when the walk read the field as its key
    and not as a hole."""
    shipped = replace(_shipped(catalog_id), value_annotations=(FIELD_SOURCES["value_annotation"],))
    client, spec = (
        (_WEBCLIENT_FQN, _WEBCLIENT_SPEC)
        if catalog_id == "spring-webclient"
        else (_RESTCLIENT_FQN, _RESTCLIENT_SPEC)
    )
    caller = _MODULE + "com/acme/http/Client#joined()."
    get, uri, retrieve = _spring_client_chain(caller, client, spec, "get", "retrieve")
    facts = [
        *_annotated_field(CLIENT + "base.", "${svc.url}"),
        _call(
            caller,
            "java/lang/invoke/StringConcatFactory#",
            "makeConcatWithConstants",
            0,
            receiver=None,
            result=88,
            arguments=[CallArgument(kind="field", symbol=CLIENT + "base.")],
            invoke_kind="static",
        ),
        get.model_copy(update={"ordinal": 1}),
        uri.model_copy(
            update={
                "ordinal": 2,
                "arguments": [CallArgument(kind="concat", source=88, value=template)],
            }
        ),
        retrieve.model_copy(update={"ordinal": 3}),
    ]
    workspace = _resolve_fluent(tmp_path, facts, shipped)
    rows = workspace.query("endpoints")
    workspace.close()

    assert [(r["peer"], r["path"], r["resolution"]) for r in rows] == [(peer, path, "resolved")]


def test_webclient_head_and_options_start_a_request_the_way_get_does(tmp_path: Path):
    """`A-M3`, the positive half. `WebClient` declares eight request-starting
    methods (CP-12 Q1, spring-webflux 6.1.6 and 7.0.2) and the catalog declared
    five. A chain rooted on one of the missing three is never rooted at all —
    the `fluent` docstring, no root means no walk — so `webClient.head().uri(…)`
    derived NO outbound row, and `docs/COVERAGE.md` listed the catalog
    "✅ shipped" with no boundary beside it."""
    webclient = _shipped("spring-webclient")
    derived = {}
    for starter, verb in (("head", "HEAD"), ("options", "OPTIONS")):
        caller = f"com/acme/http/Client#{starter}()."
        workspace = _resolve_fluent(
            tmp_path / starter,
            _spring_client_chain(caller, _WEBCLIENT_FQN, _WEBCLIENT_SPEC, starter, "retrieve"),
            webclient,
        )
        rows = workspace.query("endpoints")
        workspace.close()
        derived[verb] = [(r["method"], r["path"], r["resolution"], r["evidence"]) for r in rows]

    assert derived == {
        "HEAD": [("HEAD", "/health", "resolved", "compiler")],
        "OPTIONS": [("OPTIONS", "/health", "resolved", "compiler")],
    }


@pytest.mark.declines("spring-webclient")
@pytest.mark.pins("fluent.root-is-a-declared-request-starter")
def test_a_webclient_method_the_framework_does_not_declare_roots_nothing(tmp_path: Path):
    """`A-M3`, the near-miss. The fix is to mirror the framework's request
    starters, not to root on any nullary call: `WebClient` declares no `trace()`
    (CP-12 Q1 lists all eight, and TRACE is not among them), so a chain
    beginning with one is not a request this client can start and must derive
    nothing.

    It discriminates: the positive above differs from this only in the root's
    method name, and rooting on an undeclared name would derive a row here."""
    caller = "com/acme/http/Client#trace()."
    workspace = _resolve_fluent(
        tmp_path,
        _spring_client_chain(caller, _WEBCLIENT_FQN, _WEBCLIENT_SPEC, "trace", "retrieve"),
        _shipped("spring-webclient"),
    )
    rows = workspace.query("endpoints")
    workspace.close()

    assert rows == []


def test_webclients_exchange_terminals_are_the_ones_spring_7_still_has(tmp_path: Path):
    """`A-M4`, the positive half. The catalog declared `terminal: [retrieve,
    exchange]` and stated no version. Both entries were wrong at once (CP-12
    Q2): `exchange()` exists at spring-webflux 6.1.6 and is REMOVED at 7.0.2,
    and `exchangeToMono`/`exchangeToFlux` — the only exchange-style terminals
    at 7.0.2, and the recommended ones since 5.3 — were in the list at neither
    version, so a module using them had its whole WebClient surface absent.

    A chain that reaches no terminal derives nothing at all, which is why this
    asserts a derived row rather than a column value."""
    webclient = _shipped("spring-webclient")
    derived = {}
    for terminal in ("exchangeToMono", "exchangeToFlux"):
        caller = f"com/acme/http/Client#{terminal}()."
        workspace = _resolve_fluent(
            tmp_path / terminal,
            _spring_client_chain(caller, _WEBCLIENT_FQN, _WEBCLIENT_SPEC, "get", terminal),
            webclient,
        )
        rows = workspace.query("endpoints")
        workspace.close()
        derived[terminal] = [(r["method"], r["path"], r["resolution"]) for r in rows]

    assert derived == {
        "exchangeToMono": [("GET", "/health", "resolved")],
        "exchangeToFlux": [("GET", "/health", "resolved")],
    }


def test_a_webclient_chain_that_never_executes_derives_nothing(tmp_path: Path):
    """`A-M4`'s near-miss, and it is the reason the terminal list exists at all:
    `terminal` is what separates a request that is ISSUED from a spec that was
    built and dropped. A chain ending at `uri` reaches no terminal and derives
    nothing — which is also what makes the positive above a real assertion
    rather than one that would pass on any chain."""
    caller = "com/acme/http/Client#builtAndDropped()."
    facts = _spring_client_chain(caller, _WEBCLIENT_FQN, _WEBCLIENT_SPEC, "get", "exchangeToMono")[
        :2
    ]
    workspace = _resolve_fluent(tmp_path, facts, _shipped("spring-webclient"))
    rows = workspace.query("endpoints")
    workspace.close()

    assert rows == []


def test_restclient_head_and_options_start_a_request_the_way_get_does(tmp_path: Path):
    """`A-M3` on WebClient's synchronous twin: `RestClient` declares the same
    eight request starters (CP-12 Q3) and `spring-restclient.yml` declared the
    same five."""
    restclient = _shipped("spring-restclient")
    derived = {}
    for starter, verb in (("head", "HEAD"), ("options", "OPTIONS")):
        caller = f"com/acme/http/Sync#{starter}()."
        workspace = _resolve_fluent(
            tmp_path / starter,
            _spring_client_chain(caller, _RESTCLIENT_FQN, _RESTCLIENT_SPEC, starter, "retrieve"),
            restclient,
        )
        rows = workspace.query("endpoints")
        workspace.close()
        derived[verb] = [(r["method"], r["path"], r["resolution"]) for r in rows]

    assert derived == {
        "HEAD": [("HEAD", "/health", "resolved")],
        "OPTIONS": [("OPTIONS", "/health", "resolved")],
    }


@pytest.mark.declines("spring-restclient")
@pytest.mark.pins("fluent.root-is-a-declared-request-starter")
def test_a_restclient_method_the_framework_does_not_declare_roots_nothing(tmp_path: Path):
    """§10 near-miss for `spring-restclient` (W54), the synchronous twin of the
    WebClient one above.

    **Measured rather than assumed**, because the near-miss only means something
    if the framework really lacks the method: `javap -p` on
    `org.springframework.web.client.RestClient` at **spring-web 6.1.6 and 7.0.2 —
    the two versions this catalog's own `measured:` block records** — declares
    exactly eight methods returning a `RequestHeadersUriSpec`/`RequestBodyUriSpec`
    (`get head post put patch delete options method`) and no `trace` at either.
    Those eight are exactly the catalog's eight roots, so the list is complete and
    `trace()` is outside it for the right reason. Read at the recorded versions
    deliberately: a docstring citing a version no `measured:` block names is a
    measurement nobody can find again, which is the shape that discipline exists
    against.

    It discriminates on the ROOT METHOD alone: the positive above differs from
    this in that cell and nothing else, so a root that accepted any nullary call
    on the owner would derive `TRACE /health` here — an outbound call nothing
    makes, published at `resolved`/`compiler` where nothing downstream can tell
    it from an observation."""
    caller = "com/acme/http/Sync#trace()."
    workspace = _resolve_fluent(
        tmp_path,
        _spring_client_chain(caller, _RESTCLIENT_FQN, _RESTCLIENT_SPEC, "trace", "retrieve"),
        _shipped("spring-restclient"),
    )
    rows = workspace.query("endpoints")
    workspace.close()

    assert rows == []


def test_a_verb_held_in_an_enum_constant_derives_the_call_without_the_verb(tmp_path: Path):
    """`A-M3`'s third missing starter, and the one that cannot resolve.
    `method(HttpMethod)` is a real request starter on both clients (CP-12
    Q1/Q3), but its verb is an ENUM CONSTANT rather than a string literal, and
    `string_constants` reads string literals — so the capture is reached and
    unreadable.

    That is `resolution: unresolved` with `method` NULL and the address intact,
    which is ruling I1 and exactly what an unreadable OkHttp verb argument
    already does. The row must SHIP: the module really does call `/health` over
    HTTP, and withholding it trades nothing for a silent drop. It must NOT be
    `resolved`: a NULL verb beside `resolved` would claim the call has no verb,
    which is a different and equally wrong statement.

    This stops being the right answer the day the fact stream carries an enum
    constant's own name, at which point the verb becomes readable here with no
    catalog change."""
    caller = "com/acme/http/Sync#dynamic()."
    facts = _spring_client_chain(
        caller,
        _RESTCLIENT_FQN,
        _RESTCLIENT_SPEC,
        "method",
        "retrieve",
        starter_arguments=[CallArgument(kind="unresolved")],
    )
    workspace = _resolve_fluent(tmp_path, facts, _shipped("spring-restclient"))
    rows = workspace.query("endpoints")
    workspace.close()

    assert [(r["method"], r["path"], r["resolution"]) for r in rows] == [
        (None, "/health", "unresolved")
    ]


# --- Task 8 (2E-prep): `when` — the value-guarded step (D02 §2's fluent) ---
#
# Checkpoint-confirmed (task-6-report.md javap evidence, reviewer-reproduced):
# `KafkaHeaders.TOPIC` inlines to `LDC "kafka_topic"` at the call site, so a
# `when` guard's string-literal comparison against a real `setHeader(String,
# Object)` chain is sound. The invented catalog below stays HTTP-shaped (an
# extra `setHeader` step folded into the WebClient chain) rather than
# reaching for the real Kafka shape — `fluent`'s own `derive` still requires
# a root-seeded `http_method` today, and shipping the real
# `spring-kafka-message.yml` catalog is a later task's job, not this one's.

_GUARDED_STEP_MATCHES = {
    "roots": [
        {"owner": "com.acme.http.WebClient", "method": "get", "captures": {"http_method": "GET"}},
    ],
    "steps": [
        {"method": "uri", "captures": {"url": "arg0"}},
        {
            "method": "setHeader",
            "when": {"arg": 0, "equals": "kafka_topic"},
            "captures": {"url": "arg1"},
        },
    ],
    "terminal": ["retrieve"],
}


def test_a_guarded_step_whose_key_matches_captures_under_the_guard(tmp_path: Path):
    """D02 §2's `fluent` style, the plain case: the guard argument reads
    the declared `equals`
    literal exactly, so the step's own captures apply — a `setHeader`
    reached with `("kafka_topic", "t")` captures `url: "t"` exactly as an
    unguarded step would."""
    caller = "com/acme/http/Client#sendGuarded()."
    facts = [
        _call(caller, WEBCLIENT, "get", 0, receiver=3, result=4),
        _call(
            caller,
            URI_SPEC,
            "setHeader",
            1,
            receiver=4,
            result=10,
            arguments=[
                CallArgument(kind="string", value="kafka_topic"),
                CallArgument(kind="string", value="t"),
            ],
        ),
        _call(caller, URI_SPEC, "retrieve", 2, receiver=10, result=13),
    ]
    workspace = _resolve_fluent(tmp_path, facts, _fluent_catalog(_GUARDED_STEP_MATCHES))
    [endpoint] = [e for e in workspace.query("endpoints") if e["caller"] == caller]
    workspace.close()

    assert endpoint["path"] == "t"
    assert endpoint["resolution"] == "resolved"


def test_a_guarded_step_whose_key_is_a_different_literal_passes_through_uncaptured(
    tmp_path: Path,
):
    """The step still matches the chain either way (D02 §2's `fluent`
    style: "the step
    matches the chain either way, pass-through when the guard doesn't
    hold") — a `setHeader` keyed `"other"` captures nothing at all, and the
    url an earlier step set stands untouched, exactly like today's
    unmatched-step pass-through."""
    caller = "com/acme/http/Client#sendMismatched()."
    facts = [
        _call(caller, WEBCLIENT, "get", 0, receiver=3, result=4),
        _call(
            caller,
            URI_SPEC,
            "uri",
            1,
            receiver=4,
            result=10,
            arguments=[CallArgument(kind="string", value="/orders/1")],
        ),
        _call(
            caller,
            URI_SPEC,
            "setHeader",
            2,
            receiver=10,
            result=11,
            arguments=[
                CallArgument(kind="string", value="other"),
                CallArgument(kind="string", value="x"),
            ],
        ),
        _call(caller, URI_SPEC, "retrieve", 3, receiver=11, result=13),
    ]
    workspace = _resolve_fluent(tmp_path, facts, _fluent_catalog(_GUARDED_STEP_MATCHES))
    [endpoint] = [e for e in workspace.query("endpoints") if e["caller"] == caller]
    workspace.close()

    assert endpoint["path"] == "/orders/1"
    assert endpoint["resolution"] == "resolved"


def test_a_guarded_step_whose_key_is_unresolved_poisons_the_capture_it_declares(
    tmp_path: Path,
):
    """An unreadable guard key must never let a chain preserve an earlier
    confident answer (D02 §2's `fluent` style): the guard argument's own
    kind is the compiler's `unresolved` (never a string this catalog could compare), so
    every capture this step declares — here just `url` — poisons to
    unresolved, overwriting the resolved url an earlier `uri` step set, and
    dropping the row's own resolution (checkpoint ruling I1, unified in Task
    4's `capture_resolved`)."""
    caller = "com/acme/http/Client#sendUnresolvedKey()."
    facts = [
        _call(caller, WEBCLIENT, "get", 0, receiver=3, result=4),
        _call(
            caller,
            URI_SPEC,
            "uri",
            1,
            receiver=4,
            result=10,
            arguments=[CallArgument(kind="string", value="/orders/1")],
        ),
        _call(
            caller,
            URI_SPEC,
            "setHeader",
            2,
            receiver=10,
            result=11,
            arguments=[CallArgument(kind="unresolved"), CallArgument(kind="string", value="x")],
        ),
        _call(caller, URI_SPEC, "retrieve", 3, receiver=11, result=13),
    ]
    workspace = _resolve_fluent(tmp_path, facts, _fluent_catalog(_GUARDED_STEP_MATCHES))
    [endpoint] = [e for e in workspace.query("endpoints") if e["caller"] == caller]
    workspace.close()

    assert endpoint["path"] is None
    assert endpoint["resolution"] == "unresolved"


def test_a_later_guarded_write_supersedes_an_earlier_poison(tmp_path: Path):
    """Last-wins (D02 §4) applies across a poison too: an unresolved guard
    key poisons `url`, but a LATER `setHeader` reached with a matching,
    resolved guard key overwrites the poison exactly like any other
    repeated step's capture — the poison is not sticky once a confident
    answer follows it, and the row derives fully resolved off the later
    write."""
    caller = "com/acme/http/Client#sendUnpoisoned()."
    facts = [
        _call(caller, WEBCLIENT, "get", 0, receiver=3, result=4),
        _call(
            caller,
            URI_SPEC,
            "uri",
            1,
            receiver=4,
            result=10,
            arguments=[CallArgument(kind="string", value="/orders/1")],
        ),
        _call(
            caller,
            URI_SPEC,
            "setHeader",
            2,
            receiver=10,
            result=11,
            arguments=[CallArgument(kind="unresolved"), CallArgument(kind="string", value="x")],
        ),
        _call(
            caller,
            URI_SPEC,
            "setHeader",
            3,
            receiver=11,
            result=12,
            arguments=[
                CallArgument(kind="string", value="kafka_topic"),
                CallArgument(kind="string", value="t"),
            ],
        ),
        _call(caller, URI_SPEC, "retrieve", 4, receiver=12, result=13),
    ]
    workspace = _resolve_fluent(tmp_path, facts, _fluent_catalog(_GUARDED_STEP_MATCHES))
    [endpoint] = [e for e in workspace.query("endpoints") if e["caller"] == caller]
    workspace.close()

    assert endpoint["path"] == "t"
    assert endpoint["resolution"] == "resolved"


_TOPIC_NAME = "com/acme/msg/TopicName#"
# Final review (minor): the poison covers a step's ARGUMENT captures only.
# `merged_captures` folds a `channel_via` ladder into the SAME dict the
# argument reads live in, so poisoning every declared field replaced the
# list of `{owner, method, arg}` forms with `{"kind": "unresolved"}` — and
# `linked_channels`, iterating that mapping, raised `TypeError: string
# indices must be integers` the moment a later step rewrote `channel` with
# an argument worth following. The same poison wrote that mapping into
# `http_method`, which reaches the `method` column unstringified.
_GUARDED_CHANNEL_MATCHES = {
    "roots": [
        {
            "owner": "com.acme.http.WebClient",
            "method": "get",
            # The ladder rides forward from the root (D02 §2's `fluent`
            # style) — which is precisely what makes the poisoned copy
            # observable: no later step rewrites it.
            "captures": {"http_method": "GET", "channel": "arg0"},
            "channel_via": [{"owner": "com.acme.msg.TopicName", "method": "of", "arg": 0}],
        }
    ],
    "steps": [
        {
            "method": "setHeader",
            "when": {"arg": 0, "equals": "kafka_topic"},
            "captures": {"http_method": "POST", "channel": "arg1"},
            "channel_via": [{"owner": "com.acme.msg.TopicName", "method": "of", "arg": 0}],
        },
        # Rewrites `channel` alone, so a ladder poisoned by the step above
        # is never overwritten and survives all the way into `derive`.
        {"method": "setDestination", "captures": {"channel": "arg0"}},
    ],
    "terminal": ["retrieve"],
}


def test_an_unreadable_guard_poisons_the_argument_reads_and_leaves_the_literals_alone(
    tmp_path: Path,
):
    """A guarded step's `http_method` literal and the chain's `channel_via`
    ladder are not argument reads and have no `unresolved` form, so an
    unreadable guard key must leave both alone (D02 §2's `fluent` style,
    final review): the step contributed no readable evidence, and what an
    earlier entry declared stands.

    Poisoning them instead is not a wrong answer but a crash and a garbage
    column — `linked_channels` iterating a poisoned ladder raises
    `TypeError`, and a poisoned `http_method` reaches `method` as a mapping.
    Here the guard is `unresolved`, so `channel` poisons (and is superseded
    by the later `setDestination` write, the un-poisoning rule above), while
    the root's own verb and ladder survive to resolve the destination
    through `TopicName.of`."""
    caller = "com/acme/http/Client#sendGuardedChannel()."
    facts = [
        _call(caller, WEBCLIENT, "get", 0, receiver=3, result=4),
        _call(
            caller,
            URI_SPEC,
            "setHeader",
            1,
            receiver=4,
            result=10,
            arguments=[CallArgument(kind="unresolved"), CallArgument(kind="string", value="x")],
        ),
        _call(
            caller,
            _TOPIC_NAME,
            "of",
            2,
            receiver=None,
            result=20,
            arguments=[CallArgument(kind="string", value="raw-x")],
            invoke_kind="static",
        ),
        _call(
            caller,
            URI_SPEC,
            "setDestination",
            3,
            receiver=10,
            result=11,
            arguments=[CallArgument(kind="unresolved", source=20)],
        ),
        _call(caller, URI_SPEC, "retrieve", 4, receiver=11, result=13),
    ]
    workspace = _resolve_fluent(tmp_path, facts, _fluent_catalog(_GUARDED_CHANNEL_MATCHES))
    [endpoint] = [e for e in workspace.query("endpoints") if e["caller"] == caller]
    workspace.close()

    assert endpoint["method"] == "GET"
    assert endpoint["path"] == "raw-x"
    assert endpoint["peer"] is None
    assert endpoint["resolution"] == "resolved"


@pytest.mark.parametrize(
    "when",
    [
        {"equals": "kafka_topic"},  # missing arg
        {"arg": 0},  # missing equals
        {"arg": "0", "equals": "kafka_topic"},  # arg not an int
        {"arg": 0, "equals": 7},  # equals not a str
        {"arg": 0, "equals": "kafka_topic", "extra": True},  # extra key
        "kafka_topic",  # not even a dict
    ],
)
def test_a_malformed_when_guard_is_refused_at_run_start(tmp_path: Path, when: object):
    """A `when` guard must be `{arg: int, equals: str}` exactly — anything
    else is refused before any call site is matched, the same
    `validate_captures`/`validate_methods` discipline every other
    catalog-shape check in this file keeps: an unchecked value does not
    stay in the file."""
    matches = {
        "roots": [
            {
                "owner": "com.acme.http.WebClient",
                "method": "get",
                "captures": {"http_method": "GET"},
            },
        ],
        "steps": [{"method": "setHeader", "when": when, "captures": {"url": "arg1"}}],
        "terminal": ["retrieve"],
    }
    catalog = _fluent_catalog(matches, "invented-bad-when")
    write_fact_file(tmp_path / "facts" / "Client.jsonl", _document(), straight_line([]))
    workspace = DuckDbWorkspace(tmp_path / "ws.duckdb")
    workspace.load_facts(tmp_path / "facts")

    with pytest.raises(CatalogError) as raised:
        derive_endpoints(workspace, [catalog], capabilities=FLUENT_CAPABILITIES)
    workspace.close()

    assert "invented-bad-when.yml" in str(raised.value)
    assert "setHeader" in str(raised.value)


def test_a_when_guard_on_a_root_is_refused_at_run_start(tmp_path: Path):
    """`when` (D02 §2's `fluent` style) is a STEP's own guard — a root
    starts the chain,
    with no prior capture a guard could ever condition. Fix round 1
    (reviewer MAJOR): the root's own list construction used to carry only
    `owner`/`method`/`captures` forward, so a `when` on a root entry was
    silently stripped before validation ever saw it — exactly the "an
    unchecked value does not stay in the file" failure mode every other
    catalog-shape check in this file refuses instead. Refused here even
    though the guard itself is otherwise well-formed: placement, not
    shape, is what is wrong."""
    matches = {
        "roots": [
            {
                "owner": "com.acme.http.WebClient",
                "method": "get",
                "when": {"arg": 0, "equals": "kafka_topic"},
                "captures": {"http_method": "GET"},
            }
        ],
        "steps": [{"method": "uri", "captures": {"url": "arg0"}}],
        "terminal": ["retrieve"],
    }
    catalog = _fluent_catalog(matches, "invented-when-on-root")
    write_fact_file(tmp_path / "facts" / "Client.jsonl", _document(), straight_line([]))
    workspace = DuckDbWorkspace(tmp_path / "ws.duckdb")
    workspace.load_facts(tmp_path / "facts")

    with pytest.raises(CatalogError) as raised:
        derive_endpoints(workspace, [catalog], capabilities=FLUENT_CAPABILITIES)
    workspace.close()

    assert "invented-when-on-root.yml" in str(raised.value)
    assert "when" in str(raised.value)
    assert "get" in str(raised.value)


# --- Task 11 precondition (2E-prep, controller plan-amendment ruling):
_SQS_REQUEST = "software/amazon/awssdk/services/sqs/model/SendMessageRequest#"
_SQS_CLIENT = "software/amazon/awssdk/services/sqs/SqsClient#"
_MESSAGE_BUILDER = "org/springframework/messaging/support/MessageBuilder#"
_KAFKA_TEMPLATE = "org/springframework/kafka/core/KafkaTemplate#"


def _split_builder_chain(caller: str, *, issue: bool) -> dict[str, list]:
    """The two shipped `terminal_via_argument` chains that are NOT okhttp's, each
    with and without the executing call.

    Both frameworks split assembling a message from sending it, so `build()` is
    reached on every abandoned builder in a codebase — which is exactly why the
    execution join has to be a conjunct and not a convenience."""
    sqs = [
        _call(caller, _SQS_REQUEST, "builder", 0, receiver=None, result=1, invoke_kind="static"),
        _call(
            caller,
            _SQS_REQUEST,
            "queueUrl",
            1,
            receiver=1,
            result=2,
            arguments=[CallArgument(kind="string", value="https://sqs.eu-west-1/acme/orders")],
        ),
        _call(caller, _SQS_REQUEST, "build", 2, receiver=2, result=3),
    ]
    kafka = [
        _call(
            caller,
            _MESSAGE_BUILDER,
            "withPayload",
            10,
            receiver=None,
            result=11,
            invoke_kind="static",
            arguments=[CallArgument(kind="unresolved")],
        ),
        _call(
            caller,
            _MESSAGE_BUILDER,
            "setHeader",
            11,
            receiver=11,
            result=12,
            arguments=[
                CallArgument(kind="string", value="kafka_topic"),
                CallArgument(kind="string", value="orders"),
            ],
        ),
        _call(caller, _MESSAGE_BUILDER, "build", 12, receiver=12, result=13),
    ]
    if issue:
        sqs.append(
            _call(
                caller,
                _SQS_CLIENT,
                "sendMessage",
                3,
                receiver=90,
                result=4,
                arguments=[CallArgument(kind="instance", source=3, symbol=_SQS_REQUEST)],
            )
        )
        kafka.append(
            _call(
                caller,
                _KAFKA_TEMPLATE,
                "send",
                13,
                receiver=91,
                result=14,
                arguments=[
                    CallArgument(
                        kind="instance", source=13, symbol="org/springframework/messaging/Message#"
                    )
                ],
            )
        )
    return {"aws-sqs-sdk": sqs, "spring-kafka-message": kafka}


@pytest.mark.parametrize("catalog_id", ["aws-sqs-sdk", "spring-kafka-message"])
def test_a_split_builder_chain_that_is_issued_derives_its_destination(
    tmp_path: Path, catalog_id: str
):
    """The paired positive (W54). Without it the near-miss below would pass on a
    chain broken in some unrelated way, which is the failure the guard harness
    exists to catch and cannot catch on its own."""
    caller = "com/acme/msg/Producer#issue()."
    workspace = _resolve_fluent(
        tmp_path,
        _split_builder_chain(caller, issue=True)[catalog_id],
        _shipped(catalog_id),
    )
    rows = workspace.query("endpoints")
    workspace.close()

    assert [(r["protocol"], r["path"]) for r in rows] == {
        "aws-sqs-sdk": [("sqs", "/acme/orders")],
        "spring-kafka-message": [("kafka", "orders")],
    }[catalog_id]


@pytest.mark.declines("aws-sqs-sdk")
@pytest.mark.declines("spring-kafka-message")
@pytest.mark.pins("fluent.a-built-request-is-not-an-issued-one")
@pytest.mark.parametrize("catalog_id", ["aws-sqs-sdk", "spring-kafka-message"])
def test_a_split_builder_chain_never_issued_derives_nothing(tmp_path: Path, catalog_id: str):
    """§10 near-miss for the two remaining `terminal_via_argument` catalogs (W54),
    the same shape as okhttp's.

    Every conjunct holds — the declared root, the declared step carrying a real
    destination, `build()` reached — and only the execution join is missing:
    nothing hands the built value to `SqsClient.sendMessage` or to
    `KafkaTemplate.send`. A message assembled and dropped is not a message
    anybody sends.

    Differs from the positive above in exactly the executing row."""
    caller = "com/acme/msg/Producer#abandon()."
    workspace = _resolve_fluent(
        tmp_path,
        _split_builder_chain(caller, issue=False)[catalog_id],
        _shipped(catalog_id),
    )
    rows = workspace.query("endpoints")
    workspace.close()

    assert rows == [], f"{catalog_id} derived a row for a message that is never sent"


# --- The execute-join finds its arguments through the value walk (Quartz spec 2026-10-28
# §3c, Task 6). `sqsClient.sendMessage(request())`, with `request()` a private helper that
# builds the `SendMessageRequest` and returns it: the built value reaches the executing call
# through a return, which a same-method `source` match can never see.

_SQS_PRODUCER = "com/acme/msg/Producer#"
_SQS_REQUEST_JVM = "()Lsoftware/amazon/awssdk/services/sqs/model/SendMessageRequest;"


def _sqs_method(name: str, jvm: str = "()V") -> str:
    return _MODULE + method_descriptor(_SQS_PRODUCER, name, jvm)


def _sqs_request_chain(caller: str) -> list:
    """`SendMessageRequest.builder().queueUrl("…").build()` in `caller`, the built value
    being value 3 — `_split_builder_chain`'s SQS chain, in a method of the module."""
    return [
        _call(caller, _SQS_REQUEST, "builder", 0, receiver=None, result=1, invoke_kind="static"),
        _call(
            caller,
            _SQS_REQUEST,
            "queueUrl",
            1,
            receiver=1,
            result=2,
            arguments=[CallArgument(kind="string", value="https://sqs.eu-west-1/acme/orders")],
        ),
        _call(caller, _SQS_REQUEST, "build", 2, receiver=2, result=3),
    ]


def _sqs_send(caller: str, ordinal: int, source: int) -> CallSiteFact:
    return _call(
        caller,
        _SQS_CLIENT,
        "sendMessage",
        ordinal,
        receiver=90,
        result=None,
        # The real shape (`RawSqsClientSender`'s facts): `build()` erases to `Object` and the
        # CHECKCAST back leaves an `unresolved` entry naming the producing call's value.
        arguments=[CallArgument(kind="unresolved", source=source)],
    )


def _sqs_built_by_a_helper(
    senders: list[str], owner: str = _SQS_PRODUCER, name: str = "request"
) -> tuple[str, list]:
    """The helper `owner.name()` building and returning the request, and one method per name
    in `senders` doing `sqsClient.sendMessage(helper())`. On `_SQS_PRODUCER` the helper is
    a static method of the sending class; on another `owner` it is an instance method of a
    module class the sender holds (`factory.build()`)."""
    helper = _MODULE + method_descriptor(owner, name, _SQS_REQUEST_JVM)
    on_the_sender = owner == _SQS_PRODUCER
    facts: list = [
        SymbolFact(document_id="doc_1", symbol=_MODULE + _SQS_PRODUCER, construct_kind="class"),
        SymbolFact(
            document_id="doc_1",
            symbol=helper,
            construct_kind="method",
            enclosing=_MODULE + owner,
        ),
        *_sqs_request_chain(helper),
        MethodReturnFact(
            document_id="doc_1",
            method=helper,
            ordinal=3,
            value=CallArgument(kind="unresolved", source=3),
        ),
    ]
    if not on_the_sender:
        facts.append(
            SymbolFact(document_id="doc_1", symbol=_MODULE + owner, construct_kind="class")
        )
    for sending in senders:
        sender = _sqs_method(sending)
        facts += [
            SymbolFact(
                document_id="doc_1",
                symbol=sender,
                construct_kind="method",
                enclosing=_MODULE + _SQS_PRODUCER,
            ),
            CallSiteFact(
                document_id="doc_1",
                caller=sender,
                target=CallTarget(owner=owner, name=name, descriptor=_SQS_REQUEST_JVM),
                invoke_kind="static" if on_the_sender else "virtual",
                ordinal=0,
                # The factory the sender holds: a value no fact names, as a field read is.
                receiver=None if on_the_sender else 80,
                result=5,
            ),
            _sqs_send(sender, 1, source=5),
            MethodReturnFact(document_id="doc_1", method=sender, ordinal=2, value=None),
        ]
    return helper, facts


def _resolve_fluent_walked(tmp_path: Path, facts: list, catalog: Catalog):
    """`_resolve_fluent`, with the two derived tables a crossing reads built first, as the
    pipeline builds them before any engine runs (`_resolve_walked`)."""
    write_fact_file(tmp_path / "facts" / "Client.jsonl", _document(), straight_line(facts))
    workspace = DuckDbWorkspace(tmp_path / "ws.duckdb")
    workspace.load_facts(tmp_path / "facts")
    record_return_flows(workspace)
    record_call_edges(workspace)
    skipped = derive_endpoints(workspace, [catalog], capabilities=FLUENT_CAPABILITIES)
    assert skipped == []
    return workspace


@pytest.mark.pins("chains.the-EXECUTE-JOIN-crosses-methods")
def test_a_request_built_by_a_helper_still_joins_its_client_call(tmp_path: Path):
    """The SQS shape with the request built in a private method and returned: one row, as
    when it is inline (the test below). The built value reaches `sendMessage` through the
    helper's return, so only the value walk can pair them; a same-method `source` match
    finds no consumer in the helper and the chain derives nothing."""
    helper, facts = _sqs_built_by_a_helper(["issue"])
    workspace = _resolve_fluent_walked(tmp_path, facts, _shipped("aws-sqs-sdk"))
    rows = workspace.query("endpoints")
    workspace.close()

    assert [(r["caller"], r["protocol"], r["path"]) for r in rows] == [
        (helper, "sqs", "/acme/orders")
    ]


@pytest.mark.pins("chains.the-EXECUTE-JOIN-crosses-methods")
def test_a_chain_reaching_two_consumers_is_one_end(tmp_path: Path):
    """Two methods send the one request the helper builds. One chain is one end: the walk
    does not fork on its consumers, it lists them, in the module's order."""
    helper, facts = _sqs_built_by_a_helper(["issue", "retry"])
    catalog = _shipped("aws-sqs-sdk")
    workspace = _resolve_fluent_walked(tmp_path, facts, catalog)
    rows = workspace.query("endpoints")
    ends = list(chain_ends(workspace, catalog))
    workspace.close()

    assert [(r["caller"], r["path"]) for r in rows] == [(helper, "/acme/orders")]
    [end] = ends
    assert end.caller == helper
    assert [(c["caller"], c["ordinal"], c["name"]) for c in end.consumers] == [
        (_sqs_method("issue"), 1, "sendMessage"),
        (_sqs_method("retry"), 1, "sendMessage"),
    ]


@pytest.mark.pins("chains.a-MODULE-call-never-stops-the-join-walk")
@pytest.mark.parametrize(
    "owner",
    [_SQS_PRODUCER, "com/acme/msg/RequestFactory#"],
    ids=["a-method-named-build", "a-class-whose-build-wraps-the-chain"],
)
def test_a_module_method_named_build_still_joins_the_chain_inside_it(tmp_path: Path, owner: str):
    """The helper is NAMED like the terminal: `sendMessage(build())`, or `sendMessage(
    factory.build())` on a module class whose `build()` wraps the real chain — the
    dolphinscheduler shape (`QuartzJobDetailBuilder.build()` around `newJob(…)…build()`,
    Quartz spec 2026-10-28 §2c). The module's own `build()` has its body here, so the
    producer walk reads through it to the SDK's `build()` inside; stopping at it would pair
    the send with a call no chain walk reaches as a terminal, and the real chain would
    derive nothing, silently. One row, the helper's, as for a helper named anything else."""
    helper, facts = _sqs_built_by_a_helper(["issue"], owner=owner, name="build")
    workspace = _resolve_fluent_walked(tmp_path, facts, _shipped("aws-sqs-sdk"))
    rows = workspace.query("endpoints")
    workspace.close()

    assert [(r["caller"], r["protocol"], r["path"]) for r in rows] == [
        (helper, "sqs", "/acme/orders")
    ]


def test_the_same_method_join_is_unchanged(tmp_path: Path):
    """The inline form the helper test compares against: the request built and sent in one
    method joins through the argument's own `source`, exactly as before the walk was asked."""
    sender = _sqs_method("inline")
    facts = [
        SymbolFact(document_id="doc_1", symbol=_MODULE + _SQS_PRODUCER, construct_kind="class"),
        SymbolFact(
            document_id="doc_1",
            symbol=sender,
            construct_kind="method",
            enclosing=_MODULE + _SQS_PRODUCER,
        ),
        *_sqs_request_chain(sender),
        _sqs_send(sender, 3, source=3),
        MethodReturnFact(document_id="doc_1", method=sender, ordinal=4, value=None),
    ]
    workspace = _resolve_fluent_walked(tmp_path, facts, _shipped("aws-sqs-sdk"))
    rows = workspace.query("endpoints")
    workspace.close()

    assert [(r["caller"], r["protocol"], r["path"]) for r in rows] == [
        (sender, "sqs", "/acme/orders")
    ]


# --- A builder STARTED in a helper and finished by its caller (ruling 5, spec 2026-10-30).
# The root is in one method and the terminal in another, so no root walk ever reaches the
# terminal: the walk goes back from the terminal's receiver, across the helper's return, to
# the root.

_SQS_BUILDER_JVM = "()Lsoftware/amazon/awssdk/services/sqs/model/SendMessageRequest$Builder;"


def _sqs_started_by_a_helper() -> tuple[str, list]:
    """`base(){ return SendMessageRequest.builder().queueUrl(Q); }` and
    `send(){ sqs.sendMessage(base().messageBody("{}").build()); }`. The body is a literal so
    the row's shape needs no declared signature."""
    base = _sqs_method("base", _SQS_BUILDER_JVM)
    send = _sqs_method("send")
    facts = [
        SymbolFact(document_id="doc_1", symbol=_MODULE + _SQS_PRODUCER, construct_kind="class"),
        _declared_method(_SQS_PRODUCER, "base", _SQS_BUILDER_JVM),
        _declared_method(_SQS_PRODUCER, "send", "()V"),
        _call(base, _SQS_REQUEST, "builder", 0, receiver=None, result=1, invoke_kind="static"),
        _call(
            base,
            _SQS_REQUEST,
            "queueUrl",
            1,
            receiver=1,
            result=2,
            arguments=[CallArgument(kind="string", value="https://sqs.eu-west-1/acme/orders")],
        ),
        MethodReturnFact(
            document_id="doc_1",
            method=base,
            ordinal=2,
            value=CallArgument(kind="unresolved", source=2),
        ),
        CallSiteFact(
            document_id="doc_1",
            caller=send,
            target=CallTarget(owner=_SQS_PRODUCER, name="base", descriptor=_SQS_BUILDER_JVM),
            invoke_kind="static",
            ordinal=0,
            receiver=None,
            result=5,
        ),
        CallSiteFact(
            document_id="doc_1",
            caller=send,
            target=CallTarget(
                owner=_SQS_REQUEST,
                name="messageBody",
                descriptor="(Ljava/lang/String;)" + _SQS_BUILDER_JVM[2:],
            ),
            invoke_kind="virtual",
            ordinal=1,
            receiver=5,
            result=6,
            arguments=[CallArgument(kind="string", value="{}")],
        ),
        _call(send, _SQS_REQUEST, "build", 2, receiver=6, result=7),
        _sqs_send(send, 3, source=7),
        MethodReturnFact(document_id="doc_1", method=send, ordinal=4, value=None),
    ]
    return send, facts


@pytest.mark.pins("chains.a-ROOTLESS-terminal-walks-back-across-methods")
def test_a_request_started_in_a_helper_and_sent_by_its_caller_is_one_row(tmp_path: Path):
    """`send` holds the body, the build and the send; `base()` holds the root and the queue.
    The walk from `build()`'s receiver crosses `base()`'s return to `builder()`, folding the
    queue from the helper and the body from the caller: one row, the caller's, with the
    helper's queue."""
    send, facts = _sqs_started_by_a_helper()
    workspace = _resolve_fluent_walked(tmp_path, facts, _shipped("aws-sqs-sdk"))
    found = workspace.query("endpoints")
    workspace.close()

    rows = [(r["path"], r["resolution"]) for r in found]
    assert rows == [("/acme/orders", "resolved")]
    assert [r["caller"] for r in found] == [send]


def _sqs_built_on_branches(count: int, queue: str | None = None) -> list:
    """`base(){ return SendMessageRequest.builder().queueUrl(Q); }` and `send(){ b = base();
    if (x1) b.messageBody("1"); … if (xN) b.messageBody("N"); sqs.sendMessage(b.build()); }`,
    each `messageBody` on its own branch (spec 2026-11-02 rule 9), at the positions javac gives
    them (review 3 re-review, M-B, `probe_r4_sqs.py`). With `queue`, each branched call is
    `queueUrl(queue)` instead."""
    base = _sqs_method("base", _SQS_BUILDER_JVM)
    send = _sqs_method("send")
    build, sent = count + 1, count + 2
    facts: list = [
        SymbolFact(document_id="doc_1", symbol=_MODULE + _SQS_PRODUCER, construct_kind="class"),
        _declared_method(_SQS_PRODUCER, "base", _SQS_BUILDER_JVM),
        _declared_method(_SQS_PRODUCER, "send", "()V"),
        _call(base, _SQS_REQUEST, "builder", 0, receiver=None, result=1, invoke_kind="static"),
        _call(
            base,
            _SQS_REQUEST,
            "queueUrl",
            1,
            receiver=1,
            result=2,
            arguments=[CallArgument(kind="string", value="https://sqs.eu-west-1/acme/orders")],
        ),
        MethodReturnFact(
            document_id="doc_1",
            method=base,
            ordinal=2,
            value=CallArgument(kind="unresolved", source=2),
        ),
        CallSiteFact(
            document_id="doc_1",
            caller=send,
            target=CallTarget(owner=_SQS_PRODUCER, name="base", descriptor=_SQS_BUILDER_JVM),
            invoke_kind="static",
            ordinal=0,
            receiver=None,
            result=5,
            dominator=None,
            on_every_exit=True,
            post_dominator=build,
            reaches_return=True,
        ),
        *[
            CallSiteFact(
                document_id="doc_1",
                caller=send,
                target=CallTarget(
                    owner=_SQS_REQUEST,
                    name="messageBody" if queue is None else "queueUrl",
                    descriptor="(Ljava/lang/String;)" + _SQS_BUILDER_JVM[2:],
                ),
                invoke_kind="virtual",
                ordinal=at,
                receiver=5,
                result=10 + at,
                arguments=[CallArgument(kind="string", value=str(at) if queue is None else queue)],
                dominator=0,
                on_every_exit=False,
                post_dominator=build,
                reaches_return=True,
            )
            for at in range(1, count + 1)
        ],
        _call(send, _SQS_REQUEST, "build", build, receiver=5, result=7).model_copy(
            update={
                "dominator": 0,
                "on_every_exit": True,
                "post_dominator": sent,
                "reaches_return": True,
            }
        ),
        _sqs_send(send, sent, source=7).model_copy(
            update={"dominator": build, "on_every_exit": True, "reaches_return": True}
        ),
        MethodReturnFact(document_id="doc_1", method=send, ordinal=5, value=None),
    ]
    return straight_line(facts)


@pytest.mark.pins("chains.a-PARTIAL-path-keeps-its-row")
def test_a_request_with_two_branched_calls_keeps_its_row_partial(tmp_path: Path):
    """Review 3's re-review, M-B, and rule 4 ("never drop a row"): two `messageBody` calls on
    branches make every path `partial` (ruled 2026-11-03). The walk back still reaches the root
    on each, so the request is sent to the queue: the row is kept, `partial`, never dropped."""
    workspace = _resolve_fluent_walked(tmp_path, _sqs_built_on_branches(2), _shipped("aws-sqs-sdk"))
    found = workspace.query("endpoints")
    workspace.close()
    assert {(r["path"], r["resolution"]) for r in found} == {("/acme/orders", "partial")}


@pytest.mark.pins("fluent.an-INEXACT-chain-end-is-at-most-partial")
def test_a_request_whose_branched_calls_agree_is_still_partial(tmp_path: Path):
    """Two branched `queueUrl` calls that both set the queue the root set: every path gives one
    and the same row, so no difference between rows marks it (`fluent.context.Kept`); only the walk
    back's inexact end does. Two calls on branches set a published part, so the row is
    `partial` (ruled 2026-11-03), never `resolved` (review 3 re-review 2: the two-`messageBody`
    test above no longer tells this rule from the rows-of-one-identity rule)."""
    workspace = _resolve_fluent_walked(
        tmp_path,
        _sqs_built_on_branches(2, queue="https://sqs.eu-west-1/acme/orders"),
        _shipped("aws-sqs-sdk"),
    )
    found = workspace.query("endpoints")
    workspace.close()
    assert {(r["path"], r["resolution"]) for r in found} == {("/acme/orders", "partial")}


@pytest.mark.pins("chains.a-CAPPED-walk-back-keeps-the-terminals-row")
def test_a_request_past_the_path_cap_keeps_one_row(tmp_path: Path):
    """The same with nine branched calls: the window passes the path cap and the walk back
    answers `non_enumerable`, with no chain. The send is still a call to this catalog's
    terminal: one row, whose parts the walk did not read, never `resolved` and never dropped."""
    workspace = _resolve_fluent_walked(tmp_path, _sqs_built_on_branches(9), _shipped("aws-sqs-sdk"))
    found = workspace.query("endpoints")
    workspace.close()
    assert len(found) == 1
    assert found[0]["resolution"] != "resolved"


def test_a_chain_past_the_path_cap_through_a_helper_keeps_its_row(tmp_path: Path):
    """`base(){ return client.get().uri("http://orders/api/x"); }` and `send(){ b = base();
    if (x1) b.header("h", "1"); … if (x9) b.header("h", "9"); b.retrieve(); }`: past the path
    cap, `retrieve` is called on `RequestHeadersSpec`, a type no root returns and no step names,
    where only a step that names no owner (`header`) is called. That other call of the catalog
    on the terminal's owner makes it the catalog's: one row, never `resolved`, never dropped
    (rule 4; review of 2026-12-02)."""
    spec = "org/springframework/web/reactive/function/client/WebClient$RequestHeadersSpec#"
    spec_jvm = "L" + spec.removesuffix("#") + ";"
    base = _sqs_method("base", "()" + spec_jvm)
    send = _sqs_method("send")
    retrieve = 10

    def call(caller: str, owner: str, name: str, jvm: str, ordinal: int, **fields) -> CallSiteFact:
        return CallSiteFact(
            document_id="doc_1",
            caller=caller,
            target=CallTarget(owner=owner, name=name, descriptor=jvm),
            invoke_kind="virtual",
            ordinal=ordinal,
            **fields,
        )

    facts: list = [
        SymbolFact(document_id="doc_1", symbol=_MODULE + _SQS_PRODUCER, construct_kind="class"),
        _declared_method(_SQS_PRODUCER, "base", "()" + spec_jvm),
        _declared_method(_SQS_PRODUCER, "send", "()V"),
        call(
            base,
            _WEBCLIENT_FQN,
            "get",
            "()L" + _WEBCLIENT_SPEC.removesuffix("#") + ";",
            0,
            receiver=90,
            result=1,
        ),
        call(
            base,
            _WEBCLIENT_SPEC,
            "uri",
            "(Ljava/lang/String;[Ljava/lang/Object;)" + spec_jvm,
            1,
            receiver=1,
            result=2,
            arguments=[CallArgument(kind="string", value="http://orders/api/x")],
        ),
        MethodReturnFact(
            document_id="doc_1",
            method=base,
            ordinal=2,
            value=CallArgument(kind="unresolved", source=2),
        ),
        call(
            send,
            _SQS_PRODUCER,
            "base",
            "()" + spec_jvm,
            0,
            receiver=None,
            result=5,
            dominator=None,
            on_every_exit=True,
            post_dominator=retrieve,
            reaches_return=True,
        ),
        *[
            call(
                send,
                spec,
                "header",
                "(Ljava/lang/String;[Ljava/lang/String;)" + spec_jvm,
                at,
                receiver=5,
                result=10 + at,
                arguments=[
                    CallArgument(kind="string", value="h"),
                    CallArgument(kind="string", value=str(at)),
                ],
                dominator=0,
                on_every_exit=False,
                post_dominator=retrieve,
                reaches_return=True,
            )
            for at in range(1, retrieve)
        ],
        call(
            send,
            spec,
            "retrieve",
            "()Lorg/springframework/web/reactive/function/client/WebClient$ResponseSpec;",
            retrieve,
            receiver=5,
            result=7,
            dominator=0,
            on_every_exit=True,
            reaches_return=True,
        ),
        MethodReturnFact(document_id="doc_1", method=send, ordinal=retrieve + 1, value=None),
    ]
    workspace = _resolve_fluent_walked(tmp_path, straight_line(facts), _shipped("spring-webclient"))
    found = workspace.query("endpoints")
    workspace.close()
    assert len(found) == 1
    assert found[0]["resolution"] != "resolved"


_OKHTTP_BUILDER = "okhttp3/Request$Builder#"
_OKHTTP_HELPER = "com/acme/http/Helper#"
_REQ_JVM = "(Ljava/lang/String;)Lokhttp3/Request$Builder;"


def _okhttp_request_helper(callers: dict[str, str]) -> tuple[dict[str, str], list]:
    """`req(String svc){ return new Request.Builder().url("http://" + svc + "/x"); }` and,
    per entry of `callers` (method name to service), `name(){ client.newCall(req(svc).build());
    }`. Returns each caller's symbol by its service."""
    req = _MODULE + method_descriptor(_OKHTTP_HELPER, "req", _REQ_JVM)
    facts: list = [
        SymbolFact(document_id="doc_1", symbol=_MODULE + _OKHTTP_HELPER, construct_kind="class"),
        _declared_method(_OKHTTP_HELPER, "req", _REQ_JVM),
        _call(req, _OKHTTP_BUILDER, "<init>", 0, receiver=2, result=None, invoke_kind="special"),
        CallSiteFact(
            document_id="doc_1",
            caller=req,
            target=CallTarget(
                owner="java/lang/invoke/StringConcatFactory#",
                name="makeConcatWithConstants",
                descriptor="(Ljava/lang/String;)Ljava/lang/String;",
            ),
            invoke_kind="static",
            ordinal=1,
            receiver=None,
            result=19,
            arguments=[CallArgument(kind="parameter", value=0)],
        ),
        _call(
            req,
            _OKHTTP_BUILDER,
            "url",
            2,
            receiver=2,
            result=8,
            arguments=[CallArgument(kind="concat", source=19, value="http://{}/x")],
        ),
        MethodReturnFact(
            document_id="doc_1",
            method=req,
            ordinal=3,
            value=CallArgument(kind="unresolved", source=8),
        ),
    ]
    symbols: dict[str, str] = {}
    for name, service in callers.items():
        caller = _MODULE + method_descriptor(_OKHTTP_HELPER, name, "()V")
        symbols[service] = caller
        facts += [
            _declared_method(_OKHTTP_HELPER, name, "()V"),
            CallSiteFact(
                document_id="doc_1",
                caller=caller,
                target=CallTarget(owner=_OKHTTP_HELPER, name="req", descriptor=_REQ_JVM),
                invoke_kind="static",
                ordinal=0,
                receiver=None,
                result=5,
                arguments=[CallArgument(kind="string", value=service)],
            ),
            _call(caller, _OKHTTP_BUILDER, "build", 1, receiver=5, result=6),
            _call(
                caller,
                "okhttp3/OkHttpClient#",
                "newCall",
                2,
                receiver=99,
                result=20,
                arguments=[CallArgument(kind="instance", source=6, symbol="okhttp3/Request#")],
            ),
            MethodReturnFact(document_id="doc_1", method=caller, ordinal=3, value=None),
        ]
    return symbols, facts


@pytest.mark.pins("chains.a-ROOTLESS-terminal-walks-back-across-methods")
@pytest.mark.pins("values.a-CONSTRUCTION-is-a-whole-chain")
@pytest.mark.pins("fluent.a-chain-walked-back-reads-on-its-own-path")
def test_each_caller_of_a_request_helper_gets_its_own_value(tmp_path: Path):
    """Review Focus 2: one helper, two callers, `"svc-a"` and `"svc-b"`. Each caller's chain
    is read on the path it took into the helper, so each row holds its own caller's service,
    never one row holding both and never a row with the service unread."""
    symbols, facts = _okhttp_request_helper({"a": "svc-a", "b": "svc-b"})
    workspace = _resolve_fluent_walked(tmp_path, facts, _shipped("okhttp"))
    rows = workspace.query("endpoints")
    workspace.close()

    assert sorted((r["caller"], r["peer"]) for r in rows) == [
        (symbols["svc-a"], "svc-a"),
        (symbols["svc-b"], "svc-b"),
    ]
    assert {(r["path"], r["resolution"]) for r in rows} == {("/x", "resolved")}


@pytest.mark.pins("chains.a-REACHED-terminal-is-not-walked-back")
def test_a_terminal_a_root_walk_reached_is_never_walked_twice(tmp_path: Path):
    """The whole chain in one method: the root walk reaches `build()`, so the walk back from
    a terminal no root reached never starts there. One end and one row, not two."""
    sender = _sqs_method("inline")
    facts = [
        SymbolFact(document_id="doc_1", symbol=_MODULE + _SQS_PRODUCER, construct_kind="class"),
        _declared_method(_SQS_PRODUCER, "inline", "()V"),
        *_sqs_request_chain(sender),
        _sqs_send(sender, 3, source=3),
        MethodReturnFact(document_id="doc_1", method=sender, ordinal=4, value=None),
    ]
    catalog = _shipped("aws-sqs-sdk")
    workspace = _resolve_fluent_walked(tmp_path, facts, catalog)
    rows = workspace.query("endpoints")
    ends = list(chain_ends(workspace, catalog))
    workspace.close()

    assert [(r["caller"], r["path"]) for r in rows] == [(sender, "/acme/orders")]
    assert [(end.caller, end.path) for end in ends] == [(sender, None)]


# The final review's Important 1: what the walk back from a rootless terminal costs where
# there is nothing to walk back to. A catalog rooted at `Root.start()` and ended by `send`.
_ROOTED_AT_START = {
    "roots": [{"owner": "com.acme.http.Root", "method": "start"}],
    "steps": [],
    "terminal": ["send"],
}
_ROOT = "com/acme/http/Root#"
_SENDER = "com/acme/http/Sender#"


def _walks_back_counted(
    tmp_path: Path, facts: list, monkeypatch: pytest.MonkeyPatch
) -> tuple[int, int, list]:
    """How many times the walk back was prepared and started, and the rows, for `facts`."""
    counts = {"prepared": 0, "started": 0}
    prepare, start = chains_module._rootless_walk, chains_module._walk_back

    def prepared(*args: Any) -> Any:
        counts["prepared"] += 1
        return prepare(*args)

    def started(*args: Any) -> Any:
        counts["started"] += 1
        return start(*args)

    monkeypatch.setattr(chains_module, "_rootless_walk", prepared)
    monkeypatch.setattr(chains_module, "_walk_back", started)
    workspace = _resolve_fluent(tmp_path, facts, _fluent_catalog(_ROOTED_AT_START))
    rows = workspace.query("endpoints")
    workspace.close()
    return counts["prepared"], counts["started"], rows


@pytest.mark.pins("chains.a-module-calling-no-ROOT-OWNER-walks-nothing-back")
def test_a_module_calling_no_root_owner_tests_no_terminal(tmp_path, monkeypatch):
    """`Sender.send()` is a terminal no root walk reached, but nothing here calls `Root` at
    all, so no chain can start anywhere: the walk back is never even prepared."""
    caller = "com/acme/http/Client#only()."
    facts = [_call(caller, _SENDER, "send", 0, receiver=1, result=2)]

    assert _walks_back_counted(tmp_path, facts, monkeypatch) == (0, 0, [])


@pytest.mark.pins("chains.a-module-with-no-ROOT-CALL-stops-looking-back")
def test_a_module_calling_a_root_owner_but_no_root_stops_at_the_first_terminal(
    tmp_path, monkeypatch
):
    """`Root.configure()` is a call on the root's owner but not a root, so the walk back is
    prepared once, finds no root call in the module, and starts no walk from either
    caller's `send`."""
    first, second = "com/acme/http/Client#first().", "com/acme/http/Client#second()."
    facts = [
        _call(first, _ROOT, "configure", 0, receiver=1, result=2),
        _call(first, _SENDER, "send", 1, receiver=3, result=4),
        _call(second, _SENDER, "send", 0, receiver=1, result=2),
    ]

    assert _walks_back_counted(tmp_path, facts, monkeypatch) == (1, 0, [])


# verbless fluent chains — a root declaring NO `http_method` capture derives
# `method` NULL, resolution not penalised for the missing verb, mirroring
# single_call's own D02 §2 `verbless` row (a topic has no verb). The invented
# catalog below shapes its root as a static factory ("builder", never
# `<init>`) and its terminal through `terminal_via_argument`, deliberately
# mirroring `aws-sqs-sdk.yml`'s real
# `SendMessageRequest.builder()...queueUrl(...)...build()` chain — proving
# the static-root chain-key (`chain_key_of`: a non-`<init>` root's own
# `result`, not its `receiver`) already carries a verbless walk end to end.

ENVELOPE = "com/acme/messaging/Envelope#"
ENVELOPE_PRODUCER = "com/acme/messaging/Producer#"

_VERBLESS_MATCHES = {
    "roots": [
        # No `http_method` in this root's own captures at all — verbless by
        # declaration, not by a read that came back empty.
        {"owner": "com.acme.messaging.Envelope", "method": "builder", "captures": {}},
    ],
    "steps": [
        {"method": "destination", "captures": {"url": "arg0"}},
    ],
    "terminal": [
        {
            "method": "build",
            "terminal_via_argument": {
                "owner": "com.acme.messaging.Producer",
                "method": "send",
            },
        }
    ],
}


def _verbless_chain(caller: str, ordinal: int, destination) -> list:
    """One full builder→destination→build→send chain, `ordinal` offsetting
    every call site so two chains in the same caller never collide on their
    own `receiver`/`result` value ids."""
    base = ordinal * 10
    return [
        _call(
            caller,
            ENVELOPE,
            "builder",
            base,
            receiver=None,
            result=base + 1,
            invoke_kind="static",
        ),
        _call(
            caller,
            ENVELOPE,
            "destination",
            base + 1,
            receiver=base + 1,
            result=base + 2,
            arguments=[destination],
        ),
        _call(caller, ENVELOPE, "build", base + 2, receiver=base + 2, result=base + 3),
        _call(
            caller,
            ENVELOPE_PRODUCER,
            "send",
            base + 3,
            receiver=999,
            result=None,
            arguments=[CallArgument(kind="instance", source=base + 3, symbol=ENVELOPE)],
        ),
    ]


def test_a_verbless_chain_derives_a_null_method_resolved_row(tmp_path: Path):
    """The plain case: the root seeds no verb at all, so `method` reads NULL
    — never a dropped row, and never penalised in `resolution`, exactly as
    single_call's own verbless row (D02 §2, amended)."""
    caller = "com/acme/messaging/Client#publishOnce()."
    facts = _verbless_chain(caller, 0, CallArgument(kind="string", value="orders.created"))
    catalog = _fluent_catalog(_VERBLESS_MATCHES, "invented-verbless-fluent")
    workspace = _resolve_fluent(tmp_path, facts, catalog)
    [endpoint] = [e for e in workspace.query("endpoints") if e["caller"] == caller]
    workspace.close()

    assert endpoint["method"] is None
    assert endpoint["path"] == "orders.created"
    assert endpoint["resolution"] == "resolved"


def test_two_callers_on_one_verbless_address_stay_two_rows(tmp_path: Path):
    """**Two callers are two rows**, and this test asserted the opposite until W27's
    review measured it.

    F5 §6.1 rule 1 is "outbound: never merge — one row per (caller, target), collapse only
    WITHIN one caller, where both sides are observable". The key here spanned every caller
    in the module, so the second chain was `continue`d away: no second row, no `peer`, no
    gap row, no question — strictly worse than the `both` merge W27 deleted, which at
    least carried the caller onto the row that survived. Measured through the shipped
    `spring-resttemplate` catalog at the time: two callers on `GET /shared/path` at two
    hosts produced one row. Six rows came back across the fixture when the key gained
    `caller` and `peer`, four of them calls to genuinely different addresses.

    Dedup within ONE caller still happens, which is what the test below pins: a chain
    reached twice by two arities is one row.
    """
    first_caller = "com/acme/messaging/Client#publishFirst()."
    second_caller = "com/acme/messaging/Client#publishSecond()."
    facts = [
        *_verbless_chain(first_caller, 0, CallArgument(kind="string", value="orders.deleted")),
        *_verbless_chain(second_caller, 1, CallArgument(kind="string", value="orders.deleted")),
    ]
    catalog = _fluent_catalog(_VERBLESS_MATCHES, "invented-verbless-fluent-dedup")
    workspace = _resolve_fluent(tmp_path, facts, catalog)
    rows = [e for e in workspace.query("endpoints") if e["path"] == "orders.deleted"]
    workspace.close()

    assert len(rows) == 2
    assert sorted(str(row["caller"]).split()[-1] for row in rows) == [
        first_caller,
        second_caller,
    ]
    assert {row["method"] for row in rows} == {None}
    assert {row["resolution"] for row in rows} == {"resolved"}


def test_a_verbless_unresolved_row_never_dedups_with_its_twin(tmp_path: Path):
    """The other half: a destination the scanner could not read still
    derives the row (`path` NULL, `resolution: unresolved`), and two such
    calls never collapse into one — SQL's `NULL = NULL` is unknown, not
    true, so `path is not None` never gates the dedup key at all here, and
    each stays its own real 'this method calls something' fact."""
    first_caller = "com/acme/messaging/Client#publishDynamicFirst()."
    second_caller = "com/acme/messaging/Client#publishDynamicSecond()."
    facts = [
        *_verbless_chain(first_caller, 0, CallArgument(kind="unresolved")),
        *_verbless_chain(second_caller, 1, CallArgument(kind="unresolved")),
    ]
    catalog = _fluent_catalog(_VERBLESS_MATCHES, "invented-verbless-fluent-unresolved")
    workspace = _resolve_fluent(tmp_path, facts, catalog)
    rows = [e for e in workspace.query("endpoints") if e["caller"] in (first_caller, second_caller)]
    workspace.close()

    assert len(rows) == 2
    assert all(row["path"] is None and row["resolution"] == "unresolved" for row in rows)
    assert all(row["method"] is None for row in rows)


# --- Task 12 precondition (2E-prep, checkpoint ruling): fluent gains a
# `channel` capture field, resolved through the SAME literal-first,
# `channel_via`-fallback ladder `single_call`/`interface_implementation`
# already use (`shapes.arguments.channel_of`/`linked_channels`) — never
# `url`'s own CP-2 peer/path split, D02 §2d's "a destination is never split
# into a peer". `google-pubsub-publisher.yml`'s real chain is the shape
# this mirrors: `Publisher.newBuilder(...)` is a static-factory root (no
# `<init>`, chain-keyed on its own `result`, Task 11's precondition already
# proved this) whose own arg0 is either a literal topic string (an overload
# that genuinely exists) or a `TopicName.of(project, topic)` linked call —
# read via `channel_via`'s own `{owner, method, arg}` ladder, exactly
# `kafka-consumer.yml`'s `subscribe` row already reads off `List.of`.

PUBLISHER = "com/acme/pubsub/Publisher#"
TOPIC_NAME = "com/acme/pubsub/TopicName#"

_PUBSUB_MATCHES = {
    "roots": [
        {
            "owner": "com.acme.pubsub.Publisher",
            "method": "newBuilder",
            "captures": {"channel": "arg0"},
            "channel_via": [{"owner": "com.acme.pubsub.TopicName", "method": "of", "arg": 1}],
        }
    ],
    "steps": [],
    # `build()` returns the concrete `Publisher` type — no erasure, no
    # `CHECKCAST` — and `publish` is called directly on that same stack
    # value (`build().publish(message)`, real `javap` verified at this
    # task's checkpoint): `build`'s own result IS `publish`'s own receiver,
    # a plain receiver-linked continuation, never the OkHttp/SQS
    # `terminal_via_argument` "built value passed as a DIFFERENT call's
    # argument" shape. `publish` alone is the terminal; `build` needs no
    # entry, D02 §4's "unmatched steps pass through uncaptured".
    "terminal": ["publish"],
}


def _newbuilder_call(
    caller: str, ordinal: int, result: int, channel_arg: CallArgument
) -> CallSiteFact:
    return _call(
        caller,
        PUBLISHER,
        "newBuilder",
        ordinal,
        receiver=None,
        result=result,
        arguments=[channel_arg],
        invoke_kind="static",
    )


def _build_and_publish_calls(caller: str, ordinal: int, builder_result: int) -> list:
    build_result = builder_result + 1
    return [
        _call(caller, PUBLISHER, "build", ordinal, receiver=builder_result, result=build_result),
        _call(
            caller,
            PUBLISHER,
            "publish",
            ordinal + 1,
            receiver=build_result,
            result=None,
            arguments=[CallArgument(kind="unresolved")],
        ),
    ]


def test_a_fluent_root_channel_resolves_the_literal_argument_first(tmp_path: Path):
    """The ladder tries the literal read FIRST — `Publisher.newBuilder`
    genuinely has a same-arity `String` overload alongside the `TopicName`
    one — so a plain string argument resolves without ever consulting
    `channel_via`, exactly `interface_implementation`'s own ladder order."""
    caller = "com/acme/pubsub/Client#publishDirect()."
    facts = [
        _newbuilder_call(
            caller, 0, 1, CallArgument(kind="string", value="projects/p/topics/orders")
        ),
        *_build_and_publish_calls(caller, 1, 1),
    ]
    catalog = _fluent_catalog(_PUBSUB_MATCHES, "invented-pubsub-literal")
    workspace = _resolve_fluent(tmp_path, facts, catalog)
    [endpoint] = [e for e in workspace.query("endpoints") if e["caller"] == caller]
    workspace.close()

    assert endpoint["method"] is None
    assert endpoint["path"] == "projects/p/topics/orders"
    assert endpoint["peer"] is None
    assert endpoint["resolution"] == "resolved"


def test_a_fluent_root_channel_falls_back_to_the_linked_topicname_call(tmp_path: Path):
    """The literal read fails (`newBuilder`'s own arg0 is the compiler's
    `unresolved`, carrying only `source`) — the ladder falls back to the
    declared `channel_via` form, following `source` to `TopicName.of`'s own
    call site and reading its `arg: 1` (the topic id, project at arg 0),
    exactly the checkpoint's real-fixture shape."""
    caller = "com/acme/pubsub/Client#publishViaTopicName()."
    facts = [
        _call(
            caller,
            TOPIC_NAME,
            "of",
            0,
            receiver=None,
            result=5,
            arguments=[
                CallArgument(kind="string", value="p"),
                CallArgument(kind="string", value="orders"),
            ],
            invoke_kind="static",
        ),
        _newbuilder_call(caller, 1, 1, CallArgument(kind="unresolved", source=5)),
        *_build_and_publish_calls(caller, 2, 1),
    ]
    catalog = _fluent_catalog(_PUBSUB_MATCHES, "invented-pubsub-channel-via")
    workspace = _resolve_fluent(tmp_path, facts, catalog)
    [endpoint] = [e for e in workspace.query("endpoints") if e["caller"] == caller]
    workspace.close()

    assert endpoint["path"] == "orders"
    assert endpoint["peer"] is None
    assert endpoint["resolution"] == "resolved"


def test_a_fluent_root_channel_neither_literal_nor_linked_derives_unresolved(tmp_path: Path):
    """Neither the literal nor the linked-call follow reaches an answer (a
    field-held `TopicName` passed straight in, `source: None`) — the row
    still derives, `path` NULL, `resolution: unresolved`, D02 §2's
    unresolved-is-an-answer, never a dropped row."""
    caller = "com/acme/pubsub/Client#publishDynamic()."
    facts = [
        _newbuilder_call(caller, 0, 1, CallArgument(kind="unresolved")),
        *_build_and_publish_calls(caller, 1, 1),
    ]
    catalog = _fluent_catalog(_PUBSUB_MATCHES, "invented-pubsub-unresolved")
    workspace = _resolve_fluent(tmp_path, facts, catalog)
    [endpoint] = [e for e in workspace.query("endpoints") if e["caller"] == caller]
    workspace.close()

    assert endpoint["path"] is None
    assert endpoint["peer"] is None
    assert endpoint["resolution"] == "unresolved"


def test_a_fluent_root_declaring_channel_via_without_a_channel_capture_is_refused_at_run_start(
    tmp_path: Path,
):
    """`channel_via` says HOW to read an instance already named by
    `channel` — it is not itself a position, mirroring `single_call`'s own
    `channel_via`-without-`channel_arg` refusal (D02 §2h)."""
    matches = {
        "roots": [
            {
                "owner": "com.acme.pubsub.Publisher",
                "method": "newBuilder",
                "captures": {},
                "channel_via": [{"owner": "com.acme.pubsub.TopicName", "method": "of", "arg": 1}],
            }
        ],
        "steps": [],
        "terminal": [{"method": "build", "terminal_via_argument": True}],
    }
    catalog = _fluent_catalog(matches, "invented-pubsub-channel-via-no-position")
    write_fact_file(tmp_path / "facts" / "Client.jsonl", _document(), straight_line([]))
    workspace = DuckDbWorkspace(tmp_path / "ws.duckdb")
    workspace.load_facts(tmp_path / "facts")

    with pytest.raises(CatalogError) as raised:
        derive_endpoints(workspace, [catalog], capabilities=FLUENT_CAPABILITIES)
    workspace.close()

    assert "invented-pubsub-channel-via-no-position.yml" in str(raised.value)


def test_a_malformed_channel_via_entry_on_a_fluent_root_is_refused_at_run_start(tmp_path: Path):
    """Each declared `channel_via` entry must be `{owner, method, arg:
    int|"all_strings"}` — the same shape discipline
    `single_call`/`interface_implementation` already keep, checked once at
    `run` start rather than a crash the first time a call site reaches it."""
    matches = {
        "roots": [
            {
                "owner": "com.acme.pubsub.Publisher",
                "method": "newBuilder",
                "captures": {"channel": "arg0"},
                "channel_via": [{"method": "of", "arg": 1}],  # missing owner
            }
        ],
        "steps": [],
        "terminal": [{"method": "build", "terminal_via_argument": True}],
    }
    catalog = _fluent_catalog(matches, "invented-pubsub-bad-channel-via")
    write_fact_file(tmp_path / "facts" / "Client.jsonl", _document(), straight_line([]))
    workspace = DuckDbWorkspace(tmp_path / "ws.duckdb")
    workspace.load_facts(tmp_path / "facts")

    with pytest.raises(CatalogError) as raised:
        derive_endpoints(workspace, [catalog], capabilities=FLUENT_CAPABILITIES)
    workspace.close()

    assert "invented-pubsub-bad-channel-via.yml" in str(raised.value)


# --- `url_via` (A2 Task 8, spec §12): the `channel_via` ladder on the `url` capture ---
#
# The JDK client's address step is `uri(URI)`, and its argument is never a string: the
# `URI` comes from `URI.create("…")` or `new URI("…")`, so the step reads the compiler's
# `unresolved`/`instance` argument carrying only a `source`. `url_via` follows that
# source to the linked call in this same method and reads ITS argument as the address —
# `linked_channels`, the very call `channel_via` makes, with the answer fed to `url_of`
# as a string literal so the peer/path split and the `base` composition see it exactly
# as a literal written at the capture.

JDK_REQUEST = "java/net/http/HttpRequest#"
JDK_BUILDER = "java/net/http/HttpRequest$Builder#"
JDK_CLIENT = "java/net/http/HttpClient#"
JDK_URI = "java/net/URI#"

_JDK_SHAPED_MATCHES = {
    "roots": [
        {
            "owner": "java.net.http.HttpRequest",
            "method": "newBuilder",
            "captures": {"http_method": "GET", "url": "arg0"},
            "url_via": [
                {"owner": "java.net.URI", "method": "create", "arg": 0},
                {"owner": "java.net.URI", "method": "<init>", "arg": 0},
            ],
        }
    ],
    "steps": [
        {
            "method": "uri",
            "captures": {"url": "arg0"},
            "url_via": [
                {"owner": "java.net.URI", "method": "create", "arg": 0},
                {"owner": "java.net.URI", "method": "<init>", "arg": 0},
            ],
        },
        {"method": "GET", "captures": {"http_method": "GET"}},
    ],
    "terminal": [
        {
            "method": "build",
            "terminal_via_argument": {
                "owner": "java.net.http.HttpClient",
                "method": ["send", "sendAsync"],
            },
        }
    ],
}


def _send(caller: str, ordinal: int, built: int, name: str = "send") -> CallSiteFact:
    """`client.send(request, handler)` / `sendAsync(…)`: the built request at argument 0,
    joined to `build()` through `source` alone."""
    return _call(
        caller,
        JDK_CLIENT,
        name,
        ordinal,
        receiver=99,
        result=ordinal + 100,
        arguments=[
            CallArgument(kind="unresolved", source=built),
            CallArgument(kind="unresolved", source=98),
        ],
    )


def _shipped(catalog_id: str) -> Catalog:
    return next(c for c in YamlCatalogSource(CATALOGS_DIR).load() if c.id == catalog_id)


def test_a_uri_step_reads_its_address_off_the_uri_create_call_it_was_handed(tmp_path: Path):
    """The positive half: `newBuilder().uri(URI.create("https://h/p")).build()` handed to
    `sendAsync`. The step's argument is `unresolved`+`source`; the ladder follows the
    source to `URI.create`'s own site and reads its argument 0, and the row carries the
    peer and path split off it exactly as a literal `uri("https://h/p")` would. The root's
    own `url: arg0` read nothing (`newBuilder()` takes no argument) and the step
    overwrote it — last wins. `sendAsync` is the SECOND name of the terminal's `method`
    list, which is what lets one `build` entry join either executing call."""
    caller = "com/acme/http/Client#viaCreate()."
    facts = [
        _call(caller, JDK_REQUEST, "newBuilder", 0, receiver=None, result=2, invoke_kind="static"),
        _call(
            caller,
            JDK_URI,
            "create",
            1,
            receiver=None,
            result=6,
            arguments=[CallArgument(kind="string", value="https://h/p")],
            invoke_kind="static",
        ),
        _call(
            caller,
            JDK_BUILDER,
            "uri",
            2,
            receiver=2,
            result=7,
            arguments=[CallArgument(kind="unresolved", source=6)],
        ),
        _call(caller, JDK_BUILDER, "build", 3, receiver=7, result=20),
        _send(caller, 4, built=20, name="sendAsync"),
    ]
    workspace = _resolve_fluent(tmp_path, facts, _fluent_catalog(_JDK_SHAPED_MATCHES))
    rows = workspace.query("endpoints")
    workspace.close()

    assert [(r["method"], r["peer"], r["path"], r["resolution"]) for r in rows] == [
        ("GET", "h", "/p", "resolved")
    ]


def test_a_root_handed_a_constructed_uri_reads_its_address_off_the_constructor(tmp_path: Path):
    """`newBuilder(new URI("https://h/p")).GET().build()` handed to `send`: the root's
    argument is an `instance` whose `source` is the constructor's own `receiver` (CP-3:
    a constructor's `result` is void), and the `<init>` form of the ladder joins on
    exactly that — `linked_constructor`'s own rule, shared with `channel_via`. Run on
    the SHIPPED catalog, whose form is `{<init>, arg: 0, arity: 1}` (fix round 1): the
    one-argument constructor is exactly the arity, so it is followed."""
    caller = "com/acme/http/Client#viaConstructor()."
    facts = [
        _call(
            caller,
            JDK_URI,
            "<init>",
            0,
            receiver=4,
            result=None,
            arguments=[CallArgument(kind="string", value="https://h/p")],
            invoke_kind="special",
        ),
        _call(
            caller,
            JDK_REQUEST,
            "newBuilder",
            1,
            receiver=None,
            result=9,
            arguments=[CallArgument(kind="instance", source=4, symbol=JDK_URI)],
            invoke_kind="static",
        ),
        _call(caller, JDK_BUILDER, "GET", 2, receiver=9, result=10),
        _call(caller, JDK_BUILDER, "build", 3, receiver=10, result=11),
        _send(caller, 4, built=11),
    ]
    workspace = _resolve_fluent(tmp_path, facts, _shipped("jdk-httpclient"))
    rows = workspace.query("endpoints")
    workspace.close()

    assert [(r["method"], r["peer"], r["path"], r["resolution"]) for r in rows] == [
        ("GET", "h", "/p", "resolved")
    ]


@pytest.mark.declines("jdk-httpclient")
@pytest.mark.pins("fluent.url-via-follows-only-a-declared-call")
def test_a_uri_from_a_call_no_url_via_form_names_derives_an_unresolved_address(tmp_path: Path):
    """§10 near-miss for the SHIPPED `jdk-httpclient` catalog. Every conjunct of the
    positive holds — a real `newBuilder`, `uri`, `build`, `send` — and the only thing
    different is WHOSE `create` produced the URI: `com.acme.net.Urls.create("https://h/p")`,
    a helper on another type, same method name, a string at argument 0. The ladder's form
    names `java.net.URI` and the linked call's owner is not that, so the form does not
    join and the address is unread: `path` NULL at `unresolved`.

    The guard is the OWNER comparison in `linked_constructor`. Without it the ladder
    would follow any same-named call the value happens to come from and publish
    `/p` at `resolved` for a URL a helper this catalog knows nothing about built — a
    resolved address on evidence about a different type."""
    caller = "com/acme/http/Client#viaHelper()."
    facts = [
        _call(caller, JDK_REQUEST, "newBuilder", 0, receiver=None, result=2, invoke_kind="static"),
        _call(
            caller,
            "com/acme/net/Urls#",
            "create",
            1,
            receiver=None,
            result=6,
            arguments=[CallArgument(kind="string", value="https://h/p")],
            invoke_kind="static",
        ),
        _call(
            caller,
            JDK_BUILDER,
            "uri",
            2,
            receiver=2,
            result=7,
            arguments=[CallArgument(kind="unresolved", source=6)],
        ),
        _call(caller, JDK_BUILDER, "build", 3, receiver=7, result=20),
        _send(caller, 4, built=20),
    ]
    workspace = _resolve_fluent(tmp_path, facts, _shipped("jdk-httpclient"))
    rows = workspace.query("endpoints")
    workspace.close()

    assert [(r["method"], r["peer"], r["path"], r["resolution"]) for r in rows] == [
        ("GET", None, None, "unresolved")
    ]


def test_a_multi_argument_uri_constructor_is_not_read_as_an_address(tmp_path: Path):
    """A via form's `arity` (fix round 1), pinned on the SHIPPED catalog: `new
    URI("https", "h", "/p", null)` puts the SCHEME at argument 0, and `jdk-httpclient.yml`'s
    `<init>` form declares `arity: 1`, so the four-argument constructor matches no form
    and the constructed URI reads as unread — `path` NULL at `unresolved`, never `https`
    at `resolved`, which is what the form matched on owner and method alone published.
    `test_a_root_handed_a_constructed_uri_reads_its_address_off_the_constructor` is the
    one-argument positive on the same shipped form, and the live `fetchSeventh` row."""
    caller = "com/acme/http/Client#viaParts()."
    facts = [
        _call(
            caller,
            JDK_URI,
            "<init>",
            0,
            receiver=4,
            result=None,
            arguments=[
                CallArgument(kind="string", value="https"),
                CallArgument(kind="string", value="h"),
                CallArgument(kind="string", value="/p"),
                CallArgument(kind="null"),
            ],
            invoke_kind="special",
        ),
        _call(
            caller,
            JDK_REQUEST,
            "newBuilder",
            1,
            receiver=None,
            result=9,
            arguments=[CallArgument(kind="instance", source=4, symbol=JDK_URI)],
            invoke_kind="static",
        ),
        _call(caller, JDK_BUILDER, "build", 2, receiver=9, result=11),
        _send(caller, 3, built=11),
    ]
    workspace = _resolve_fluent(tmp_path, facts, _shipped("jdk-httpclient"))
    rows = workspace.query("endpoints")
    workspace.close()

    assert [(r["method"], r["peer"], r["path"], r["resolution"]) for r in rows] == [
        ("GET", None, None, "unresolved")
    ]


@pytest.mark.declines("jdk-httpclient")
@pytest.mark.pins("fluent.root-is-a-declared-request-starter")
def test_a_builder_method_the_jdk_does_not_declare_roots_no_request(tmp_path: Path):
    """§10 near-miss for the SHIPPED `jdk-httpclient` catalog: `HttpRequest.builder()` —
    the name every other Java builder answers to, on the RIGHT owner, with a real
    `uri`/`build`/`send` chain after it — is a method the JDK does not declare
    (`javap --module java.net.http`: `newBuilder` in three overloads and nothing else
    static). The root matches owner AND method; on the owner alone every static call on
    `HttpRequest` would mint a request the platform never builds."""
    caller = "com/acme/http/Client#viaGuessedName()."
    facts = [
        _call(caller, JDK_REQUEST, "builder", 0, receiver=None, result=2, invoke_kind="static"),
        _call(
            caller,
            JDK_URI,
            "create",
            1,
            receiver=None,
            result=6,
            arguments=[CallArgument(kind="string", value="https://h/p")],
            invoke_kind="static",
        ),
        _call(
            caller,
            JDK_BUILDER,
            "uri",
            2,
            receiver=2,
            result=7,
            arguments=[CallArgument(kind="unresolved", source=6)],
        ),
        _call(caller, JDK_BUILDER, "build", 3, receiver=7, result=20),
        _send(caller, 4, built=20),
    ]
    workspace = _resolve_fluent(tmp_path, facts, _shipped("jdk-httpclient"))
    rows = workspace.query("endpoints")
    workspace.close()

    assert rows == []


APACHE_BUILDER = "org/apache/hc/core5/http/io/support/ClassicRequestBuilder#"
APACHE_CLIENT = "org/apache/hc/client5/http/impl/classic/CloseableHttpClient#"
APACHE_POST = "org/apache/hc/client5/http/classic/methods/HttpPost#"


def _execute(caller: str, ordinal: int, request: int) -> CallSiteFact:
    """`client.execute(request, handler)`: the request at argument 0, joined by `source`."""
    return _call(
        caller,
        APACHE_CLIENT,
        "execute",
        ordinal,
        receiver=9,
        result=ordinal + 100,
        arguments=[
            CallArgument(kind="instance", source=request, symbol=APACHE_POST),
            CallArgument(kind="lambda", source=11, symbol=f"{caller[:-2]}$0()."),
        ],
    )


def test_a_constructed_request_handed_to_execute_is_issued(tmp_path: Path):
    """The constructor form (fix round 1): `new HttpPost("https://h/p")` handed straight
    to `execute`, no `build()` between — a `<init>` root that is itself the terminal.
    The join reads the row's CHAIN KEY (CP-3): a constructor's `result` is void and the
    constructed value's id is its `receiver`, which is what `execute`'s argument `source`
    names. Reading `result` there made every such chain derive nothing — measured on the
    fixture before the fix. The paired near-miss is the abandoned-builder one: a
    constructed request nobody hands to `execute` still derives nothing."""
    caller = "com/acme/http/Client#viaConstructorForm()."
    facts = [
        _call(
            caller,
            APACHE_POST,
            "<init>",
            0,
            receiver=2,
            result=None,
            arguments=[CallArgument(kind="string", value="https://h/p")],
            invoke_kind="special",
        ),
        _execute(caller, 1, request=2),
    ]
    workspace = _resolve_fluent(tmp_path, facts, _shipped("apache-httpclient"))
    rows = workspace.query("endpoints")
    workspace.close()

    assert [(r["method"], r["peer"], r["path"], r["resolution"]) for r in rows] == [
        ("POST", "h", "/p", "resolved")
    ]


def test_a_constructed_request_handed_to_execute_open_is_issued(tmp_path: Path):
    """`executeOpen(HttpHost, ClassicHttpRequest, HttpContext)` — the classic client's
    streaming call, a `default` method on the `HttpClient` interface since 5.2 that
    `CloseableHttpClient` inherits — issues the request exactly as `execute` does (fix
    round 2: the terminal named `execute` alone, so a request handed to `executeOpen`
    derived nothing while the catalog claimed every executing overload). The request is
    argument 1 here, behind the `HttpHost`, which the join does not care about — it reads
    every argument's `source`."""
    caller = "com/acme/http/Client#viaExecuteOpen()."
    facts = [
        _call(
            caller,
            APACHE_POST,
            "<init>",
            0,
            receiver=2,
            result=None,
            arguments=[CallArgument(kind="string", value="https://h/p")],
            invoke_kind="special",
        ),
        _call(
            caller,
            "org/apache/hc/client5/http/classic/HttpClient#",
            "executeOpen",
            1,
            receiver=9,
            result=12,
            arguments=[
                CallArgument(kind="unresolved", source=7),
                CallArgument(kind="instance", source=2, symbol=APACHE_POST),
                CallArgument(kind="null"),
            ],
        ),
    ]
    workspace = _resolve_fluent(tmp_path, facts, _shipped("apache-httpclient"))
    rows = workspace.query("endpoints")
    workspace.close()

    assert [(r["method"], r["peer"], r["path"], r["resolution"]) for r in rows] == [
        ("POST", "h", "/p", "resolved")
    ]


def test_a_constructed_request_never_executed_derives_nothing(tmp_path: Path):
    """The constructor form's abandoned half: `new HttpPost("https://h/p")` built and
    dropped is not a call anyone makes, exactly as an abandoned `build()` is."""
    caller = "com/acme/http/Client#constructedAndDropped()."
    facts = [
        _call(
            caller,
            APACHE_POST,
            "<init>",
            0,
            receiver=2,
            result=None,
            arguments=[CallArgument(kind="string", value="https://h/p")],
            invoke_kind="special",
        ),
    ]
    workspace = _resolve_fluent(tmp_path, facts, _shipped("apache-httpclient"))
    rows = workspace.query("endpoints")
    workspace.close()

    assert rows == []


@pytest.mark.pins("catalog.apache-httpclient.setUri-RETURNS-its-receiver")
def test_a_statement_style_set_uri_is_the_request_built(tmp_path: Path):
    """Review 3 re-review (out of scope, a false `resolved`): `b = ClassicRequestBuilder.get(
    "http://svc/a"); b.setUri("http://svc/b"); http.execute(b.build());`. `setUri` returns the
    builder it was called on (`aload_0; areturn`, `javap -c` of httpcore5 5.2.4), so the
    statement-style call configures the request: it is sent to `/b`, and no `/a` row is
    published."""
    caller = "com/acme/http/Client#stmt()."
    facts = [
        _call(
            caller,
            APACHE_BUILDER,
            "get",
            0,
            receiver=None,
            result=1,
            arguments=[CallArgument(kind="string", value="http://svc/a")],
            invoke_kind="static",
        ),
        _call(
            caller,
            APACHE_BUILDER,
            "setUri",
            1,
            receiver=1,
            result=2,
            arguments=[CallArgument(kind="string", value="http://svc/b")],
        ),
        _call(caller, APACHE_BUILDER, "build", 2, receiver=1, result=3),
        _call(
            caller,
            APACHE_CLIENT,
            "execute",
            3,
            receiver=9,
            result=4,
            arguments=[CallArgument(kind="unresolved", source=3)],
        ),
    ]
    workspace = _resolve_fluent(tmp_path, straight_line(facts), _shipped("apache-httpclient"))
    rows = workspace.query("endpoints")
    workspace.close()

    assert [(r["method"], r["peer"], r["path"], r["resolution"]) for r in rows] == [
        ("GET", "svc", "/b", "resolved")
    ]


# **Rule 9 in the forward chain walk** (review 3 re-review, the walk's branch blindness): a
# statement-style call the walk folds into the chain in place (void, or `returns_receiver`)
# that is not on the terminal's `dominator` chain forks the chain — a row with it and a row
# without — by the same split and proof the value walk uses (`values.Flow`). Positions are the
# ones javac 21 gives the review's `r4/src/q/Calls.java`, read off the extractor's output.


def _placed_at(fact: CallSiteFact, dominator, every, post, returns=True, group=None):
    return fact.model_copy(
        update={
            "dominator": dominator,
            "on_every_exit": every,
            "post_dominator": post,
            "reaches_return": returns,
            "loop_group": group,
        }
    )


def _apache_set_uris(
    caller: str, uris: list[str], places: dict[int, tuple], build_at: int | None = None
) -> list:
    """`b = ClassicRequestBuilder.get("http://svc/a"); b.setUri(u1); …; http.execute(b.build())`,
    each site at its stated place (`places[ordinal] = (dominator, on_every_exit,
    post_dominator[, reaches_return[, loop_group]])`)."""
    build = len(uris) + 1 if build_at is None else build_at
    sites = [
        _call(
            caller,
            APACHE_BUILDER,
            "get",
            0,
            receiver=None,
            result=3,
            arguments=[CallArgument(kind="string", value="http://svc/a")],
            invoke_kind="static",
        ),
        *[
            _call(
                caller,
                APACHE_BUILDER,
                "setUri",
                at,
                receiver=3,
                result=10 + at,
                arguments=[CallArgument(kind="string", value=uri)],
            )
            for at, uri in enumerate(uris, start=1)
            if at != build
        ],
        _call(caller, APACHE_BUILDER, "build", build, receiver=3, result=50),
        _call(
            caller,
            APACHE_CLIENT,
            "execute",
            build + 1,
            receiver=9,
            result=51,
            arguments=[CallArgument(kind="unresolved", source=50)],
        ),
    ]
    if build_at is not None:
        sites += [
            _call(
                caller,
                APACHE_BUILDER,
                "setUri",
                build_at + 2,
                receiver=3,
                result=60,
                arguments=[CallArgument(kind="string", value=uris[-1])],
            )
        ]
    return [_placed_at(site, *places[site.ordinal]) for site in sites]


def _apache_rows(tmp_path: Path, facts: list) -> list[tuple]:
    workspace = _resolve_fluent(tmp_path, facts, _shipped("apache-httpclient"))
    rows = workspace.query("endpoints")
    workspace.close()
    return sorted((r["method"], r["path"], r["resolution"]) for r in rows)


@pytest.mark.pins("chains.a-folded-call-NOT-on-every-path-to-the-terminal-FORKS")
def test_a_set_uri_on_one_branch_gives_a_row_with_it_and_one_without(tmp_path: Path):
    """`if (x) b.setUri("http://svc/b")`: the setter is not on `build()`'s dominator chain, so
    a run builds the request with it and a run builds it without. Two rows, both `resolved`:
    `/a` and `/b`. Before, the walk folded the setter into every path: `/b` alone."""
    facts = _apache_set_uris(
        "com/acme/http/Calls#oneBranch().",
        ["http://svc/b"],
        {0: (None, True, 2), 1: (0, False, 2), 2: (0, True, 3), 3: (2, True, None)},
    )
    assert _apache_rows(tmp_path, facts) == [("GET", "/a", "resolved"), ("GET", "/b", "resolved")]


@pytest.mark.pins("chains.two-or-more-FORKS-make-every-row-partial")
def test_two_set_uris_on_branches_make_every_row_partial(tmp_path: Path):
    """`if (x) b.setUri(".../b"); if (y) b.setUri(".../c");`: two calls on branches, so every
    row from the fork is `partial` (ruled 2026-11-03, "A: every row partial")."""
    facts = _apache_set_uris(
        "com/acme/http/Calls#twoBranches().",
        ["http://svc/b", "http://svc/c"],
        {
            0: (None, True, 3),
            1: (0, False, 3),
            2: (0, False, 3),
            3: (0, True, 4),
            4: (3, True, None),
        },
    )
    assert _apache_rows(tmp_path, facts) == [
        ("GET", "/a", "partial"),
        ("GET", "/b", "partial"),
        ("GET", "/c", "partial"),
    ]


@pytest.mark.pins(
    "chains.the-row-WITH-a-forked-call-needs-the-terminal-on-its-post-dominator-chain"
)
def test_a_set_uri_before_an_early_return_gives_its_row_partial(tmp_path: Path):
    """`if (x) { b.setUri(".../b"); return; } http.execute(b.build())`: `build()` is not on the
    setter's `post_dominator` chain, so no run builds the request with `/b`: that row is
    `partial`; `/a` is `resolved`."""
    facts = _apache_set_uris(
        "com/acme/http/Calls#early().",
        ["http://svc/b"],
        {0: (None, True, None), 1: (0, False, None), 2: (0, False, 3), 3: (2, False, None)},
    )
    assert _apache_rows(tmp_path, facts) == [("GET", "/a", "resolved"), ("GET", "/b", "partial")]


@pytest.mark.pins("chains.a-folded-call-AFTER-the-terminal-in-its-LOOP-forks")
def test_a_set_uri_after_the_build_in_its_loop_gives_its_row_partial(tmp_path: Path):
    """`for (…) { http.execute(b.build()); b.setUri(".../b"); }`: the setter comes after the
    build but shares its loop group, so it can run before a later build (the value walk's
    loop-later rule): two rows, `/a` `resolved` — the first time round — and `/b` `partial`."""
    facts = _apache_set_uris(
        "com/acme/http/Calls#loop().",
        ["http://svc/b"],
        {
            0: (None, True, None),
            1: (0, False, 2, True, 1),
            2: (1, False, 3, True, 1),
            3: (2, False, None, True, 1),
        },
        build_at=1,
    )
    assert _apache_rows(tmp_path, facts) == [("GET", "/a", "resolved"), ("GET", "/b", "partial")]


def test_an_okhttp_post_on_one_branch_gives_a_get_row_and_a_post_row(tmp_path: Path):
    """The shipped `okhttp` catalog: `b = new Request.Builder(); b.url(u); if (x) b.post(body);
    client.newCall(b.build())` — `GET` without the call, `POST` with it, both `resolved`."""
    caller = "com/acme/http/Client#maybePost()."
    builder = "okhttp3/Request$Builder#"
    sites = [
        _call(caller, builder, "<init>", 0, receiver=2, result=None, invoke_kind="special"),
        _call(
            caller,
            builder,
            "url",
            1,
            receiver=2,
            result=8,
            arguments=[CallArgument(kind="string", value="https://h/orders")],
        ),
        _call(
            caller,
            builder,
            "post",
            2,
            receiver=2,
            result=9,
            arguments=[CallArgument(kind="instance", source=5, symbol=ORDER_REQUEST)],
        ),
        _call(caller, builder, "build", 3, receiver=2, result=14),
        _call(
            caller,
            "okhttp3/OkHttpClient#",
            "newCall",
            4,
            receiver=99,
            result=104,
            arguments=[CallArgument(kind="unresolved", source=14)],
        ),
    ]
    places = {
        0: (None, True, 1),
        1: (0, True, 3),
        2: (1, False, 3),
        3: (1, True, 4),
        4: (3, True, None),
    }
    workspace = _resolve_fluent(
        tmp_path, [_placed_at(site, *places[site.ordinal]) for site in sites], _shipped("okhttp")
    )
    rows = sorted((r["method"], r["path"], r["resolution"]) for r in workspace.query("endpoints"))
    workspace.close()
    assert rows == [("GET", "/orders", "resolved"), ("POST", "/orders", "resolved")]


# The several-splits rule counts only the splits that set a part the row publishes (ruled by the
# user 2026-11-03, option A). `tag` captures `note`, a part no row of this reader shows.
_TAGGED_MATCHES = {
    "roots": [
        {
            "owner": "com.acme.http.Request$Builder",
            "method": "<init>",
            "captures": {"http_method": "GET", "url": "arg0"},
        }
    ],
    "steps": [
        {"method": "url", "returns_receiver": True, "captures": {"url": "arg0"}},
        {"method": "tag", "returns_receiver": True, "captures": {"note": "arg0"}},
    ],
    "terminal": [{"method": "build", "terminal_via_argument": True}],
}


def _url_and_tag_on_branches(caller: str, second: str = "tag") -> list:
    """`b = new Builder("https://h/a"); if (x) b.url("https://h/b"); if (y) b.<second>(…);
    newCall(b.build())`, at the positions javac gives two independent `if`s."""
    sites = [
        _call(
            caller,
            BUILDER,
            "<init>",
            0,
            receiver=2,
            result=None,
            arguments=[CallArgument(kind="string", value="https://h/a")],
            invoke_kind="special",
        ),
        _url(caller, 1, "https://h/b", result=8),
        _call(
            caller,
            BUILDER,
            second,
            2,
            receiver=2,
            result=9,
            arguments=[
                CallArgument(kind="string", value="https://h/c" if second == "url" else "t")
            ],
        ),
        _call(caller, BUILDER, "build", 3, receiver=2, result=14),
        _new_call(caller, 4, request=14),
    ]
    places = {
        0: (None, True, 3),
        1: (0, False, 3),
        2: (0, False, 3),
        3: (0, True, 4),
        4: (3, True, None),
    }
    return [_placed_at(site, *places[site.ordinal]) for site in sites]


@pytest.mark.pins("chains.a-split-setting-NO-PUBLISHED-part-does-not-count")
def test_a_branched_call_setting_no_published_part_leaves_one_split(tmp_path: Path):
    """`if (x) b.url(".../b"); if (y) b.tag("t");`: `tag` sets `note`, which no column of the
    row shows, so it is no split for that row (the user's ruling of 2026-11-03, option A). One
    split remains, and the one-split rules apply: `/a` and `/b`, both `resolved`."""
    rows = _rows_of(
        tmp_path, _url_and_tag_on_branches("com/acme/http/Client#tagged()."), _TAGGED_MATCHES
    )
    assert sorted(rows) == [
        ("GET", "/a", "h", "resolved"),
        ("GET", "/b", "h", "resolved"),
    ]


def test_two_branched_calls_setting_the_path_still_make_every_row_partial(tmp_path: Path):
    """The near-miss: `if (x) b.url(".../b"); if (y) b.url(".../c");` — both set the path,
    which the row publishes: every row `partial`."""
    rows = _rows_of(
        tmp_path,
        _url_and_tag_on_branches("com/acme/http/Client#twoUrls().", second="url"),
        _TAGGED_MATCHES,
    )
    assert {resolution for _, _, _, resolution in rows} == {"partial"}


@pytest.mark.pins("chains.a-reader-with-NO-DECLARED-PARTS-counts-every-split")
def test_a_reader_stating_no_published_parts_counts_every_split(tmp_path: Path):
    """A reader that states no published parts (`chain_ends(…, published=None)`) keeps counting
    every split: the same `url` + `tag` chain ends inexact, both ends."""
    workspace = _resolve_fluent(
        tmp_path,
        _url_and_tag_on_branches("com/acme/http/Client#tagged()."),
        _fluent_catalog(_TAGGED_MATCHES, "invented-receiver"),
    )
    catalog = _fluent_catalog(_TAGGED_MATCHES, "invented-receiver")
    counted_all = {end.inexact for end in chain_ends(workspace, catalog)}
    stated = {end.inexact for end in chain_ends(workspace, catalog, published=frozenset({"url"}))}
    workspace.close()
    assert (counted_all, stated) == ({True}, {False})


@pytest.mark.pins("chains.the-PATH-CAP-counts-splits-across-CHAINED-forks")
def test_the_path_cap_counts_splits_across_chained_forks(tmp_path: Path):
    """The forward walk's cap counts the WHOLE path, as the value walk's does: five guarded
    `tag` calls before a forking `url`, and five more on its result before `build()` — 2^10
    paths on the whole chain. The second fork passes the cap and gives one path for each the
    first gave: 32 chain ends, never 1,024."""
    caller = "com/acme/http/Client#chained()."
    matches = {
        **_TAGGED_MATCHES,
        "steps": [
            {"method": "url", "captures": {"url": "arg0"}},
            {"method": "tag", "returns_receiver": True, "captures": {"note": "arg0"}},
        ],
    }
    tag = lambda at, receiver: _call(
        caller,
        BUILDER,
        "tag",
        at,
        receiver=receiver,
        result=100 + at,
        arguments=[CallArgument(kind="string", value=str(at))],
    )
    sites = [
        _call(
            caller,
            BUILDER,
            "<init>",
            0,
            receiver=2,
            result=None,
            arguments=[CallArgument(kind="string", value="https://h/a")],
            invoke_kind="special",
        ),
        *[tag(at, 2) for at in range(1, 6)],
        _call(
            caller,
            BUILDER,
            "url",
            6,
            receiver=2,
            result=30,
            arguments=[CallArgument(kind="string", value="https://h/b")],
        ),
        *[tag(at, 30) for at in range(7, 12)],
        _call(caller, BUILDER, "build", 12, receiver=30, result=14),
        _new_call(caller, 13, request=14),
    ]
    places = {
        0: (None, True, 6),
        **{at: (0, False, 6) for at in range(1, 6)},
        6: (0, True, 12),
        **{at: (6, False, 12) for at in range(7, 12)},
        12: (6, True, 13),
        13: (12, True, None),
    }
    workspace = _resolve_fluent(
        tmp_path,
        [_placed_at(site, *places[site.ordinal]) for site in sites],
        _fluent_catalog(matches, "invented-receiver"),
    )
    ends = list(chain_ends(workspace, _fluent_catalog(matches, "invented-receiver")))
    workspace.close()
    assert len(ends) == 32


# **Rule 9 fix round 4** (review 3 re-review 2): a split whose parts are not known counts (C-1),
# the forward walk follows a hand-off of the chain's value by rules 1 and 2 (C-2), and a call on
# a skipped call's result is no split of its own (m-1). Positions are the ones javac 21 gives the
# review's `r4/src/q/Calls{2,3,4}.java`, read off the extractor's output.

_HTTP_OWNER = "com/acme/http/Calls#"
_SET_B_JVM = "(Lorg/apache/hc/core5/http/io/support/ClassicRequestBuilder;)V"
_MAYBE_B_JVM = "(Lorg/apache/hc/core5/http/io/support/ClassicRequestBuilder;Z)V"


def _http_method(name: str, jvm: str = "(Z)V") -> str:
    return _MODULE + method_descriptor(_HTTP_OWNER, name, jvm)


def _apache_set_uri_helper(name: str, uri: str, every: bool = True) -> list:
    """`static void name(ClassicRequestBuilder b) { b.setUri(uri); }`, the setter on every
    path through the body, or (`every` False, `maybeB`) `if (x) b.setUri(uri);`."""
    jvm = _SET_B_JVM if every else _MAYBE_B_JVM
    helper = _http_method(name, jvm)
    return [
        _declared_method(_HTTP_OWNER, name, jvm),
        _placed_at(
            _call(
                helper,
                APACHE_BUILDER,
                "setUri",
                0,
                receiver=None,
                result=4,
                arguments=[CallArgument(kind="string", value=uri)],
            ).model_copy(update={"receiver_parameter": 0}),
            None,
            every,
            None,
        ),
        MethodReturnFact(document_id="doc_1", method=helper, ordinal=0, value=None),
    ]


def _apache_handing(name: str, events: list[tuple], places: dict[int, tuple]) -> list:
    """`b = ClassicRequestBuilder.get("http://svc/a"); <events>; http.execute(b.build())` in
    `Calls.name(boolean)`, each event at ordinal 1, 2, … in order: `("set", uri)` is
    `b.setUri(uri)`, `("hand", helper, jvm)` is `helper(b)` (or `helper(b, x)`), `("hash",)`
    is `Objects.hash(b)`, `("chained", u1, u2)` is `b.setUri(u1).setUri(u2)` (two ordinals).
    Each site sits at `places[ordinal]`."""
    caller = _http_method(name)
    sites: list = [
        _call(
            caller,
            APACHE_BUILDER,
            "get",
            0,
            receiver=None,
            result=3,
            arguments=[CallArgument(kind="string", value="http://svc/a")],
            invoke_kind="static",
        )
    ]
    at = 1
    for event in events:
        if event[0] == "set":
            sites.append(
                _call(
                    caller,
                    APACHE_BUILDER,
                    "setUri",
                    at,
                    receiver=3,
                    result=10 + at,
                    arguments=[CallArgument(kind="string", value=event[1])],
                )
            )
        elif event[0] == "chained":
            sites += [
                _call(
                    caller,
                    APACHE_BUILDER,
                    "setUri",
                    at,
                    receiver=3,
                    result=10 + at,
                    arguments=[CallArgument(kind="string", value=event[1])],
                ),
                _call(
                    caller,
                    APACHE_BUILDER,
                    "setUri",
                    at + 1,
                    receiver=10 + at,
                    result=11 + at,
                    arguments=[CallArgument(kind="string", value=event[2])],
                ),
            ]
            at += 1
        elif event[0] == "hand":
            arguments = [CallArgument(kind="unresolved", source=3)]
            if event[2] == _MAYBE_B_JVM:
                arguments.append(CallArgument(kind="parameter", value=0))
            sites.append(
                CallSiteFact(
                    document_id="doc_1",
                    caller=caller,
                    target=CallTarget(owner=_HTTP_OWNER, name=event[1], descriptor=event[2]),
                    invoke_kind="static",
                    ordinal=at,
                    receiver=None,
                    result=None,
                    arguments=arguments,
                )
            )
        else:
            sites.append(
                CallSiteFact(
                    document_id="doc_1",
                    caller=caller,
                    target=CallTarget(
                        owner="java/util/Objects#", name="hash", descriptor="([Ljava/lang/Object;)I"
                    ),
                    invoke_kind="static",
                    ordinal=at,
                    receiver=None,
                    result=15,
                    arguments=[
                        CallArgument(
                            kind="array", elements=[CallArgument(kind="unresolved", source=3)]
                        )
                    ],
                )
            )
        at += 1
    sites += [
        _call(caller, APACHE_BUILDER, "build", at, receiver=3, result=50),
        _call(
            caller,
            APACHE_CLIENT,
            "execute",
            at + 1,
            receiver=9,
            result=51,
            arguments=[CallArgument(kind="unresolved", source=50)],
        ),
    ]
    return [
        SymbolFact(document_id="doc_1", symbol=_MODULE + _HTTP_OWNER, construct_kind="class"),
        _declared_method(_HTTP_OWNER, name, "(Z)V"),
        *[
            _placed_at(site, *places[site.ordinal]) if site.ordinal in places else site
            for site in sites
        ],
        MethodReturnFact(document_id="doc_1", method=caller, ordinal=0, value=None),
    ]


def _apache_walked_rows(tmp_path: Path, facts: list) -> list[tuple]:
    workspace = _resolve_fluent_walked(tmp_path, facts, _shipped("apache-httpclient"))
    rows = workspace.query("endpoints")
    workspace.close()
    return sorted(((r["method"], r["path"], r["resolution"]) for r in rows), key=str)


@pytest.mark.pins("chains.a-HAND-OFF-of-the-chains-value-is-read-as-the-value-walk-reads-it")
def test_a_builder_handed_to_a_helper_on_every_path_carries_what_the_helper_set(
    tmp_path: Path,
):
    """C-2, rule 1 in the forward walk (`Calls3.helperAlways`): `setB(b){ b.setUri("/b"); }`,
    then `b = get("/a"); setB(b); http.execute(b.build())`. The helper's setter runs on every
    path through it and the hand-off on every path to the build: one row, `/b`, `resolved`.
    Before, the walk read the hand-off as nothing: `/a resolved`, which no run sends."""
    facts = [
        *_apache_set_uri_helper("setB", "http://svc/b"),
        *_apache_handing(
            "helperAlways",
            [("hand", "setB", _SET_B_JVM)],
            {0: (None, True, 1), 1: (0, True, 2), 2: (1, True, 3), 3: (2, True, None)},
        ),
    ]
    assert _apache_walked_rows(tmp_path, facts) == [("GET", "/b", "resolved")]


@pytest.mark.pins("chains.a-HAND-OFF-of-the-chains-value-is-read-as-the-value-walk-reads-it")
def test_a_builder_handed_to_a_helper_on_one_branch_is_a_row_with_it_and_one_without(
    tmp_path: Path,
):
    """`Calls3.helperBranch`: `if (x) setB(b);` is one split, so `/a` and `/b`, both
    `resolved` (rule 9's one-split case, across the hand-off)."""
    facts = [
        *_apache_set_uri_helper("setB", "http://svc/b"),
        *_apache_handing(
            "helperBranch",
            [("hand", "setB", _SET_B_JVM)],
            {0: (None, True, 2), 1: (0, False, 2), 2: (0, True, 3), 3: (2, True, None)},
        ),
    ]
    assert _apache_walked_rows(tmp_path, facts) == [
        ("GET", "/a", "resolved"),
        ("GET", "/b", "resolved"),
    ]


@pytest.mark.pins("chains.a-HAND-OFF-of-the-chains-value-is-read-as-the-value-walk-reads-it")
def test_two_branched_hand_offs_setting_the_url_make_every_row_partial(tmp_path: Path):
    """`Calls2.twoHelpers`: `if (x) setB(b); if (!x) setB(b);` — two calls on branches that set
    the url, a published part, so every row is `partial` (ruled 2026-11-03). Before, `/a
    resolved`, which no run sends."""
    facts = [
        *_apache_set_uri_helper("setB", "http://svc/b"),
        *_apache_handing(
            "twoHelpers",
            [("hand", "setB", _SET_B_JVM), ("hand", "setB", _SET_B_JVM)],
            {
                0: (None, True, 3),
                1: (0, False, 3),
                2: (0, False, 3),
                3: (0, True, 4),
                4: (3, True, None),
            },
        ),
    ]
    assert _apache_walked_rows(tmp_path, facts) == [
        ("GET", "/a", "partial"),
        ("GET", "/b", "partial"),
    ]


@pytest.mark.pins("chains.a-HAND-OFF-of-the-chains-value-is-read-as-the-value-walk-reads-it")
def test_a_branched_setter_before_a_branched_helper_publishes_no_false_resolved(
    tmp_path: Path,
):
    """`Calls3.reversed`: `if (x) b.setUri("/c"); maybeB(b, x);` with `maybeB` setting `/b` on
    a branch of its own. Two splits, one in each frame, both setting the url: every row
    `partial`, and the `/b` a run sends when `maybeB` sets it is a row. Before, `/a` and `/c`
    `resolved`; `/c` is false whenever `x` holds."""
    facts = [
        *_apache_set_uri_helper("maybeB", "http://svc/b", every=False),
        *_apache_handing(
            "reversed",
            [("set", "http://svc/c"), ("hand", "maybeB", _MAYBE_B_JVM)],
            {
                0: (None, True, 2),
                1: (0, False, 2),
                2: (0, True, 3),
                3: (2, True, 4),
                4: (3, True, None),
            },
        ),
    ]
    assert _apache_walked_rows(tmp_path, facts) == [
        ("GET", "/a", "partial"),
        ("GET", "/b", "partial"),
        ("GET", "/c", "partial"),
    ]


@pytest.mark.pins("chains.a-hand-off-into-code-we-do-NOT-HAVE-leaves-the-parts-unknown")
def test_a_builder_handed_to_code_we_do_not_have_is_partial_with_its_url_unknown(
    tmp_path: Path,
):
    """C-2, rule 2 in the forward walk: `Objects.hash(b)` reaches the builder through a varargs
    array, code the module does not have. What it does to the builder is unknown, so the url
    the builder carries is unknown: one row, its path not read, never dropped and never `/a
    resolved`. An address not read is `unresolved` by fluent's own rule, which is no surer than
    `partial`."""
    facts = _apache_handing(
        "escapeAlways",
        [("hash",)],
        {0: (None, True, 1), 1: (0, True, 2), 2: (1, True, 3), 3: (2, True, None)},
    )
    rows = _apache_walked_rows(tmp_path, facts)
    assert len(rows) == 1
    assert rows[0][1] is None
    assert rows[0][2] in ("partial", "unresolved")


@pytest.mark.pins("values.a-split-whose-PARTS-ARE-NOT-KNOWN-counts")
def test_a_branched_escape_beside_a_branched_setter_counts_as_a_split(tmp_path: Path):
    """`Calls2.escapeSplit`: `if (x) Objects.hash(b); if (x) b.setUri("/c");`. The escape's
    parts are not known, so it counts (C-1's rule): two splits, no row `resolved` — the paths
    through the escape have no address read. Before, `/a` and `/c` `resolved`."""
    facts = _apache_handing(
        "escapeSplit",
        [("hash",), ("set", "http://svc/c")],
        {
            0: (None, True, 3),
            1: (0, False, 3),
            2: (0, False, 3),
            3: (0, True, 4),
            4: (3, True, None),
        },
    )
    rows = _apache_walked_rows(tmp_path, facts)
    assert ("GET", "/a", "partial") in rows
    assert ("GET", "/c", "partial") in rows
    assert "resolved" not in {resolution for _, _, resolution in rows}


@pytest.mark.pins("values.a-call-on-a-configuring-calls-result-runs-WHERE-THAT-CALL-DOES")
def test_a_call_on_a_skipped_calls_result_is_no_split_of_its_own(tmp_path: Path):
    """m-1, `Calls2.chainedOnBranch`: `if (x) b.setUri("/b").setUri("/c");`. The second call is
    made on the first's result, so it runs exactly where the first does: ONE split, as the
    value walk reads it. `/a` and `/c`, both `resolved`; no run sends `/b`. Before, `/a`, `/b`
    and `/c`, all `partial`."""
    facts = _apache_handing(
        "chainedOnBranch",
        [("chained", "http://svc/b", "http://svc/c")],
        {
            0: (None, True, 3),
            1: (0, False, 2),
            2: (1, False, 3),
            3: (0, True, 4),
            4: (3, True, None),
        },
    )
    assert _apache_walked_rows(tmp_path, facts) == [
        ("GET", "/a", "resolved"),
        ("GET", "/c", "resolved"),
    ]


@pytest.mark.pins("values.a-child-is-absorbed-only-BEFORE-THE-USE")
def test_a_child_after_the_build_in_its_loop_keeps_its_own_split(tmp_path: Path):
    """Review 3 re-review 3, N-1, `Calls5.loopChild`: `for (…) { r = b.setUri("/b");
    http.execute(b.build()); r.setUri("/c"); }`. Every build sees `/b`, set just before it; `/c`
    reaches a build only on a later pass, and `/b` overwrites it first. The child is absorbed
    into its parent only before the use, so here it keeps its own split, never proven: `/b`
    `resolved`, `/c` `partial`. Before, `/c resolved` alone, with the true `/b` row dropped."""
    facts = _apache_handing(
        "loopChild",
        [("chained", "http://svc/b", "http://svc/c")],
        {0: (None, True, None), 1: (0, False, 2, True, 1), 2: (1, False, 3, True, 1)},
    )
    caller = _http_method("loopChild")
    # Rebuilt in the loop's order: `setUri("/b")` 1, `build` 2, `execute` 3, `setUri("/c")` 4.
    facts = [
        fact
        if not (isinstance(fact, CallSiteFact) and fact.caller == caller)
        else {
            0: lambda f: f,
            1: lambda f: f,
            2: lambda f: _placed_at(
                _call(caller, APACHE_BUILDER, "build", 2, receiver=3, result=21),
                1,
                False,
                3,
                True,
                1,
            ),
            3: lambda f: _placed_at(
                _call(
                    caller,
                    APACHE_CLIENT,
                    "execute",
                    3,
                    receiver=19,
                    result=22,
                    arguments=[CallArgument(kind="unresolved", source=21)],
                ),
                2,
                False,
                4,
                True,
                1,
            ),
            4: lambda f: _placed_at(
                _call(
                    caller,
                    APACHE_BUILDER,
                    "setUri",
                    4,
                    receiver=11,
                    result=26,
                    arguments=[CallArgument(kind="string", value="http://svc/c")],
                ),
                3,
                False,
                None,
                True,
                1,
            ),
        }[fact.ordinal](fact)
        for fact in facts
    ]
    assert _apache_walked_rows(tmp_path, facts) == [
        ("GET", "/b", "resolved"),
        ("GET", "/c", "partial"),
    ]


@pytest.mark.pins("chains.a-fold-AFTER-the-fork-outside-its-loop-is-not-in-its-window")
def test_a_child_after_the_build_with_no_loop_is_no_row(tmp_path: Path):
    """Concern 1 of fix round 5: `r = b.setUri("/b"); http.execute(b.build());
    r.setUri("/c");` with no loop. The second `setUri` runs after the only build, so no request
    is sent to `/c`: one row, `/b` `resolved`. The fork reads its folds by the value walk's
    window (`Flow.inside`). Before, a `/c` row, `partial`, for a request that never happens."""
    caller = _http_method("afterBuild")
    facts = [
        *_apache_handing(
            "afterBuild",
            [("set", "http://svc/b")],
            {0: (None, True, 1), 1: (0, True, 2), 2: (1, True, 3), 3: (2, True, 4)},
        ),
        _placed_at(
            _call(
                caller,
                APACHE_BUILDER,
                "setUri",
                4,
                receiver=11,
                result=26,
                arguments=[CallArgument(kind="string", value="http://svc/c")],
            ),
            3,
            True,
            None,
        ),
    ]
    assert _apache_walked_rows(tmp_path, facts) == [("GET", "/b", "resolved")]


@pytest.mark.pins("chains.a-HAND-OFF-after-the-use-in-its-LOOP-forks")
def test_a_hand_off_after_the_build_in_its_loop_gives_its_row_partial(tmp_path: Path):
    """Review 3 re-review 3, N-2, `Calls6.helperLoopLater`: `for (…) {
    http.execute(b.build()); setBthenC(b); }` with `setBthenC(b){ b.setUri("/b");
    b.setUri("/c"); }`. The hand-off comes after the build but shares its loop group, so it can
    run before a later build, as a direct setter there does (`loopFork`): `/a` `resolved` (the
    first time round), `/c` `partial`. Before, `/a resolved` alone, the `/c` row dropped."""
    helper = _http_method("setBthenC", _SET_B_JVM)
    caller = _http_method("helperLoopLater")
    setter = lambda at, uri, dominator, post: _placed_at(
        _call(
            helper,
            APACHE_BUILDER,
            "setUri",
            at,
            receiver=None,
            result=4 + 4 * at,
            arguments=[CallArgument(kind="string", value=uri)],
        ).model_copy(update={"receiver_parameter": 0}),
        dominator,
        True,
        post,
    )
    facts = [
        SymbolFact(document_id="doc_1", symbol=_MODULE + _HTTP_OWNER, construct_kind="class"),
        _declared_method(_HTTP_OWNER, "setBthenC", _SET_B_JVM),
        setter(0, "http://svc/b", None, 1),
        setter(1, "http://svc/c", 0, None),
        MethodReturnFact(document_id="doc_1", method=helper, ordinal=0, value=None),
        _declared_method(_HTTP_OWNER, "helperLoopLater", "(Z)V"),
        _placed_at(
            _call(
                caller,
                APACHE_BUILDER,
                "get",
                0,
                receiver=None,
                result=3,
                arguments=[CallArgument(kind="string", value="http://svc/a")],
                invoke_kind="static",
            ),
            None,
            True,
            None,
        ),
        _placed_at(
            _call(caller, APACHE_BUILDER, "build", 1, receiver=3, result=15), 0, False, 2, True, 1
        ),
        _placed_at(
            _call(
                caller,
                APACHE_CLIENT,
                "execute",
                2,
                receiver=13,
                result=16,
                arguments=[CallArgument(kind="unresolved", source=15)],
            ),
            1,
            False,
            3,
            True,
            1,
        ),
        _placed_at(
            CallSiteFact(
                document_id="doc_1",
                caller=caller,
                target=CallTarget(owner=_HTTP_OWNER, name="setBthenC", descriptor=_SET_B_JVM),
                invoke_kind="static",
                ordinal=3,
                receiver=None,
                result=None,
                arguments=[CallArgument(kind="unresolved", source=3)],
            ),
            2,
            False,
            None,
            True,
            1,
        ),
        MethodReturnFact(document_id="doc_1", method=caller, ordinal=0, value=None),
    ]
    assert _apache_walked_rows(tmp_path, facts) == [
        ("GET", "/a", "resolved"),
        ("GET", "/c", "partial"),
    ]


def _apache_sent_by_a_helper(senders: dict[str, tuple[list[tuple], dict[int, tuple]]]) -> list:
    """`send2(ClassicRequestBuilder b) { http.execute(b.build()); }` and, per entry of
    `senders`, `name(x){ b = get("/a"); <events>; send2(b); }` — the builder handed to a module
    method that builds and executes it (`Calls4`)."""
    send2 = _http_method("send2", _SET_B_JVM)
    facts: list = [
        _declared_method(_HTTP_OWNER, "send2", _SET_B_JVM),
        _call(send2, APACHE_BUILDER, "build", 0, receiver=None, result=11).model_copy(
            update={"receiver_parameter": 0}
        ),
        _call(
            send2,
            APACHE_CLIENT,
            "execute",
            1,
            receiver=9,
            result=12,
            arguments=[CallArgument(kind="unresolved", source=11)],
        ),
        MethodReturnFact(document_id="doc_1", method=send2, ordinal=0, value=None),
    ]
    for name, (events, places) in senders.items():
        handing = _apache_handing(name, [*events, ("hand", "send2", _SET_B_JVM)], places)
        caller = _http_method(name)
        # No build and no execute in the sender: the hand-off is its last call.
        last = max(fact.ordinal for fact in handing if isinstance(fact, CallSiteFact)) - 2
        facts += [
            fact
            for fact in handing
            if not (
                isinstance(fact, CallSiteFact) and fact.caller == caller and fact.ordinal > last
            )
        ]
    return straight_line(facts)


def test_a_builder_handed_to_a_module_method_that_sends_it_keeps_its_row(tmp_path: Path):
    """M-1, `Calls4.acrossPlain`: `send2(get("/a"))` with `send2` building and executing what
    it is handed. The row exists, `GET /a`, `resolved`: the walk back from `send2`'s build
    crosses its parameter to the caller's root (ruling 5)."""
    facts = _apache_sent_by_a_helper({"acrossPlain": ([], {})})
    assert _apache_walked_rows(tmp_path, facts) == [("GET", "/a", "resolved")]


_REQUIRE_NON_NULL = CallTarget(
    owner="java/util/Objects#",
    name="requireNonNull",
    descriptor="(Ljava/lang/Object;)Ljava/lang/Object;",
)
# A call into code this module does not have that the catalogs state nothing about: the stand-in
# for "the value was handed to the JDK" (rule 2). `Objects.requireNonNull` is not one since the
# user's ruling of 2026-11-03 (option B, `value-models/compiler-null-checks.yml`).
_HANDED_TO_JDK = CallTarget(
    owner="java/util/List#", name="of", descriptor="(Ljava/lang/Object;)Ljava/util/List;"
)


_SEND_POST_JVM = "(Lorg/apache/hc/client5/http/classic/methods/HttpPost;)V"


def _post_handed_to_send(caller_name: str, sends: int = 1, helper_sets: str | None = None) -> list:
    """`if (order == null) return; HttpPost p = new HttpPost("http://svc/a");
    p.setUri("http://svc/b"); send(p);` in `Calls.caller_name(boolean)` (the `send(p)` call
    `sends` times), and `send(HttpPost r) { [r.setUri(helper_sets);] http.execute(r, h); }`.
    The early return means no call runs on every path to the caller's exit; each call
    dominates the next."""
    caller = _http_method(caller_name)
    send = _http_method("send", _SEND_POST_JVM)
    sites = [
        _call(
            caller,
            APACHE_POST,
            "<init>",
            0,
            receiver=3,
            result=None,
            arguments=[CallArgument(kind="string", value="http://svc/a")],
            invoke_kind="special",
        ),
        _call(
            caller,
            APACHE_POST,
            "setUri",
            1,
            receiver=3,
            result=None,
            arguments=[CallArgument(kind="string", value="http://svc/b")],
        ),
        *(
            CallSiteFact(
                document_id="doc_1",
                caller=caller,
                target=CallTarget(owner=_HTTP_OWNER, name="send", descriptor=_SEND_POST_JVM),
                invoke_kind="static",
                ordinal=2 + index,
                receiver=None,
                result=None,
                arguments=[CallArgument(kind="unresolved", source=3)],
            )
            for index in range(sends)
        ),
    ]
    last = len(sites) - 1
    return [
        SymbolFact(document_id="doc_1", symbol=_MODULE + _HTTP_OWNER, construct_kind="class"),
        _declared_method(_HTTP_OWNER, caller_name, "(Z)V"),
        _declared_method(_HTTP_OWNER, "send", _SEND_POST_JVM),
        *[
            _placed_at(
                site,
                None if site.ordinal == 0 else site.ordinal - 1,
                False,
                None if site.ordinal == last else site.ordinal + 1,
            )
            for site in sites
        ],
        MethodReturnFact(document_id="doc_1", method=caller, ordinal=0, value=None),
        *(
            ()
            if helper_sets is None
            else (
                _placed_at(
                    _call(
                        send,
                        APACHE_POST,
                        "setUri",
                        0,
                        receiver=None,
                        result=None,
                        arguments=[CallArgument(kind="string", value=helper_sets)],
                    ).model_copy(update={"receiver_parameter": 0}),
                    None,
                    True,
                    1,
                ),
            )
        ),
        _call(
            send,
            APACHE_CLIENT,
            "execute",
            0 if helper_sets is None else 1,
            receiver=9,
            result=12,
            arguments=[CallArgument(kind="parameter", value=0)],
        ),
        MethodReturnFact(document_id="doc_1", method=send, ordinal=0, value=None),
    ]


@pytest.mark.pins("chains.a-HAND-OFF-toward-the-send-is-the-reference")
@pytest.mark.pins("values.a-call-the-reader-READS-opens-no-escapes-window")
def test_a_request_handed_to_a_send_helper_is_decided_at_the_hand_off(tmp_path: Path):
    """`if (order == null) return; HttpPost p = new HttpPost(a); p.setUri(b); send(p);`, where
    `send` calls `http.execute(r, h)`. The request is sent in another method, so the call in
    this method that hands it toward the send, `send(p)`, is where this method's steps are
    decided (controller ruling I-1, an application of the user's ruling of 2026-11-05). Both
    calls run on every path to it: one row, `/b`, `resolved`. Decided at the method's exit,
    which the early return makes no call reach on every path, the steps split."""
    rows = _apache_walked_rows(tmp_path, _post_handed_to_send("early"))
    assert rows == [("POST", "/b", "resolved")], rows


@pytest.mark.declines("apache-httpclient")
@pytest.mark.pins("chains.a-STEP-on-the-way-to-the-send-is-not-read-as-folded")
def test_a_send_helper_that_sets_the_address_leaves_the_row_partial(tmp_path: Path):
    """Review round 2, N-1: the same request, and `send(r) { r.setUri("http://svc/c");
    http.execute(r, h); }`. The request goes to `/c`, and the forward walk, decided at the
    hand-off `send(p)`, never folds the helper's setter. So the pairing stays by identity and
    the row is `partial`: never `/b resolved`, which no run sends. A step counts as read only in
    the chain's own method (`chain_joins._read_in`)."""
    rows = _apache_walked_rows(tmp_path, _post_handed_to_send("early", helper_sets="http://svc/c"))
    assert rows == [("POST", "/b", "partial")], rows


@pytest.mark.pins("chains.a-walk-back-that-ESCAPES-keeps-the-terminals-row")
def test_a_builder_a_helper_hands_to_code_we_do_not_have_before_sending_keeps_its_row(
    tmp_path: Path,
):
    """Item 2's B list, `chains._walk_back` (spec 2026-11-02 rule 4, "never drop a row"):
    `sendEscaping(b) { List.of(b); http.execute(b.build()); }`, called with
    `get("/a")`. The JDK call is code we do not have, so the walk back from `build()` ends at
    `escapes` (rule 2) and reads no chain — but the request is sent: one row, its parts the walk
    did not read, never surer than `partial`. Measured on real javac 21 bytecode before the
    change: no row at all."""
    send = _http_method("sendEscaping", _SET_B_JVM)
    facts = [
        _declared_method(_HTTP_OWNER, "sendEscaping", _SET_B_JVM),
        CallSiteFact(
            document_id="doc_1",
            caller=send,
            target=_HANDED_TO_JDK,
            invoke_kind="static",
            ordinal=0,
            receiver=None,
            result=10,
            arguments=[CallArgument(kind="parameter", value=0)],
        ),
        _call(send, APACHE_BUILDER, "build", 1, receiver=None, result=11).model_copy(
            update={"receiver_parameter": 0}
        ),
        _call(
            send,
            APACHE_CLIENT,
            "execute",
            2,
            receiver=9,
            result=12,
            arguments=[CallArgument(kind="unresolved", source=11)],
        ),
        MethodReturnFact(document_id="doc_1", method=send, ordinal=0, value=None),
    ]
    handing = _apache_handing("callsEscaping", [("hand", "sendEscaping", _SET_B_JVM)], {})
    caller = _http_method("callsEscaping")
    facts += [
        fact
        for fact in handing
        if not (isinstance(fact, CallSiteFact) and fact.caller == caller and fact.ordinal > 1)
    ]

    rows = _apache_walked_rows(tmp_path, _with_root_descriptor(facts))
    assert len(rows) == 1, rows
    assert rows[0][2] in ("partial", "unresolved"), rows


@pytest.mark.pins("chains.a-request-executed-only-through-an-UNREAD-window-keeps-its-row")
@pytest.mark.pins("chains.a-request-executed-only-through-an-UNREAD-window-is-PARTIAL")
def test_a_built_request_handed_to_code_we_do_not_have_before_it_is_sent_keeps_its_row(
    tmp_path: Path,
):
    """Item 2's B list, `chain_joins.joined_through_values` (rules 4 and 8): `makeOnce()` returns
    `get("http://svc/b").build()`, and `joinEscaping()` does `req = makeOnce();
    List.of(req); http.execute(req, h)`. Which `build()` made the request is
    identity, which no hand-off changes (rule 8), so the join pairs them; what the JDK call did
    to the request is not known (rule 2), so the row is no surer than `partial`. Measured on
    real javac 21 bytecode before the change: no row at all."""
    make = _http_method("makeOnce", "()Lorg/apache/hc/core5/http/ClassicHttpRequest;")
    join = _http_method("joinEscaping", "()V")
    facts = [
        SymbolFact(document_id="doc_1", symbol=_MODULE + _HTTP_OWNER, construct_kind="class"),
        _declared_method(
            _HTTP_OWNER, "makeOnce", "()Lorg/apache/hc/core5/http/ClassicHttpRequest;"
        ),
        _declared_method(_HTTP_OWNER, "joinEscaping", "()V"),
        _call(
            make,
            APACHE_BUILDER,
            "get",
            0,
            receiver=None,
            result=3,
            arguments=[CallArgument(kind="string", value="http://svc/b")],
            invoke_kind="static",
        ),
        _call(make, APACHE_BUILDER, "build", 1, receiver=3, result=4),
        MethodReturnFact(
            document_id="doc_1",
            method=make,
            ordinal=0,
            value=CallArgument(kind="unresolved", source=4),
        ),
        CallSiteFact(
            document_id="doc_1",
            caller=join,
            target=CallTarget(
                owner=_HTTP_OWNER,
                name="makeOnce",
                descriptor="()Lorg/apache/hc/core5/http/ClassicHttpRequest;",
            ),
            invoke_kind="static",
            ordinal=0,
            receiver=None,
            result=5,
        ),
        CallSiteFact(
            document_id="doc_1",
            caller=join,
            target=_HANDED_TO_JDK,
            invoke_kind="static",
            ordinal=1,
            receiver=None,
            result=6,
            arguments=[CallArgument(kind="unresolved", source=5)],
        ),
        _call(
            join,
            APACHE_CLIENT,
            "execute",
            2,
            receiver=9,
            result=7,
            arguments=[CallArgument(kind="unresolved", source=5)],
        ),
        MethodReturnFact(document_id="doc_1", method=join, ordinal=0, value=None),
    ]

    assert _apache_walked_rows(tmp_path, facts) == [("GET", "/b", "partial")]


def test_two_forks_across_a_consumer_hand_off_make_every_row_partial(tmp_path: Path):
    """The review's "two forks across a consumer hand-off" check, `Calls3.acrossConsumer`'s
    shape on `send3`: `if (x) b.setUri("/c"); send3(b, y)` with `send3` doing `if (y)
    b.setUri("/d"); http.execute(b.build())`. One split in each frame, both setting the url:
    every row `partial`, and the `/d` the callee may set is a row."""
    send3 = _http_method("send3", _MAYBE_B_JVM)
    caller = _http_method("acrossTwo")
    facts = [
        _declared_method(_HTTP_OWNER, "send3", _MAYBE_B_JVM),
        _placed_at(
            _call(
                send3,
                APACHE_BUILDER,
                "setUri",
                0,
                receiver=None,
                result=6,
                arguments=[CallArgument(kind="string", value="http://svc/d")],
            ).model_copy(update={"receiver_parameter": 0}),
            None,
            False,
            1,
        ),
        _placed_at(
            _call(send3, APACHE_BUILDER, "build", 1, receiver=None, result=11).model_copy(
                update={"receiver_parameter": 0}
            ),
            None,
            True,
            2,
        ),
        _placed_at(
            _call(
                send3,
                APACHE_CLIENT,
                "execute",
                2,
                receiver=9,
                result=12,
                arguments=[CallArgument(kind="unresolved", source=11)],
            ),
            1,
            True,
            None,
        ),
        MethodReturnFact(document_id="doc_1", method=send3, ordinal=0, value=None),
        *[
            fact
            for fact in _apache_handing(
                "acrossTwo",
                [("set", "http://svc/c"), ("hand", "send3", _MAYBE_B_JVM)],
                {
                    0: (None, True, 2),
                    1: (0, False, 2),
                    2: (0, True, None),
                    3: (2, True, 4),
                    4: (3, True, None),
                },
            )
            if not (isinstance(fact, CallSiteFact) and fact.caller == caller and fact.ordinal > 2)
        ],
    ]
    assert _apache_walked_rows(tmp_path, facts) == [
        ("GET", "/a", "partial"),
        ("GET", "/c", "partial"),
        ("GET", "/d", "partial"),
    ]


@pytest.mark.pins("fluent.rows-of-ONE-IDENTITY-EQUAL-in-every-part-keep-the-most-EXACT")
def test_two_equal_requests_keep_the_most_exact_resolution(tmp_path: Path):
    """m-2, `Calls2.equalTwo`: a request built with two branched `setUri("/b")` (every row
    `partial`), then a second request from `get("/b")` (`resolved`). Both send `GET svc /b`
    and are equal in every published part, so the one row keeps the most exact resolution,
    `resolved`: a run always sends it. Before, the first wins and the row is `partial`."""
    caller = _http_method("equalTwo", "(ZZ)V")
    facts = [
        *_apache_set_uris(
            caller,
            ["http://svc/b", "http://svc/b"],
            {
                0: (None, True, 3),
                1: (0, False, 3),
                2: (0, False, 3),
                3: (0, True, 4),
                4: (3, True, 5),
                5: (4, True, 6),
                6: (5, True, 7),
                7: (6, True, None),
            },
        ),
        _placed_at(
            _call(
                caller,
                APACHE_BUILDER,
                "get",
                5,
                receiver=None,
                result=70,
                arguments=[CallArgument(kind="string", value="http://svc/b")],
                invoke_kind="static",
            ),
            4,
            True,
            6,
        ),
        _placed_at(_call(caller, APACHE_BUILDER, "build", 6, receiver=70, result=71), 5, True, 7),
        _placed_at(
            _call(
                caller,
                APACHE_CLIENT,
                "execute",
                7,
                receiver=9,
                result=72,
                arguments=[CallArgument(kind="unresolved", source=71)],
            ),
            6,
            True,
            None,
        ),
    ]
    assert _apache_rows(tmp_path, facts) == [("GET", "/a", "partial"), ("GET", "/b", "resolved")]


def _sqs_handed_on_a_branch() -> list:
    """C-1's input (`probe_r5_sqs_handoff.py`): `base(){ return
    SendMessageRequest.builder().queueUrl(Q); }`, `helper(b){ b.queueUrl(QH); }` and `send(){ b
    = base(); if (x) helper(b); if (x) b.queueUrl(Q2); sqs.sendMessage(b.build()); }`, both
    calls on branches, at the positions javac gives them."""
    queue = lambda name: CallArgument(kind="string", value=f"https://sqs.eu-west-1/acme/{name}")
    queue_jvm = "(Ljava/lang/String;)" + _SQS_BUILDER_JVM[2:]
    helper_jvm = "(Lsoftware/amazon/awssdk/services/sqs/model/SendMessageRequest$Builder;)V"
    base = _sqs_method("base", _SQS_BUILDER_JVM)
    send = _sqs_method("send")
    helper = _sqs_method("helper", helper_jvm)
    placed = lambda fact, dominator, every, post: fact.model_copy(
        update={
            "dominator": dominator,
            "on_every_exit": every,
            "post_dominator": post,
            "reaches_return": True,
        }
    )
    facts = [
        SymbolFact(document_id="doc_1", symbol=_MODULE + _SQS_PRODUCER, construct_kind="class"),
        _declared_method(_SQS_PRODUCER, "base", _SQS_BUILDER_JVM),
        _declared_method(_SQS_PRODUCER, "send", "()V"),
        _declared_method(_SQS_PRODUCER, "helper", helper_jvm),
        _call(base, _SQS_REQUEST, "builder", 0, receiver=None, result=1, invoke_kind="static"),
        _call(base, _SQS_REQUEST, "queueUrl", 1, receiver=1, result=2, arguments=[queue("orders")]),
        MethodReturnFact(
            document_id="doc_1",
            method=base,
            ordinal=2,
            value=CallArgument(kind="unresolved", source=2),
        ),
        placed(
            CallSiteFact(
                document_id="doc_1",
                caller=helper,
                target=CallTarget(owner=_SQS_REQUEST, name="queueUrl", descriptor=queue_jvm),
                invoke_kind="interface",
                ordinal=0,
                receiver_parameter=0,
                result=3,
                arguments=[queue("helper")],
            ),
            None,
            True,
            None,
        ),
        MethodReturnFact(document_id="doc_1", method=helper, ordinal=1, value=None),
        placed(
            CallSiteFact(
                document_id="doc_1",
                caller=send,
                target=CallTarget(owner=_SQS_PRODUCER, name="base", descriptor=_SQS_BUILDER_JVM),
                invoke_kind="static",
                ordinal=0,
                receiver=None,
                result=5,
            ),
            None,
            True,
            3,
        ),
        placed(
            CallSiteFact(
                document_id="doc_1",
                caller=send,
                target=CallTarget(owner=_SQS_PRODUCER, name="helper", descriptor=helper_jvm),
                invoke_kind="static",
                ordinal=1,
                arguments=[CallArgument(kind="unresolved", source=5)],
            ),
            0,
            False,
            3,
        ),
        placed(
            CallSiteFact(
                document_id="doc_1",
                caller=send,
                target=CallTarget(owner=_SQS_REQUEST, name="queueUrl", descriptor=queue_jvm),
                invoke_kind="interface",
                ordinal=2,
                receiver=5,
                result=12,
                arguments=[queue("second")],
            ),
            0,
            False,
            3,
        ),
        placed(_call(send, _SQS_REQUEST, "build", 3, receiver=5, result=7), 0, True, 4),
        placed(_sqs_send(send, 4, source=7), 3, True, None),
        MethodReturnFact(document_id="doc_1", method=send, ordinal=5, value=None),
    ]
    return straight_line(facts)


@pytest.mark.pins("values.a-HAND-OFF-split-counts-by-what-its-BODY-sets")
def test_a_branched_hand_off_into_a_helper_counts_by_what_the_helper_sets(tmp_path: Path):
    """C-1: the helper sets the queue, a published part, so its branched hand-off is a split
    that counts. Two splits: every row `partial`, and never `/acme/helper resolved` — which no
    run sends, since `second` overwrites it whenever `x` holds. Before, all three `resolved`."""
    workspace = _resolve_fluent_walked(tmp_path, _sqs_handed_on_a_branch(), _shipped("aws-sqs-sdk"))
    found = workspace.query("endpoints")
    workspace.close()
    assert {(r["path"], r["resolution"]) for r in found} == {
        ("/acme/orders", "partial"),
        ("/acme/helper", "partial"),
        ("/acme/second", "partial"),
    }


def _apache_builder_chain(caller: str) -> list:
    """`ClassicRequestBuilder.get("https://h/p").build()`, not yet executed."""
    return [
        _call(
            caller,
            APACHE_BUILDER,
            "get",
            0,
            receiver=None,
            result=3,
            arguments=[CallArgument(kind="string", value="https://h/p")],
            invoke_kind="static",
        ),
        _call(caller, APACHE_BUILDER, "build", 1, receiver=3, result=4),
    ]


@pytest.mark.declines("apache-httpclient")
@pytest.mark.pins("fluent.a-built-request-is-not-an-issued-one")
def test_an_apache_request_built_and_never_executed_derives_nothing(tmp_path: Path):
    """§10 near-miss for the SHIPPED `apache-httpclient` catalog: every conjunct of the
    rule holds — `ClassicRequestBuilder.get` on the real owner, a real URL, `build()`
    reached — and only the execution join is missing: nothing hands the built request
    to `CloseableHttpClient.execute`. A request assembled and dropped is not a call
    anyone makes. Paired with the positive below, which differs in exactly the
    `execute` row."""
    caller = "com/acme/http/Client#abandoned()."
    workspace = _resolve_fluent(
        tmp_path, _apache_builder_chain(caller), _shipped("apache-httpclient")
    )
    rows = workspace.query("endpoints")
    workspace.close()

    assert rows == []


def test_an_apache_request_handed_to_execute_derives_the_factorys_own_verb(tmp_path: Path):
    """The positive half: the same chain, plus `client.execute(request, handler)` whose
    argument 0's `source` is `build()`'s result. GET is the factory's own name, not a
    seeded default; the peer is split off the URL."""
    caller = "com/acme/http/Client#issued()."
    facts = [
        *_apache_builder_chain(caller),
        _call(
            caller,
            APACHE_CLIENT,
            "execute",
            2,
            receiver=9,
            result=12,
            arguments=[
                CallArgument(kind="unresolved", source=4),
                CallArgument(
                    kind="lambda", source=11, symbol="com/acme/http/Client#lambda$issued$0()."
                ),
            ],
        ),
    ]
    workspace = _resolve_fluent(tmp_path, facts, _shipped("apache-httpclient"))
    rows = workspace.query("endpoints")
    workspace.close()

    assert [(r["method"], r["peer"], r["path"], r["resolution"]) for r in rows] == [
        ("GET", "h", "/p", "resolved")
    ]


@pytest.mark.parametrize(
    ("entry", "reason"),
    [
        (
            {
                "method": "uri",
                "captures": {},
                "url_via": [{"owner": "java.net.URI", "method": "create", "arg": 0}],
            },
            "without a `url` capture",
        ),
        (
            {
                "method": "uri",
                "captures": {"url": "arg0"},
                "url_via": [{"owner": "java.net.URI", "method": "create", "arg": "all_strings"}],
            },
            "arg: int",
        ),
        (
            {
                "method": "uri",
                "captures": {"url": "arg0"},
                "url_via": [{"owner": "java.net.URI", "method": "<init>", "arg": 0, "arity": "1"}],
            },
            "arity?: int",
        ),
    ],
)
def test_a_url_via_ladder_that_reads_no_position_is_refused_at_run_start(
    tmp_path: Path, entry: dict, reason: str
):
    """`url_via` says HOW to read an instance already named by `url` — it is not itself a
    position, the same refusal `channel_via` gets without `channel` — and it reads ONE
    position: a URL is one string, where `all_strings` is for a list of topics, so the
    `channel_via`-only spelling is refused here rather than answering several
    addresses for one request. `arity`, when declared, is an int — a string would
    compare equal to no argument count and silently match nothing."""
    matches = {
        "roots": [{"owner": "java.net.http.HttpRequest", "method": "newBuilder", "captures": {}}],
        "steps": [entry],
        "terminal": ["build"],
    }
    catalog = _fluent_catalog(matches, "invented-bad-url-via")
    write_fact_file(tmp_path / "facts" / "Client.jsonl", _document(), straight_line([]))
    workspace = DuckDbWorkspace(tmp_path / "ws.duckdb")
    workspace.load_facts(tmp_path / "facts")

    with pytest.raises(CatalogError) as raised:
        derive_endpoints(workspace, [catalog], capabilities=FLUENT_CAPABILITIES)
    workspace.close()

    assert "invented-bad-url-via.yml" in str(raised.value)
    assert reason in str(raised.value)


def test_a_terminal_join_naming_no_executing_method_is_refused_at_run_start(tmp_path: Path):
    """`terminal_via_argument.method` may name one executing call or several; an EMPTY
    list is a terminal no chain can ever reach, refused by name rather than deriving
    nothing with no error saying why."""
    matches = {
        "roots": [{"owner": "java.net.http.HttpRequest", "method": "newBuilder", "captures": {}}],
        "steps": [],
        "terminal": [
            {
                "method": "build",
                "terminal_via_argument": {"owner": "java.net.http.HttpClient", "method": []},
            }
        ],
    }
    catalog = _fluent_catalog(matches, "invented-empty-join")
    write_fact_file(tmp_path / "facts" / "Client.jsonl", _document(), straight_line([]))
    workspace = DuckDbWorkspace(tmp_path / "ws.duckdb")
    workspace.load_facts(tmp_path / "facts")

    with pytest.raises(CatalogError) as raised:
        derive_endpoints(workspace, [catalog], capabilities=FLUENT_CAPABILITIES)
    workspace.close()

    assert "EMPTY list" in str(raised.value)


def test_a_url_and_a_channel_capture_on_the_same_entry_is_refused_at_run_start(
    tmp_path: Path,
):
    """The plain case (fix round 1, closing MINOR-6's untested per-entry
    refusal): one root declaring both `url` and `channel` is refused —
    `derive` only ever reads one of the two."""
    matches = {
        "roots": [
            {
                "owner": "com.acme.pubsub.Publisher",
                "method": "newBuilder",
                "captures": {"url": "arg0", "channel": "arg0"},
            }
        ],
        "steps": [],
        "terminal": ["build"],
    }
    catalog = _fluent_catalog(matches, "invented-url-and-channel-same-entry")
    write_fact_file(tmp_path / "facts" / "Client.jsonl", _document(), straight_line([]))
    workspace = DuckDbWorkspace(tmp_path / "ws.duckdb")
    workspace.load_facts(tmp_path / "facts")

    with pytest.raises(CatalogError) as raised:
        derive_endpoints(workspace, [catalog], capabilities=FLUENT_CAPABILITIES)
    workspace.close()

    assert "invented-url-and-channel-same-entry.yml" in str(raised.value)


def test_a_url_on_one_step_and_a_channel_on_a_different_step_is_refused_at_run_start(
    tmp_path: Path,
):
    """The mutation-proven case (fix round 1, MAJOR): `url` declared on ONE
    step and `channel` declared on a DIFFERENT step, in the same chain,
    used to load with no error at all — a per-entry-only check never saw
    the two together, and `derive` silently discarded whichever one folded
    in first (a real okhttp-shaped probe: resolved became unresolved with
    no diagnostic). Refused now: the check runs over the UNION of every
    root's and every step's own captures, not one entry at a time."""
    matches = {
        "roots": [
            {"owner": "com.acme.http.WebClient", "method": "get", "captures": {}},
        ],
        "steps": [
            {"method": "uri", "captures": {"url": "arg0"}},
            {"method": "topic", "captures": {"channel": "arg0"}},
        ],
        "terminal": ["retrieve"],
    }
    catalog = _fluent_catalog(matches, "invented-url-and-channel-different-steps")
    write_fact_file(tmp_path / "facts" / "Client.jsonl", _document(), straight_line([]))
    workspace = DuckDbWorkspace(tmp_path / "ws.duckdb")
    workspace.load_facts(tmp_path / "facts")

    with pytest.raises(CatalogError) as raised:
        derive_endpoints(workspace, [catalog], capabilities=FLUENT_CAPABILITIES)
    workspace.close()

    assert "invented-url-and-channel-different-steps.yml" in str(raised.value)


# --- Task 8 (2F): the field ladder and base composition -------------------
#
# The annotations below are INVENTED, exactly as the catalogs in this file
# are: the ladder reads which annotation carries configuration from the
# catalog's own `field_sources` block (2F design §4), so a test proving the
# rungs must not need the real framework's names to make them fire.

VALUE_ANNOTATION = "com/acme/config/Value#"
PROPERTIES_ANNOTATION = "com/acme/config/ConfigurationProperties#"
FIELD_SOURCES = {
    "value_annotation": "com.acme.config.Value",
    "properties_annotation": "com.acme.config.ConfigurationProperties",
    "prefix_from": "prefix",
    "getter_prefixes": ["get", "is"],
}

CLIENT = "com/acme/http/Client#"
PROPERTIES = "com/acme/config/BillingProperties#"
BUILDER_SPEC = "com/acme/http/WebClient$Builder#"

_BASE_MATCHES = {
    "roots": [
        {"owner": "com.acme.http.WebClient", "method": "get", "captures": {"http_method": "GET"}}
    ],
    "steps": [
        # `baseUrl` declares its owner because only an owner-declared step
        # folds BACKWARD (fix round 1) — the shipped catalogs declare theirs
        # for the same reason. `uri`/`bodyValue` stay owner-free, exactly as
        # the shipped ones do, which is what the two fabrication probes below
        # exercise.
        {
            "method": "baseUrl",
            "owner": "com.acme.http.WebClient$Builder",
            "captures": {"base": "arg0"},
        },
        {"method": "uri", "captures": {"url": "arg0"}},
        {"method": "bodyValue", "captures": {"body": "arg0"}},
    ],
    "terminal": ["retrieve"],
    "field_sources": FIELD_SOURCES,
}


def _base_chain(caller: str, base: CallArgument, path: str | None = "/invoices") -> list:
    """The real emitted shape of `WebClient.builder().baseUrl(x).build()
    .get().uri("/invoices").retrieve()` (Task 6 checkpoint (2), verbatim):
    the base sits TWO calls before the row that roots the chain, so only the
    pre-root backward walk can ever see it."""
    calls = [
        _call(caller, WEBCLIENT, "builder", 0, receiver=None, result=2, invoke_kind="static"),
        _call(caller, BUILDER_SPEC, "baseUrl", 1, receiver=2, result=7, arguments=[base]),
        _call(caller, BUILDER_SPEC, "build", 2, receiver=7, result=10),
        _call(caller, WEBCLIENT, "get", 3, receiver=10, result=11),
    ]
    if path is not None:
        calls.append(
            _call(
                caller,
                URI_SPEC,
                "uri",
                4,
                receiver=11,
                result=12,
                arguments=[CallArgument(kind="string", value=path)],
            )
        )
    calls.append(_call(caller, URI_SPEC, "retrieve", 5, receiver=12 if path else 11, result=13))
    return calls


def _annotated_field(field: str, expression: str) -> list:
    """A field carrying the catalog's own value annotation — rung 1's whole
    input, as an `annotation` fact on the module-prefixed field symbol
    (checkpoint (3): the field's target carries module coordinates, the
    `field`-kind argument's own symbol does not)."""
    return [
        SymbolFact(document_id="doc_1", symbol=_MODULE + field, construct_kind="field"),
        AnnotationFact(
            document_id="doc_1",
            target=_MODULE + field,
            retention="runtime",
            use=AnnotationUse(annotation=VALUE_ANNOTATION, args={"value": expression}),
        ),
    ]


def _endpoint_of(workspace, caller: str) -> dict:
    [endpoint] = [e for e in workspace.query("endpoints") if e["caller"] == caller]
    return endpoint


def test_rung_one_returns_the_fields_own_value_expression_verbatim(tmp_path: Path):
    """Rung 1: the base argument reads a field, and that field's own value
    annotation already spells the expression — returned as written, never
    reinterpreted, and composed with the chain's own path."""
    caller = "com/acme/http/Client#fieldFed()."
    facts = [
        *_base_chain(caller, CallArgument(kind="field", symbol=CLIENT + "fieldUrl.")),
        *_annotated_field(CLIENT + "fieldUrl.", "${billing.url}"),
    ]
    workspace = _resolve_fluent(tmp_path, facts, _fluent_catalog(_BASE_MATCHES))
    endpoint = _endpoint_of(workspace, caller)
    workspace.close()

    assert (endpoint["path"], endpoint["peer"]) == ("${billing.url}/invoices", None)
    assert endpoint["resolution"] == "resolved"


def test_rung_two_follows_a_field_write_to_the_annotated_constructor_parameter(
    tmp_path: Path,
):
    """Rung 2: the field itself carries nothing. A `field_write` fact says it
    was assigned straight from constructor parameter 0, and THAT parameter's
    annotation — which lives only inside the `<init>` signature, never as an
    `annotation` fact of its own (checkpoint (3)) — carries the expression."""
    caller = "com/acme/http/Client#constructorFed()."
    facts = [
        *_base_chain(caller, CallArgument(kind="field", symbol=CLIENT + "constructorUrl.")),
        SymbolFact(
            document_id="doc_1",
            symbol=_MODULE + CLIENT + "constructorUrl.",
            construct_kind="field",
        ),
        SymbolFact(
            document_id="doc_1",
            symbol=_MODULE + CLIENT + "<init>(sig_96735f85).",
            construct_kind="constructor",
            enclosing=_MODULE + CLIENT,
            signature=Signature(
                parameters=[
                    Parameter(
                        name="url",
                        type=TypeRef(symbol="java/lang/String#"),
                        annotations=[
                            AnnotationUse(
                                annotation=VALUE_ANNOTATION, args={"value": "${billing.url}"}
                            )
                        ],
                    )
                ]
            ),
        ),
        FieldWriteFact(document_id="doc_1", field=CLIENT + "constructorUrl.", from_parameter=0),
    ]
    workspace = _resolve_fluent(tmp_path, facts, _fluent_catalog(_BASE_MATCHES))
    endpoint = _endpoint_of(workspace, caller)
    workspace.close()

    assert endpoint["path"] == "${billing.url}/invoices"
    assert endpoint["resolution"] == "resolved"


def _annotated_constructor() -> SymbolFact:
    """`Client(@Value("${billing.url}") String url)` — a constructor whose parameter 0
    carries the expression rung 2 reads."""
    return SymbolFact(
        document_id="doc_1",
        symbol=_MODULE + CLIENT + "<init>(sig_96735f85).",
        construct_kind="constructor",
        enclosing=_MODULE + CLIENT,
        signature=Signature(
            parameters=[
                Parameter(
                    name="url",
                    type=TypeRef(symbol="java/lang/String#"),
                    annotations=[
                        AnnotationUse(annotation=VALUE_ANNOTATION, args={"value": "${billing.url}"})
                    ],
                )
            ]
        ),
    )


def test_rung_two_reads_the_annotation_of_the_constructor_that_wrote_the_field(
    tmp_path: Path,
):
    """Rung 2 with the writer NAMED: the `field_write` says `Client#<init>` wrote the field
    from its parameter 0, and that constructor's parameter 0 carries the expression."""
    caller = "com/acme/http/Client#constructorNamed()."
    facts = [
        *_base_chain(caller, CallArgument(kind="field", symbol=CLIENT + "constructorUrl.")),
        SymbolFact(
            document_id="doc_1", symbol=_MODULE + CLIENT + "constructorUrl.", construct_kind="field"
        ),
        _annotated_constructor(),
        FieldWriteFact(
            document_id="doc_1",
            field=CLIENT + "constructorUrl.",
            from_parameter=0,
            written_by=_MODULE + CLIENT + "<init>(sig_96735f85).",
        ),
    ]
    workspace = _resolve_fluent(tmp_path, facts, _fluent_catalog(_BASE_MATCHES))
    endpoint = _endpoint_of(workspace, caller)
    workspace.close()

    assert endpoint["path"] == "${billing.url}/invoices"
    assert endpoint["resolution"] == "resolved"


@pytest.mark.pins("shapes.a-field-borrows-an-annotation-only-from-its-CONSTRUCTOR-write")
def test_rung_two_lends_no_constructor_annotation_to_a_field_a_SETTER_wrote(tmp_path: Path):
    """`OI-214`. `static void setHost(String h) { Client.host = h; }` writes the field from
    ITS parameter 0, and the type also has a constructor whose parameter 0 carries
    `@Value("${billing.url}")`. Nothing ties the two: the setter's own parameter is what the
    field holds. Lending the constructor's annotation published `${billing.url}` as this
    address at `resolved`. Real input reaches it since `PUTSTATIC` became a field write
    (2026-10-26), and an instance setter beside an annotated constructor reached it before."""
    caller = "com/acme/http/Client#setterFed()."
    facts = [
        *_base_chain(caller, CallArgument(kind="field", symbol=CLIENT + "host.")),
        SymbolFact(document_id="doc_1", symbol=_MODULE + CLIENT + "host.", construct_kind="field"),
        _annotated_constructor(),
        FieldWriteFact(
            document_id="doc_1",
            field=CLIENT + "host.",
            from_parameter=0,
            written_by=_MODULE + CLIENT + "setHost(sig_5c2e1a01).",
        ),
    ]
    workspace = _resolve_fluent(tmp_path, facts, _fluent_catalog(_BASE_MATCHES))
    endpoint = _endpoint_of(workspace, caller)
    workspace.close()

    assert "${billing.url}" not in str(endpoint["path"])
    assert endpoint["resolution"] != "resolved"


def test_rung_three_synthesises_the_key_from_a_properties_field_read_directly(
    tmp_path: Path,
):
    """Rung 3, the direct form: the base argument reads a field of a type the
    properties annotation binds to a prefix, so the key is that prefix and
    the field's own declared name — synthesised into a placeholder
    expression, so every rung's answer has the one shape downstream reads."""
    caller = "com/acme/http/Client#propertiesFieldFed()."
    facts = [
        *_base_chain(caller, CallArgument(kind="field", symbol=PROPERTIES + "url.")),
        SymbolFact(
            document_id="doc_1", symbol=_MODULE + PROPERTIES + "url.", construct_kind="field"
        ),
        AnnotationFact(
            document_id="doc_1",
            target=_MODULE + PROPERTIES,
            retention="runtime",
            use=AnnotationUse(annotation=PROPERTIES_ANNOTATION, args={"prefix": "billing"}),
        ),
    ]
    workspace = _resolve_fluent(tmp_path, facts, _fluent_catalog(_BASE_MATCHES))
    endpoint = _endpoint_of(workspace, caller)
    workspace.close()

    assert endpoint["path"] == "${billing.url}/invoices"
    assert endpoint["resolution"] == "resolved"


def test_rung_three_follows_a_getter_result_to_the_property_it_binds(tmp_path: Path):
    """Rung 3, the getter form (checkpoint F-1, the realistic idiom): the
    argument is not a field read at all — it is the `unresolved` RESULT of
    `properties.getUrl()`. One hop from its `source` to the call site that
    produced it (D02 §2h's precedent, within this caller's own sites) names
    the owner; the owner carries the prefix; `getUrl` de-prefixes to `url`
    and relaxed-binds to the type's own declared `url` field, whose spelling
    the key then uses."""
    caller = "com/acme/http/Client#propertiesGetterFed()."
    facts = [
        _call(
            caller,
            PROPERTIES,
            "getUrl",
            0,
            receiver=4,
            result=20,
        ),
        *_base_chain(caller, CallArgument(kind="unresolved", source=20)),
        SymbolFact(
            document_id="doc_1", symbol=_MODULE + PROPERTIES + "url.", construct_kind="field"
        ),
        AnnotationFact(
            document_id="doc_1",
            target=_MODULE + PROPERTIES,
            retention="runtime",
            use=AnnotationUse(annotation=PROPERTIES_ANNOTATION, args={"prefix": "billing"}),
        ),
    ]
    workspace = _resolve_fluent(tmp_path, facts, _fluent_catalog(_BASE_MATCHES))
    endpoint = _endpoint_of(workspace, caller)
    workspace.close()

    assert endpoint["path"] == "${billing.url}/invoices"
    assert endpoint["resolution"] == "resolved"


def test_rung_three_relaxed_binds_a_getter_onto_the_fields_own_spelling(tmp_path: Path):
    """The relaxed binding is the point of the rung, not decoration: the
    accessor is `getBaseUrl` and the declared field is `base_url`, one key
    written two ways (`domain/config_keys.py`'s `normalize_key`, the very rule
    §2i's own `${...}` lookups use). The expression carries the field's
    spelling, which is what the configuration key is written as."""
    caller = "com/acme/http/Client#relaxedGetterFed()."
    facts = [
        _call(caller, PROPERTIES, "getBaseUrl", 0, receiver=4, result=20),
        *_base_chain(caller, CallArgument(kind="unresolved", source=20)),
        SymbolFact(
            document_id="doc_1", symbol=_MODULE + PROPERTIES + "base_url.", construct_kind="field"
        ),
        AnnotationFact(
            document_id="doc_1",
            target=_MODULE + PROPERTIES,
            retention="runtime",
            use=AnnotationUse(annotation=PROPERTIES_ANNOTATION, args={"prefix": "billing"}),
        ),
    ]
    workspace = _resolve_fluent(tmp_path, facts, _fluent_catalog(_BASE_MATCHES))
    endpoint = _endpoint_of(workspace, caller)
    workspace.close()

    assert endpoint["path"] == "${billing.base_url}/invoices"


def test_rung_four_leaves_a_field_nothing_explains_exactly_as_it_was(tmp_path: Path):
    """Rung 4: a field carrying no annotation, written by no constructor, on
    a type bound to no prefix. The ladder answers nothing and the row is
    today's honest answer — path NULL, `unresolved` — never a guess."""
    caller = "com/acme/http/Client#unexplainedFed()."
    facts = [
        *_base_chain(caller, CallArgument(kind="field", symbol=CLIENT + "mysteryUrl.")),
        SymbolFact(
            document_id="doc_1", symbol=_MODULE + CLIENT + "mysteryUrl.", construct_kind="field"
        ),
    ]
    workspace = _resolve_fluent(tmp_path, facts, _fluent_catalog(_BASE_MATCHES))
    endpoint = _endpoint_of(workspace, caller)
    workspace.close()

    assert (endpoint["path"], endpoint["peer"]) == (None, None)
    assert endpoint["resolution"] == "unresolved"


def test_a_catalog_declaring_no_field_sources_never_consults_the_ladder(tmp_path: Path):
    """The gate: the very facts rung 1 resolves from, under a catalog that
    declares no `field_sources` block at all. The ladder is never consulted,
    so the base is a field nobody read and the row is exactly what it was
    before 2F — which is what keeps every catalog that names no
    configuration vocabulary byte-identical."""
    caller = "com/acme/http/Client#fieldFed()."
    matches = {**_BASE_MATCHES}
    del matches["field_sources"]
    facts = [
        *_base_chain(caller, CallArgument(kind="field", symbol=CLIENT + "fieldUrl.")),
        *_annotated_field(CLIENT + "fieldUrl.", "${billing.url}"),
    ]
    workspace = _resolve_fluent(tmp_path, facts, _fluent_catalog(matches, "invented-no-sources"))
    endpoint = _endpoint_of(workspace, caller)
    workspace.close()

    assert (endpoint["path"], endpoint["resolution"]) == (None, "unresolved")


def test_a_literal_base_and_a_literal_path_compose_and_split_by_cp_two(tmp_path: Path):
    """Base composition's plain case: two literals concatenate into the one
    address the call really makes, and CP-2 splits THAT — the authority is
    the peer, the remainder the path. Before this task the base was captured
    by nobody and the row carried the relative path alone."""
    caller = "com/acme/http/Client#literalBase()."
    facts = _base_chain(
        caller, CallArgument(kind="string", value="https://billing.internal"), path="/invoices"
    )
    workspace = _resolve_fluent(tmp_path, facts, _fluent_catalog(_BASE_MATCHES))
    endpoint = _endpoint_of(workspace, caller)
    workspace.close()

    assert (endpoint["peer"], endpoint["path"]) == ("billing.internal", "/invoices")
    assert endpoint["resolution"] == "resolved"


def test_a_base_with_no_path_capture_stands_alone_as_the_address(tmp_path: Path):
    """A chain that never reaches a url step: the base IS the whole address,
    read exactly as a url capture would be."""
    caller = "com/acme/http/Client#baseOnly()."
    facts = _base_chain(
        caller, CallArgument(kind="string", value="https://billing.internal/root"), path=None
    )
    workspace = _resolve_fluent(tmp_path, facts, _fluent_catalog(_BASE_MATCHES))
    endpoint = _endpoint_of(workspace, caller)
    workspace.close()

    assert (endpoint["peer"], endpoint["path"]) == ("billing.internal", "/root")
    assert endpoint["resolution"] == "resolved"


def test_an_expression_bearing_composition_keeps_the_whole_expression_as_the_path(
    tmp_path: Path,
):
    """A composed address beginning `${` matches no scheme, so there is no
    authority to split off: the WHOLE expression is the path and `peer` stays
    NULL, unsplittable until the per-environment join resolves it.

    Deliberately built from facts none of the rung tests above use — its own
    field, its own key, its own path — and asserted as a WHOLE row, so it
    cannot pass on another test's evidence (fix round 1, F5)."""
    caller = "com/acme/http/Client#gatewaySettle()."
    facts = [
        *_base_chain(
            caller,
            CallArgument(kind="field", symbol=CLIENT + "gatewayUrl."),
            path="/settle",
        ),
        *_annotated_field(CLIENT + "gatewayUrl.", "${orders.gateway}"),
    ]
    workspace = _resolve_fluent(tmp_path, facts, _fluent_catalog(_BASE_MATCHES))
    endpoint = _endpoint_of(workspace, caller)
    workspace.close()

    assert (
        endpoint["protocol"],
        endpoint["direction"],
        endpoint["method"],
        endpoint["path"],
        endpoint["peer"],
        endpoint["resolution"],
        endpoint["handler"],
        endpoint["caller"],
        endpoint["catalog_id"],
    ) == (
        "http",
        "outbound",
        "GET",
        "${orders.gateway}/settle",
        None,
        "resolved",
        None,
        caller,
        "invented-fluent",
    )


def test_an_absolute_base_with_an_embedded_placeholder_is_never_split(tmp_path: Path):
    """Fix round 1, F2: `https://${billing.host}` + `/orders` matches CP-2's
    absolute-URL shape exactly, so the split fired and wrote
    `${billing.host}` into `peer` — an authority no environment ever named,
    and one the per-environment join reads only as a whole expression. The
    placeholder check runs BEFORE the split now: the whole composition is the
    path, `peer` NULL."""
    caller = "com/acme/http/Client#embeddedHost()."
    facts = _base_chain(
        caller,
        CallArgument(kind="string", value="https://${billing.host}"),
        path="/orders",
    )
    workspace = _resolve_fluent(tmp_path, facts, _fluent_catalog(_BASE_MATCHES))
    endpoint = _endpoint_of(workspace, caller)
    workspace.close()

    assert (endpoint["peer"], endpoint["path"]) == (None, "https://${billing.host}/orders")
    assert endpoint["resolution"] == "resolved"


def test_a_poisoned_base_never_reports_the_path_alone_as_the_address(tmp_path: Path):
    """Checkpoint D-4: a base that WAS captured and could not be read poisons
    the row — path NULL, `unresolved` — rather than letting the relative path
    stand in for an address it is only half of. `/invoices` presented as the
    whole answer would state a URL the module never calls."""
    caller = "com/acme/http/Client#poisonedBase()."
    facts = _base_chain(caller, CallArgument(kind="unresolved"), path="/invoices")
    workspace = _resolve_fluent(tmp_path, facts, _fluent_catalog(_BASE_MATCHES))
    endpoint = _endpoint_of(workspace, caller)
    workspace.close()

    assert (endpoint["peer"], endpoint["path"]) == (None, None)
    assert endpoint["resolution"] == "unresolved"


def test_a_field_kind_body_capture_drops_the_rows_resolution(tmp_path: Path):
    """Checkpoint F-2, the one place `field` did NOT already degrade like
    `unresolved`: a DECLARED payload capture holding a field argument names
    the field, never a payload type, so `request_shape` stays NULL — and a
    row claiming `resolved` beside a NULL payload column is exactly the
    ambiguity D01 §3's amendment exists to remove. The url still carries
    what it read (I1 narrows the row, never the column)."""
    caller = "com/acme/http/Client#fieldBody()."
    facts = [
        *_base_chain(
            caller, CallArgument(kind="string", value="https://billing.internal"), path="/invoices"
        ),
        _call(
            caller,
            URI_SPEC,
            "bodyValue",
            6,
            receiver=13,
            result=14,
            arguments=[CallArgument(kind="field", symbol=CLIENT + "payload.")],
        ),
    ]
    workspace = _resolve_fluent(tmp_path, facts, _fluent_catalog(_BASE_MATCHES))
    endpoint = _endpoint_of(workspace, caller)
    workspace.close()

    assert (endpoint["peer"], endpoint["path"]) == ("billing.internal", "/invoices")
    assert endpoint["request_shape"] is None
    assert endpoint["resolution"] == "unresolved"


def test_a_base_capture_and_a_channel_capture_together_are_refused_at_run_start(
    tmp_path: Path,
):
    """`base` is half of an address, so it collides with `channel` for the
    same reason `url` does — the two are different readings of one identity
    position, and `derive` only ever reads one of them. Refused by name at
    load rather than silently discarding the base."""
    matches = {
        "roots": [{"owner": "com.acme.http.WebClient", "method": "get", "captures": {}}],
        "steps": [
            {"method": "baseUrl", "captures": {"base": "arg0"}},
            {"method": "topic", "captures": {"channel": "arg0"}},
        ],
        "terminal": ["retrieve"],
    }
    catalog = _fluent_catalog(matches, "invented-base-and-channel")
    write_fact_file(tmp_path / "facts" / "Client.jsonl", _document(), straight_line([]))
    workspace = DuckDbWorkspace(tmp_path / "ws.duckdb")
    workspace.load_facts(tmp_path / "facts")

    with pytest.raises(CatalogError) as raised:
        derive_endpoints(workspace, [catalog], capabilities=FLUENT_CAPABILITIES)
    workspace.close()

    assert "invented-base-and-channel.yml" in str(raised.value)


@pytest.mark.parametrize(
    "block",
    [
        # Declared but EMPTY (fix round 1): a block naming nothing it must
        # name is a broken file, not a catalog opting out — only absence opts
        # out. `if not declared` read the two as the same thing and turned
        # this into a silent no-op.
        {},
        {
            "properties_annotation": "com.acme.config.ConfigurationProperties",
            "prefix_from": "prefix",
        },
        {
            "value_annotation": "com.acme.config.Value",
            "properties_annotation": "com.acme.config.ConfigurationProperties",
            "prefix_from": 7,
        },
        {
            "value_annotation": "com.acme.config.Value",
            "properties_annotation": "com.acme.config.ConfigurationProperties",
            "prefix_from": "prefix",
            "getter_prefixes": "get",
        },
    ],
)
def test_a_malformed_field_sources_block_is_refused_at_run_start(tmp_path: Path, block: dict):
    """An unchecked value does not stay in the file: a `field_sources` block
    missing an annotation, or spelling one as something other than a name,
    would make the whole ladder a silent no-op — indistinguishable from a
    catalog that deliberately declares none."""
    catalog = _fluent_catalog(
        {**_BASE_MATCHES, "field_sources": block}, "invented-bad-field-sources"
    )
    write_fact_file(tmp_path / "facts" / "Client.jsonl", _document(), straight_line([]))
    workspace = DuckDbWorkspace(tmp_path / "ws.duckdb")
    workspace.load_facts(tmp_path / "facts")

    with pytest.raises(CatalogError) as raised:
        derive_endpoints(workspace, [catalog], capabilities=FLUENT_CAPABILITIES)
    workspace.close()

    assert "invented-bad-field-sources.yml" in str(raised.value)


def test_a_single_call_url_argument_climbs_the_same_ladder(tmp_path: Path):
    """The ladder is shared, not a fluent-only rung: a `single_call` row's own
    `url_arg` reading a `@Value`-fed field resolves the same expression, and
    CP-2 splits it exactly as it would a literal at that position."""
    caller = "com/acme/http/Client#getBalance()."
    catalog = _single_call_catalog(
        {
            "owner": "com.acme.http.Client",
            "methods": [{"name": "getForObject", "http_method": "GET", "url_arg": 0}],
            "field_sources": FIELD_SOURCES,
        },
        catalog_id="invented-single-call-ladder",
        protocol="http",
    )
    facts = [
        CallSiteFact(
            document_id="doc_1",
            caller=caller,
            target=CallTarget(
                owner=CLIENT,
                name="getForObject",
                descriptor="(Ljava/lang/String;)Ljava/lang/Object;",
            ),
            invoke_kind="virtual",
            ordinal=0,
            receiver=3,
            result=12,
            arguments=[CallArgument(kind="field", symbol=CLIENT + "fieldUrl.")],
        ),
        *_annotated_field(CLIENT + "fieldUrl.", "${billing.url}/balances"),
    ]
    workspace = _resolve(tmp_path, facts, catalog)
    endpoint = _endpoint_of(workspace, caller)
    workspace.close()

    assert endpoint["path"] == "${billing.url}/balances"
    assert endpoint["resolution"] == "resolved"


# --- Fix round 1: the pre-root walk's bound, and three mutation survivors --

REGISTRY = "com/acme/http/Registry#"


def test_an_owner_free_step_reached_backward_never_fabricates_an_address(tmp_path: Path):
    """Reviewer probe 1: `registry.uri("registry-key")` produces the value the
    WebClient root is reached on. `uri` is an owner-free step, so an
    unbounded backward fold read that unrelated call's argument as this row's
    address — a resolved endpoint at `registry-key`, invented whole.

    Backward folding consults owner-DECLARED steps only (the `combinator`
    rooting rule reapplied), so the registry call folds nothing and the row is
    the honest answer: this chain never captured an address."""
    caller = "com/acme/http/Client#registryRooted()."
    facts = [
        _call(
            caller,
            REGISTRY,
            "uri",
            0,
            receiver=1,
            result=5,
            arguments=[CallArgument(kind="string", value="registry-key")],
        ),
        _call(caller, WEBCLIENT, "get", 1, receiver=5, result=6),
        _call(caller, URI_SPEC, "retrieve", 2, receiver=6, result=7),
    ]
    workspace = _resolve_fluent(tmp_path, facts, _fluent_catalog(_BASE_MATCHES))
    endpoint = _endpoint_of(workspace, caller)
    workspace.close()

    assert (endpoint["path"], endpoint["peer"]) == (None, None)
    assert endpoint["resolution"] == "unresolved"


def test_one_chains_url_never_leaks_backward_into_another_chains_row(tmp_path: Path):
    """Reviewer probe 2: two roots in one caller, the second reached from a
    value produced DOWNSTREAM of the first chain's own `uri("/a")`. An
    unbounded backward fold walked through it and gave root B an address it
    never captured — `/a` reported twice, once on a chain that never
    mentioned it.

    Root B captures no url of its own, so its honest row is path NULL; `/a`
    belongs to root A alone."""
    caller = "com/acme/http/Client#twoChains()."
    facts = [
        _call(caller, WEBCLIENT, "get", 0, receiver=10, result=11),
        _call(
            caller,
            URI_SPEC,
            "uri",
            1,
            receiver=11,
            result=12,
            arguments=[CallArgument(kind="string", value="/a")],
        ),
        _call(caller, URI_SPEC, "retrieve", 2, receiver=12, result=13),
        # Something consumes the first chain's own `uri` result and hands
        # back a client the second chain roots on.
        _call(caller, URI_SPEC, "unwrap", 3, receiver=12, result=40),
        _call(caller, WEBCLIENT, "get", 4, receiver=40, result=41),
        _call(caller, URI_SPEC, "retrieve", 5, receiver=41, result=42),
    ]
    workspace = _resolve_fluent(tmp_path, facts, _fluent_catalog(_BASE_MATCHES))
    rows = [e for e in workspace.query("endpoints") if e["caller"] == caller]
    workspace.close()

    assert {(row["path"], row["resolution"]) for row in rows} == {
        ("/a", "resolved"),
        (None, "unresolved"),
    }


def test_the_pre_root_fold_reads_the_prefix_in_real_chain_order(tmp_path: Path):
    """Two `baseUrl` calls before the root: the SECOND is what the builder
    ends up carrying, so last-wins has to mean the same backward as forward.
    The producers are collected root-outward and folded reversed; drop the
    reversal and the first base wins instead — a silently wrong address, the
    kind no other assertion here would catch."""
    caller = "com/acme/http/Client#twoBases()."
    facts = [
        _call(caller, WEBCLIENT, "builder", 0, receiver=None, result=2, invoke_kind="static"),
        _call(
            caller,
            BUILDER_SPEC,
            "baseUrl",
            1,
            receiver=2,
            result=5,
            arguments=[CallArgument(kind="string", value="https://first.internal")],
        ),
        _call(
            caller,
            BUILDER_SPEC,
            "baseUrl",
            2,
            receiver=5,
            result=7,
            arguments=[CallArgument(kind="string", value="https://second.internal")],
        ),
        _call(caller, BUILDER_SPEC, "build", 3, receiver=7, result=10),
        _call(caller, WEBCLIENT, "get", 4, receiver=10, result=11),
        _call(
            caller,
            URI_SPEC,
            "uri",
            5,
            receiver=11,
            result=12,
            arguments=[CallArgument(kind="string", value="/orders")],
        ),
        _call(caller, URI_SPEC, "retrieve", 6, receiver=12, result=13),
    ]
    workspace = _resolve_fluent(tmp_path, facts, _fluent_catalog(_BASE_MATCHES))
    endpoint = _endpoint_of(workspace, caller)
    workspace.close()

    assert (endpoint["peer"], endpoint["path"]) == ("second.internal", "/orders")


def test_a_readable_base_beside_an_unreadable_url_still_derives_unresolved(tmp_path: Path):
    """The url capture was REACHED — the chain ran `uri(<a lambda>)` — and
    could not be read. Half an address is not an address, so the row is path
    NULL, `unresolved`, even though the base read perfectly. Distinct from a
    chain that never reaches a url step at all, where the base legitimately
    stands alone (the test above)."""
    caller = "com/acme/http/Client#unreadableUri()."
    facts = [
        _call(caller, WEBCLIENT, "builder", 0, receiver=None, result=2, invoke_kind="static"),
        _call(
            caller,
            BUILDER_SPEC,
            "baseUrl",
            1,
            receiver=2,
            result=7,
            arguments=[CallArgument(kind="string", value="https://billing.internal")],
        ),
        _call(caller, BUILDER_SPEC, "build", 2, receiver=7, result=10),
        _call(caller, WEBCLIENT, "get", 3, receiver=10, result=11),
        _call(
            caller,
            URI_SPEC,
            "uri",
            4,
            receiver=11,
            result=12,
            arguments=[CallArgument(kind="lambda", symbol=CLIENT + "lambda$build$0().")],
        ),
        _call(caller, URI_SPEC, "retrieve", 5, receiver=12, result=13),
    ]
    workspace = _resolve_fluent(tmp_path, facts, _fluent_catalog(_BASE_MATCHES))
    endpoint = _endpoint_of(workspace, caller)
    workspace.close()

    assert (endpoint["path"], endpoint["peer"]) == (None, None)
    assert endpoint["resolution"] == "unresolved"


def test_rung_three_never_follows_a_call_that_takes_arguments(tmp_path: Path):
    """A property accessor takes none. `properties.getUrl(tenant)` is a
    lookup, not a property read, and reading it as one would name a key the
    configuration does not have — so the zero-argument guard holds and the
    ladder answers nothing."""
    caller = "com/acme/http/Client#parameterisedGetter()."
    facts = [
        _call(
            caller,
            PROPERTIES,
            "getUrl",
            0,
            receiver=4,
            result=20,
            arguments=[CallArgument(kind="string", value="tenant-a")],
        ),
        *_base_chain(caller, CallArgument(kind="unresolved", source=20)),
        SymbolFact(
            document_id="doc_1", symbol=_MODULE + PROPERTIES + "url.", construct_kind="field"
        ),
        AnnotationFact(
            document_id="doc_1",
            target=_MODULE + PROPERTIES,
            retention="runtime",
            use=AnnotationUse(annotation=PROPERTIES_ANNOTATION, args={"prefix": "billing"}),
        ),
    ]
    workspace = _resolve_fluent(tmp_path, facts, _fluent_catalog(_BASE_MATCHES))
    endpoint = _endpoint_of(workspace, caller)
    workspace.close()

    assert (endpoint["path"], endpoint["resolution"]) == (None, "unresolved")


# --- 2I Task 5: the argument-type identity and the configured address ------
#
# Two `single_call` vocabulary forms (2I design §4), over an INVENTED
# framework exactly as the sections above invent theirs. Both exist because
# some protocols put the operation's identity on the SOAPISH_PAYLOAD rather than in
# the address, and put the address on the client rather than at the call.

SOAPISH_TEMPLATE = "com/acme/soapish/Template#"
SOAPISH_PAYLOAD = "com/acme/soapish/PlaceRequest#"
SOAPISH_ROOT = "com/acme/soapish/Root#"
SOAPISH_CLIENT = "com/acme/soapish/Client#"

_SOAPISH_IDENTITY = {
    "arg": 0,
    "annotation": "com.acme.soapish.Root",
    "name_from": "name",
    "qualifier_from": "namespace",
    "format": "qname",
}


def _soapish_catalog(matches: dict, catalog_id: str = "invented-argument-type") -> Catalog:
    return Catalog(
        id=catalog_id,
        style="single_call",
        protocol="soap",
        direction="outbound",
        requires=("call_site", "string_constants"),
        matches=matches,
        source=Path(f"tests/{catalog_id}.yml"),
    )


def _identity_matches(**extra: object) -> dict:
    return {
        "owner": "com.acme.soapish.Template",
        "methods": [{"name": "send", "arity": 1, "path_from_argument_type": _SOAPISH_IDENTITY}],
        **extra,
    }


def _soapish_payload_method(name: str, payload: str = SOAPISH_PAYLOAD) -> SymbolFact:
    """The calling method's own declaration — the ONE place the argument's
    declared type is written down (the call's own descriptor is erased)."""
    return SymbolFact(
        document_id="doc_1",
        symbol=_MODULE + SOAPISH_CLIENT + f"{name}(sig_a).",
        construct_kind="method",
        enclosing=_MODULE + SOAPISH_CLIENT,
        signature=Signature(
            parameters=[Parameter(name="request", type=TypeRef(symbol=payload))],
            returns=TypeRef(symbol="java/lang/Object#"),
        ),
    )


def _soapish_root_annotation(args: dict, target: str = SOAPISH_PAYLOAD) -> AnnotationFact:
    return AnnotationFact(
        document_id="doc_1",
        target=_MODULE + target,
        retention="runtime",
        use=AnnotationUse(annotation=SOAPISH_ROOT, args=args),
    )


def _soapish_send(caller: str, arguments: list, name: str = "send") -> CallSiteFact:
    return CallSiteFact(
        document_id="doc_1",
        caller=caller,
        target=CallTarget(owner=SOAPISH_TEMPLATE, name=name, descriptor="(Ljava/lang/Object;)V"),
        invoke_kind="virtual",
        ordinal=0,
        receiver=3,
        result=5,
        arguments=arguments,
    )


def test_a_payload_arguments_declared_type_names_the_operation(tmp_path: Path):
    """2I design §4, form 1. The call site carries `{"kind": "parameter",
    "value": 0}` and an ERASED descriptor, so nothing at the call names the
    payload — the identity is one hop out, through the caller's own declared
    signature to the argument's type, and off that type's annotation.
    `{namespace}name` is the same QName notation the annotation-driven side
    composes, which is what lets a caller and a handler meet on one string."""
    caller = _MODULE + SOAPISH_CLIENT + "place(sig_a)."
    facts = [
        _soapish_send(caller, [CallArgument(kind="parameter", value=0)]),
        _soapish_payload_method("place"),
        _soapish_root_annotation({"name": "placeRequest", "namespace": "http://acme.example/ws"}),
    ]
    workspace = _resolve(tmp_path, facts, _soapish_catalog(_identity_matches()))
    [endpoint] = workspace.query("endpoints")
    workspace.close()

    assert endpoint["path"] == "{http://acme.example/ws}placeRequest"
    assert (endpoint["method"], endpoint["peer"]) == (None, None)
    assert endpoint["resolution"] == "resolved"
    assert endpoint["caller"] == caller
    # The type the identity was read THROUGH is the payload, so the row
    # describes its request without a `body_arg` that would have failed on a
    # bare parameter (checkpoint ruling I1).
    assert json.loads(str(endpoint["request_shape"]))["shape_id"] == SOAPISH_PAYLOAD


def test_a_url_literal_beside_the_identity_fills_peer_and_never_the_path(tmp_path: Path):
    """The URI-carrying overload. `peer_of` keeps the whole address rather
    than splitting it (CP-2's split answers a different question: for this
    protocol the address is not the identity), and the `path` column stays
    the operation's — an address written into it would publish a transport
    URL as an operation name."""
    caller = _MODULE + SOAPISH_CLIENT + "placeAt(sig_a)."
    matches = {
        "owner": "com.acme.soapish.Template",
        "methods": [
            {
                "name": "send",
                "arity": 2,
                "url_arg": 0,
                "path_from_argument_type": {**_SOAPISH_IDENTITY, "arg": 1},
            }
        ],
    }
    facts = [
        _soapish_send(
            caller,
            [
                CallArgument(kind="string", value="http://acme.example/ws/direct"),
                CallArgument(kind="parameter", value=0),
            ],
        ),
        _soapish_payload_method("placeAt"),
        _soapish_root_annotation({"name": "placeRequest", "namespace": "http://acme.example/ws"}),
    ]
    workspace = _resolve(tmp_path, facts, _soapish_catalog(matches, "invented-argument-type-url"))
    [endpoint] = workspace.query("endpoints")
    workspace.close()

    assert endpoint["path"] == "{http://acme.example/ws}placeRequest"
    assert endpoint["peer"] == "http://acme.example/ws/direct"
    assert endpoint["resolution"] == "resolved"


def test_an_argument_that_is_not_a_bare_parameter_names_no_operation(tmp_path: Path):
    """The soundness boundary, unchanged from the parse join it shares its
    primitive with: only a BARE parameter reference names one declared type.
    A constructed instance at that position is a real payload the row can
    still describe from its own symbol — but it is not the caller's declared
    parameter, so the identity hop does not run and the operation is honestly
    unresolved rather than guessed from the instance's type."""
    caller = _MODULE + SOAPISH_CLIENT + "place(sig_a)."
    facts = [
        _soapish_send(caller, [CallArgument(kind="instance", symbol=SOAPISH_PAYLOAD)]),
        _soapish_payload_method("place"),
        _soapish_root_annotation({"name": "placeRequest", "namespace": "http://acme.example/ws"}),
    ]
    workspace = _resolve(
        tmp_path, facts, _soapish_catalog(_identity_matches(), "invented-not-bare")
    )
    [endpoint] = workspace.query("endpoints")
    workspace.close()

    assert endpoint["path"] is None
    assert endpoint["resolution"] == "unresolved"


@pytest.mark.parametrize(
    "args",
    [
        pytest.param({"namespace": "http://acme.example/ws"}, id="no name"),
        pytest.param({"name": "placeRequest"}, id="no namespace"),
        pytest.param({}, id="neither"),
    ],
)
def test_an_absent_identity_attribute_derives_no_operation_rather_than_a_default(
    tmp_path: Path, args: dict
):
    """DR-6's refusal-to-default, at the one place this phase could most
    easily have guessed. A framework's own defaults for these attributes are
    never written into the annotation USE (checkpoint item 4) and, for a
    namespace, live in a schema no class file carries — so an absent
    attribute derives an unresolved operation, never a plausible-looking one
    published at `resolved`/`compiler`.

    The SOAPISH_PAYLOAD is still described: the annotation was found, so the type is
    a payload of the family the catalog names — it is only unnamed."""
    caller = _MODULE + SOAPISH_CLIENT + "place(sig_a)."
    facts = [
        _soapish_send(caller, [CallArgument(kind="parameter", value=0)]),
        _soapish_payload_method("place"),
        _soapish_root_annotation(args),
    ]
    workspace = _resolve(tmp_path, facts, _soapish_catalog(_identity_matches(), "invented-absent"))
    [endpoint] = workspace.query("endpoints")
    workspace.close()

    assert (endpoint["path"], endpoint["resolution"]) == (None, "unresolved")
    assert json.loads(str(endpoint["request_shape"]))["shape_id"] == SOAPISH_PAYLOAD


def test_an_unannotated_argument_type_describes_no_payload_either(tmp_path: Path):
    """A type carrying none of the catalog's annotation is not evidence of a
    payload — the position could be anything (a callback, an option object).
    So neither the identity nor the request shape is claimed, which is what
    keeps an overload this catalog mis-guessed from describing the wrong
    type as its contract."""
    caller = _MODULE + SOAPISH_CLIENT + "place(sig_a)."
    facts = [
        _soapish_send(caller, [CallArgument(kind="parameter", value=0)]),
        _soapish_payload_method("place"),
    ]
    workspace = _resolve(
        tmp_path, facts, _soapish_catalog(_identity_matches(), "invented-unannotated")
    )
    [endpoint] = workspace.query("endpoints")
    workspace.close()

    assert (endpoint["path"], endpoint["request_shape"]) == (None, None)
    assert endpoint["resolution"] == "unresolved"


@pytest.mark.parametrize(
    "rule",
    [
        pytest.param({**_SOAPISH_IDENTITY, "format": "brackets"}, id="unknown format"),
        pytest.param(
            {k: v for k, v in _SOAPISH_IDENTITY.items() if k != "format"}, id="qualifier, no format"
        ),
        pytest.param(
            {k: v for k, v in _SOAPISH_IDENTITY.items() if k != "qualifier_from"},
            id="format, no qualifier",
        ),
        pytest.param(
            {k: v for k, v in _SOAPISH_IDENTITY.items() if k != "name_from"}, id="no name_from"
        ),
        pytest.param({**_SOAPISH_IDENTITY, "arg": "0"}, id="arg not an int"),
        pytest.param({**_SOAPISH_IDENTITY, "extra": 1}, id="unknown key"),
        pytest.param("root", id="not a mapping"),
    ],
)
def test_a_malformed_identity_rule_is_refused_at_run_start(tmp_path: Path, rule: object):
    """The `validate_methods` discipline: an unchecked value does not stay in
    the file. Each shape here would otherwise derive a quietly WRONG identity
    or silently none at all — both worse than a refused catalog, because both
    are published at `resolved`/`compiler`."""
    matches = {
        "owner": "com.acme.soapish.Template",
        "methods": [{"name": "send", "arity": 1, "path_from_argument_type": rule}],
    }
    with pytest.raises(CatalogError):
        _resolve(tmp_path, [], _soapish_catalog(matches, "invented-bad-identity"))


def test_an_identity_rule_beside_record_arg_is_refused_at_run_start(tmp_path: Path):
    """`record_arg` IS the channel+payload source (D02 §2), so a row naming
    both states one capture twice — contradictory evidence, not a richer
    row."""
    matches = {
        "owner": "com.acme.soapish.Template",
        "methods": [
            {
                "name": "send",
                "arity": 1,
                "record_arg": 0,
                "path_from_argument_type": _SOAPISH_IDENTITY,
            }
        ],
    }
    with pytest.raises(CatalogError):
        _resolve(tmp_path, [], _soapish_catalog(matches, "invented-identity-record"))


def test_an_identity_rule_beside_body_arg_is_refused_at_run_start(tmp_path: Path):
    """The same collision one key along, and `OI-77` is what made it reachable.

    The identity rule resolves the payload from its argument's DECLARED TYPE, and the run
    loop falls back to that whenever `body_arg` read nothing. Since a produced descriptor
    now keeps a row `resolved`, a row declaring both would report a body capture that
    genuinely failed as resolved — a wrong `resolution` published at `compiler` evidence,
    which is the one thing `_validate_identity` exists to stop.

    No shipped catalog declares the pair. Refusing it at load is what keeps that true
    without asking the next author to know it."""
    matches = {
        "owner": "com.acme.soapish.Template",
        "methods": [
            {
                "name": "send",
                "arity": 2,
                "body_arg": 1,
                "path_from_argument_type": _SOAPISH_IDENTITY,
            }
        ],
    }
    with pytest.raises(CatalogError):
        _resolve(tmp_path, [], _soapish_catalog(matches, "invented-identity-body"))


# --- 2I Task 5, form 2: the address the client was CONFIGURED with --------

_SOAPISH_FIELD_SOURCES = {
    "value_annotation": "com.acme.config.Value",
    "properties_annotation": "com.acme.config.Properties",
    "prefix_from": "prefix",
    "getter_prefixes": ["get"],
}
SOAPISH_VALUE = "com/acme/config/Value#"


def _soapish_constructor(expression: str = "${acme.billing.uri}") -> SymbolFact:
    """The client's own constructor, its address parameter carrying the
    configuration expression — a parameter's annotations live inside its
    declaration's signature and nowhere else (Task 6 checkpoint (3))."""
    return SymbolFact(
        document_id="doc_1",
        symbol=_MODULE + SOAPISH_CLIENT + "<init>(sig_c).",
        construct_kind="constructor",
        enclosing=_MODULE + SOAPISH_CLIENT,
        signature=Signature(
            parameters=[
                Parameter(
                    name="uri",
                    type=TypeRef(symbol="java/lang/String#"),
                    annotations=[
                        AnnotationUse(annotation=SOAPISH_VALUE, args={"value": expression})
                    ],
                )
            ]
        ),
    )


def _soapish_setup_call(caller: str, argument: CallArgument, ordinal: int = 1) -> CallSiteFact:
    return CallSiteFact(
        document_id="doc_1",
        caller=caller,
        target=CallTarget(
            owner=SOAPISH_TEMPLATE, name="setDefaultUri", descriptor="(Ljava/lang/String;)V"
        ),
        invoke_kind="virtual",
        ordinal=ordinal,
        receiver=12,
        result=None,
        arguments=[argument],
    )


def test_an_address_less_call_takes_the_address_its_own_type_configured(tmp_path: Path):
    """2I design §4, form 2, end to end: the call passes no address, the
    declaring type set one on the client in its own constructor, and that
    setter argument is the constructor's own `@Value` parameter — the field
    ladder's parameter rung, reached without a field to follow. The
    expression lands in `peer` whole, where the per-environment join reads
    it."""
    caller = _MODULE + SOAPISH_CLIENT + "place(sig_a)."
    facts = [
        _soapish_send(caller, [CallArgument(kind="parameter", value=0)]),
        _soapish_payload_method("place"),
        _soapish_root_annotation({"name": "placeRequest", "namespace": "http://acme.example/ws"}),
        _soapish_setup_call(
            _MODULE + SOAPISH_CLIENT + "<init>(sig_c).", CallArgument(kind="parameter", value=0)
        ),
        _soapish_constructor(),
    ]
    matches = _identity_matches(
        default_address={"method": "setDefaultUri", "arg": 0}, field_sources=_SOAPISH_FIELD_SOURCES
    )
    workspace = _resolve(tmp_path, facts, _soapish_catalog(matches, "invented-default-address"))
    [endpoint] = workspace.query("endpoints")
    workspace.close()

    assert endpoint["peer"] == "${acme.billing.uri}"
    assert endpoint["path"] == "{http://acme.example/ws}placeRequest"
    assert endpoint["resolution"] == "resolved"


def test_two_configured_addresses_in_one_type_refuse_rather_than_pick(tmp_path: Path):
    """Two candidates are not an address. Picking either would publish a peer
    the code does not state, so the row keeps its operation and drops its
    resolution — I1's own shape, applied to a declared capture that read two
    answers instead of none."""
    caller = _MODULE + SOAPISH_CLIENT + "place(sig_a)."
    facts = [
        _soapish_send(caller, [CallArgument(kind="parameter", value=0)]),
        _soapish_payload_method("place"),
        _soapish_root_annotation({"name": "placeRequest", "namespace": "http://acme.example/ws"}),
        _soapish_setup_call(
            _MODULE + SOAPISH_CLIENT + "<init>(sig_c).",
            CallArgument(kind="string", value="http://one.example"),
        ),
        _soapish_setup_call(
            _MODULE + SOAPISH_CLIENT + "reconfigure().",
            CallArgument(kind="string", value="http://two.example"),
            ordinal=0,
        ),
    ]
    matches = _identity_matches(
        default_address={"method": "setDefaultUri", "arg": 0}, field_sources=_SOAPISH_FIELD_SOURCES
    )
    workspace = _resolve(tmp_path, facts, _soapish_catalog(matches, "invented-two-addresses"))
    [endpoint] = workspace.query("endpoints")
    workspace.close()

    assert endpoint["peer"] is None
    assert endpoint["path"] == "{http://acme.example/ws}placeRequest"
    assert endpoint["resolution"] == "unresolved"


def test_a_configuration_made_by_another_type_is_never_borrowed(tmp_path: Path):
    """The boundary that makes form 2 sound. Nothing links a call's receiver
    to the field holding it — a receiver is a value id, meaningless outside
    its own method (D00 §5) — so a client configured in some OTHER class
    proves nothing about this one's address, and the row says so."""
    caller = _MODULE + SOAPISH_CLIENT + "place(sig_a)."
    other = "com/acme/soapish/OtherConfig#"
    facts = [
        _soapish_send(caller, [CallArgument(kind="parameter", value=0)]),
        _soapish_payload_method("place"),
        _soapish_root_annotation({"name": "placeRequest", "namespace": "http://acme.example/ws"}),
        _soapish_setup_call(
            _MODULE + other + "configure().",
            CallArgument(kind="string", value="http://one.example"),
        ),
    ]
    matches = _identity_matches(
        default_address={"method": "setDefaultUri", "arg": 0}, field_sources=_SOAPISH_FIELD_SOURCES
    )
    workspace = _resolve(tmp_path, facts, _soapish_catalog(matches, "invented-other-type"))
    [endpoint] = workspace.query("endpoints")
    workspace.close()

    assert endpoint["peer"] is None
    assert endpoint["resolution"] == "unresolved"


def test_a_declared_url_position_always_wins_over_the_configured_address(tmp_path: Path):
    """A declared position is the call's OWN answer. A framework whose client
    carries a default and whose call may override it states both, and the
    call is the nearer declaration — the same precedence a method-level scope
    takes over a type-level one."""
    caller = _MODULE + SOAPISH_CLIENT + "placeAt(sig_a)."
    matches = {
        "owner": "com.acme.soapish.Template",
        "methods": [
            {
                "name": "send",
                "arity": 2,
                "url_arg": 0,
                "path_from_argument_type": {**_SOAPISH_IDENTITY, "arg": 1},
            }
        ],
        "default_address": {"method": "setDefaultUri", "arg": 0},
        "field_sources": _SOAPISH_FIELD_SOURCES,
    }
    facts = [
        _soapish_send(
            caller,
            [
                CallArgument(kind="string", value="http://acme.example/ws/direct"),
                CallArgument(kind="parameter", value=0),
            ],
        ),
        _soapish_payload_method("placeAt"),
        _soapish_root_annotation({"name": "placeRequest", "namespace": "http://acme.example/ws"}),
        _soapish_setup_call(
            _MODULE + SOAPISH_CLIENT + "<init>(sig_c).",
            CallArgument(kind="string", value="http://configured.example"),
        ),
    ]
    workspace = _resolve(tmp_path, facts, _soapish_catalog(matches, "invented-position-wins"))
    [endpoint] = workspace.query("endpoints")
    workspace.close()

    assert endpoint["peer"] == "http://acme.example/ws/direct"


@pytest.mark.parametrize(
    "declared",
    [
        pytest.param({"method": "setDefaultUri"}, id="no arg"),
        pytest.param({"arg": 0}, id="no method"),
        pytest.param({"method": "setDefaultUri", "arg": "0"}, id="arg not an int"),
        pytest.param({"method": "setDefaultUri", "arg": 0, "extra": 1}, id="unknown key"),
        pytest.param("setDefaultUri", id="not a mapping"),
    ],
)
def test_a_malformed_default_address_is_refused_at_run_start(tmp_path: Path, declared: object):
    """A block that cannot be honoured would resolve every address-less call
    to nothing — indistinguishable from a catalog that never declared the
    word, which is exactly the silence `ports/catalogs.py`'s discipline
    refuses."""
    matches = _identity_matches(default_address=declared, field_sources=_SOAPISH_FIELD_SOURCES)
    with pytest.raises(CatalogError):
        _resolve(tmp_path, [], _soapish_catalog(matches, "invented-bad-default-address"))


def test_the_declared_format_is_what_composes_the_identity(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    """The composition branches on the DECLARED word rather than assuming
    today's only one — `derive_endpoints.sql`'s own `$qualifier_format`
    shape. Proved by widening the validated set without teaching the composer
    the new word: validation accepts the rule, and the identity comes out
    UNRESOLVED rather than silently composed as a QName. A hardcoded
    composition would have published `{ns}name` for a format nobody
    implemented."""
    monkeypatch.setattr(sc_word_checks, "_IDENTITY_FORMATS", frozenset({"qname", "curie"}))
    caller = _MODULE + SOAPISH_CLIENT + "place(sig_a)."
    matches = {
        "owner": "com.acme.soapish.Template",
        "methods": [
            {
                "name": "send",
                "arity": 1,
                "path_from_argument_type": {**_SOAPISH_IDENTITY, "format": "curie"},
            }
        ],
    }
    facts = [
        _soapish_send(caller, [CallArgument(kind="parameter", value=0)]),
        _soapish_payload_method("place"),
        _soapish_root_annotation({"name": "placeRequest", "namespace": "http://acme.example/ws"}),
    ]
    workspace = _resolve(tmp_path, facts, _soapish_catalog(matches, "invented-second-format"))
    [endpoint] = workspace.query("endpoints")
    workspace.close()

    assert (endpoint["path"], endpoint["resolution"]) == (None, "unresolved")


# --- 2O Task 7: `spring-rabbit-template.yml`, proved against the REAL shipped
# file (no fixture module calls a `RabbitTemplate` — the `spring-websocket.yml`
# precedent above), and its §10 near-miss.

RABBIT_TEMPLATE = "org/springframework/amqp/rabbit/core/RabbitTemplate#"


def _rabbit_template_catalog() -> Catalog:
    return next(
        c for c in YamlCatalogSource(CATALOGS_DIR).load() if c.id == "spring-rabbit-template"
    )


# Every descriptor below is `javap -s`'s own output, spring-rabbit 3.1.4 and
# spring-jms 6.1.6 — the versions the catalogs' comments name.
_RABBIT_EXCHANGE_KEY_BODY = "(Ljava/lang/String;Ljava/lang/String;Ljava/lang/Object;)V"
_RABBIT_KEY_BODY = "(Ljava/lang/String;Ljava/lang/Object;)V"
_RABBIT_KEY_BODY_POST = (
    "(Ljava/lang/String;Ljava/lang/Object;Lorg/springframework/amqp/core/MessagePostProcessor;)V"
)
_RABBIT_BODY_POST = "(Ljava/lang/Object;Lorg/springframework/amqp/core/MessagePostProcessor;)V"
_JMS_DESTINATION_BODY = "(Ljava/lang/String;Ljava/lang/Object;)V"
_JMS_BODY_POST = "(Ljava/lang/Object;Lorg/springframework/jms/core/MessagePostProcessor;)V"


def _convert_and_send(
    caller: str,
    owner: str,
    arguments: list,
    descriptor: str = _RABBIT_EXCHANGE_KEY_BODY,
) -> CallSiteFact:
    return CallSiteFact(
        document_id="doc_1",
        caller=caller,
        target=CallTarget(owner=owner, name="convertAndSend", descriptor=descriptor),
        invoke_kind="virtual",
        ordinal=0,
        receiver=3,
        result=None,
        arguments=arguments,
    )


def test_the_rabbit_template_renders_the_exchange_and_routing_key_as_one_identity(
    tmp_path: Path,
):
    """AMQP routes on the exchange AND the routing key, so the pair is the
    wire identity. Either half published alone names a different destination —
    the exchange alone names everything bound to it, the routing key alone
    names whatever the default exchange routes it to — and this is the shipped
    file's own `address_arg_2` + `address_separator` doing the composing."""
    caller = "com/acme/orders/messaging/OrderPublisher#publish()."
    facts = [
        _convert_and_send(
            caller,
            RABBIT_TEMPLATE,
            [
                CallArgument(kind="string", value="orders.exchange"),
                CallArgument(kind="string", value="order.created"),
                CallArgument(kind="class", symbol=ORDER_VIEW),
            ],
        )
    ]
    workspace = _resolve(tmp_path, facts, _rabbit_template_catalog())
    [endpoint] = [e for e in workspace.query("endpoints") if e["caller"] == caller]
    workspace.close()

    assert (endpoint["protocol"], endpoint["direction"]) == ("amqp", "outbound")
    assert endpoint["path"] == "orders.exchange/order.created"
    assert endpoint["resolution"] == "resolved"
    assert endpoint["peer"] is None


@pytest.mark.declines("spring-rabbit-template")
@pytest.mark.pins("single_call.call-site-owner")
def test_a_convertandsend_on_an_owner_that_is_not_a_rabbit_template_derives_nothing(
    tmp_path: Path,
):
    """§10 near-miss, negating the catalog's `owner` conjunct while satisfying
    every other one: the method name, the arity and all three argument kinds
    are exactly a matching call, and only the receiver's type differs.

    `convertAndSend` is not a name Spring AMQP owns — `JmsTemplate` declares
    it too, and so may any application class. A row derived here would publish
    an AMQP destination for a call that never reached a broker, at
    `resolved`/`compiler` where nothing downstream could tell it from an
    observation. It would also DOUBLE every JMS publication, since
    `spring-jms-template.yml` matches the same name."""
    caller = "com/acme/orders/messaging/OrderPublisher#publish()."
    facts = [
        _convert_and_send(
            caller,
            "com/acme/orders/messaging/HomeGrownTemplate#",
            [
                CallArgument(kind="string", value="orders.exchange"),
                CallArgument(kind="string", value="order.created"),
                CallArgument(kind="class", symbol=ORDER_VIEW),
            ],
        )
    ]
    workspace = _resolve(tmp_path, facts, _rabbit_template_catalog())
    rows = workspace.query("endpoints")
    workspace.close()

    assert rows == []


def test_a_convertandsend_on_the_declared_interface_derives_the_same_row(tmp_path: Path):
    """W10, and the delivery W9 exists for: a catalog may name ONE library under
    several names (§3.1), and a call site's owner is the DECLARED type.

    A codebase that writes `AmqpTemplate rabbit` rather than `RabbitTemplate
    rabbit` — which is the idiomatic Spring style, and what every Spring guide
    shows — produced a call site whose owner the catalog did not name, so the
    publication derived NOTHING. Not a wrong row: no row, silently.

    The interface is a measured alternate, not a guessed one: CP-10's harness
    resolves `AmqpTemplate` out of spring-amqp 3.1.4 and confirms it declares
    every descriptor this catalog matches. It aborted the run until its
    coordinate was added, which is how the wrong artifact was caught —
    `AmqpTemplate` is in spring-amqp, not in spring-rabbit where the template
    class lives.
    """
    caller = "com/acme/orders/messaging/OrderPublisher#publish()."
    facts = [
        _convert_and_send(
            caller,
            "org/springframework/amqp/core/AmqpTemplate#",
            [
                CallArgument(kind="string", value="orders.exchange"),
                CallArgument(kind="string", value="order.created"),
                CallArgument(kind="class", symbol=ORDER_VIEW),
            ],
        )
    ]
    workspace = _resolve(tmp_path, facts, _rabbit_template_catalog())
    rows = workspace.query("endpoints")
    workspace.close()

    # The same row the class-typed call derives, composed address and all — which
    # is the assertion: the alternate is a NAME for the same library, not a second
    # rule with its own behaviour.
    assert [(row["protocol"], row["path"]) for row in rows] == [
        ("amqp", "orders.exchange/order.created")
    ]


# --- 2O Task 7 review, Critical 1, against the SHIPPED files: the two calls the
# reviewer reproduced, each of which published a MESSAGE PAYLOAD as a wire
# destination at `resolved`/`compiler`. Both descriptor sets are `javap -s`
# output (spring-rabbit 3.1.4, spring-jms 6.1.6), not recollection.


@pytest.mark.declines("spring-rabbit-template")
@pytest.mark.pins("single_call.claimed-arity")
def test_the_rabbit_arity_three_post_processor_overload_derives_nothing(tmp_path: Path):
    """§10 near-miss, and the exact fabrication the review reproduced against
    the shipped catalog: `convertAndSend(String routingKey, Object message,
    MessagePostProcessor after)`. Every conjunct of the arity-3 row is
    satisfied — the owner, the name, the arity, a string literal at position 0
    and another at position 1 — and only the descriptor differs.

    Position 1 of THIS overload is the payload, not a routing key, so before
    the descriptor key the row published `order.created/SECRET PAYLOAD BODY`
    as an AMQP destination at `resolved`/`compiler`."""
    caller = "com/acme/orders/messaging/OrderPublisher#publish()."
    facts = [
        _convert_and_send(
            caller,
            RABBIT_TEMPLATE,
            [
                CallArgument(kind="string", value="order.created"),
                CallArgument(kind="string", value="SECRET PAYLOAD BODY"),
                CallArgument(kind="class", symbol=ORDER_VIEW),
            ],
            descriptor=_RABBIT_KEY_BODY_POST,
        )
    ]
    workspace = _resolve(tmp_path, facts, _rabbit_template_catalog())
    rows = workspace.query("endpoints")
    workspace.close()

    assert rows == []


@pytest.mark.declines("spring-rabbit-template")
@pytest.mark.pins("single_call.claimed-arity")
def test_the_rabbit_arity_two_post_processor_overload_derives_nothing(tmp_path: Path):
    """§10 near-miss for the arity the shipped catalog's comment did not even
    admit was exposed: arity 2 is `(String, Object)` AND `(Object,
    MessagePostProcessor)`. Position 0 of the second is the PAYLOAD, so a
    string-literal payload — ordinary over AMQP — was published as the routing
    key."""
    caller = "com/acme/orders/messaging/OrderPublisher#publishDefaultExchange()."
    facts = [
        _convert_and_send(
            caller,
            RABBIT_TEMPLATE,
            [
                CallArgument(kind="string", value="SECRET PAYLOAD BODY"),
                CallArgument(kind="class", symbol=ORDER_VIEW),
            ],
            descriptor=_RABBIT_BODY_POST,
        )
    ]
    workspace = _resolve(tmp_path, facts, _rabbit_template_catalog())
    rows = workspace.query("endpoints")
    workspace.close()

    assert rows == []


def test_the_rabbit_arity_two_routing_key_overload_still_derives(tmp_path: Path):
    """The positive that stops the fix above from being a silencer: the
    DECLARED arity-2 overload, `convertAndSend(String routingKey, Object
    message)`, still resolves — and to the routing key alone, because the
    default exchange has no name (the `_paired_destination` rule the file
    already documents)."""
    caller = "com/acme/orders/messaging/OrderPublisher#publishDefaultExchange()."
    facts = [
        _convert_and_send(
            caller,
            RABBIT_TEMPLATE,
            [
                CallArgument(kind="string", value="order.created"),
                CallArgument(kind="class", symbol=ORDER_VIEW),
            ],
            descriptor=_RABBIT_KEY_BODY,
        )
    ]
    workspace = _resolve(tmp_path, facts, _rabbit_template_catalog())
    [endpoint] = [e for e in workspace.query("endpoints") if e["caller"] == caller]
    workspace.close()

    assert (endpoint["path"], endpoint["resolution"]) == ("order.created", "resolved")


@pytest.mark.declines("spring-rabbit-template")
@pytest.mark.pins("single_call.claimed-arity")
def test_a_rabbit_receive_from_the_default_queue_derives_nothing(tmp_path: Path):
    """§10 near-miss for `G-44`'s receive rows: `receive(long)` — a timeout, no queue —
    reads the template's configured default queue. It shares its NAME and its ARITY with
    the addressable `receive(String)` overload and differs only in descriptor, which is
    what the descriptor pin (`single_call.claimed-arity`) is for. A row here would
    publish a queue nobody named."""
    caller = "com/acme/orders/messaging/OrderPoller#pollDefaultQueue()."
    facts = [
        CallSiteFact(
            document_id="doc_1",
            caller=caller,
            target=CallTarget(
                owner=RABBIT_TEMPLATE,
                name="receive",
                descriptor="(J)Lorg/springframework/amqp/core/Message;",
            ),
            invoke_kind="virtual",
            ordinal=0,
            receiver=3,
            result=None,
            arguments=[CallArgument(kind="number", value=500)],
        )
    ]
    workspace = _resolve(tmp_path, facts, _rabbit_template_catalog())
    rows = workspace.query("endpoints")
    workspace.close()

    assert rows == []


JMS_TEMPLATE = "org/springframework/jms/core/JmsTemplate#"


def _jms_template_catalog() -> Catalog:
    return next(c for c in YamlCatalogSource(CATALOGS_DIR).load() if c.id == "spring-jms-template")


@pytest.mark.declines("spring-jms-template")
@pytest.mark.pins("single_call.claimed-arity")
def test_the_jms_arity_two_post_processor_overload_derives_nothing(tmp_path: Path):
    """§10 near-miss, the second live fabrication the review reproduced:
    `JmsTemplate.convertAndSend(Object message, MessagePostProcessor after)`
    published `SECRET PAYLOAD BODY` as a JMS destination. Arity 2 is three
    overloads on this class — `(String, Object)`, `(Destination, Object)` and
    this one (javap, spring-jms 6.1.6) — and the shipped comment claimed the
    other two were simply "not declared", which arity matching made false."""
    caller = "com/acme/orders/messaging/OrderPublisher#publish()."
    facts = [
        CallSiteFact(
            document_id="doc_1",
            caller=caller,
            target=CallTarget(owner=JMS_TEMPLATE, name="convertAndSend", descriptor=_JMS_BODY_POST),
            invoke_kind="virtual",
            ordinal=0,
            receiver=3,
            result=None,
            arguments=[
                CallArgument(kind="string", value="SECRET PAYLOAD BODY"),
                CallArgument(kind="class", symbol=ORDER_VIEW),
            ],
        )
    ]
    workspace = _resolve(tmp_path, facts, _jms_template_catalog())
    rows = workspace.query("endpoints")
    workspace.close()

    assert rows == []


def test_the_jms_arity_two_destination_name_overload_still_derives(tmp_path: Path):
    """The paired positive: `convertAndSend(String destinationName, Object
    message)` is the overload the catalog declares, and it keeps resolving."""
    caller = "com/acme/orders/messaging/OrderPublisher#publish()."
    facts = [
        CallSiteFact(
            document_id="doc_1",
            caller=caller,
            target=CallTarget(
                owner=JMS_TEMPLATE, name="convertAndSend", descriptor=_JMS_DESTINATION_BODY
            ),
            invoke_kind="virtual",
            ordinal=0,
            receiver=3,
            result=None,
            arguments=[
                CallArgument(kind="string", value="orders.queue"),
                CallArgument(kind="class", symbol=ORDER_VIEW),
            ],
        )
    ]
    workspace = _resolve(tmp_path, facts, _jms_template_catalog())
    [endpoint] = [e for e in workspace.query("endpoints") if e["caller"] == caller]
    workspace.close()

    assert (endpoint["path"], endpoint["resolution"]) == ("orders.queue", "resolved")


@pytest.mark.declines("spring-jms-template")
@pytest.mark.pins("single_call.claimed-arity")
def test_a_jms_receive_selected_from_a_destination_object_derives_nothing(tmp_path: Path):
    """`G-44`'s receive-half arity collision: `receiveSelected(Destination, String)`
    shares its NAME and its ARITY with the addressable `receiveSelected(String,
    String)` row and differs only in descriptor — argument 0 is a `Destination`
    object built elsewhere, never a string constant a call site carries (measured,
    w59). A row here would read that object as if it were the destination name,
    the same fabrication `single_call.claimed-arity` exists to stop."""
    caller = "com/acme/orders/messaging/OrderPoller#pollSelectedFromDestination()."
    facts = [
        CallSiteFact(
            document_id="doc_1",
            caller=caller,
            target=CallTarget(
                owner=JMS_TEMPLATE,
                name="receiveSelected",
                descriptor="(Ljakarta/jms/Destination;Ljava/lang/String;)Ljakarta/jms/Message;",
            ),
            invoke_kind="virtual",
            ordinal=0,
            receiver=3,
            result=None,
            arguments=[
                CallArgument(kind="instance", symbol="jakarta/jms/Queue#"),
                CallArgument(kind="string", value="priority > 5"),
            ],
        )
    ]
    workspace = _resolve(tmp_path, facts, _jms_template_catalog())
    rows = workspace.query("endpoints")
    workspace.close()

    assert rows == []


def test_a_jms_receive_selected_at_arity_one_reads_the_default_destination_derives_nothing(
    tmp_path: Path,
):
    """`G-44`'s other trap, on the same method name: `receiveSelected(String)` — arity
    1 — takes a SELECTOR and reads the default destination (spring-jms's own javadoc).
    Its descriptor, `(Ljava/lang/String;)Ljakarta/jms/Message;`, happens to equal
    `receive(String)`'s, but the catalog separates overloads by NAME first, so this
    call never reaches a `receiveSelected` candidate at all — the catalog declares no
    arity-1 row for this name (`tests/e2e/test_jms_and_amqp_delivered.py` asserts the
    same fact against real bytecode). Not `@pytest.mark.declines`: there is no
    same-name, same-arity descriptor collision here for a guard to defend, so no
    `scripts/guard_check.py` id fits — the boundary is the catalog's own `methods:`
    list declaring no row, not a removable conjunct in the engine. A row here would
    publish `priority > 5` as a queue."""
    caller = "com/acme/orders/messaging/OrderPoller#pollDefaultSelected()."
    facts = [
        CallSiteFact(
            document_id="doc_1",
            caller=caller,
            target=CallTarget(
                owner=JMS_TEMPLATE,
                name="receiveSelected",
                descriptor="(Ljava/lang/String;)Ljakarta/jms/Message;",
            ),
            invoke_kind="virtual",
            ordinal=0,
            receiver=3,
            result=None,
            arguments=[CallArgument(kind="string", value="priority > 5")],
        )
    ]
    workspace = _resolve(tmp_path, facts, _jms_template_catalog())
    rows = workspace.query("endpoints")
    workspace.close()

    assert rows == []


KAFKA_TEMPLATE = "org/springframework/kafka/core/KafkaTemplate#"


def _kafka_template_catalog() -> Catalog:
    return next(
        c for c in YamlCatalogSource(CATALOGS_DIR).load() if c.id == "spring-kafka-template"
    )


def test_a_kafka_receive_by_topic_partition_offsets_derives_nothing(tmp_path: Path):
    """`G-44`'s other `KafkaTemplate.receive` overload:
    `receive(Collection<TopicPartitionOffset>, Duration)` takes ADDRESSES built
    elsewhere — each `TopicPartitionOffset` constructed from a topic, partition and
    offset the caller already assembled — never a topic name the call site itself
    carries. Its arity is 2, the addressable row's (`receive(String, int, long,
    Duration)`) is 4, so `single_call`'s own name+arity filter
    (`matching_method`'s `candidates` comprehension) excludes this call from the
    candidate list before any `descriptor` is even compared — the same "no row at
    this arity at all" shape as JMS's arity-1 `receiveSelected` twin above. Not
    `@pytest.mark.declines`: there is no same-name, same-arity descriptor collision
    here for a guard to defend, so no `scripts/guard_check.py` id fits — measured,
    not assumed: `python scripts/guard_check.py single_call.claimed-arity` reports
    this test SURVIVED (not discriminating) while it carried
    `@pytest.mark.pins("single_call.claimed-arity")`, because `candidates` is
    already empty at that point and `any(DESCRIPTOR in row for row in candidates)`
    is `False` whether or not the guard's own conjunct is disabled — the same
    finding Task 2 made for JMS's arity-1 twin. `tests/architecture/
    test_guard_pins.py::test_every_declining_test_names_exactly_one_guard` is why
    the marker cannot simply be added anyway: a `declines` test with no matching
    guard is what that check exists to forbid. A row here would publish whatever
    the collection's first element resolved to as a topic."""
    caller = "com/acme/orders/messaging/OrderPoller#pollByPartitionOffsets()."
    facts = [
        CallSiteFact(
            document_id="doc_1",
            caller=caller,
            target=CallTarget(
                owner=KAFKA_TEMPLATE,
                name="receive",
                descriptor=(
                    "(Ljava/util/Collection;Ljava/time/Duration;)"
                    "Lorg/apache/kafka/clients/consumer/ConsumerRecords;"
                ),
            ),
            invoke_kind="virtual",
            ordinal=0,
            receiver=3,
            result=None,
            arguments=[
                CallArgument(kind="instance", symbol="java/util/List#"),
                CallArgument(kind="instance", symbol="java/time/Duration#"),
            ],
        )
    ]
    workspace = _resolve(tmp_path, facts, _kafka_template_catalog())
    rows = workspace.query("endpoints")
    workspace.close()

    assert rows == []


# --- Descriptor sweep (2O), R1: the SAME overload collision as Task 7's, still
# live in `spring-ws-template.yml`. `marshalSendAndReceive` overloads at arity 2
# as `(String uri, Object payload)` and `(Object payload,
# WebServiceMessageCallback after)`, and the shipped row read position 0 as the
# ADDRESS for both. Every descriptor below is `javap -p -s`'s own output,
# spring-ws-core 4.1.4 — the version `scripts/probes/cp10_catalog_descriptors.md`
# records reading.

WS_TEMPLATE = "org/springframework/ws/client/core/WebServiceTemplate#"
WS_CLIENT = "com/acme/orders/soap/BillingSoapClient#"
WS_PAYLOAD = "com/acme/orders/soap/PlaceOrderRequest#"
_XML_ROOT_ELEMENT = "jakarta/xml/bind/annotation/XmlRootElement#"

_WS_PAYLOAD_ONLY = "(Ljava/lang/Object;)Ljava/lang/Object;"
_WS_URI_PAYLOAD = "(Ljava/lang/String;Ljava/lang/Object;)Ljava/lang/Object;"
_WS_PAYLOAD_CALLBACK = (
    "(Ljava/lang/Object;Lorg/springframework/ws/client/core/WebServiceMessageCallback;)"
    "Ljava/lang/Object;"
)

# `spring-ws-template.yml` reads an annotation's arguments and a caller's own
# declared signature — the payload type IS the identity — so it declares two
# capabilities beyond the pair every other `single_call` catalog needs. Granting
# less would SKIP the catalog, and a skipped catalog derives nothing for the
# same reason a correct one does, which would make the near-miss below vacuous.
_WS_CAPABILITIES = CAPABILITIES | {"annotation_args", "typed_signatures"}


def _ws_template_catalog() -> Catalog:
    return next(c for c in YamlCatalogSource(CATALOGS_DIR).load() if c.id == "spring-ws-template")


def _resolve_ws(tmp_path: Path, facts: list):
    write_fact_file(tmp_path / "facts" / "Client.jsonl", _document(), straight_line(facts))
    workspace = DuckDbWorkspace(tmp_path / "ws.duckdb")
    workspace.load_facts(tmp_path / "facts")
    skipped = derive_endpoints(workspace, [_ws_template_catalog()], capabilities=_WS_CAPABILITIES)
    assert skipped == []
    return workspace


def _marshal_send_and_receive(caller: str, arguments: list, descriptor: str) -> CallSiteFact:
    return CallSiteFact(
        document_id="doc_1",
        caller=caller,
        target=CallTarget(owner=WS_TEMPLATE, name="marshalSendAndReceive", descriptor=descriptor),
        invoke_kind="virtual",
        ordinal=0,
        receiver=3,
        result=9,
        arguments=arguments,
    )


def _ws_caller_method(name: str) -> SymbolFact:
    """The calling method's own declaration — the one place the payload
    argument's declared type is written down, the call's descriptor being
    erased."""
    return SymbolFact(
        document_id="doc_1",
        symbol=_MODULE + WS_CLIENT + f"{name}(sig_a).",
        construct_kind="method",
        enclosing=_MODULE + WS_CLIENT,
        signature=Signature(
            parameters=[Parameter(name="request", type=TypeRef(symbol=WS_PAYLOAD))],
            returns=TypeRef(symbol="java/lang/Object#"),
        ),
    )


def _ws_root_annotation() -> AnnotationFact:
    return AnnotationFact(
        document_id="doc_1",
        target=_MODULE + WS_PAYLOAD,
        retention="runtime",
        use=AnnotationUse(
            annotation=_XML_ROOT_ELEMENT,
            args={"name": "placeOrderRequest", "namespace": "http://acme.example/orders"},
        ),
    )


@pytest.mark.declines("spring-ws-template")
@pytest.mark.pins("single_call.claimed-arity")
def test_the_ws_arity_two_callback_overload_derives_nothing(tmp_path: Path):
    """§10 near-miss, and the live fabrication R1 exists to close. Every
    conjunct of the shipped arity-2 row is satisfied — the owner, the name, the
    arity, and a compile-time string constant sitting at position 0 — and ONLY
    the descriptor differs: this is `marshalSendAndReceive(Object payload,
    WebServiceMessageCallback after)`, whose position 0 is the SOAP request
    PAYLOAD.

    The call has to pass a LAMBDA for the callback and that is not incidental:
    javac rejects a typed `WebServiceMessageCallback` variable beside a `String`
    literal as ambiguous, while a lambda is not compatible with the `(String,
    Object)` overload's `Object` parameter, so overload resolution picks the
    callback form unambiguously. This is therefore a shape a real caller
    writes, not one contrived to break the row.

    Before the descriptor, this derived a row whose `peer` was the string
    `PAYLOAD-LITERAL` — the message body published as the SOAP service the
    module calls, at `evidence: compiler`. Delete the `descriptor` from
    `spring-ws-template.yml`'s arity-2 row and this test fails with exactly
    that peer; verified by reverting it, not assumed."""
    caller = _MODULE + WS_CLIENT + "placeWithHeader(sig_a)."
    facts = [
        _marshal_send_and_receive(
            caller,
            [
                CallArgument(kind="string", value="PAYLOAD-LITERAL"),
                CallArgument(kind="lambda"),
            ],
            descriptor=_WS_PAYLOAD_CALLBACK,
        ),
        _ws_caller_method("placeWithHeader"),
        _ws_root_annotation(),
    ]
    workspace = _resolve_ws(tmp_path, facts)
    rows = workspace.query("endpoints")
    workspace.close()

    assert rows == []


def test_the_ws_arity_two_uri_overload_still_derives(tmp_path: Path):
    """The paired positive that stops the fix above from being a silencer:
    `marshalSendAndReceive(String uri, Object payload)` is the overload the row
    means, and it still resolves — the URI to `peer` whole (`peer_of`), the
    operation to `path` off the payload type's own `@XmlRootElement`."""
    caller = _MODULE + WS_CLIENT + "place(sig_a)."
    facts = [
        _marshal_send_and_receive(
            caller,
            [
                CallArgument(kind="string", value="http://billing.acme.example/ws"),
                CallArgument(kind="parameter", value=0),
            ],
            descriptor=_WS_URI_PAYLOAD,
        ),
        _ws_caller_method("place"),
        _ws_root_annotation(),
    ]
    workspace = _resolve_ws(tmp_path, facts)
    [endpoint] = workspace.query("endpoints")
    workspace.close()

    assert endpoint["peer"] == "http://billing.acme.example/ws"
    assert endpoint["path"] == "{http://acme.example/orders}placeOrderRequest"
    assert endpoint["resolution"] == "resolved"


# --- Descriptor sweep (2O), R2/R3/R4/R5/R6: every remaining `methods` row is
# closed against the JLS rather than against arity.
#
# Java identifies a method by name and PARAMETER TYPES IN ORDER; argument count
# is a consequence of that list, never the rule (GUIDELINES §8.1's language
# rule). A row matched on name+arity is therefore matching on a rule the
# language does not have, and two overloads sharing a count are indistinguishable
# to it — which is how a message payload came to be published as a destination
# twice, and a SOAP payload as a peer once.
#
# The pair below is §10's, applied to every row this sweep claimed:
#
#   * the NEAR-MISS drives the SHIPPED catalog with a call satisfying every
#     conjunct of the row — owner, name, argument count, argument kinds — and
#     differing ONLY in `target.descriptor`, and asserts NOTHING is derived;
#   * the PAIRED POSITIVE drives the same catalog with the descriptor the row
#     declares, and asserts the row still FIRES. A claim that silences
#     everything passes every near-miss ever written.
#
# Where a `sibling` below is a real overload of the same jar, the case proves the
# discrimination between two things a caller can actually write. Where the row's
# overload is UNIQUE at its arity, the sibling is deliberately hypothetical and
# said to be so in the case id: the claim those rows make is precisely about the
# release that adds one, and a test is the only thing that can hold it.

_PUBSUB_MESSAGE = "com/google/pubsub/v1/PubsubMessage#"
_PRODUCER_RECORD = "org/apache/kafka/clients/producer/ProducerRecord#"
_SPRING_MESSAGE = "org/springframework/messaging/Message#"


def _shipped_catalog(catalog_id: str) -> Catalog:
    return next(c for c in YamlCatalogSource(CATALOGS_DIR).load() if c.id == catalog_id)


def _resolve_shipped(
    tmp_path: Path, facts: list, catalog_id: str, capabilities: set[str] = CAPABILITIES
):
    write_fact_file(tmp_path / "facts" / "Client.jsonl", _document(), straight_line(facts))
    workspace = DuckDbWorkspace(tmp_path / "ws.duckdb")
    workspace.load_facts(tmp_path / "facts")
    skipped = derive_endpoints(workspace, [_shipped_catalog(catalog_id)], capabilities=capabilities)
    assert skipped == []
    return workspace


def _call_to(owner: str, name: str, descriptor: str, arguments: list) -> CallSiteFact:
    return CallSiteFact(
        document_id="doc_1",
        caller=_CLAIM_CALLER,
        target=CallTarget(owner=owner, name=name, descriptor=descriptor),
        invoke_kind="virtual",
        ordinal=0,
        receiver=3,
        result=9,
        arguments=arguments,
    )


_CLAIM_CALLER = "com/acme/orders/messaging/Outbound#publish()."

# `(catalog id, owner, method, the descriptor the row declares, a DIFFERENT
# descriptor at the same argument count, the call's arguments)`.
_CLAIMED_ARITIES = [
    pytest.param(
        "google-pubsub-client",
        "com/google/cloud/pubsub/v1/Publisher#",
        "publish",
        "(Lcom/google/pubsub/v1/PubsubMessage;)Lcom/google/api/core/ApiFuture;",
        "(Ljava/lang/String;)Lcom/google/api/core/ApiFuture;",
        [CallArgument(kind="instance", symbol=_PUBSUB_MESSAGE)],
        id="Publisher.publish — hypothetical arity-1 sibling",
    ),
    pytest.param(
        "jakarta-jms",
        "jakarta/jms/Session#",
        "createProducer",
        "(Ljakarta/jms/Destination;)Ljakarta/jms/MessageProducer;",
        "(Ljava/lang/String;)Ljakarta/jms/MessageProducer;",
        [CallArgument(kind="instance", symbol="jakarta/jms/Queue#")],
        id="Session.createProducer — hypothetical arity-1 sibling",
    ),
    # W12's twin, and its near-miss is the mistake the twin could have made: the
    # `javax` owner carrying the JAKARTA descriptor. Every conjunct of
    # `javax-jms.yml`'s row holds — owner, name, argument count, argument kind —
    # and only the descriptor differs, which is exactly what would have been left
    # behind by copying `jakarta-jms.yml` and changing the owner. Measured over
    # javax.jms-api 2.0.1: all four compared descriptors differ between the
    # spellings, because `Session`'s own parameter and return types moved with the
    # API (`scripts/probes/w11_javax_jakarta.md`, finding 2).
    pytest.param(
        "javax-jms",
        "javax/jms/Session#",
        "createProducer",
        "(Ljavax/jms/Destination;)Ljavax/jms/MessageProducer;",
        "(Ljakarta/jms/Destination;)Ljakarta/jms/MessageProducer;",
        [CallArgument(kind="instance", symbol="javax/jms/Queue#")],
        id="javax Session.createProducer — the jakarta descriptor at the same arity",
    ),
    pytest.param(
        "jakarta-jms",
        "jakarta/jms/Session#",
        "createConsumer",
        "(Ljakarta/jms/Destination;)Ljakarta/jms/MessageConsumer;",
        "(Ljava/lang/String;)Ljakarta/jms/MessageConsumer;",
        [CallArgument(kind="instance", symbol="jakarta/jms/Queue#")],
        id="Session.createConsumer — hypothetical arity-1 sibling",
    ),
    pytest.param(
        "kafka-clients",
        "org/apache/kafka/clients/producer/KafkaProducer#",
        "send",
        "(Lorg/apache/kafka/clients/producer/ProducerRecord;)Ljava/util/concurrent/Future;",
        "(Lorg/springframework/messaging/Message;)Ljava/util/concurrent/Future;",
        [CallArgument(kind="instance", symbol=_PRODUCER_RECORD)],
        id="KafkaProducer.send — hypothetical arity-1 sibling",
    ),
    pytest.param(
        "spring-rabbit-template",
        "org/springframework/amqp/rabbit/core/RabbitTemplate#",
        "convertAndSend",
        "(Ljava/lang/Object;)V",
        "(Lorg/springframework/amqp/core/Message;)V",
        [CallArgument(kind="class", symbol=ORDER_VIEW)],
        id="RabbitTemplate.convertAndSend/1 — hypothetical arity-1 sibling",
    ),
    # --- `A-M6`/`A-M7` (principles sweep §3.3): the overloads three broker
    # catalogs left undeclared, each of which derived NOTHING because
    # `matching_method` filters on arity before it consults a descriptor.
    # Measured at CP-12 Q6/Q7/Q8/Q9 and pinned to bytecode by CP-10.
    pytest.param(
        "kafka-clients",
        "org/apache/kafka/clients/producer/KafkaProducer#",
        "send",
        "(Lorg/apache/kafka/clients/producer/ProducerRecord;"
        "Lorg/apache/kafka/clients/producer/Callback;)Ljava/util/concurrent/Future;",
        "(Lorg/apache/kafka/clients/producer/ProducerRecord;Ljava/lang/String;)"
        "Ljava/util/concurrent/Future;",
        [CallArgument(kind="instance", symbol=_PRODUCER_RECORD), CallArgument(kind="unresolved")],
        id="KafkaProducer.send(record, callback) — hypothetical arity-2 sibling",
    ),
    pytest.param(
        "kafka-consumer",
        "org/apache/kafka/clients/consumer/KafkaConsumer#",
        "subscribe",
        "(Ljava/util/Collection;Lorg/apache/kafka/clients/consumer/ConsumerRebalanceListener;)V",
        "(Ljava/util/Collection;Ljava/lang/String;)V",
        [CallArgument(kind="unresolved"), CallArgument(kind="unresolved")],
        id="KafkaConsumer.subscribe(Collection, listener) — hypothetical arity-2 sibling",
    ),
    pytest.param(
        "kafka-consumer",
        "org/apache/kafka/clients/consumer/KafkaConsumer#",
        "subscribe",
        "(Ljava/util/regex/Pattern;Lorg/apache/kafka/clients/consumer/ConsumerRebalanceListener;)V",
        "(Ljava/util/regex/Pattern;Ljava/lang/String;)V",
        [CallArgument(kind="unresolved"), CallArgument(kind="unresolved")],
        id="KafkaConsumer.subscribe(Pattern, listener) — hypothetical arity-2 sibling",
    ),
    # W43's near-miss is the mistake this catalog could have made, spelled out.
    # `KafkaTemplate.send(String, V)` erases to a STRING destination, and mirroring
    # it here would declare `(Ljava/lang/String;Ljava/lang/Object;)V` — which
    # `SimpMessagingTemplate` does not have. `convertAndSend` is declared on
    # `MessageSendingOperations<D>`, `D` erases to `Object`, and the class declares
    # no bridge, so a real call site compiled against spring-messaging 6.1.6 emits
    # the OBJECT descriptor for a `String` argument. Every conjunct of the shipped
    # row holds here and only the descriptor differs, so the row that would have
    # been copied derives nothing at all.
    pytest.param(
        "spring-stomp-template",
        "org/springframework/messaging/simp/SimpMessagingTemplate#",
        "convertAndSend",
        "(Ljava/lang/Object;Ljava/lang/Object;)V",
        "(Ljava/lang/String;Ljava/lang/Object;)V",
        [
            CallArgument(kind="string", value="/topic/orders"),
            CallArgument(kind="class", symbol=ORDER_VIEW),
        ],
        id="SimpMessagingTemplate.convertAndSend — the String destination it does not declare",
    ),
    pytest.param(
        "spring-kafka-template",
        "org/springframework/kafka/core/KafkaTemplate#",
        "send",
        "(Ljava/lang/String;Ljava/lang/Integer;Ljava/lang/Object;Ljava/lang/Object;)"
        "Ljava/util/concurrent/CompletableFuture;",
        "(Ljava/lang/String;Ljava/lang/Integer;Ljava/lang/Object;Ljava/util/Map;)"
        "Ljava/util/concurrent/CompletableFuture;",
        [
            CallArgument(kind="string", value="orders"),
            CallArgument(kind="unresolved"),
            CallArgument(kind="unresolved"),
            CallArgument(kind="class", symbol=ORDER_VIEW),
        ],
        id="KafkaTemplate.send(topic, partition, key, value) — hypothetical arity-4 sibling",
    ),
    pytest.param(
        "spring-kafka-template",
        "org/springframework/kafka/core/KafkaTemplate#",
        "send",
        "(Ljava/lang/String;Ljava/lang/Integer;Ljava/lang/Long;Ljava/lang/Object;Ljava/lang/Object;)"
        "Ljava/util/concurrent/CompletableFuture;",
        "(Ljava/lang/String;Ljava/lang/Integer;Ljava/lang/Long;Ljava/lang/Object;Ljava/util/Map;)"
        "Ljava/util/concurrent/CompletableFuture;",
        [
            CallArgument(kind="string", value="orders"),
            CallArgument(kind="unresolved"),
            CallArgument(kind="unresolved"),
            CallArgument(kind="unresolved"),
            CallArgument(kind="class", symbol=ORDER_VIEW),
        ],
        id="KafkaTemplate.send(topic, partition, timestamp, key, value) — "
        "hypothetical arity-5 sibling",
    ),
    pytest.param(
        "spring-kafka-template",
        "org/springframework/kafka/core/KafkaTemplate#",
        "sendDefault",
        "(Ljava/lang/Object;Ljava/lang/Object;)Ljava/util/concurrent/CompletableFuture;",
        "(Ljava/lang/Object;Ljava/util/Map;)Ljava/util/concurrent/CompletableFuture;",
        [CallArgument(kind="unresolved"), CallArgument(kind="class", symbol=ORDER_VIEW)],
        id="KafkaTemplate.sendDefault(key, value) — hypothetical arity-2 sibling",
    ),
    pytest.param(
        "spring-kafka-template",
        "org/springframework/kafka/core/KafkaTemplate#",
        "sendDefault",
        "(Ljava/lang/Integer;Ljava/lang/Object;Ljava/lang/Object;)"
        "Ljava/util/concurrent/CompletableFuture;",
        "(Ljava/lang/Integer;Ljava/lang/Object;Ljava/util/Map;)"
        "Ljava/util/concurrent/CompletableFuture;",
        [
            CallArgument(kind="unresolved"),
            CallArgument(kind="unresolved"),
            CallArgument(kind="class", symbol=ORDER_VIEW),
        ],
        id="KafkaTemplate.sendDefault(partition, key, value) — hypothetical arity-3 sibling",
    ),
    pytest.param(
        "spring-kafka-template",
        "org/springframework/kafka/core/KafkaTemplate#",
        "sendDefault",
        "(Ljava/lang/Integer;Ljava/lang/Long;Ljava/lang/Object;Ljava/lang/Object;)"
        "Ljava/util/concurrent/CompletableFuture;",
        "(Ljava/lang/Integer;Ljava/lang/Long;Ljava/lang/Object;Ljava/util/Map;)"
        "Ljava/util/concurrent/CompletableFuture;",
        [
            CallArgument(kind="unresolved"),
            CallArgument(kind="unresolved"),
            CallArgument(kind="unresolved"),
            CallArgument(kind="class", symbol=ORDER_VIEW),
        ],
        id="KafkaTemplate.sendDefault(partition, timestamp, key, value) — "
        "hypothetical arity-4 sibling",
    ),
    pytest.param(
        "jakarta-jms",
        "jakarta/jms/Session#",
        "createConsumer",
        "(Ljakarta/jms/Destination;Ljava/lang/String;)Ljakarta/jms/MessageConsumer;",
        "(Ljakarta/jms/Destination;Ljava/lang/Integer;)Ljakarta/jms/MessageConsumer;",
        [
            CallArgument(kind="instance", symbol="jakarta/jms/Queue#"),
            CallArgument(kind="unresolved"),
        ],
        id="Session.createConsumer/2 (selector) — hypothetical arity-2 sibling",
    ),
    pytest.param(
        "jakarta-jms",
        "jakarta/jms/Session#",
        "createConsumer",
        "(Ljakarta/jms/Destination;Ljava/lang/String;Z)Ljakarta/jms/MessageConsumer;",
        "(Ljakarta/jms/Destination;Ljava/lang/String;Ljava/lang/String;"
        ")Ljakarta/jms/MessageConsumer;",
        [
            CallArgument(kind="instance", symbol="jakarta/jms/Queue#"),
            CallArgument(kind="unresolved"),
            CallArgument(kind="unresolved"),
        ],
        id="Session.createConsumer/3 (selector + noLocal) — hypothetical arity-3 sibling",
    ),
    pytest.param(
        "jakarta-jms",
        "jakarta/jms/Session#",
        "createSharedConsumer",
        "(Ljakarta/jms/Topic;Ljava/lang/String;)Ljakarta/jms/MessageConsumer;",
        "(Ljakarta/jms/Topic;Ljava/lang/Integer;)Ljakarta/jms/MessageConsumer;",
        [
            CallArgument(kind="instance", symbol="jakarta/jms/Topic#"),
            CallArgument(kind="unresolved"),
        ],
        id="Session.createSharedConsumer/2 (shared subscription) — hypothetical arity-2 sibling",
    ),
    pytest.param(
        "jakarta-jms",
        "jakarta/jms/Session#",
        "createSharedConsumer",
        "(Ljakarta/jms/Topic;Ljava/lang/String;Ljava/lang/String;)Ljakarta/jms/MessageConsumer;",
        "(Ljakarta/jms/Topic;Ljava/lang/String;Z)Ljakarta/jms/MessageConsumer;",
        [
            CallArgument(kind="instance", symbol="jakarta/jms/Topic#"),
            CallArgument(kind="unresolved"),
            CallArgument(kind="unresolved"),
        ],
        id="Session.createSharedConsumer/3 (shared subscription + selector) — hypothetical arity-3 sibling",
    ),
    pytest.param(
        "jakarta-jms",
        "jakarta/jms/Session#",
        "createDurableSubscriber",
        "(Ljakarta/jms/Topic;Ljava/lang/String;)Ljakarta/jms/TopicSubscriber;",
        "(Ljakarta/jms/Topic;Ljava/lang/Integer;)Ljakarta/jms/TopicSubscriber;",
        [
            CallArgument(kind="instance", symbol="jakarta/jms/Topic#"),
            CallArgument(kind="unresolved"),
        ],
        id="Session.createDurableSubscriber/2 (durable subscription) — hypothetical arity-2 sibling",
    ),
    pytest.param(
        "jakarta-jms",
        "jakarta/jms/Session#",
        "createDurableSubscriber",
        "(Ljakarta/jms/Topic;Ljava/lang/String;Ljava/lang/String;Z)Ljakarta/jms/TopicSubscriber;",
        "(Ljakarta/jms/Topic;Ljava/lang/String;Ljava/lang/String;Ljava/lang/String;"
        ")Ljakarta/jms/TopicSubscriber;",
        [
            CallArgument(kind="instance", symbol="jakarta/jms/Topic#"),
            CallArgument(kind="unresolved"),
            CallArgument(kind="unresolved"),
            CallArgument(kind="unresolved"),
        ],
        id="Session.createDurableSubscriber/4 (durable subscription + selector + noLocal) — hypothetical arity-4 sibling",
    ),
    pytest.param(
        "jakarta-jms",
        "jakarta/jms/Session#",
        "createDurableConsumer",
        "(Ljakarta/jms/Topic;Ljava/lang/String;)Ljakarta/jms/MessageConsumer;",
        "(Ljakarta/jms/Topic;Ljava/lang/Integer;)Ljakarta/jms/MessageConsumer;",
        [
            CallArgument(kind="instance", symbol="jakarta/jms/Topic#"),
            CallArgument(kind="unresolved"),
        ],
        id="Session.createDurableConsumer/2 (durable consumer) — hypothetical arity-2 sibling",
    ),
    pytest.param(
        "jakarta-jms",
        "jakarta/jms/Session#",
        "createDurableConsumer",
        "(Ljakarta/jms/Topic;Ljava/lang/String;Ljava/lang/String;Z)Ljakarta/jms/MessageConsumer;",
        "(Ljakarta/jms/Topic;Ljava/lang/String;Ljava/lang/String;Ljava/lang/String;"
        ")Ljakarta/jms/MessageConsumer;",
        [
            CallArgument(kind="instance", symbol="jakarta/jms/Topic#"),
            CallArgument(kind="unresolved"),
            CallArgument(kind="unresolved"),
            CallArgument(kind="unresolved"),
        ],
        id="Session.createDurableConsumer/4 (durable consumer + selector + noLocal) — hypothetical arity-4 sibling",
    ),
    pytest.param(
        "jakarta-jms",
        "jakarta/jms/Session#",
        "createSharedDurableConsumer",
        "(Ljakarta/jms/Topic;Ljava/lang/String;)Ljakarta/jms/MessageConsumer;",
        "(Ljakarta/jms/Topic;Ljava/lang/Integer;)Ljakarta/jms/MessageConsumer;",
        [
            CallArgument(kind="instance", symbol="jakarta/jms/Topic#"),
            CallArgument(kind="unresolved"),
        ],
        id="Session.createSharedDurableConsumer/2 (shared durable subscription) — hypothetical arity-2 sibling",
    ),
    pytest.param(
        "jakarta-jms",
        "jakarta/jms/Session#",
        "createSharedDurableConsumer",
        "(Ljakarta/jms/Topic;Ljava/lang/String;Ljava/lang/String;)Ljakarta/jms/MessageConsumer;",
        "(Ljakarta/jms/Topic;Ljava/lang/String;Z)Ljakarta/jms/MessageConsumer;",
        [
            CallArgument(kind="instance", symbol="jakarta/jms/Topic#"),
            CallArgument(kind="unresolved"),
            CallArgument(kind="unresolved"),
        ],
        id="Session.createSharedDurableConsumer/3 (shared durable subscription + selector) — hypothetical arity-3 sibling",
    ),
    # --- R3: rows that legitimately mean several overloads, split one row per
    # overload. Each overload's own row is a case, so the near-miss proves the
    # arity is claimed against everything NEITHER row declares and the positive
    # proves BOTH still fire — the failure a single descriptor would have caused
    # here is the second row going silent, which only a positive can catch.
    pytest.param(
        "kafka-consumer",
        "org/apache/kafka/clients/consumer/KafkaConsumer#",
        "subscribe",
        "(Ljava/util/Collection;)V",
        "(Ljava/lang/String;)V",
        [CallArgument(kind="unresolved")],
        id="KafkaConsumer.subscribe(Collection) — hypothetical third arity-1 overload",
    ),
    pytest.param(
        "kafka-consumer",
        "org/apache/kafka/clients/consumer/KafkaConsumer#",
        "subscribe",
        "(Ljava/util/regex/Pattern;)V",
        "(Ljava/lang/String;)V",
        [CallArgument(kind="unresolved")],
        id="KafkaConsumer.subscribe(Pattern) — hypothetical third arity-1 overload",
    ),
    pytest.param(
        "spring-pubsub",
        "com/google/cloud/spring/pubsub/core/PubSubTemplate#",
        "publish",
        "(Ljava/lang/String;Ljava/lang/Object;)Ljava/util/concurrent/CompletableFuture;",
        "(Ljava/lang/String;Ljava/util/Map;)Ljava/util/concurrent/CompletableFuture;",
        [
            CallArgument(kind="string", value="orders-topic"),
            CallArgument(kind="class", symbol=ORDER_VIEW),
        ],
        id="PubSubTemplate.publish(String, T) — hypothetical third arity-2 overload",
    ),
    pytest.param(
        "spring-pubsub",
        "com/google/cloud/spring/pubsub/core/PubSubTemplate#",
        "publish",
        "(Ljava/lang/String;Lcom/google/pubsub/v1/PubsubMessage;)"
        "Ljava/util/concurrent/CompletableFuture;",
        "(Ljava/lang/String;Ljava/util/Map;)Ljava/util/concurrent/CompletableFuture;",
        [
            CallArgument(kind="string", value="orders-topic"),
            CallArgument(kind="instance", symbol=_PUBSUB_MESSAGE),
        ],
        id="PubSubTemplate.publish(String, PubsubMessage) — the overload a single descriptor "
        "would have silenced",
    ),
    pytest.param(
        "spring-pubsub",
        "com/google/cloud/spring/pubsub/core/PubSubTemplate#",
        "subscribeAndConvert",
        "(Ljava/lang/String;Ljava/util/function/Consumer;Ljava/lang/Class;)"
        "Lcom/google/cloud/pubsub/v1/Subscriber;",
        "(Ljava/lang/String;Ljava/util/function/Consumer;"
        "Lorg/springframework/core/ParameterizedTypeReference;)"
        "Lcom/google/cloud/pubsub/v1/Subscriber;",
        [
            CallArgument(kind="string", value="orders-subscription"),
            CallArgument(kind="lambda"),
            CallArgument(kind="class", symbol=ORDER_VIEW),
        ],
        id="PubSubTemplate.subscribeAndConvert — hypothetical arity-3 sibling",
    ),
    pytest.param(
        "spring-sqs-template",
        "io/awspring/cloud/sqs/operations/SqsTemplate#",
        "send",
        "(Ljava/lang/String;Ljava/lang/Object;)Lio/awspring/cloud/sqs/operations/SendResult;",
        "(Ljava/lang/String;Ljava/util/Map;)Lio/awspring/cloud/sqs/operations/SendResult;",
        [
            CallArgument(kind="string", value="orders-queue"),
            CallArgument(kind="class", symbol=ORDER_VIEW),
        ],
        id="SqsTemplate.send(String, T) — hypothetical third arity-2 overload",
    ),
    pytest.param(
        "spring-sqs-template",
        "io/awspring/cloud/sqs/operations/SqsTemplate#",
        "send",
        "(Ljava/lang/String;Lorg/springframework/messaging/Message;)"
        "Lio/awspring/cloud/sqs/operations/SendResult;",
        "(Ljava/lang/String;Ljava/util/Map;)Lio/awspring/cloud/sqs/operations/SendResult;",
        [
            CallArgument(kind="string", value="orders-queue"),
            CallArgument(kind="instance", symbol=_SPRING_MESSAGE),
        ],
        id="SqsTemplate.send(String, Message) — the overload a single descriptor would "
        "have silenced",
    ),
    pytest.param(
        "spring-sqs-template",
        "io/awspring/cloud/sqs/operations/SqsTemplate#",
        "send",
        "(Ljava/lang/Object;)Lio/awspring/cloud/sqs/operations/SendResult;",
        "(Ljava/util/Collection;)Lio/awspring/cloud/sqs/operations/SendResult;",
        [CallArgument(kind="string", value="A PAYLOAD THAT IS A STRING")],
        id="SqsTemplate.send(T) — the destination-less form, still capture-free",
    ),
    pytest.param(
        "spring-sqs-template",
        "io/awspring/cloud/sqs/operations/SqsTemplate#",
        "send",
        "(Ljava/util/function/Consumer;)Lio/awspring/cloud/sqs/operations/SendResult;",
        "(Ljava/util/Collection;)Lio/awspring/cloud/sqs/operations/SendResult;",
        [CallArgument(kind="lambda")],
        id="SqsTemplate.send(Consumer) — the queue-in-lambda builder form",
    ),
    pytest.param(
        "spring-kafka-template",
        "org/springframework/kafka/core/KafkaTemplate#",
        "send",
        "(Ljava/lang/String;Ljava/lang/Object;)Ljava/util/concurrent/CompletableFuture;",
        "(Ljava/lang/String;Lorg/springframework/messaging/Message;)"
        "Ljava/util/concurrent/CompletableFuture;",
        [
            CallArgument(kind="string", value="orders.created"),
            CallArgument(kind="class", symbol=ORDER_VIEW),
        ],
        id="KafkaTemplate.send(String, V) — hypothetical arity-2 sibling",
    ),
    pytest.param(
        "spring-kafka-template",
        "org/springframework/kafka/core/KafkaTemplate#",
        "send",
        "(Ljava/lang/String;Ljava/lang/Object;Ljava/lang/Object;)"
        "Ljava/util/concurrent/CompletableFuture;",
        "(Ljava/lang/String;Ljava/lang/Integer;Ljava/lang/Object;)"
        "Ljava/util/concurrent/CompletableFuture;",
        [
            CallArgument(kind="string", value="orders.created"),
            CallArgument(kind="string", value="order-key"),
            CallArgument(kind="class", symbol=ORDER_VIEW),
        ],
        id="KafkaTemplate.send(String, K, V) — hypothetical arity-3 sibling",
    ),
    pytest.param(
        "spring-kafka-template",
        "org/springframework/kafka/core/KafkaTemplate#",
        "send",
        "(Lorg/apache/kafka/clients/producer/ProducerRecord;)Ljava/util/concurrent/CompletableFuture;",
        "(Lorg/apache/kafka/common/header/Headers;)Ljava/util/concurrent/CompletableFuture;",
        [CallArgument(kind="instance", symbol=_PRODUCER_RECORD)],
        id="KafkaTemplate.send(ProducerRecord) — hypothetical third arity-1 overload",
    ),
    pytest.param(
        "spring-kafka-template",
        "org/springframework/kafka/core/KafkaTemplate#",
        "send",
        "(Lorg/springframework/messaging/Message;)Ljava/util/concurrent/CompletableFuture;",
        "(Lorg/apache/kafka/common/header/Headers;)Ljava/util/concurrent/CompletableFuture;",
        [CallArgument(kind="instance", symbol=_SPRING_MESSAGE)],
        id="KafkaTemplate.send(Message) — the capture-free row that keeps today's recall",
    ),
    pytest.param(
        "spring-kafka-template",
        "org/springframework/kafka/core/KafkaTemplate#",
        "sendDefault",
        "(Ljava/lang/Object;)Ljava/util/concurrent/CompletableFuture;",
        "(Lorg/springframework/messaging/Message;)Ljava/util/concurrent/CompletableFuture;",
        [CallArgument(kind="class", symbol=ORDER_VIEW)],
        id="KafkaTemplate.sendDefault — hypothetical arity-1 sibling",
    ),
    pytest.param(
        "spring-kafka-replying",
        "org/springframework/kafka/requestreply/ReplyingKafkaTemplate#",
        "sendAndReceive",
        "(Lorg/apache/kafka/clients/producer/ProducerRecord;)"
        "Lorg/springframework/kafka/requestreply/RequestReplyFuture;",
        "(Lorg/apache/kafka/common/header/Headers;)"
        "Lorg/springframework/kafka/requestreply/RequestReplyFuture;",
        [CallArgument(kind="instance", symbol=_PRODUCER_RECORD)],
        id="ReplyingKafkaTemplate.sendAndReceive(ProducerRecord) — hypothetical third overload",
    ),
    pytest.param(
        "spring-kafka-replying",
        "org/springframework/kafka/requestreply/ReplyingKafkaTemplate#",
        "sendAndReceive",
        "(Lorg/springframework/messaging/Message;)"
        "Lorg/springframework/kafka/requestreply/RequestReplyMessageFuture;",
        "(Lorg/apache/kafka/common/header/Headers;)"
        "Lorg/springframework/kafka/requestreply/RequestReplyFuture;",
        [CallArgument(kind="instance", symbol=_SPRING_MESSAGE)],
        id="ReplyingKafkaTemplate.sendAndReceive(Message) — the capture-free row",
    ),
    # --- R5: the two `JmsTemplate.convertAndSend` rows the file did not have.
    # Both siblings below are REAL undeclared overloads of spring-jms 6.1.6, so
    # these two near-misses measure a shape a caller can actually write.
    pytest.param(
        "spring-jms-template",
        "org/springframework/jms/core/JmsTemplate#",
        "convertAndSend",
        "(Ljava/lang/String;Ljava/lang/Object;Lorg/springframework/jms/core/MessagePostProcessor;)V",
        "(Ljakarta/jms/Destination;Ljava/lang/Object;"
        "Lorg/springframework/jms/core/MessagePostProcessor;)V",
        [
            CallArgument(kind="string", value="orders.queue"),
            CallArgument(kind="class", symbol=ORDER_VIEW),
            CallArgument(kind="lambda"),
        ],
        id="JmsTemplate.convertAndSend(String, Object, MessagePostProcessor) — arity 3, "
        "undeclared until R5",
    ),
    pytest.param(
        "spring-jms-template",
        "org/springframework/jms/core/JmsTemplate#",
        "convertAndSend",
        "(Ljakarta/jms/Destination;Ljava/lang/Object;)V",
        "(Ljava/lang/Object;Lorg/springframework/jms/core/MessagePostProcessor;)V",
        [
            CallArgument(kind="instance", symbol="jakarta/jms/Queue#"),
            CallArgument(kind="class", symbol=ORDER_VIEW),
        ],
        id="JmsTemplate.convertAndSend(Destination, Object) — the row b023f61 claimed away",
    ),
    pytest.param(
        "spring-jms-template",
        "org/springframework/jms/core/JmsTemplate#",
        "convertAndSend",
        "(Ljava/lang/Object;)V",
        "(Ljakarta/jms/Message;)V",
        [CallArgument(kind="class", symbol=ORDER_VIEW)],
        id="JmsTemplate.convertAndSend/1 — hypothetical arity-1 sibling",
    ),
    # --- R4: `spring-resttemplate.yml`, converted wholesale. All twenty-six
    # overloads are declared, so no sibling a caller can write is undeclared and
    # every case here is hypothetical — which is what the claim is FOR: the
    # release that adds a twenty-seventh must derive nothing rather than reach a
    # row written for a different parameter list.
    pytest.param(
        "spring-resttemplate",
        RESTTEMPLATE,
        "getForObject",
        "(Ljava/lang/String;Ljava/lang/Class;[Ljava/lang/Object;)Ljava/lang/Object;",
        "(Ljava/lang/String;Ljava/lang/Class;Lorg/springframework/http/HttpHeaders;)"
        "Ljava/lang/Object;",
        [
            CallArgument(kind="string", value="/billing/balances/{id}"),
            CallArgument(kind="class", symbol=ORDER_VIEW),
            CallArgument(kind="array", elements=[]),
        ],
        id="RestTemplate.getForObject(String, Class, Object...) — hypothetical arity-3 sibling",
    ),
    pytest.param(
        "spring-resttemplate",
        RESTTEMPLATE,
        "getForObject",
        "(Ljava/net/URI;Ljava/lang/Class;)Ljava/lang/Object;",
        "(Ljava/net/URL;Ljava/lang/Class;)Ljava/lang/Object;",
        [
            CallArgument(kind="instance", symbol="java/net/URI#"),
            CallArgument(kind="class", symbol=ORDER_VIEW),
        ],
        id="RestTemplate.getForObject(URI, Class) — the overload whose arg 0 is not a template",
    ),
    pytest.param(
        "spring-resttemplate",
        RESTTEMPLATE,
        "delete",
        "(Ljava/net/URI;)V",
        "(Ljava/net/URL;)V",
        [CallArgument(kind="instance", symbol="java/net/URI#")],
        id="RestTemplate.delete(URI) — hypothetical arity-1 sibling",
    ),
    pytest.param(
        "spring-resttemplate",
        RESTTEMPLATE,
        "exchange",
        "(Ljava/lang/String;Lorg/springframework/http/HttpMethod;"
        "Lorg/springframework/http/HttpEntity;Ljava/lang/Class;[Ljava/lang/Object;)"
        "Lorg/springframework/http/ResponseEntity;",
        "(Ljava/lang/String;Lorg/springframework/http/HttpMethod;"
        "Lorg/springframework/http/HttpEntity;Ljava/lang/Class;"
        "Lorg/springframework/http/HttpHeaders;)Lorg/springframework/http/ResponseEntity;",
        [
            CallArgument(kind="string", value="/billing/invoices"),
            CallArgument(kind="enum", symbol="org/springframework/http/HttpMethod#", value="POST"),
            CallArgument(kind="instance", symbol="org/springframework/http/HttpEntity#"),
            CallArgument(kind="class", symbol=ORDER_VIEW),
            CallArgument(kind="array", elements=[]),
        ],
        id="RestTemplate.exchange(String, HttpMethod, HttpEntity, Class, Object...) — "
        "hypothetical arity-5 sibling",
    ),
    # `G-31`. `KStream.to(TopicNameExtractor[, Produced])` is a REAL overload of the
    # same jar (kafka-streams 3.6.2, w60) — not hypothetical — and it is exactly the
    # near-miss this table exists for: same name, same arity as `to(String)`, and
    # only the descriptor tells them apart. The extractor picks the topic per
    # RECORD at runtime, so there is no string constant here to publish; a row
    # would have to fabricate one out of the class name. `to` is `kafka-streams-
    # sink.yml`'s own row (the three-owner `kafka-streams` catalog was split by
    # owner — see that file's header comment).
    pytest.param(
        "kafka-streams-sink",
        "org/apache/kafka/streams/kstream/KStream#",
        "to",
        "(Ljava/lang/String;)V",
        "(Lorg/apache/kafka/streams/processor/TopicNameExtractor;)V",
        [
            CallArgument(
                kind="instance", symbol="org/apache/kafka/streams/processor/TopicNameExtractor#"
            )
        ],
        id="KStream.to(TopicNameExtractor) — the real overload with no declared row",
    ),
    # `alpakka-pekko` (w62). `Consumer.plainSource(ConsumerSettings, Subscription)`'s
    # own arity-2 shape is unique in pekko-connectors-kafka 1.1.0 — no sibling
    # overload shares its name and arity — so the near-miss is hypothetical, stated as
    # such in the case id: a caller passing a plain object at argument 1, never built
    # by `Subscriptions`, is exactly the shape a release adding a same-name-same-arity
    # overload with a wider parameter type would produce, and the row must not read it.
    pytest.param(
        "pekko-connectors-kafka",
        "org/apache/pekko/kafka/javadsl/Consumer#",
        "plainSource",
        "(Lorg/apache/pekko/kafka/ConsumerSettings;Lorg/apache/pekko/kafka/Subscription;)"
        "Lorg/apache/pekko/stream/javadsl/Source;",
        "(Lorg/apache/pekko/kafka/ConsumerSettings;Ljava/lang/Object;)"
        "Lorg/apache/pekko/stream/javadsl/Source;",
        [
            CallArgument(kind="instance", symbol="org/apache/pekko/kafka/ConsumerSettings#"),
            CallArgument(kind="instance", symbol="java/lang/Object#"),
        ],
        id="Consumer.plainSource(ConsumerSettings, Object) — hypothetical arity-2 sibling, "
        "argument 1 a plain object",
    ),
]


@pytest.mark.declines("google-pubsub-client")
@pytest.mark.declines("jakarta-jms")
@pytest.mark.declines("javax-jms")
@pytest.mark.declines("kafka-clients")
@pytest.mark.declines("kafka-consumer")
@pytest.mark.declines("kafka-streams-sink")
@pytest.mark.declines("pekko-connectors-kafka")
@pytest.mark.declines("spring-pubsub")
@pytest.mark.declines("spring-sqs-template")
@pytest.mark.declines("spring-kafka-template")
@pytest.mark.declines("spring-stomp-template")
@pytest.mark.declines("spring-kafka-replying")
@pytest.mark.declines("spring-resttemplate")
@pytest.mark.pins("single_call.claimed-arity")
@pytest.mark.parametrize(
    ("catalog_id", "owner", "name", "declared", "sibling", "arguments"), _CLAIMED_ARITIES
)
def test_an_overload_no_row_declares_derives_nothing_at_a_claimed_arity(
    tmp_path: Path,
    catalog_id: str,
    owner: str,
    name: str,
    declared: str,
    sibling: str,
    arguments: list,
):
    """§10 near-miss, once per row this sweep claimed. Every conjunct of the
    shipped row holds — the owner, the name, the argument count and the argument
    kinds — and only `target.descriptor` differs, so this measures the
    descriptor and nothing else.

    Nothing at all is the required answer, not "something different": falling
    through to a descriptor-less sibling is the fabrication the key exists to
    stop, and falling through to the row itself would read this overload's own
    argument 0 as whatever that row declares it to be."""
    workspace = _resolve_shipped(tmp_path, [_call_to(owner, name, sibling, arguments)], catalog_id)
    rows = workspace.query("endpoints")
    workspace.close()

    assert rows == [], f"{catalog_id}: {name} matched a row it does not declare"


@pytest.mark.parametrize(
    ("catalog_id", "owner", "name", "declared", "sibling", "arguments"), _CLAIMED_ARITIES
)
def test_the_declared_overload_of_a_claimed_arity_still_derives(
    tmp_path: Path,
    catalog_id: str,
    owner: str,
    name: str,
    declared: str,
    sibling: str,
    arguments: list,
):
    """The paired positive for every near-miss above, and the half that cannot
    be skipped: a descriptor that is well-formed and WRONG silences its whole
    overload set, and every near-miss still passes against a row that matches
    nothing (GUIDELINES §10). Each descriptor here is `javap -p -s`'s own
    output, recorded with the jar it came from in
    `scripts/probes/cp10_catalog_descriptors.md`."""
    workspace = _resolve_shipped(tmp_path, [_call_to(owner, name, declared, arguments)], catalog_id)
    rows = workspace.query("endpoints")
    workspace.close()

    assert len(rows) == 1, f"{catalog_id}: {name} no longer derives its own declared overload"


# `kafka-streams.yml` and `kafka-streams-topology.yml` (`G-31`, w60) have no
# claimed-arity near-miss available: every `stream`/`table`/`globalTable` overload
# at every arity `StreamsBuilder` declares is already read, so there is no
# undeclared same-name-same-arity sibling to collide with. Their near-miss is the
# OTHER conjunct `single_call` checks — the receiver's OWN type — the
# `spring-rabbit-template`/`HomeGrownTemplate` precedent above, applied here.
@pytest.mark.declines("kafka-streams")
@pytest.mark.pins("single_call.call-site-owner")
def test_a_stream_call_on_an_owner_that_is_not_streamsbuilder_derives_nothing(
    tmp_path: Path,
):
    """§10 near-miss, negating the catalog's `owner` conjunct while satisfying
    every other one: the method name, arity and descriptor are exactly
    `StreamsBuilder.stream(String)`'s own, and only the receiver's type differs.

    `stream` is not a name Kafka Streams owns exclusively — any application
    helper class is free to declare one — and a row derived here would publish
    an unrelated call's argument as a Kafka topic."""
    workspace = _resolve_shipped(
        tmp_path,
        [
            _call_to(
                "com/acme/streams/HomeGrownBuilder#",
                "stream",
                "(Ljava/lang/String;)Lorg/apache/kafka/streams/kstream/KStream;",
                [CallArgument(kind="string", value="not-a-real-topic")],
            )
        ],
        "kafka-streams",
    )
    rows = workspace.query("endpoints")
    workspace.close()

    assert rows == []


@pytest.mark.declines("kafka-streams-topology")
@pytest.mark.pins("single_call.call-site-owner")
def test_an_addsink_call_on_an_owner_that_is_not_topology_derives_nothing(
    tmp_path: Path,
):
    """§10 near-miss for `kafka-streams-topology.yml`, the same shape as the
    `StreamsBuilder` one above: `addSink`'s name, arity and descriptor are
    exactly `Topology`'s own, and only the receiver's type differs."""
    workspace = _resolve_shipped(
        tmp_path,
        [
            _call_to(
                "com/acme/streams/HomeGrownTopology#",
                "addSink",
                "(Ljava/lang/String;Ljava/lang/String;[Ljava/lang/String;)Lorg/apache/kafka/streams/Topology;",
                [
                    CallArgument(kind="string", value="snk"),
                    CallArgument(kind="string", value="not-a-real-topic"),
                    CallArgument(kind="array", elements=[]),
                ],
            )
        ],
        "kafka-streams-topology",
    )
    rows = workspace.query("endpoints")
    workspace.close()

    assert rows == []


def test_javalin_add_http_handler_derives_nothing(tmp_path: Path):
    """`javalin.yml` (`javalin-routing`, w61): `addHttpHandler(HandlerType, String,
    Handler)` carries the verb as an ENUM at argument 0 and the path at argument 1 —
    the near miss `get`/`post`/etc.'s own descriptors would be if Javalin named the
    verb this way instead of in the method name. No `single_call` row declares
    `addHttpHandler` at all (`javalin.yml`'s own comment states why: no word reads a
    verb off an argument), so this is a "no row at this NAME" near-miss, not a same-
    name-same-arity collision. Not `@pytest.mark.declines`: there is no descriptor
    collision here for a guard to defend — `matching_method`'s name+arity filter
    already excludes `addHttpHandler` from every candidate list before any descriptor
    is compared, so `python scripts/guard_check.py single_call.call-site-owner` and
    `single_call.claimed-arity` would both report this test SURVIVING while
    discriminating nothing, the same finding Task 2 made for JMS's arity-1 twin and
    Task 5 restated for `SqsTemplate.receive(Collection, Duration)` above. A row here
    would publish whatever the caller passed as `HandlerType.GET` as a path."""
    workspace = _resolve_shipped(
        tmp_path,
        [
            _call_to(
                "io/javalin/router/JavalinDefaultRoutingApi#",
                "addHttpHandler",
                "(Lio/javalin/http/HandlerType;Ljava/lang/String;Lio/javalin/http/Handler;)"
                "Lio/javalin/router/RoutingApi;",
                [
                    CallArgument(kind="enum", symbol="io/javalin/http/HandlerType#GET."),
                    CallArgument(kind="string", value="/jv/orders"),
                    CallArgument(kind="unresolved"),
                ],
            )
        ],
        "javalin",
    )
    rows = workspace.query("endpoints")
    workspace.close()

    assert rows == []


@pytest.mark.declines("javalin")
@pytest.mark.pins("single_call.call-site-owner")
def test_a_javalin_get_call_on_an_owner_that_is_not_javalin_derives_nothing(tmp_path: Path):
    """§10 near-miss, negating `javalin.yml`'s `owner` conjunct while satisfying every
    other one: the method name, arity and descriptor are exactly `Javalin.get(String,
    Handler)`'s own, and only the receiver's type differs. `get` is not a name
    Javalin owns exclusively — any application router helper is free to declare
    one — and a row derived here would publish an unrelated call's argument as an
    HTTP route."""
    workspace = _resolve_shipped(
        tmp_path,
        [
            _call_to(
                "com/acme/own/Router#",
                "get",
                "(Ljava/lang/String;Lio/javalin/http/Handler;)Lio/javalin/router/RoutingApi;",
                [
                    CallArgument(kind="string", value="/not-a-real-route"),
                    CallArgument(kind="unresolved"),
                ],
            )
        ],
        "javalin",
    )
    rows = workspace.query("endpoints")
    workspace.close()

    assert rows == []


@pytest.mark.declines("spring-ws-template")
@pytest.mark.pins("single_call.claimed-arity")
def test_the_ws_arity_one_and_three_rows_decline_an_overload_they_do_not_declare(
    tmp_path: Path,
):
    """§10 near-miss for `spring-ws-template.yml`'s two unique overloads (R2).
    Both are the ONLY `marshalSendAndReceive` at their argument count in
    spring-ws-core 4.1.4, so each sibling below is hypothetical by construction —
    which is the point: the descriptor's whole value on a unique overload is
    what it does the day the jar declares a second one, and nothing but a test
    can hold a claim about a release that has not happened."""
    caller = _MODULE + WS_CLIENT + "place(sig_a)."
    for descriptor, arguments in (
        (
            "(Lorg/springframework/ws/WebServiceMessage;)Ljava/lang/Object;",
            [CallArgument(kind="parameter", value=0)],
        ),
        (
            "(Ljava/lang/String;Ljava/lang/Object;Ljava/lang/String;)Ljava/lang/Object;",
            [
                CallArgument(kind="string", value="http://billing.acme.example/ws"),
                CallArgument(kind="parameter", value=0),
                CallArgument(kind="string", value="SOAPACTION"),
            ],
        ),
    ):
        facts = [
            _marshal_send_and_receive(caller, arguments, descriptor=descriptor),
            _ws_caller_method("place"),
            _ws_root_annotation(),
        ]
        workspace = _resolve_ws(tmp_path / descriptor[:12].replace("/", "_"), facts)
        rows = workspace.query("endpoints")
        workspace.close()

        assert rows == [], f"an undeclared overload matched: {descriptor}"


def test_the_ws_arity_one_row_still_derives_its_own_overload(tmp_path: Path):
    """The paired positive: `marshalSendAndReceive(Object)` — the template's own
    configured address, no URI at the call — still resolves its operation off
    the payload type's `@XmlRootElement`."""
    caller = _MODULE + WS_CLIENT + "place(sig_a)."
    facts = [
        _marshal_send_and_receive(
            caller, [CallArgument(kind="parameter", value=0)], descriptor=_WS_PAYLOAD_ONLY
        ),
        _ws_caller_method("place"),
        _ws_root_annotation(),
    ]
    workspace = _resolve_ws(tmp_path, facts)
    [endpoint] = workspace.query("endpoints")
    workspace.close()

    assert endpoint["path"] == "{http://acme.example/orders}placeOrderRequest"


# --- R3, the case a single descriptor would have half-answered:
# `kafka-consumer.yml`'s `subscribe` row named FOUR `channel_via` resolvers for
# TWO overloads, and splitting the row without splitting that list would have
# left one overload reaching resolvers that can never fire for it.

_SUBSCRIBE_COLLECTION = "(Ljava/util/Collection;)V"
_SUBSCRIBE_PATTERN = "(Ljava/util/regex/Pattern;)V"
_SUBSCRIBER = "com/acme/orders/messaging/raw/RawConsumer#subscribeAll()."


def _shipped_subscribe(descriptor: str, ordinal: int, source: int) -> CallSiteFact:
    return CallSiteFact(
        document_id="doc_1",
        caller=_SUBSCRIBER,
        target=CallTarget(owner=KAFKA_CONSUMER, name="subscribe", descriptor=descriptor),
        invoke_kind="virtual",
        ordinal=ordinal,
        receiver=3,
        result=None,
        arguments=[CallArgument(kind="unresolved", source=source)],
    )


def _pattern_compile_call(ordinal: int, result: int, pattern: str) -> CallSiteFact:
    return CallSiteFact(
        document_id="doc_1",
        caller=_SUBSCRIBER,
        target=CallTarget(
            owner="java/util/regex/Pattern#",
            name="compile",
            descriptor="(Ljava/lang/String;)Ljava/util/regex/Pattern;",
        ),
        invoke_kind="static",
        ordinal=ordinal,
        result=result,
        receiver=None,
        arguments=[CallArgument(kind="string", value=pattern)],
    )


def test_the_collection_and_pattern_subscribe_rows_each_read_their_own_resolvers(
    tmp_path: Path,
):
    """The paired positive for R3's split, and the reason a single descriptor
    was the wrong fix for this row: `List.of` produces a `Collection` and
    `Pattern.compile` produces a `Pattern`, so the two overloads do not share a
    resolver list. One descriptor would have claimed arity 1 for one of them and
    deleted the other half of the row's stated purpose — silently, since a
    claimed arity derives nothing rather than erroring.

    Both halves are asserted in one run, over the SHIPPED catalog: the
    `Collection` call resolves one row per topic (`all_strings`), and the
    `Pattern` call resolves the pattern verbatim, never expanded into topic
    names."""
    facts = [
        _list_of_call(
            _SUBSCRIBER,
            0,
            7,
            [
                CallArgument(kind="string", value="orders.created"),
                CallArgument(kind="string", value="orders.shipped"),
            ],
        ),
        _shipped_subscribe(_SUBSCRIBE_COLLECTION, 1, 7),
        _pattern_compile_call(2, 11, "orders\\..*"),
        _shipped_subscribe(_SUBSCRIBE_PATTERN, 3, 11),
    ]
    workspace = _resolve_shipped(tmp_path, facts, "kafka-consumer")
    paths = sorted(str(row["path"]) for row in workspace.query("endpoints"))
    workspace.close()

    assert paths == ["orders.created", "orders.shipped", "orders\\..*"]


def test_the_pattern_row_does_not_borrow_the_collection_rows_resolvers(tmp_path: Path):
    """§10 near-miss for the SPLIT itself rather than for the descriptor: a
    `subscribe(Pattern)` call whose argument was produced by `List.of` is not a
    shape either overload can be written as, and the `Pattern` row declares only
    `Pattern.compile`. So the linked read finds no form, and the row derives its
    honest `path` NULL rather than the two topic names the OTHER row's resolver
    list would have handed it.

    A row is derived here, not nothing: the call matched its own descriptor.
    What must be absent is the destination — which is what a shared resolver
    list would have fabricated, and what makes this test fail if the two
    `channel_via` lists are merged back into one."""
    facts = [
        _list_of_call(
            _SUBSCRIBER,
            0,
            7,
            [
                CallArgument(kind="string", value="orders.created"),
                CallArgument(kind="string", value="orders.shipped"),
            ],
        ),
        _shipped_subscribe(_SUBSCRIBE_PATTERN, 1, 7),
    ]
    workspace = _resolve_shipped(tmp_path, facts, "kafka-consumer")
    [endpoint] = workspace.query("endpoints")
    workspace.close()

    assert (endpoint["path"], endpoint["resolution"]) == (None, "unresolved")


# --- R5: `spring-jms-template.yml`'s two missing rows, and what each is worth.


def test_the_jms_destination_overload_derives_its_honest_row_again(tmp_path: Path):
    """`convertAndSend(Destination destination, Object message)` is a
    legitimate destination-carrying call whose argument 0 is a `Queue`/`Topic`
    INSTANCE, never a string constant — so `channel_of` reads it as unresolved
    and it cannot fabricate anything at all. Before `b023f61` it derived an
    honest path-NULL row; the arity-2 descriptor claimed the arity and it began
    deriving nothing, which was a pure regression rather than a boundary. Its
    own row restores exactly the row it used to have.

    The assertion is the ROW, not its path: "this method publishes to JMS" is
    true and useful with the destination unread (D02 §2's
    unresolved-is-an-answer), and it is the fact that went missing."""
    facts = [
        _call_to(
            "org/springframework/jms/core/JmsTemplate#",
            "convertAndSend",
            "(Ljakarta/jms/Destination;Ljava/lang/Object;)V",
            [
                CallArgument(kind="instance", symbol="jakarta/jms/Queue#"),
                CallArgument(kind="class", symbol=ORDER_VIEW),
            ],
        )
    ]
    workspace = _resolve_shipped(tmp_path, facts, "spring-jms-template")
    [endpoint] = workspace.query("endpoints")
    workspace.close()

    assert (endpoint["protocol"], endpoint["direction"]) == ("jms", "outbound")
    assert (endpoint["path"], endpoint["resolution"]) == (None, "unresolved")


def test_the_jms_post_processor_overload_at_arity_three_now_resolves_its_queue(
    tmp_path: Path,
):
    """`convertAndSend(String destinationName, Object message,
    MessagePostProcessor after)` was never declared at ANY arity, so every such
    call derived nothing — a recall gap the file did not record. The
    destination is genuinely at position 0 and genuinely readable, so the row
    resolves it, and this is pure gain rather than a trade: the positions the
    row reads are the positions that overload declares."""
    facts = [
        _call_to(
            "org/springframework/jms/core/JmsTemplate#",
            "convertAndSend",
            "(Ljava/lang/String;Ljava/lang/Object;"
            "Lorg/springframework/jms/core/MessagePostProcessor;)V",
            [
                CallArgument(kind="string", value="orders.queue"),
                CallArgument(kind="class", symbol=ORDER_VIEW),
                CallArgument(kind="lambda"),
            ],
        )
    ]
    workspace = _resolve_shipped(tmp_path, facts, "spring-jms-template")
    [endpoint] = workspace.query("endpoints")
    workspace.close()

    assert (endpoint["path"], endpoint["resolution"]) == ("orders.queue", "resolved")
    assert endpoint["peer"] is None


# --- R4: the two `exchange(RequestEntity, …)` rows, which read nothing.


@pytest.mark.parametrize(
    "descriptor",
    [
        (
            "(Lorg/springframework/http/RequestEntity;Ljava/lang/Class;)"
            "Lorg/springframework/http/ResponseEntity;"
        ),
        (
            "(Lorg/springframework/http/RequestEntity;Lorg/springframework/core/"
            "ParameterizedTypeReference;)Lorg/springframework/http/ResponseEntity;"
        ),
    ],
    ids=["Class", "ParameterizedTypeReference"],
)
def test_the_request_entity_exchange_rows_derive_an_honest_empty_row(
    tmp_path: Path, descriptor: str
):
    """The paired positive for the two overloads that DISAGREE with the other
    six about what position 0 is. A `RequestEntity` carries the url, the verb
    and the body inside itself, where no capture this style has can reach — so
    these rows declare no `url_arg`, no `method_arg`, no `body_arg` and no
    `response_arg` at all (`spring-sqs-template.yml`'s precedent).

    What must NOT happen is either failure mode this sweep sits between:
    reading argument 0 as an address, which would publish a `RequestEntity` in
    the url column; and deriving no row at all, which would lose "this method
    calls something over HTTP" — a fact these calls used to carry, since the
    arity-less rows matched them and `url_of` read them as unresolved. The row
    below is exactly the row they derived before the conversion."""
    facts = [
        _call_to(
            RESTTEMPLATE,
            "exchange",
            descriptor,
            [
                CallArgument(kind="instance", symbol="org/springframework/http/RequestEntity#"),
                CallArgument(kind="class", symbol=ORDER_VIEW),
            ],
        )
    ]
    workspace = _resolve_shipped(tmp_path, facts, "spring-resttemplate")
    [endpoint] = workspace.query("endpoints")
    workspace.close()

    assert (endpoint["protocol"], endpoint["direction"]) == ("http", "outbound")
    assert (endpoint["method"], endpoint["path"]) == (None, None)
    assert endpoint["resolution"] == "unresolved"


def test_the_map_variable_overload_of_a_name_derives_beside_the_varargs_one(tmp_path: Path):
    """`getForObject(String, Class, Map)` and `getForObject(String, Class,
    Object...)` are two overloads at ONE arity that this file declares as two
    rows. The pair matters because the wholesale conversion is where a
    same-arity sibling is easiest to lose: declare one descriptor at arity 3 and
    the other overload goes silent with no error.

    Both are driven here in one run, and both resolve their own url."""
    facts = [
        CallSiteFact(
            document_id="doc_1",
            caller="com/acme/http/Client#byMap().",
            target=CallTarget(
                owner=RESTTEMPLATE,
                name="getForObject",
                descriptor="(Ljava/lang/String;Ljava/lang/Class;Ljava/util/Map;)Ljava/lang/Object;",
            ),
            invoke_kind="virtual",
            ordinal=0,
            receiver=3,
            result=9,
            arguments=[
                CallArgument(kind="string", value="/billing/by-map/{id}"),
                CallArgument(kind="class", symbol=ORDER_VIEW),
                CallArgument(kind="unresolved"),
            ],
        ),
        CallSiteFact(
            document_id="doc_1",
            caller="com/acme/http/Client#byVarargs().",
            target=CallTarget(
                owner=RESTTEMPLATE,
                name="getForObject",
                descriptor=(
                    "(Ljava/lang/String;Ljava/lang/Class;[Ljava/lang/Object;)Ljava/lang/Object;"
                ),
            ),
            invoke_kind="virtual",
            ordinal=1,
            receiver=3,
            result=10,
            arguments=[
                CallArgument(kind="string", value="/billing/by-varargs/{id}"),
                CallArgument(kind="class", symbol=ORDER_VIEW),
                CallArgument(kind="array", elements=[]),
            ],
        ),
    ]
    workspace = _resolve_shipped(tmp_path, facts, "spring-resttemplate")
    paths = sorted(str(row["path"]) for row in workspace.query("endpoints"))
    workspace.close()

    assert paths == ["/billing/by-map/{id}", "/billing/by-varargs/{id}"]


# --- `A-M6`/`A-M7`: the idiomatic calls three broker catalogs dropped --------
#
# The parametrized pair above proves each new descriptor claims its own arity
# and nothing else. These prove the thing the finding is actually about: the
# call a real module writes derives its real destination, where before it
# derived nothing at all.

_KAFKA_PRODUCER = "org/apache/kafka/clients/producer/KafkaProducer#"


def test_the_kafka_producers_callback_overload_reads_the_records_own_topic(tmp_path: Path):
    """`A-M6`. `producer.send(new ProducerRecord<>("orders", event), (m, e) -> …)`
    is the idiomatic asynchronous producer call, and `kafka-clients.yml`
    declared the arity-1 form alone. `matching_method` filters candidates on
    `row.get("arity") in (None, len(arguments))` BEFORE consulting descriptors,
    so this call never saw the arity-1 row and derived nothing — while
    `docs/COVERAGE.md` listed the catalog "✅ shipped" with no arity
    qualification.

    The callback is a TRAILING argument, so the record stays at position 0 and
    the new row reads it exactly as its sibling does. That is what makes this a
    mirror rather than a second rule."""
    caller = "com/acme/orders/messaging/EventProducers#publishAsync()."
    facts = [
        _record_ctor(
            caller,
            0,
            10,
            [
                CallArgument(kind="string", value="orders"),
                CallArgument(kind="class", symbol=ORDER_EVENT),
            ],
        ),
        CallSiteFact(
            document_id="doc_1",
            caller=caller,
            target=CallTarget(
                owner=_KAFKA_PRODUCER,
                name="send",
                descriptor="(Lorg/apache/kafka/clients/producer/ProducerRecord;"
                "Lorg/apache/kafka/clients/producer/Callback;)Ljava/util/concurrent/Future;",
            ),
            invoke_kind="virtual",
            ordinal=1,
            receiver=3,
            result=None,
            arguments=[
                CallArgument(kind="instance", source=10, symbol=PRODUCER_RECORD),
                CallArgument(kind="unresolved"),
            ],
        ),
    ]
    workspace = _resolve_shipped(tmp_path, facts, "kafka-clients")
    rows = workspace.query("endpoints")
    workspace.close()

    assert [(r["path"], r["direction"], r["resolution"]) for r in rows] == [
        ("orders", "outbound", "resolved")
    ]


def test_the_consumer_group_subscribe_reads_the_topics_beside_its_listener(tmp_path: Path):
    """`A-M6`. `consumer.subscribe(List.of("a", "b"), rebalanceListener)` is the
    idiomatic consumer-group call and `kafka-consumer.yml` declared only the
    arity-1 forms, so it derived nothing. The listener is a trailing argument
    and the destination stays at position 0, so the new row carries the same
    `channel_via` list its arity-1 twin does — and the `Collection` row's list
    rather than the `Pattern` row's, which is the split R3 already established
    and which this must not undo."""
    caller = "com/acme/orders/messaging/raw/RawConsumer#subscribeGrouped()."
    facts = [
        _list_of_call(
            caller,
            0,
            7,
            [
                CallArgument(kind="string", value="orders.created"),
                CallArgument(kind="string", value="orders.shipped"),
            ],
        ),
        CallSiteFact(
            document_id="doc_1",
            caller=caller,
            target=CallTarget(
                owner=KAFKA_CONSUMER,
                name="subscribe",
                descriptor="(Ljava/util/Collection;"
                "Lorg/apache/kafka/clients/consumer/ConsumerRebalanceListener;)V",
            ),
            invoke_kind="virtual",
            ordinal=1,
            receiver=3,
            result=None,
            arguments=[CallArgument(kind="unresolved", source=7), CallArgument(kind="unresolved")],
        ),
    ]
    workspace = _resolve_shipped(tmp_path, facts, "kafka-consumer")
    paths = sorted(str(row["path"]) for row in workspace.query("endpoints"))
    workspace.close()

    assert paths == ["orders.created", "orders.shipped"]


def _create_receiver_call(
    caller: str, name: str, descriptor: str, ordinal: int, source: int, arity: int
) -> CallSiteFact:
    return CallSiteFact(
        document_id="doc_1",
        caller=caller,
        target=CallTarget(owner=SESSION, name=name, descriptor=descriptor),
        invoke_kind="interface",
        ordinal=ordinal,
        receiver=5,
        result=None,
        # **`unresolved`, not `instance`, and the probe above says why**: a factory
        # RESULT reaches its consumer as the compiler's `unresolved` kind carrying a
        # `source`. Only a `NEW` names a concrete type, and `createTopic` is a method
        # result rather than a constructor. Measured on the real scanner —
        # `orders-service`'s own `createConsumer` site carries
        # `{"kind":"unresolved","source":7}`. This fixture said `instance` with a
        # `jakarta/jms/Queue#` symbol, which the scanner never emits here, and the
        # mismatch hid behind a ladder that read `source` and ignored the symbol.
        arguments=[CallArgument(kind="unresolved", source=source)]
        + [CallArgument(kind="string", value="orderType = 'RUSH'")] * (arity - 1),
    )


def _create_topic_call(caller: str, ordinal: int, result: int, topic: str) -> CallSiteFact:
    """`createTopic`, for the rows whose declared parameter type is `Topic`.

    `jakarta.jms.Queue` and `jakarta.jms.Topic` are SIBLINGS under `Destination` —
    measured, `javap -cp jakarta.jms-api-3.1.0.jar` — so neither stands where the other
    is declared, and a durable or shared TOPIC subscription fed by `createQueue` is a
    call that cannot compile. This fixture used `createQueue`, which is why the type gate
    refused it; the catalogs declared `createQueue` on those rows too, and both were
    corrected together."""
    return CallSiteFact(
        document_id="doc_1",
        caller=caller,
        target=CallTarget(
            owner=SESSION, name="createTopic", descriptor="(Ljava/lang/String;)Ljakarta/jms/Topic;"
        ),
        invoke_kind="interface",
        ordinal=ordinal,
        receiver=5,
        result=result,
        arguments=[CallArgument(kind="string", value=topic)],
    )


def test_a_durable_jms_subscription_derives_the_destination_it_subscribes_to(tmp_path: Path):
    """`A-M7`. `jakarta.jms.Session` declares eleven factories that open a
    consumer on a destination (CP-12 Q9) and `jakarta-jms.yml` modelled ONE, so
    every selector-carrying consumer and every durable or shared subscription
    derived nothing — a real inbound JMS endpoint on a destination
    `channel_via` could already resolve, silently absent with no COVERAGE row.

    All eleven take their destination at argument 0; the selector, the
    subscription name and the `noLocal` flag are trailing. So the ten new rows
    read the destination through the same `createQueue`/`createTopic` link the
    original row uses, which is why this asserts the resolved topic rather than
    merely a row."""
    caller = "com/acme/orders/messaging/JmsRoutes#durable()."
    facts = [
        # `createTopic`, not `createQueue`: this row's declared parameter type IS `Topic`.
        _create_topic_call(caller, 0, 11, "orders.audit"),
        _create_receiver_call(
            caller,
            "createDurableConsumer",
            "(Ljakarta/jms/Topic;Ljava/lang/String;)Ljakarta/jms/MessageConsumer;",
            1,
            11,
            2,
        ),
    ]
    workspace = _resolve_shipped(tmp_path, facts, "jakarta-jms")
    rows = workspace.query("endpoints")
    workspace.close()

    assert [(r["path"], r["direction"], r["resolution"]) for r in rows] == [
        ("orders.audit", "inbound", "resolved")
    ]


@pytest.mark.declines("jakarta-jms")
@pytest.mark.pins("jakarta-jms.consuming-factories-only")
def test_a_jms_queue_browser_is_not_a_subscription(tmp_path: Path):
    """`A-M7`'s stated boundary, pinned so it cannot be added by momentum.
    `createBrowser(Queue[, String])` is the twelfth and thirteenth factory CP-12
    Q9 found, and it returns a `QueueBrowser`: it ENUMERATES a queue without
    consuming from it. Publishing it as an inbound endpoint would say the
    module receives messages the broker never delivers to it.

    Identical to the positive above in every conjunct the catalog reads — same
    session, same linked `createQueue`, same argument 0 — and different only in
    which factory was called, so it measures the factory and nothing else.

    That reading is the specification's rather than a measurement of a running
    broker, and it stops being right if the model wants every READ of a
    destination on the graph regardless of delivery semantics — which is a
    modelling decision and not a catalog one."""
    caller = "com/acme/orders/messaging/JmsRoutes#browse()."
    facts = [
        _create_queue_call(caller, 0, 11, "orders.audit"),
        _create_receiver_call(
            caller,
            "createBrowser",
            "(Ljakarta/jms/Queue;)Ljakarta/jms/QueueBrowser;",
            1,
            11,
            1,
        ),
    ]
    workspace = _resolve_shipped(tmp_path, facts, "jakarta-jms")
    rows = workspace.query("endpoints")
    workspace.close()

    assert rows == []


# --- F2 §3.9 (W18): `PubSubTemplate`'s nine unread inbound methods. -----------
_PUBSUB_TEMPLATE = "com/google/cloud/spring/pubsub/core/PubSubTemplate#"

# Every consuming method the class declares, with the descriptor
# `scripts/probes/w18_pubsub_inbound.md` section 1 read out of the 5.1.2 jar and
# the argument that carries a payload TYPE where the overload takes one. Written
# as data rather than nine near-identical tests, because the finding is about the
# SET: reading one of ten was the defect, and a list is what a reader counts.
_PUBSUB_INBOUND = [
    ("pull", "(Ljava/lang/String;Ljava/lang/Integer;Ljava/lang/Boolean;)Ljava/util/List;", 3, None),
    (
        "pullAsync",
        "(Ljava/lang/String;Ljava/lang/Integer;Ljava/lang/Boolean;)Ljava/util/concurrent/CompletableFuture;",
        3,
        None,
    ),
    (
        "pullAndConvert",
        "(Ljava/lang/String;Ljava/lang/Integer;Ljava/lang/Boolean;Ljava/lang/Class;)Ljava/util/List;",
        4,
        3,
    ),
    (
        "pullAndConvertAsync",
        "(Ljava/lang/String;Ljava/lang/Integer;Ljava/lang/Boolean;Ljava/lang/Class;)Ljava/util/concurrent/CompletableFuture;",
        4,
        3,
    ),
    (
        "pullAndAck",
        "(Ljava/lang/String;Ljava/lang/Integer;Ljava/lang/Boolean;)Ljava/util/List;",
        3,
        None,
    ),
    (
        "pullAndAckAsync",
        "(Ljava/lang/String;Ljava/lang/Integer;Ljava/lang/Boolean;)Ljava/util/concurrent/CompletableFuture;",
        3,
        None,
    ),
    ("pullNext", "(Ljava/lang/String;)Lcom/google/pubsub/v1/PubsubMessage;", 1, None),
    ("pullNextAsync", "(Ljava/lang/String;)Ljava/util/concurrent/CompletableFuture;", 1, None),
    (
        "subscribe",
        "(Ljava/lang/String;Ljava/util/function/Consumer;)Lcom/google/cloud/pubsub/v1/Subscriber;",
        2,
        None,
    ),
]


def _pubsub_inbound_call(
    name: str, descriptor: str, arity: int, payload_arg: int | None = None
) -> CallSiteFact:
    """One call to a `PubSubTemplate` consuming method, subscription name at
    argument 0 — the position all ten share.

    Where the overload takes a `Class<T>`, `payload_arg` puts a real class
    LITERAL in that position rather than an opaque parameter, because the two
    derive different rows and a test that always passed a parameter could not
    tell them apart."""
    arguments: list = [CallArgument(kind="string", value="orders-subscription")]
    for position in range(1, arity):
        if position == payload_arg:
            arguments.append(CallArgument(kind="class", symbol=ORDER_VIEW))
        else:
            arguments.append(CallArgument(kind="parameter", value=position))
    return _call_to(_PUBSUB_TEMPLATE, name, descriptor, arguments)


@pytest.mark.parametrize(
    ("name", "descriptor", "arity", "payload_arg"),
    [pytest.param(*row, id=row[0]) for row in _PUBSUB_INBOUND],
)
def test_every_pubsub_consuming_method_derives_an_inbound_row(
    tmp_path: Path, name: str, descriptor: str, arity: int, payload_arg: int | None
):
    """F2 §3.9's acceptance: pull-based Pub/Sub consumers stop deriving nothing.

    Each of these nine derived NOTHING before W18 — not a partial row and not a
    question, but silence, which is the output a module consuming no Pub/Sub
    produces. `spring-pubsub.yml` read one of the ten consuming methods the class
    declares (`scripts/probes/w18_pubsub_inbound.md` section 1 enumerates them
    from the jar), and the one it read is the only one a batch job would not use.

    GUIDELINES §8.6 is why each is a boundary on its own evidence: the call IS the
    consumption, so a trace reaching it is the whole chain and there is no later
    terminal to require.
    """
    workspace = _resolve_shipped(
        tmp_path, [_pubsub_inbound_call(name, descriptor, arity)], "spring-pubsub"
    )
    rows = workspace.query("endpoints")
    workspace.close()
    assert len(rows) == 1
    assert (str(rows[0]["protocol"]), str(rows[0]["direction"]), str(rows[0]["path"])) == (
        "pubsub",
        "inbound",
        "orders-subscription",
    )
    # The deriving method lands in `handler`, not `caller`: this row is inbound.
    assert rows[0]["handler"] == _CLAIM_CALLER
    assert rows[0]["caller"] is None


@pytest.mark.parametrize(
    ("name", "descriptor", "arity", "payload_arg"),
    [pytest.param(*row, id=row[0]) for row in _PUBSUB_INBOUND],
)
def test_a_pubsub_consuming_method_states_a_payload_shape_only_where_it_captures_one(
    tmp_path: Path, name: str, descriptor: str, arity: int, payload_arg: int | None
):
    """The other half, and the one a reader has to be able to trust.

    Only the two `*AndConvert*` overloads take a `Class<T>`; the rest hand back an
    untyped envelope. Given a real class LITERAL in that position, those two must
    state the payload shape — and the other seven must state NULL, because
    deriving a shape for them from the return type would be fabrication.

    **Both arms put a class LITERAL in the call**, which is what makes the NULL
    arm mean anything. An earlier version passed an opaque parameter to every
    overload that declares no `body_arg`, so its seven NULL assertions held
    whether or not the row declared one — measured: adding `body_arg: 2` to the
    `pull` row left that version green, while the same mutated row given a class
    literal at position 2 derives a `request_shape` from a `Boolean` argument.
    That is exactly the fabrication these seven cases exist to forbid, and the
    test could not see it. Here the literal sits at the LAST argument position of
    every overload, so a row that declares a `body_arg` it should not have has
    something to read and the assertion fails.
    """
    facts = [
        SymbolFact(document_id="doc_1", symbol=_MODULE + ORDER_VIEW, construct_kind="class"),
        _pubsub_inbound_call(
            name, descriptor, arity, arity - 1 if payload_arg is None else payload_arg
        ),
    ]
    workspace = _resolve_shipped(tmp_path, facts, "spring-pubsub")
    rows = workspace.query("endpoints")
    workspace.close()
    assert str(rows[0]["path"]) == "orders-subscription"
    if payload_arg is None:
        assert rows[0]["request_shape"] is None
    else:
        assert rows[0]["request_shape"] is not None


@pytest.mark.declines("spring-pubsub")
@pytest.mark.pins("single_call.claimed-arity")
@pytest.mark.parametrize(
    ("name", "descriptor", "arity", "payload_arg"),
    [pytest.param(*row, id=row[0]) for row in _PUBSUB_INBOUND],
)
def test_a_pubsub_overload_no_row_declares_derives_nothing(
    tmp_path: Path, name: str, descriptor: str, arity: int, payload_arg: int | None
):
    """§10's near-miss, once per descriptor W18 claimed — and the reason this file
    already carries `_CLAIMED_ARITIES`.

    A `descriptor:` is checked only for opening with `(`. A wrong one still CLAIMS
    its candidate set in `matching_method`, and every overload of that name then
    derives nothing at all, silently. So each of these nine rows makes a claim
    about the release that adds a sibling overload, and a test is the only thing
    that holds it.

    Every conjunct of the shipped row holds here — the owner, the name, the
    argument count and the argument kinds — and only `target.descriptor` differs,
    so this measures the descriptor and nothing else. Nothing at all is the
    required answer, not "something different": falling through to the declared
    row would read this overload's own argument 0 as whatever that row says it is.
    """
    # A sibling at the same arity that no row declares: the last parameter
    # re-typed, which is how a real release adds an overload.
    last = _last_parameter(descriptor)
    assert last, f"no parameter to re-type in {name}'s descriptor"
    sibling = descriptor.replace(last, "Lcom/acme/Unknown;", 1)
    assert sibling != descriptor, f"could not build a sibling descriptor for {name}"
    arguments = [CallArgument(kind="string", value="orders-subscription")]
    arguments += [CallArgument(kind="parameter", value=position) for position in range(1, arity)]
    workspace = _resolve_shipped(
        tmp_path, [_call_to(_PUBSUB_TEMPLATE, name, sibling, arguments)], "spring-pubsub"
    )
    rows = workspace.query("endpoints")
    workspace.close()
    assert rows == []


def _last_parameter(descriptor: str) -> str:
    """The descriptor's final parameter type, verbatim — the one an added
    overload would most plausibly re-type."""
    arguments = descriptor[1 : descriptor.index(")")]
    positions, index = [], 0
    while index < len(arguments):
        start = index
        while arguments[index] == "[":
            index += 1
        index = arguments.index(";", index) + 1 if arguments[index] == "L" else index + 1
        positions.append(arguments[start:index])
    return positions[-1] if positions else ""


# --- F2 §4.1: identity is name plus PARAMETER types (JLS 8.4.2) --------------
#
# The descriptor sweep over-corrected — from arity, past parameter types, to the whole
# descriptor string — and made every row version-dependent by accident. A library that
# changes a return type changes NOTHING in its callers' source and the descriptor
# entirely, so every Spring Kafka 2.x producer derived nothing: this catalog's ten
# `send`/`sendDefault` rows declare `CompletableFuture`, the 3.x return, and 2.x
# returns `ListenableFuture`.

_KAFKA_TEMPLATE = "org/springframework/kafka/core/KafkaTemplate#"
_SEND_PARAMETERS = "(Ljava/lang/String;Ljava/lang/Object;)"


# No `pins` and no `declines` marker, and both were wrong here. `pins` names a guard
# this test must DISCRIMINATE — `scripts/guard_check.py` disables the named line and
# requires the test to fail — but these calls match their row in the loop above and
# return before reaching the claimed-arity fallthrough, so disabling it changes nothing
# and the tool reported NOT DISCRIMINATING. `declines` claims the catalog refuses
# near-miss input; this test asserts a row IS derived, and the ledger reads the marker
# statically without checking the body, so it was a false entry the mechanism could not
# detect. The paired positive `test_the_declared_overload_of_a_claimed_arity_still_derives`
# carries neither, for the same reason.
@pytest.mark.parametrize(
    ("label", "returns"),
    [
        pytest.param("2.x", "Lorg/springframework/util/concurrent/ListenableFuture;", id="2.x"),
        pytest.param("3.x", "Ljava/util/concurrent/CompletableFuture;", id="3.x"),
    ],
)
def test_a_call_differing_only_in_return_type_still_matches(
    tmp_path: Path, label: str, returns: str
):
    """Both Spring Kafka majors derive the same row from the same source.

    The catalog declares the 3.x descriptor. Under a verbatim comparison the 2.x call
    matched nothing — and because ANY row declaring a descriptor claims that arity, it
    fell through to no row at all rather than to a looser sibling. A whole major
    version of the most widely deployed Kafka client derived silence.
    """
    arguments = [
        CallArgument(kind="string", value="orders-topic"),
        CallArgument(kind="parameter", value=1),
    ]
    workspace = _resolve_shipped(
        tmp_path,
        [_call_to(_KAFKA_TEMPLATE, "send", _SEND_PARAMETERS + returns, arguments)],
        "spring-kafka-template",
    )
    rows = workspace.query("endpoints")
    workspace.close()

    assert [str(row["path"]) for row in rows] == ["orders-topic"], (
        f"the Spring Kafka {label} call must derive its topic; the return type is not "
        f"part of method identity (JLS 8.4.2)"
    )


@pytest.mark.declines("jakarta-websocket-programmatic")
@pytest.mark.pins("single_call.call-site-owner")
def test_a_programmatic_registration_on_somebody_elses_builder_derives_nothing(tmp_path: Path):
    """§10 near-miss for `G-34`'s catalog, measuring the OWNER conjunct alone.

    `create(Class, String)` is an ordinary factory signature — an application's own
    builder with a `create` taking a class and a string is not exotic — and every other
    conjunct holds here: name, erased descriptor, a real path in the position the catalog
    reads. Only the type the call is made ON differs. Without the owner conjunct that call
    would publish a WebSocket endpoint at `resolved`/`compiler`.
    """
    call = CallSiteFact(
        document_id="doc_1",
        caller="com/acme/app/WsConfig#getEndpointConfigs().",
        target=CallTarget(
            owner="com/acme/app/OwnEndpointBuilder#",
            name="create",
            descriptor="(Ljava/lang/Class;Ljava/lang/String;)Ljakarta/websocket/server/ServerEndpointConfig$Builder;",
        ),
        invoke_kind="static",
        ordinal=0,
        receiver=None,
        result=1,
        arguments=[
            CallArgument(kind="instance", symbol="com/acme/app/TicketEndpoint#"),
            CallArgument(kind="string", value="/ws/tickets"),
        ],
    )
    workspace = _resolve(tmp_path, [call], _catalog_by_id("jakarta-websocket-programmatic"))
    rows = workspace.query("endpoints")
    workspace.close()

    assert rows == [], "matched `create(Class, String)` on a type that is not the Builder"


# --- temporal-untyped: the workflow type at argument 0, and only there -----

_WORKFLOW_CLIENT = "io/temporal/client/WorkflowClient#"
_NEW_UNTYPED = "(Ljava/lang/String;)Lio/temporal/client/WorkflowStub;"


def test_an_untyped_workflow_stub_names_the_workflow_type_it_starts(tmp_path: Path):
    """The positive the near-miss below is measured against (§2f, CP-30 Q7).

    `WorkflowClient.newUntypedWorkflowStub(String)` takes the workflow TYPE at
    argument 0 — measured, with no workflow type anywhere else in the descriptor —
    so the derived path is the same identity `temporal-workflow.yml` derives from
    the `@WorkflowInterface` declaration itself. That agreement is the whole
    reason the untyped stub is worth reading."""
    call = CallSiteFact(
        document_id="doc_1",
        caller="com/acme/tp/client/OrderClient#startUntyped().",
        target=CallTarget(
            owner=_WORKFLOW_CLIENT, name="newUntypedWorkflowStub", descriptor=_NEW_UNTYPED
        ),
        invoke_kind="interface",
        ordinal=0,
        receiver=1,
        result=2,
        arguments=[CallArgument(kind="string", value="OrderWorkflow")],
    )
    workspace = _resolve(tmp_path, [call], _catalog_by_id("temporal-untyped"))
    rows = [
        (str(row["protocol"]), str(row["direction"]), str(row["method"]), str(row["path"]))
        for row in workspace.query("endpoints")
    ]
    workspace.close()

    assert rows == [("temporal", "outbound", "workflow", "OrderWorkflow")]


@pytest.mark.declines("temporal-untyped")
@pytest.mark.pins("single_call.call-site-owner")
def test_a_new_untyped_workflow_stub_on_somebody_elses_type_derives_nothing(tmp_path: Path):
    """§10 near-miss, measuring the OWNER conjunct alone.

    Every other conjunct of the row holds — the method name, the erased descriptor
    CP-10 read off `temporal-sdk` 1.27.0, and a plain string in the position the
    catalog reads as a workflow type. Only the type the call is made ON differs,
    and an application's own thin wrapper named `newUntypedWorkflowStub` around the
    real client is the ordinary way that happens. Without the owner conjunct that
    wrapper's own argument would publish a Temporal workflow type at
    `resolved`/`compiler`, where nothing downstream can tell it from an
    observation."""
    call = CallSiteFact(
        document_id="doc_1",
        caller="com/acme/app/Clients#start().",
        target=CallTarget(
            owner="com/acme/app/OwnWorkflowClients#",
            name="newUntypedWorkflowStub",
            descriptor=_NEW_UNTYPED,
        ),
        invoke_kind="virtual",
        ordinal=0,
        receiver=1,
        result=2,
        arguments=[CallArgument(kind="string", value="OrderWorkflow")],
    )
    workspace = _resolve(tmp_path, [call], _catalog_by_id("temporal-untyped"))
    rows = workspace.query("endpoints")
    workspace.close()

    assert rows == [], "matched `newUntypedWorkflowStub` on a type that is not the client"


def test_a_stub_signal_names_a_member_and_derives_nothing(tmp_path: Path):
    """§2f's refusal, as a row that is not there rather than as a comment.

    `WorkflowStub.signal(String, Object...)` names a MEMBER at argument 0 with no
    workflow type anywhere in the descriptor (CP-30 Q7), so a row read off it would
    publish the bare path `cancel` — an identity colliding with every other
    workflow's signal of that name. The catalog declares no row for it, and this is
    what holds that: the same shape as the positive above, on the method §2f names,
    deriving nothing.

    **Two calls, because the real one alone pinned the wrong conjunct.**
    `WorkflowStub.signal` is declared on `WorkflowStub` while the catalog's `owner:` is
    `WorkflowClient`, so the OWNER gate rejects it first and a verbatim `signal` row added
    to `temporal-untyped.yml` left this green — it measured the owner, not the decision.
    The second call is a CONSTRUCTED shape, and constructed on purpose: `signal` on the
    catalog's own owner, which the SDK does not declare there. Holding the owner constant
    is what isolates §2f's actual decision — that no `signal` row exists — so adding one
    turns this red.

    Not marked `declines`: it measures a row this catalog never had rather than a
    conjunct of one it does, so no guard's removal makes it fire."""
    call = CallSiteFact(
        document_id="doc_1",
        caller="com/acme/tp/client/OrderClient#signalUntyped().",
        target=CallTarget(
            owner="io/temporal/client/WorkflowStub#",
            name="signal",
            descriptor="(Ljava/lang/String;[Ljava/lang/Object;)V",
        ),
        invoke_kind="interface",
        ordinal=0,
        receiver=1,
        result=None,
        arguments=[
            CallArgument(kind="string", value="cancel"),
            CallArgument(kind="array", elements=[]),
        ],
    )
    on_the_declared_owner = CallSiteFact(
        document_id="doc_1",
        caller="com/acme/tp/client/OrderClient#signalUntyped().",
        target=CallTarget(
            owner="io/temporal/client/WorkflowClient#",
            name="signal",
            descriptor="(Ljava/lang/String;[Ljava/lang/Object;)V",
        ),
        invoke_kind="interface",
        ordinal=1,
        receiver=1,
        result=None,
        arguments=[
            CallArgument(kind="string", value="cancel"),
            CallArgument(kind="array", elements=[]),
        ],
    )
    workspace = _resolve(
        tmp_path, [call, on_the_declared_owner], _catalog_by_id("temporal-untyped")
    )
    rows = workspace.query("endpoints")
    workspace.close()

    assert rows == [], "a bare member name was published as a workflow identity"


@pytest.mark.declines("temporal-untyped")
@pytest.mark.pins("single_call.claimed-arity")
def test_an_untyped_stub_for_a_running_execution_derives_nothing(tmp_path: Path):
    """§10 near-miss for the DESCRIPTOR conjunct, and the one false positive the
    three-row shape was chosen to prevent (§2g).

    CP-30 Q7 measured four `newUntypedWorkflowStub` overloads. Three take the
    workflow TYPE as a bare `String` at argument 0 and are declared; the fourth,
    `(WorkflowExecution, Optional<String>)`, takes a RUNNING EXECUTION's identity
    there instead — and it shares its arity with `(String, WorkflowOptions)`, so
    name and arity cannot tell the two apart. Every conjunct holds here except the
    erased descriptor: same owner, same name, same argument count.

    Without the claimed-arity rule this call falls through to a sibling row and
    argument 0 is read positionally as a workflow type — a running execution's
    identity published as the name of a workflow, which is the fabrication class
    descriptors were added to this engine for."""
    call = CallSiteFact(
        document_id="doc_1",
        caller="com/acme/tp/client/OrderClient#attachToRunning().",
        target=CallTarget(
            owner=_WORKFLOW_CLIENT,
            name="newUntypedWorkflowStub",
            descriptor="(Lio/temporal/api/common/v1/WorkflowExecution;Ljava/util/Optional;)"
            "Lio/temporal/client/WorkflowStub;",
        ),
        invoke_kind="interface",
        ordinal=0,
        receiver=1,
        result=3,
        arguments=[
            CallArgument(kind="instance", symbol="io/temporal/api/common/v1/WorkflowExecution#"),
            CallArgument(kind="instance", symbol="java/util/Optional#"),
        ],
    )
    workspace = _resolve(tmp_path, [call], _catalog_by_id("temporal-untyped"))
    rows = workspace.query("endpoints")
    workspace.close()

    assert rows == [], "a running execution's identity was read as a workflow type"


# --- vertx-eventbus: the one-call forms, and the two conjuncts that gate them ----------
#
# The catalog's rules and the bytecode behind them are CP-31's (vertx-core 4.5.10 and
# 5.0.0). What is measured here is what the SHIPPED file does with a call site: the
# positive it derives, and the two near-misses it must decline.

_EB = "io/vertx/core/eventbus/EventBus#"
_EB_SEND_2 = "(Ljava/lang/String;Ljava/lang/Object;)Lio/vertx/core/eventbus/EventBus;"
_EB_CONSUMER_1 = "(Ljava/lang/String;)Lio/vertx/core/eventbus/MessageConsumer;"


def _eventbus_call(
    *,
    owner: str = _EB,
    name: str,
    descriptor: str,
    address: str = "orders.created",
    body: bool = True,
) -> CallSiteFact:
    """`body=False` drops the payload argument, which is what a ONE-argument event-bus
    call carries — `consumer(String)`. The default two-element list would be rejected on
    ARITY before any catalog rule was consulted, so a near-miss about a missing row and
    not about arity has to be able to say so."""
    arguments = [CallArgument(kind="string", value=address)]
    if body:
        arguments.append(CallArgument(kind="parameter", value=0))
    return CallSiteFact(
        document_id="doc_1",
        caller="com/acme/eb/OrderBus#placeOrder().",
        target=CallTarget(owner=owner, name=name, descriptor=descriptor),
        invoke_kind="interface",
        ordinal=0,
        receiver=1,
        result=2,
        arguments=arguments,
    )


def _eventbus_rows(tmp_path: Path, call: CallSiteFact) -> list[tuple]:
    workspace = _resolve(tmp_path, [call], _catalog_by_id("vertx-eventbus"))
    rows = sorted(
        (str(row["direction"]), str(row["protocol"]), str(row["path"]), str(row["resolution"]))
        for row in workspace.query("endpoints")
    )
    workspace.close()
    return rows


def test_an_event_bus_send_derives_the_address_it_names(tmp_path: Path):
    """The positive both near-misses below are measured against: `send(String, Object)`
    at the erased descriptor CP-31 read off vertx-core 4.5.10 and 5.0.0 alike, on the
    interface the catalog names, with a literal address at argument 0.

    `unresolved` is the row's honest resolution HERE and not a defect: these facts carry
    no signature for the method whose parameter is handed to `body_arg`, so the request
    shape is unknown and the capture is incomplete. Against the compiled fixture the same
    call derives `resolved` with the payload's own shape —
    `tests/e2e/test_async_delivered.py::test_eventbus_shapes_rows` is what pins that."""
    assert _eventbus_rows(tmp_path, _eventbus_call(name="send", descriptor=_EB_SEND_2)) == [
        ("outbound", "eventbus", "orders.created", "unresolved")
    ]


@pytest.mark.declines("vertx-eventbus")
@pytest.mark.pins("single_call.call-site-owner")
def test_an_event_bus_send_on_an_applications_own_type_derives_nothing(tmp_path: Path):
    """§10 near-miss, measuring the OWNER conjunct alone.

    Every other conjunct holds — the method name, the erased descriptor, a literal
    string where the catalog reads an address — and only the type the call is made ON
    differs. An application's own thin wrapper called `send` that returns the bus it
    wraps is the ordinary way that happens, and without the owner conjunct that
    wrapper's own argument 0 would publish an event-bus address at
    `resolved`/`compiler`, where nothing downstream can tell it from an observation."""
    assert (
        _eventbus_rows(
            tmp_path,
            _eventbus_call(owner="com/acme/eb/OwnBus#", name="send", descriptor=_EB_SEND_2),
        )
        == []
    )


def test_a_bare_event_bus_consumer_derives_nothing_from_the_one_call_catalog(tmp_path: Path):
    """M6's consequence, as a row that is not there rather than as a comment.

    MEASURED (CP-31 Q4, both versions): `EventBusImpl.consumer(String, Handler)` calls
    `consumer(String)` at offset 9 and `MessageConsumer.handler` at offset 15, so the
    registration lives in `handler` and a consumer never given one receives nothing.
    `vertx-eventbus.yml` therefore declares the two-argument overload and NOT the
    one-argument one — the call below carries the real descriptor of the real method on
    the real owner AND the one argument that method takes, and still derives nothing.
    `vertx-eventbus-chain.yml` is what reads it, and only once a chain reaches
    `.handler(...)`.

    **The argument list is the load-bearing part and this test did not have it right.**
    Written with the helper's default two-element list the site was rejected on ARITY
    before any catalog rule was consulted, so declaring a verbatim `consumer(String)` row
    in `vertx-eventbus.yml` left it green — it pinned the helper, not the catalog. With
    one argument, as the method really has, adding that row turns it red.

    Not marked `declines`: it measures a row this catalog never had rather than a
    conjunct of one it does."""
    assert (
        _eventbus_rows(
            tmp_path,
            _eventbus_call(
                name="consumer",
                descriptor=_EB_CONSUMER_1,
                address="orders.unhandled",
                body=False,
            ),
        )
        == []
    )


# --- vertx-eventbus-mutiny: the facade, and the descriptors that keep it apart ---------

_MUTINY_EB = "io/vertx/mutiny/core/eventbus/EventBus#"
_MUTINY_SEND_2 = "(Ljava/lang/String;Ljava/lang/Object;)Lio/vertx/mutiny/core/eventbus/EventBus;"


def _mutiny_rows(tmp_path: Path, call: CallSiteFact, catalog_id: str) -> list[tuple]:
    workspace = _resolve(tmp_path, [call], _catalog_by_id(catalog_id))
    rows = sorted(
        (str(row["direction"]), str(row["protocol"]), str(row["path"]), str(row["resolution"]))
        for row in workspace.query("endpoints")
    )
    workspace.close()
    return rows


def test_a_mutiny_event_bus_send_derives_the_address_it_names(tmp_path: Path):
    """The positive both near-misses below are measured against: `send(String, Object)` at
    the erased descriptor CP-31 Q8 read off smallrye-mutiny-vertx-core 3.16.0, on the
    facade type a Quarkus service injects.

    `unresolved` for the reason the core catalog's own positive states: these facts carry
    no signature for the parameter handed to `body_arg`. The compiled fixture derives
    `resolved` and `test_eventbus_shapes_rows` pins that."""
    assert _mutiny_rows(
        tmp_path,
        _eventbus_call(
            owner=_MUTINY_EB,
            name="send",
            descriptor=_MUTINY_SEND_2,
            address="mutiny.orders.created",
        ),
        "vertx-eventbus-mutiny",
    ) == [("outbound", "eventbus", "mutiny.orders.created", "unresolved")]


@pytest.mark.declines("vertx-eventbus-mutiny")
@pytest.mark.pins("single_call.call-site-owner")
def test_a_mutiny_send_on_an_applications_own_type_derives_nothing(tmp_path: Path):
    """§10 near-miss, measuring the OWNER conjunct alone: the facade's own erased
    descriptor on a module's own wrapper type. Without the owner conjunct that wrapper's
    argument 0 would publish an event-bus address at `resolved`/`compiler`."""
    assert (
        _mutiny_rows(
            tmp_path,
            _eventbus_call(
                owner="com/acme/eb/OwnMutinyBus#",
                name="send",
                descriptor=_MUTINY_SEND_2,
                address="mutiny.orders.created",
            ),
            "vertx-eventbus-mutiny",
        )
        == []
    )


def test_the_core_catalog_declines_the_facades_descriptor_and_the_facade_the_cores(
    tmp_path: Path,
):
    """The two files partition the surface, and the DESCRIPTORS are what do it.

    MEASURED (CP-31 Q8): not one of the facade's 56 descriptors equals one on
    `io.vertx.core.eventbus.EventBus` — every `send`/`publish` returns the mutiny
    `EventBus`, `request` returns `io.smallrye.mutiny.Uni`, `consumer` takes a
    `java.util.function.Consumer`. So a call on the facade must derive nothing from
    `vertx-eventbus.yml` and a call on the core interface nothing from
    `vertx-eventbus-mutiny.yml`. Both directions are asserted, because a catalog whose
    rows leaked onto the other owner would double every send this fixture makes.

    Not marked `declines`: it measures the boundary BETWEEN two catalogs rather than a
    conjunct of a row either one has."""
    assert (
        _mutiny_rows(
            tmp_path,
            _eventbus_call(owner=_MUTINY_EB, name="send", descriptor=_MUTINY_SEND_2),
            "vertx-eventbus",
        )
        == []
    )
    assert (
        _mutiny_rows(
            tmp_path,
            _eventbus_call(name="send", descriptor=_EB_SEND_2),
            "vertx-eventbus-mutiny",
        )
        == []
    )


# --- Ruling 4 (spec 2026-10-30): a call that returns its own receiver configures it ---

# The OkHttp shape with `url` and `post` flagged `returns_receiver: true`: each returns the
# builder it was called on, so a statement that drops its result still configures the
# builder the later `build()` reads.
_RETURNS_RECEIVER_MATCHES = {
    **_OKHTTP_MATCHES,
    "steps": [
        {"method": "url", "returns_receiver": True, "captures": {"url": "arg0"}},
        {
            "method": "post",
            "returns_receiver": True,
            "captures": {"http_method": "POST", "body": "arg0"},
        },
    ],
}


def _url(caller: str, ordinal: int, url: str, result: int) -> CallSiteFact:
    return _call(
        caller,
        BUILDER,
        "url",
        ordinal,
        receiver=2,
        result=result,
        arguments=[CallArgument(kind="string", value=url)],
    )


def _new_call(caller: str, ordinal: int, request: int) -> CallSiteFact:
    return _call(
        caller,
        OKHTTP_CLIENT,
        "newCall",
        ordinal,
        receiver=99,
        result=ordinal + 100,
        arguments=[CallArgument(kind="instance", source=request, symbol=REQUEST)],
    )


def _builder_over_statements(caller: str) -> list:
    """`b = new Builder(); b.url("https://h/orders"); b.post(body); newCall(b.build())` —
    four statements on one builder, the results of `url` and `post` dropped."""
    return [
        _call(caller, BUILDER, "<init>", 0, receiver=2, result=None, invoke_kind="special"),
        _url(caller, 1, "https://h/orders", result=8),
        _call(
            caller,
            BUILDER,
            "post",
            2,
            receiver=2,
            result=9,
            arguments=[CallArgument(kind="instance", source=5, symbol=ORDER_REQUEST)],
        ),
        _call(caller, BUILDER, "build", 3, receiver=2, result=14),
        _new_call(caller, 4, request=14),
    ]


def _rows_of(tmp_path: Path, facts: list, matches: dict) -> list:
    workspace = _resolve_fluent(tmp_path, facts, _fluent_catalog(matches, "invented-receiver"))
    rows = workspace.query("endpoints")
    workspace.close()
    return [(r["method"], r["path"], r["peer"], r["resolution"]) for r in rows]


@pytest.mark.pins("chains.a-call-returning-its-RECEIVER-configures-it")
def test_a_builder_configured_over_several_statements_is_one_chain(tmp_path: Path):
    """`url` and `post` return the builder they were called on, so a statement dropping
    that result still configures the builder: the walk folds both into the chain in place,
    as it folds a void setter, and `build()` reads them. Walked as forks, each saw only
    itself, and `build()` read a builder with no address and the root's verb."""
    facts = _builder_over_statements("com/acme/http/Client#export().")

    assert _rows_of(tmp_path, facts, _RETURNS_RECEIVER_MATCHES) == [
        ("POST", "/orders", "h", "resolved")
    ]


def test_configuration_after_a_build_never_reaches_the_built_request(tmp_path: Path):
    """Review Focus 1: `b.url(a); r1 = b.build(); newCall(r1); b.url(c); r2 = b.build();
    newCall(r2)`. `build()` returns a new value, so it still forks, copying the captures
    as they stand when it is reached: r1 carries `a` alone, and the later `url(c)` reaches
    r2 only."""
    caller = "com/acme/http/Client#twice()."
    facts = [
        _call(caller, BUILDER, "<init>", 0, receiver=2, result=None, invoke_kind="special"),
        _url(caller, 1, "https://h/a-path", result=8),
        _call(caller, BUILDER, "build", 2, receiver=2, result=14),
        _new_call(caller, 3, request=14),
        _url(caller, 4, "https://h/c-path", result=9),
        _call(caller, BUILDER, "build", 5, receiver=2, result=15),
        _new_call(caller, 6, request=15),
    ]

    paths = [path for _, path, _, _ in _rows_of(tmp_path, facts, _RETURNS_RECEIVER_MATCHES)]

    assert sorted(paths) == ["/a-path", "/c-path"]


def test_an_unflagged_call_returning_a_value_still_forks(tmp_path: Path):
    """The flag is per step. `post` left unflagged is walked as it always was, a fork of
    its own: its verb never reaches the `build()` called on the builder beside it, while
    the flagged `url` does."""
    matches = {
        **_RETURNS_RECEIVER_MATCHES,
        "steps": [
            {"method": "url", "returns_receiver": True, "captures": {"url": "arg0"}},
            {"method": "post", "captures": {"http_method": "POST", "body": "arg0"}},
        ],
    }
    facts = _builder_over_statements("com/acme/http/Client#export().")

    assert _rows_of(tmp_path, facts, matches) == [("GET", "/orders", "h", "resolved")]


def test_a_flagged_terminal_folds_in_place_and_what_follows_it_configures_the_chain(
    tmp_path: Path,
):
    """A terminal written `{method: send, returns_receiver: true}` makes the chain
    executable and folds in place: the `url` set on the same object afterwards reaches the
    row. Unflagged, `send` forks with what it has, and that row has no address."""
    caller = "com/acme/http/Client#send()."
    facts = [
        _call(caller, BUILDER, "<init>", 0, receiver=2, result=None, invoke_kind="special"),
        _call(caller, BUILDER, "send", 1, receiver=2, result=7),
        _url(caller, 2, "https://h/orders", result=8),
    ]
    flagged = {
        **_RETURNS_RECEIVER_MATCHES,
        "terminal": [{"method": "send", "returns_receiver": True}],
    }

    assert _rows_of(tmp_path, facts, flagged) == [("GET", "/orders", "h", "resolved")]


@pytest.mark.pins("chains.a-flagged-terminal-is-matched-on-its-OWNER")
def test_a_flagged_terminal_naming_an_owner_does_not_fold_a_call_on_another(tmp_path: Path):
    """Final review, Minor 4: a flagged terminal is matched as a step is, on its `owner`
    and `descriptor` where it names them. `{method: send, owner: Sender, returns_receiver:
    true}` says nothing about `Request$Builder.send`, which is walked as an unflagged
    terminal: it forks with what it has. Naming the builder's own type, it folds in place."""
    caller = "com/acme/http/Client#send()."
    facts = [
        _call(caller, BUILDER, "<init>", 0, receiver=2, result=None, invoke_kind="special"),
        _call(caller, BUILDER, "send", 1, receiver=2, result=7),
        _url(caller, 2, "https://h/orders", result=8),
    ]

    def terminal(**entry: Any) -> dict:
        return {**_RETURNS_RECEIVER_MATCHES, "terminal": [{"method": "send", **entry}]}

    unflagged = _rows_of(tmp_path / "plain", facts, terminal())
    elsewhere = terminal(owner="com.acme.other.Sender", returns_receiver=True)
    own = terminal(owner="com.acme.http.Request$Builder", returns_receiver=True)

    assert _rows_of(tmp_path / "elsewhere", facts, elsewhere) == unflagged
    assert _rows_of(tmp_path / "own", facts, own) == [("GET", "/orders", "h", "resolved")]


def test_a_flagged_terminal_naming_an_owner_configures_only_calls_on_it():
    """The backward half of Minor 4: `configuring_calls`, which the walk back reads, matches
    a flagged terminal on its owner too, so the two walks agree."""
    catalog = _fluent_catalog(
        {
            **_RETURNS_RECEIVER_MATCHES,
            "steps": [],
            "terminal": [
                {
                    "method": "send",
                    "owner": "com.acme.http.Request$Builder",
                    "returns_receiver": True,
                }
            ],
        }
    )
    sites = [
        {"owner": BUILDER, "name": "send", "descriptor": "()V"},
        {"owner": "com/acme/other/Sender#", "name": "send", "descriptor": "()V"},
    ]

    assert configuring_calls(chain_words(catalog), sites) == {(BUILDER, "send", "()V")}


def test_a_base_set_as_a_statement_on_a_held_builder_reaches_the_row(tmp_path: Path):
    """`b = WebClient.builder(); b.baseUrl("http://a"); c = b.build(); c.get().uri("/x")
    .retrieve()`. The base is set by a statement on `b`, not on the chain that leads to the
    root, so the pre-root fold reaches it only because `baseUrl` is flagged: it returns
    `b`, and a flagged call on a value the chain passes through, before that chain reads
    it, configures it."""
    caller = "com/acme/http/Client#heldBuilder()."
    matches = {
        **_BASE_MATCHES,
        "steps": [
            {
                "method": "baseUrl",
                "owner": "com.acme.http.WebClient$Builder",
                "returns_receiver": True,
                "captures": {"base": "arg0"},
            },
            *_BASE_MATCHES["steps"][1:],
        ],
    }
    facts = [
        _call(caller, WEBCLIENT, "builder", 0, receiver=None, result=2, invoke_kind="static"),
        _call(
            caller,
            BUILDER_SPEC,
            "baseUrl",
            1,
            receiver=2,
            result=7,
            arguments=[CallArgument(kind="string", value="http://a")],
        ),
        _call(caller, BUILDER_SPEC, "build", 2, receiver=2, result=10),
        _call(caller, WEBCLIENT, "get", 3, receiver=10, result=11),
        _call(
            caller,
            URI_SPEC,
            "uri",
            4,
            receiver=11,
            result=12,
            arguments=[CallArgument(kind="string", value="/x")],
        ),
        _call(caller, URI_SPEC, "retrieve", 5, receiver=12, result=13),
    ]
    workspace = _resolve_fluent(tmp_path, facts, _fluent_catalog(matches))
    row = _endpoint_of(workspace, caller)
    workspace.close()

    assert row["peer"] == "a" and row["path"] == "/x"


@pytest.mark.parametrize(
    "matches",
    [
        {
            **_OKHTTP_MATCHES,
            "steps": [{"method": "url", "returns_receiver": "yes", "captures": {"url": "arg0"}}],
        },
        {**_OKHTTP_MATCHES, "terminal": [{"method": "build", "returns_receiver": 1}]},
    ],
    ids=["a step", "a terminal"],
)
def test_a_non_bool_returns_receiver_is_refused(tmp_path: Path, matches: dict):
    """`returns_receiver` is true or false. Anything else is a broken catalog, refused at
    load and naming the key, never read as truthy."""
    with pytest.raises(CatalogError, match="returns_receiver"):
        _resolve_fluent(tmp_path, [], _fluent_catalog(matches, "invented-receiver"))


_SET_U_JVM = "(Lorg/apache/hc/core5/http/io/support/ClassicRequestBuilder;Ljava/lang/String;)V"
# What javac writes for `ClassicRequestBuilder.get(String)` and `copy(ClassicHttpRequest)`: the
# walk back reads the builder type a root hands back off it (`chains._RootlessWalk.types`).
_ROOT_JVM = "(Ljava/lang/String;)Lorg/apache/hc/core5/http/io/support/ClassicRequestBuilder;"
_COPY_JVM = (
    "(Lorg/apache/hc/core5/http/ClassicHttpRequest;)"
    "Lorg/apache/hc/core5/http/io/support/ClassicRequestBuilder;"
)


def _with_root_descriptor(facts: list) -> list:
    """`facts` with each root call `ClassicRequestBuilder.get` spelled as javac writes it."""
    return [
        fact.model_copy(update={"target": fact.target.model_copy(update={"descriptor": _ROOT_JVM})})
        if isinstance(fact, CallSiteFact)
        and fact.target.name == "get"
        and fact.target.owner == APACHE_BUILDER
        else fact
        for fact in facts
    ]


def _apache_rows_by_caller(tmp_path: Path, facts: list) -> list[tuple]:
    workspace = _resolve_fluent_walked(tmp_path, facts, _shipped("apache-httpclient"))
    rows = workspace.query("endpoints")
    workspace.close()
    return sorted(
        (str(r["caller"]).split("#")[-1].split("(")[0], r["method"], r["path"], r["resolution"])
        for r in rows
    )


def _apache_rows_with_roots(tmp_path: Path, facts: list) -> list[tuple]:
    return _apache_rows_by_caller(tmp_path, _with_root_descriptor(facts))


def _apache_sender(name: str, uri: str) -> list:
    """`name(x) { b = get("http://svc/zero"); setU(b, uri); http.execute(b.build()); }`."""
    caller = _http_method(name)
    return [
        _declared_method(_HTTP_OWNER, name, "(Z)V"),
        _call(
            caller,
            APACHE_BUILDER,
            "get",
            0,
            receiver=None,
            result=3,
            arguments=[CallArgument(kind="string", value="http://svc/zero")],
            invoke_kind="static",
        ),
        CallSiteFact(
            document_id="doc_1",
            caller=caller,
            target=CallTarget(owner=_HTTP_OWNER, name="setU", descriptor=_SET_U_JVM),
            invoke_kind="static",
            ordinal=1,
            receiver=None,
            result=None,
            arguments=[
                CallArgument(kind="unresolved", source=3),
                CallArgument(kind="string", value=uri),
            ],
        ),
        _call(caller, APACHE_BUILDER, "build", 2, receiver=3, result=50),
        _call(
            caller,
            APACHE_CLIENT,
            "execute",
            3,
            receiver=9,
            result=51,
            arguments=[CallArgument(kind="unresolved", source=50)],
        ),
        MethodReturnFact(document_id="doc_1", method=caller, ordinal=0, value=None),
    ]


@pytest.mark.pins("chains.a-step-in-an-ENTERED-body-reads-its-argument-through-the-HAND-OFF")
def test_a_helper_setter_reads_the_uri_its_own_caller_hands_in(tmp_path: Path):
    """Item 2 review, C2 (concern 6 in the forward chain walk): `a` and `c` each build
    `get("/zero")` and hand it to `setU(b, u) { b.setUri(u); }` with their own uri. The step's
    argument is `setU`'s parameter, read at the call that entered `setU` on the chain's own path
    (`values.entered_position`): `a` sends `/one` and `c` sends `/two` — never both each, which
    crossing the parameter to every caller of `setU` published, `resolved`."""
    helper = _http_method("setU", _SET_U_JVM)
    facts = [
        SymbolFact(document_id="doc_1", symbol=_MODULE + _HTTP_OWNER, construct_kind="class"),
        _declared_method(_HTTP_OWNER, "setU", _SET_U_JVM),
        _call(
            helper,
            APACHE_BUILDER,
            "setUri",
            0,
            receiver=None,
            result=4,
            arguments=[CallArgument(kind="parameter", value=1)],
        ).model_copy(update={"receiver_parameter": 0}),
        MethodReturnFact(document_id="doc_1", method=helper, ordinal=0, value=None),
        *_apache_sender("a", "http://svc/one"),
        *_apache_sender("c", "http://svc/two"),
    ]
    assert _apache_rows_by_caller(tmp_path, facts) == [
        ("a", "GET", "/one", "resolved"),
        ("c", "GET", "/two", "resolved"),
    ]


@pytest.mark.pins("chains.a-walk-back-ending-EXTERNAL-keeps-the-terminals-row")
def test_a_builder_parameter_no_module_code_hands_in_keeps_its_row(tmp_path: Path):
    """Item 2 review, M1 (rule 4): `sendNoCaller(b) { http.execute(b.build()); }`, public, with
    no caller in the module. The walk back from `build()` ends `external` — the builder comes
    from code we do not have — but the request is sent: one row, its parts unread. Before, no
    row at all."""
    send = _http_method("sendNoCaller", _SET_B_JVM)
    facts = [
        _declared_method(_HTTP_OWNER, "sendNoCaller", _SET_B_JVM),
        _call(send, APACHE_BUILDER, "build", 0, receiver=None, result=11).model_copy(
            update={"receiver_parameter": 0}
        ),
        _call(
            send,
            APACHE_CLIENT,
            "execute",
            1,
            receiver=9,
            result=12,
            arguments=[CallArgument(kind="unresolved", source=11)],
        ),
        MethodReturnFact(document_id="doc_1", method=send, ordinal=0, value=None),
        # A call of a root elsewhere, so the catalog's walk back runs in this module at all.
        *_apache_sender("a", "http://svc/one"),
    ]
    rows = [row for row in _apache_rows_with_roots(tmp_path, facts) if row[0] == "sendNoCaller"]
    assert len(rows) == 1, rows
    assert rows[0][3] in ("partial", "unresolved"), rows


@pytest.mark.pins("chains.a-walk-back-keeps-a-row-for-a-terminal-of-the-chains-OWN-TYPE")
def test_a_builder_from_a_factory_no_root_names_keeps_its_row_where_it_escapes(tmp_path: Path):
    """Item 2 review, M1: `copyEscaping(src) { b = ClassicRequestBuilder.copy(src);
    List.of(b); http.execute(b.build()); }`. `copy` is no root of the catalog,
    but `build()` is called on the catalog's own builder type: the request is sent, one row, its
    parts unread. The object-origin gate dropped it."""
    caller = _http_method("copyEscaping")
    facts = [
        _declared_method(_HTTP_OWNER, "copyEscaping", "(Z)V"),
        _call(
            caller, APACHE_BUILDER, "copy", 0, receiver=None, result=3, invoke_kind="static"
        ).model_copy(
            update={"target": CallTarget(owner=APACHE_BUILDER, name="copy", descriptor=_COPY_JVM)}
        ),
        CallSiteFact(
            document_id="doc_1",
            caller=caller,
            target=_HANDED_TO_JDK,
            invoke_kind="static",
            ordinal=1,
            receiver=None,
            result=4,
            arguments=[CallArgument(kind="unresolved", source=3)],
        ),
        _call(caller, APACHE_BUILDER, "build", 2, receiver=3, result=50),
        _call(
            caller,
            APACHE_CLIENT,
            "execute",
            3,
            receiver=9,
            result=51,
            arguments=[CallArgument(kind="unresolved", source=50)],
        ),
        MethodReturnFact(document_id="doc_1", method=caller, ordinal=0, value=None),
        *_apache_sender("a", "http://svc/one"),
    ]
    rows = [row for row in _apache_rows_with_roots(tmp_path, facts) if row[0] == "copyEscaping"]
    assert len(rows) == 1, rows
    assert rows[0][3] in ("partial", "unresolved"), rows


_OK_BUILDER = "okhttp3/Request$Builder#"
_OK_SEND_JVM = "(Lokhttp3/Request$Builder;)V"


@pytest.mark.pins("chains.a-CONSTRUCTOR-roots-type-is-its-owner")
def test_a_constructor_rooted_builder_handed_away_before_sending_keeps_its_row(tmp_path: Path):
    """Item 2 re-review, N1: OkHttp's one root is `new Request.Builder()`, a constructor, whose
    descriptor hands back nothing — the type it builds is its owner. `send(b) {
    Objects.hash(b); client.newCall(b.build()); }`, called with `new
    Request.Builder().url("https://svc/ok")`: the walk back from `build()` ends `escapes`, and
    the request is sent, so it keeps its row, its parts unread. Read off the descriptor alone,
    the chain had no type and the row was dropped."""
    owner = "com/acme/http/OkSend#"
    send = _MODULE + method_descriptor(owner, "send", _OK_SEND_JVM)
    caller = _MODULE + method_descriptor(owner, "caller", "()V")
    facts = [
        SymbolFact(document_id="doc_1", symbol=_MODULE + owner, construct_kind="class"),
        _declared_method(owner, "send", _OK_SEND_JVM),
        _declared_method(owner, "caller", "()V"),
        CallSiteFact(
            document_id="doc_1",
            caller=send,
            target=CallTarget(
                owner="java/util/Objects#", name="hash", descriptor="([Ljava/lang/Object;)I"
            ),
            invoke_kind="static",
            ordinal=0,
            receiver=None,
            result=10,
            arguments=[
                CallArgument(kind="array", elements=[CallArgument(kind="parameter", value=0)])
            ],
        ),
        _call(send, _OK_BUILDER, "build", 1, receiver=None, result=11).model_copy(
            update={"receiver_parameter": 0}
        ),
        _call(
            send,
            "okhttp3/OkHttpClient#",
            "newCall",
            2,
            receiver=99,
            result=12,
            arguments=[CallArgument(kind="unresolved", source=11)],
        ),
        MethodReturnFact(document_id="doc_1", method=send, ordinal=0, value=None),
        _call(caller, _OK_BUILDER, "<init>", 0, receiver=2, result=None, invoke_kind="special"),
        _call(
            caller,
            _OK_BUILDER,
            "url",
            1,
            receiver=2,
            result=8,
            arguments=[CallArgument(kind="string", value="https://svc/ok")],
        ),
        CallSiteFact(
            document_id="doc_1",
            caller=caller,
            target=CallTarget(owner=owner, name="send", descriptor=_OK_SEND_JVM),
            invoke_kind="static",
            ordinal=2,
            receiver=None,
            result=None,
            arguments=[CallArgument(kind="unresolved", source=2)],
        ),
        MethodReturnFact(document_id="doc_1", method=caller, ordinal=0, value=None),
    ]
    workspace = _resolve_fluent_walked(tmp_path, facts, _shipped("okhttp"))
    rows = [
        (r["resolution"],)
        for r in workspace.query("endpoints")
        if "OkSend#send" in str(r["caller"])
    ]
    workspace.close()
    assert len(rows) == 1, rows
    assert rows[0][0] in ("partial", "unresolved"), rows


@pytest.mark.pins("values.a-JDK-NULL-CHECK-is-not-a-hand-off")
def test_a_jdk_null_check_on_a_builder_is_not_a_hand_off(tmp_path: Path):
    """The user's ruling of 2026-11-03 (OI-262, option B): `Objects.requireNonNull` and the other
    JDK null checks only test for null and throw, so `send(b) { Objects.requireNonNull(b);
    http.execute(b.build()); }` called with `get("http://svc/a")` reads past the check and the
    row is the caller's own, `GET /a`, `resolved`. Read as a hand-off, it was a row with nothing
    read."""
    send = _http_method("sendChecked", _SET_B_JVM)
    facts = [
        _declared_method(_HTTP_OWNER, "sendChecked", _SET_B_JVM),
        CallSiteFact(
            document_id="doc_1",
            caller=send,
            target=_REQUIRE_NON_NULL,
            invoke_kind="static",
            ordinal=0,
            receiver=None,
            result=10,
            arguments=[CallArgument(kind="parameter", value=0)],
        ),
        _call(send, APACHE_BUILDER, "build", 1, receiver=None, result=11).model_copy(
            update={"receiver_parameter": 0}
        ),
        _call(
            send,
            APACHE_CLIENT,
            "execute",
            2,
            receiver=9,
            result=12,
            arguments=[CallArgument(kind="unresolved", source=11)],
        ),
        MethodReturnFact(document_id="doc_1", method=send, ordinal=0, value=None),
    ]
    handing = _apache_handing("callsChecked", [("hand", "sendChecked", _SET_B_JVM)], {})
    caller = _http_method("callsChecked")
    facts += [
        fact
        for fact in handing
        if not (isinstance(fact, CallSiteFact) and fact.caller == caller and fact.ordinal > 1)
    ]
    assert _apache_walked_rows(tmp_path, _with_root_descriptor(facts)) == [
        ("GET", "/a", "resolved")
    ]


def _apache_same_method(name: str, between: list[tuple[int, CallTarget]], executes: int = 1):
    """`name() { req = get("http://svc/<name>").build(); <between>; http.execute(req, h)…; }`:
    each `between` entry `(after_executes, target)` a static call handed `req`, placed after that
    many executes; `executes` executes of the one request."""
    caller = _http_method(name)
    sites: list = [
        _call(
            caller,
            APACHE_BUILDER,
            "get",
            0,
            receiver=None,
            result=3,
            arguments=[CallArgument(kind="string", value=f"http://svc/{name}")],
            invoke_kind="static",
        ).model_copy(
            update={"target": CallTarget(owner=APACHE_BUILDER, name="get", descriptor=_ROOT_JVM)}
        ),
        _call(caller, APACHE_BUILDER, "build", 1, receiver=3, result=4),
    ]
    ordinal = 2
    for done in range(executes + 1):
        for after, target in between:
            if after == done:
                sites.append(
                    CallSiteFact(
                        document_id="doc_1",
                        caller=caller,
                        target=target,
                        invoke_kind="static",
                        ordinal=ordinal,
                        receiver=None,
                        result=20 + ordinal,
                        arguments=[CallArgument(kind="unresolved", source=4)],
                    )
                )
                ordinal += 1
        if done < executes:
            sites.append(
                _call(
                    caller,
                    APACHE_CLIENT,
                    "execute",
                    ordinal,
                    receiver=9,
                    result=40 + ordinal,
                    arguments=[CallArgument(kind="unresolved", source=4)],
                )
            )
            ordinal += 1
    return [
        _declared_method(_HTTP_OWNER, name, "(Z)V"),
        *sites,
        MethodReturnFact(document_id="doc_1", method=caller, ordinal=0, value=None),
    ]


@pytest.mark.pins("chains.a-request-handed-to-the-JDK-before-its-SAME-METHOD-execute-is-partial")
def test_a_built_request_handed_to_the_jdk_before_its_execute_in_one_method_is_partial(
    tmp_path: Path,
):
    """Item 2 review, C3 (rule 2): `req = get("/c5b").build(); List.of(req).forEach(…);
    http.execute(req, h)` in one method. The request was handed to code we do not have before it
    was sent, so what it holds is not known: `partial`. The `source` match found the execute
    first and never read that window, so the row was `resolved`. A null check there
    (`Objects.requireNonNull(req)`, ruled not a hand-off) leaves it `resolved`."""
    facts = [
        SymbolFact(document_id="doc_1", symbol=_MODULE + _HTTP_OWNER, construct_kind="class"),
        *_apache_same_method("handed", [(0, _HANDED_TO_JDK)]),
        *_apache_same_method("checked", [(0, _REQUIRE_NON_NULL)]),
    ]
    assert _apache_rows_by_caller(tmp_path, facts) == [
        ("checked", "GET", "/checked", "resolved"),
        ("handed", "GET", "/handed", "partial"),
    ]


@pytest.mark.pins("chains.a-hand-off-AFTER-the-first-execute-leaves-its-request-as-built")
def test_a_hand_off_after_the_first_execute_leaves_that_request_as_built(tmp_path: Path):
    """The re-review's minor on the held C3: `req = get("/twice").build(); http.execute(req);
    List.of(req); http.execute(req)`. The first execute sends the request as built, before the
    hand-off, and the one row of that identity keeps its most exact reading: `resolved`."""
    facts = [
        SymbolFact(document_id="doc_1", symbol=_MODULE + _HTTP_OWNER, construct_kind="class"),
        *_apache_same_method("twice", [(1, _HANDED_TO_JDK)], executes=2),
    ]
    assert _apache_rows_by_caller(tmp_path, facts) == [("twice", "GET", "/twice", "resolved")]


def test_url_of_reads_an_inexact_string_as_partial():
    from sextant.application.resolve.shapes.call_urls import url_of

    assert url_of({"kind": "string", "value": "/x"}) == (None, "/x", "resolved")
    assert url_of({"kind": "string", "value": "/x", "inexact": True}) == (None, "/x", "partial")


def test_an_inexact_template_answer_publishes_partial_and_the_exact_one_resolved(monkeypatch):
    from sextant.application.resolve.shapes import call_urls
    from sextant.application.resolve.shapes.call_urls import with_authority

    exact = Answer(kind=EXPRESSION, value="/owners/{ownerId}/pets")
    inexact = Answer(kind=EXPRESSION, value="/owners/{ownerId}/pets", inexact=True)
    assert url_of_answer(exact) == (None, "/owners/{ownerId}/pets", "resolved")
    assert url_of_answer(inexact) == (None, "/owners/{ownerId}/pets", "partial")
    # `with_authority` keeps `partial` for an inexact input where it would otherwise raise it.
    monkeypatch.setattr(call_urls, "authority_of", lambda *args: "svc")
    host = (None, "<host>/owners/{ownerId}", "partial")
    assert with_authority(host, None, None, None, ()) == (
        "svc",
        "/owners/{ownerId}",
        "resolved",
    )
    assert with_authority(host, None, None, None, (), inexact=True) == (
        "svc",
        "/owners/{ownerId}",
        "partial",
    )


@pytest.mark.parametrize("unread_first", [True, False])
def test_one_identity_read_twice_keeps_the_strongest_row(tmp_path: Path, unread_first: bool):
    """The same call twice, the first read less well (its response type unread): the row is
    one, and the exact read proves it, whatever the order the calls came in."""
    caller = "com/acme/http/Client#getBalanceTwice()."

    def _call(ordinal: int, response: CallArgument) -> CallSiteFact:
        return CallSiteFact(
            document_id="doc_1",
            caller=caller,
            target=CallTarget(
                owner=RESTTEMPLATE,
                name="getForObject",
                descriptor="(Ljava/lang/String;Ljava/lang/Class;[Ljava/lang/Object;)Ljava/lang/Object;",
            ),
            invoke_kind="virtual",
            ordinal=ordinal,
            receiver=3,
            result=12 + ordinal,
            arguments=[
                CallArgument(kind="string", value="/billing/strongest"),
                response,
                CallArgument(kind="unresolved"),
            ],
        )

    unread, read = CallArgument(kind="unresolved"), CallArgument(kind="class", symbol=ORDER_VIEW)
    facts = (
        [_call(0, unread), _call(1, read)] if unread_first else [_call(0, read), _call(1, unread)]
    )
    workspace = _resolve(tmp_path, facts)
    rows = [e for e in workspace.query("endpoints") if e["path"] == "/billing/strongest"]
    workspace.close()

    assert [row["resolution"] for row in rows] == ["resolved"]
    # The stronger row's own columns come with its word, whichever site was read first.
    assert rows[0]["response_shape"] is not None


def test_only_an_inexact_answer_an_exact_read_would_resolve_is_joinable():
    """Decided from the ANSWER: a named-hole relative path joins; an unread host or authority
    (which leaves a clean path behind) and an anonymous hole do not."""
    read = url_of_answer

    def inexact(value, kind=EXPRESSION):
        return Answer(kind=kind, value=value, inexact=True, literal_kind=STRING)

    assert sc_destination._inexact_but_whole(inexact("/guilds/{guild_id}/roles/{role_id}"), read)
    assert sc_destination._inexact_but_whole(inexact("/x", LITERAL), read)
    for refused in ("{}/users", "http://{}/x", "http://{host}:8080/x", "<host>/users"):
        assert not sc_destination._inexact_but_whole(inexact(refused), read), refused
    assert not sc_destination._inexact_but_whole(Answer(kind=EXPRESSION, value="/u/{id}"), read)
    assert not sc_destination._inexact_but_whole(None, read)


# A row that says nothing but its name.
_PLAIN_ROW = sc_words._method_row(
    {"name": "get"}, None, SimpleNamespace(direction="outbound", source="test")
)


def test_the_joinable_flag_decides_the_client_base_join(monkeypatch):
    monkeypatch.setattr(sc_destination, "shared_index", lambda resolve: None)
    monkeypatch.setattr(
        sc_destination,
        "against_client_base",
        lambda workspace, values, client, declared, path, *rest: (
            "http://api.x/v1" + path,
            "resolved",
        ),
    )
    site = {"arguments": [], "caller": "c", "ordinal": 0, "invoke_kind": "virtual"}
    declared = SimpleNamespace(client_arg=CLIENT_IS_RECEIVER)
    destination = (None, "/u/{id}", "partial")
    assert sc_destination.sent_to(destination, site, _PLAIN_ROW, declared, None, True) == (
        "api.x",
        "/v1/u/{id}",
        "partial",
    )
    assert (
        sc_destination.sent_to(destination, site, _PLAIN_ROW, declared, None, False) == destination
    )


def test_an_inexact_relative_address_is_joined_to_the_client_base_and_stays_partial(monkeypatch):
    monkeypatch.setattr(sc_destination, "shared_index", lambda resolve: None)
    monkeypatch.setattr(
        sc_destination, "against_client_base", lambda *args: ("http://d.example/x", "resolved")
    )
    site = {"arguments": [], "caller": "c", "ordinal": 0, "invoke_kind": "virtual"}
    declared = SimpleNamespace(client_arg=CLIENT_IS_RECEIVER)
    relative = (None, "/x", "partial")
    assert sc_destination.sent_to(relative, site, _PLAIN_ROW, declared, None, True) == (
        "d.example",
        "/x",
        "partial",
    )
    # Not inexact: a partial address is never joined; an exact one is, at resolved.
    assert sc_destination.sent_to(relative, site, _PLAIN_ROW, declared, None) == relative
    assert sc_destination.sent_to((None, "/x", "resolved"), site, _PLAIN_ROW, declared, None) == (
        "d.example",
        "/x",
        "resolved",
    )


def test_a_host_the_code_writes_is_the_peer_of_an_address_with_a_key_after_it():
    """Only an authority that is itself a key keeps the text whole."""
    written = Answer(kind=EXPRESSION, value="https://api.example.com/${region}/orders")
    assert url_of_answer(written) == ("api.example.com", "/${region}/orders", "resolved")
    keyed = Answer(kind=EXPRESSION, value="https://${HOST}/orders")
    assert url_of_answer(keyed) == (None, "https://${HOST}/orders", "resolved")


def test_an_inexact_configuration_template_publishes_partial_and_the_exact_one_resolved():
    exact = Answer(kind=EXPRESSION, value="${HOST}/x")
    assert url_of_answer(exact) == (None, "${HOST}/x", "resolved")
    assert url_of_answer(Answer(kind=EXPRESSION, value="${HOST}/x", inexact=True)) == (
        None,
        "${HOST}/x",
        "partial",
    )
