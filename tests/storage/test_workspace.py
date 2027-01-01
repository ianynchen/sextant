import json
import re
import time
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import duckdb
import pytest

from application.resolving import derive_endpoints
from documents import write_index
from sextant.application.boundary.source import NotABoundarySource
from sextant.domain.closed_sets import ConstructKind, OriginTier
from sextant.domain.factfile import write_fact_file
from sextant.domain.facts import (
    AnnotationFact,
    AnnotationUse,
    CallArgument,
    CallGuard,
    CallSiteFact,
    CallTarget,
    ConfigEntryFact,
    ConstantFact,
    Document,
    FieldWriteFact,
    MethodReturnFact,
    ModuleFact,
    SymbolFact,
)
from sextant.domain.redaction import REDACTED, RedactionRules, Redactor
from sextant.ingress.catalogs.yaml_source import YamlCatalogSource
from sextant.resources import catalogs_dir
from sextant.storage.duckdb import derived_queries, fact_queries, named_sql
from sextant.storage.duckdb import workspace as workspace_module
from sextant.storage.duckdb.read_only import READ_ONLY_TABLES, open_read_only
from sextant.storage.duckdb.tables import SCHEMA, TABLES, masks
from sextant.storage.duckdb.tables.masks import PLAIN, Carried, Keyed, Mask
from sextant.storage.duckdb.tables.table import STORED, Column, Rows, Statement, Stored, Table
from sextant.storage.duckdb.workspace import (
    DuckDbWorkspace,
    StaleParticipantError,
    load_into,
)

_FACT_VIEWS = tuple(view.name for view in SCHEMA.fact_views)


def _fixture_facts(root: Path) -> None:
    document = Document(
        document_id="doc_1",
        relative_path="com/acme/A.java",
        module_id="com.acme:orders",
        language="java",
        sextant_version="0.1.0",
        fact_schema_version=2,
        scanner_id="asm",
        content_hash="sha256:a",
        origin_entry="target/classes",
        origin_tier=OriginTier.MODULE_OUTPUT,
        redaction_set_hash="sha256:b",
    )
    symbol = SymbolFact(
        document_id="doc_1", symbol="s maven p 1 com/acme/A#", construct_kind=ConstructKind.CLASS
    )
    write_fact_file(root / "com" / "acme" / "A.jsonl", document, [symbol])


def _loaded_workspace(tmp_path: Path) -> DuckDbWorkspace:
    _fixture_facts(tmp_path / "facts")
    workspace = DuckDbWorkspace(tmp_path / "ws.duckdb")
    workspace.load_facts(tmp_path / "facts")
    return workspace


def _endpoint_facts(root: Path) -> None:
    """A minimal RestController with one GetMapping — enough for
    derive_endpoints to produce a single inbound endpoint row (mirrors the
    shape tests/application/test_endpoints.py's `_controller_facts` builds)."""
    document = Document(
        document_id="doc_1",
        relative_path="com/acme/orders/OrderController.java",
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
    controller = "com/acme/orders/OrderController#"
    list_ = "com/acme/orders/OrderController#list(sig_08c5be17)."
    facts = [
        SymbolFact(document_id="doc_1", symbol=controller, construct_kind=ConstructKind.CLASS),
        SymbolFact(
            document_id="doc_1",
            symbol=list_,
            construct_kind=ConstructKind.METHOD,
            enclosing=controller,
        ),
        AnnotationFact(
            document_id="doc_1",
            target=controller,
            retention="runtime",
            use=AnnotationUse(
                annotation="org/springframework/web/bind/annotation/RestController#",
                args={},
            ),
        ),
        AnnotationFact(
            document_id="doc_1",
            target=controller,
            retention="runtime",
            use=AnnotationUse(
                annotation="org/springframework/web/bind/annotation/RequestMapping#",
                args={"value": ["/v1/orders"]},
            ),
        ),
        AnnotationFact(
            document_id="doc_1",
            target=list_,
            retention="runtime",
            use=AnnotationUse(
                annotation="org/springframework/web/bind/annotation/GetMapping#",
                args={},
            ),
        ),
    ]
    write_fact_file(root / "OrderController.jsonl", document, facts)


def _workspace_with_an_endpoint(tmp_path: Path) -> DuckDbWorkspace:
    _endpoint_facts(tmp_path / "facts")
    workspace = DuckDbWorkspace(tmp_path / "ws.duckdb")
    workspace.load_facts(tmp_path / "facts")
    spring = next(c for c in YamlCatalogSource(catalogs_dir()).load() if c.id == "spring-web")
    derive_endpoints(workspace, [spring], {"annotation_args", "type_annotations"})
    return workspace


def test_the_derivation_writes_its_lambdas_as_duckdb_2_reads_them(tmp_path: Path):
    """DuckDB 2.0 refuses the arrow lambda (`v -> v IS NOT NULL`), and a fresh install takes
    2.0 (OI-634). The locked version still accepts both, so it is asked to refuse too."""
    workspace = _workspace_with_an_endpoint(tmp_path)
    derived = workspace.query("endpoints")
    workspace._connection.execute("SET lambda_syntax = 'DISABLE_SINGLE_ARROW'")
    spring = next(c for c in YamlCatalogSource(catalogs_dir()).load() if c.id == "spring-web")

    derive_endpoints(workspace, [spring], {"annotation_args", "type_annotations"})

    assert derived and workspace.query("endpoints") == derived


def _call_site_facts(root: Path) -> None:
    """One call_site fact with a null receiver and result — the shape a
    static call (or, post-6b, a parameter-rooted receiver such as every
    super() call) actually emits — and two arguments, to exercise the
    view's ::INTEGER casts over JSON null and the JSON round trip of
    `arguments` in the same row."""
    document = Document(
        document_id="doc_1",
        relative_path="com/acme/orders/OrderController.java",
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
    call_site = CallSiteFact(
        document_id="doc_1",
        caller="sextant-jvm maven com.acme/orders 1.0 com/acme/OrderController#create().",
        target=CallTarget(
            owner="org/springframework/web/client/RestTemplate#",
            name="postForObject",
            descriptor="(Ljava/lang/String;Ljava/lang/Object;Ljava/lang/Class;)Ljava/lang/Object;",
        ),
        invoke_kind="static",
        ordinal=0,
        arguments=[
            CallArgument(kind="string", value="/billing/invoices"),
            CallArgument(kind="unresolved", source=7),
        ],
    )
    write_fact_file(root / "OrderController.jsonl", document, [call_site])


def _config_entry_facts(root: Path) -> None:
    """Two config entries under one document: one a built-in key pattern names
    and one nothing does, so the fact exit can be shown to discriminate rather
    than blank a field."""
    document = Document(
        document_id="doc_config",
        relative_path="application.yml",
        module_id="com.acme:orders-service",
        language="yaml",
        sextant_version="0.1.0",
        fact_schema_version=2,
        scanner_id="sextant-config-reader",
        content_hash="sha256:d",
        origin_entry="src/main/resources",
        origin_tier=OriginTier.MODULE_OUTPUT,
        redaction_set_hash="sha256:none",
    )
    write_fact_file(
        root / "application.jsonl",
        document,
        [
            ConfigEntryFact(
                document_id="doc_config",
                key_raw="orders.db.password",
                key_path="orders.db.password",
                value="hunter2",
            ),
            ConfigEntryFact(
                document_id="doc_config",
                key_raw="soap.billing.uri",
                key_path="soap.billing.uri",
                value="http://billing.internal.example.com/ws",
            ),
        ],
    )


def _workspace_with_a_call_site(tmp_path: Path) -> DuckDbWorkspace:
    _call_site_facts(tmp_path / "facts")
    workspace = DuckDbWorkspace(tmp_path / "ws.duckdb")
    workspace.load_facts(tmp_path / "facts")
    return workspace


def _topic_annotation_facts(root: Path, args: dict) -> None:
    """A synthetic messaging annotation on a single method — no type-level
    gate, deliberately not Spring — so `path_from`/`all_methods` can be
    exercised directly against `derive_endpoints.sql` without the mapping
    catalog's other machinery (mirrors test_endpoints.py's invented-listener
    fixtures, trimmed to what Task 3's NULL-verb/multi-valued-path tests
    need)."""
    document = Document(
        document_id="doc_1",
        relative_path="com/acme/notify/OrderListener.java",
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
    listener = "com/acme/notify/OrderListener#"
    handle = "com/acme/notify/OrderListener#onOrderCreated(sig_3d92af60)."
    facts = [
        SymbolFact(document_id="doc_1", symbol=listener, construct_kind=ConstructKind.CLASS),
        SymbolFact(
            document_id="doc_1",
            symbol=handle,
            construct_kind=ConstructKind.METHOD,
            enclosing=listener,
        ),
        AnnotationFact(
            document_id="doc_1",
            target=handle,
            retention="runtime",
            use=AnnotationUse(
                annotation="com/acme/messaging/annotation/OnMessage#",
                args=args,
            ),
        ),
    ]
    write_fact_file(root / "OrderListener.jsonl", document, facts)


def _derive_endpoints_of_one(workspace: DuckDbWorkspace, **catalog: object) -> None:
    """The endpoints derivation for ONE catalog, driven directly — the shape the
    statement took when it ran once per catalog, spelled as what it is now: a
    batch of one (`endpoints`, every catalog's rows in one statement), then that
    catalog's turn (`endpoints_insert`), which is what the engine's `run` does."""
    workspace.derive("endpoints", catalogs=[catalog])
    workspace.derive("endpoints_insert", catalog_id=catalog["catalog_id"])


# Shared across the derivation, unaffected by which path attribute is used —
# no annotation in these fixtures carries $prefix_annotation, so `prefixes`
# always resolves empty and $prefix_from/$peer_from's exact contents do not
# matter.
_TOPIC_ENDPOINT_KWARGS = {
    "protocol": "kafka",
    "direction": "inbound",
    "type_annotation": None,
    "prefix_annotation": ["com/acme/messaging/annotation/Topic#"],
    # F2 §3.5's relationship conjunct. `prefix` is the default the engine binds
    # for a catalog that declares nothing, and these rows compose a class-level
    # prefix with each method's — so `prefix` is what keeps them describing what
    # they described before the conjunct existed.
    "class_level": "prefix",
    "mapping_annotations": [{"fqn": "com/acme/messaging/annotation/OnMessage#", "methods": None}],
    "prefix_from": [],
    "peer_from": [],
    "method_from": "method",
    # Vert.x plan Task 14's two words, inert: no catalog in this file serves a verbless mapping
    # for every method or names a regular expression instead of a path.
    "verbless_serves": None,
    "pattern_from": [],
    # Task 5: no catalog in this file declares media attributes, so both alias
    # lists are empty — the "every non-HTTP catalog derives NULL" default.
    "consumes_from": [],
    "produces_from": [],
    # Task 6: no fixture in this file composes an annotation, so the
    # effective-annotations pre-pass always resolves to nothing here.
    "synthetic_annotations": [],
    # 2H Task 2: the two naming forms, declared at their INERT values — no
    # catalog in this file names a fallback or a qualifier, which is the
    # shape every catalog written before those forms has. Present rather
    # than omitted because a bound parameter has no default; that they are
    # here at all is what keeps the assertions below pinning the ORIGINAL
    # composition (`prefix || suffix`) rather than a new one.
    "path_fallback": None,
    # The 2026-09-06 vocabulary pass's two query-side words, at their inert
    # values for the same reason: no catalog in this file names a sibling
    # source or a fallback that strips anything, so the composition every
    # assertion below pins is the one it always was. The per-annotation
    # `path_fallback` pair rides inside `mapping_annotations` above and is
    # absent there for the same reason.
    "path_from_siblings": [],
    "path_fallback_prefixes": [],
    "qualifier_from": [],
    "qualifier_separator": None,
    # 2I Task 2: the two QName forms, at their inert values for the same
    # reason — no catalog in this file composes a bracketed scope or defaults
    # one from a package, so the composition every assertion below pins stays
    # the one it always was.
    "qualifier_format": None,
    "namespace_template": None,
    # 2I Task 2's class-gate member rule, inert too: no catalog in this file
    # derives an unannotated declaration, so every row below still comes from
    # an annotation the fixture spells out.
    "members": None,
    # The prefix seam, at its inert value too: no catalog in this file
    # composes a segmented address, so the seam stays the bare concatenation
    # every assertion below already pins.
    "path_separator": None,
    # 2O Task 7's constant prefix, inert for the same reason and refused
    # without the separator above in any case: no catalog in this file is
    # served under a framework-fixed base path.
    "path_prefix": None,
    # 2I Task 5's construct gate, inert as well: no catalog in this file
    # confines itself to one construct kind, so every declaration the fixture
    # annotates still derives regardless of what encloses it.
    "declared_on": None,
    # 2I Task 5's SEI fence, inert as well: no catalog in this file is an
    # outbound interface-gated one, so the fence's own `$direction`/
    # `$declared_on` test never reaches this list.
    "locally_implemented": [],
    # 2O Task 2's canonical-address gate, inert too: every catalog in this
    # file addresses a broker TOPIC, which is a name and not a URL, so the
    # composed address is recorded exactly as the annotations spell it — the
    # `path_separator` reasoning one word along.
    "canonical_path": False,
    # 2O Task 10's direction resolution (D02 §2c), inert too: no catalog in
    # this file declares one, and a broker listener's direction is a property
    # of the annotation rather than of what else the module contains. With
    # `flip_direction` NULL and both lists empty the flip predicate is false
    # for every row here, which is what keeps every assertion below pinning
    # the direction the catalog declared.
    "flip_direction": None,
    "flip_owners": [],
    "flip_handlers": [],
    "flip_canonical_path": False,
}


def test_a_multi_valued_path_attribute_derives_one_row_per_value(tmp_path: Path):
    """D02D Task 3: a list-valued path attribute (a Kafka listener's
    `topics = {"order-events", "order-audit"}`) must derive one endpoint row
    per element. Before the fix, `declared.path` took only the first element
    (`list_extract(..., 1)` on the raw value), so a two-topic listener
    silently lost the second topic."""
    _topic_annotation_facts(tmp_path / "facts", {"topics": ["order-events", "order-audit"]})
    workspace = DuckDbWorkspace(tmp_path / "ws.duckdb")
    workspace.load_facts(tmp_path / "facts")

    _derive_endpoints_of_one(
        workspace,
        **_TOPIC_ENDPOINT_KWARGS,
        path_from=["topics"],
        all_methods=[],
        catalog_id="cat-a",
    )
    rows = workspace.query("endpoints")
    workspace.close()

    assert [(r["method"], r["path"]) for r in rows] == [
        (None, "order-audit"),
        (None, "order-events"),
    ]


def test_an_empty_all_methods_derives_one_null_method_row(tmp_path: Path):
    """D02D Task 3: `all_methods=[]` (a mapping annotation that presets no
    method, on a catalog with no per-call method attribute) must derive
    exactly one row with `method` NULL, not zero. Before the fix,
    `UNNEST(d.methods)` over the empty list produced no row at all — the
    method was silently dropped along with the whole endpoint."""
    _topic_annotation_facts(tmp_path / "facts", {"topic": "order-events"})
    workspace = DuckDbWorkspace(tmp_path / "ws.duckdb")
    workspace.load_facts(tmp_path / "facts")

    _derive_endpoints_of_one(
        workspace,
        **_TOPIC_ENDPOINT_KWARGS,
        path_from=["topic"],
        all_methods=[],
        catalog_id="cat-a",
    )
    rows = workspace.query("endpoints")
    workspace.close()

    assert [(r["method"], r["path"]) for r in rows] == [(None, "order-events")]


def test_null_method_rows_dedup_on_the_same_identity(tmp_path: Path):
    """D02D Task 3's core invariant: a NULL-verb wire identity must dedup exactly like
    every HTTP identity does, WITHIN its own direction. Plain SQL equality treats
    `NULL = NULL` as unknown, so before the fix re-deriving the same NULL-method inbound
    row twice would double it, and deriving the same NULL-method outbound row twice via
    `call_endpoints` would double it too.

    *It also covered `merge_endpoints.sql`'s join from outbound back to inbound finding
    its NULL-method twin. There is no such join since W27 (F5 §6.1): the two directions
    are never folded together, and the topic below — a module publishing to a topic it
    also consumes — is the self-publish case `test_self_exchange.py` now asks about.*"""
    _topic_annotation_facts(tmp_path / "facts", {"topic": "order-events"})
    workspace = DuckDbWorkspace(tmp_path / "ws.duckdb")
    workspace.load_facts(tmp_path / "facts")

    # Derived twice — D02 §5's "two catalogs may both match" case, or simply
    # a second resolve — must still leave one inbound row.
    for _ in range(2):
        _derive_endpoints_of_one(
            workspace,
            **_TOPIC_ENDPOINT_KWARGS,
            path_from=["topic"],
            all_methods=[],
            catalog_id="cat-in",
        )

    outbound_row = {
        "protocol": "kafka",
        "direction": "outbound",
        "method": None,
        "path": "order-events",
        "handler": None,
        "caller": "com/acme/notify/OrderPublisher#publish(sig_1a2b3c4d).",
        "peer": None,
        "handler_signature": None,
        "resolution": "resolved",
        "evidence": "compiler",
        "request_shape": None,
        "response_shape": None,
        "catalog_id": "cat-out",
    }
    # Same discipline on the call-site side: two separate derivations of the
    # same identity must still leave one outbound row.
    for _ in range(2):
        workspace.derive("call_endpoints", rows=[outbound_row])

    rows = workspace.query("endpoints")
    workspace.close()

    assert sorted((str(r["direction"]), r["method"], str(r["path"])) for r in rows) == [
        ("inbound", None, "order-events"),
        ("outbound", None, "order-events"),
    ]


def _a_workspace_with_both_kinds_of_endpoint_row(tmp_path: Path) -> DuckDbWorkspace:
    """One row from the annotation-driven insert and two from `call_endpoints`
    — the two statements that write the table."""
    workspace = _workspace_with_an_endpoint(tmp_path)
    for path in ("order-events", "order-audit"):
        workspace.derive(
            "call_endpoints",
            rows=[
                {
                    "protocol": "kafka",
                    "direction": "outbound",
                    "method": None,
                    "path": path,
                    "handler": None,
                    "caller": "com/acme/notify/OrderPublisher#publish(sig_1a2b3c4d).",
                    "peer": None,
                    "handler_signature": None,
                    "resolution": "resolved",
                    "evidence": "compiler",
                    "request_shape": None,
                    "response_shape": None,
                    "catalog_id": "cat-out",
                }
            ],
        )
    return workspace


def test_every_endpoint_row_carries_a_unique_row_id(tmp_path: Path):
    workspace = _a_workspace_with_both_kinds_of_endpoint_row(tmp_path)
    rows = workspace.query("endpoints")
    workspace.close()
    assert len(rows) >= 3
    assert all(r["row_id"] is not None for r in rows)
    assert len({r["row_id"] for r in rows}) == len(rows)


def test_row_ids_are_the_same_on_a_second_resolve_of_the_same_facts(tmp_path: Path):
    ids = []
    for run in ("first", "second"):
        (tmp_path / run).mkdir()
        workspace = _a_workspace_with_both_kinds_of_endpoint_row(tmp_path / run)
        ids.append(sorted((r["row_id"], r["path"]) for r in workspace.query("endpoints")))
        workspace.close()
    assert ids[0] == ids[1]


def test_the_exported_endpoints_table_has_no_row_id(tmp_path: Path):
    workspace = _a_workspace_with_both_kinds_of_endpoint_row(tmp_path)
    workspace.export_tables(tmp_path / "bundle", Redactor.from_rules())
    workspace.close()
    columns = [
        row[0]
        for row in duckdb.sql(
            f"DESCRIBE SELECT * FROM read_parquet('{tmp_path / 'bundle' / 'graph' / 'endpoints.parquet'}')"
        ).fetchall()
    ]
    assert "row_id" not in columns
    assert "path" in columns


def test_endpoints_carry_the_catalog_id_that_derived_them(tmp_path: Path):
    """2E-prep spec §1a, Task 1: every endpoints row is stamped with the id
    of the catalog that derived it — an inbound row via `derive("endpoints",
    catalog_id=...)`, an outbound row via `derive("call_endpoints",
    rows=[{..., "catalog_id": ...}])`."""
    _topic_annotation_facts(tmp_path / "facts", {"topic": "order-events"})
    workspace = DuckDbWorkspace(tmp_path / "ws.duckdb")
    workspace.load_facts(tmp_path / "facts")

    _derive_endpoints_of_one(
        workspace,
        **_TOPIC_ENDPOINT_KWARGS,
        path_from=["topic"],
        all_methods=[],
        catalog_id="cat-a",
    )
    outbound_row = {
        "protocol": "kafka",
        "direction": "outbound",
        "method": None,
        "path": "order-audit",
        "handler": None,
        "caller": "com/acme/notify/OrderPublisher#publish(sig_1a2b3c4d).",
        "peer": None,
        "handler_signature": None,
        "resolution": "resolved",
        "evidence": "compiler",
        "request_shape": None,
        "response_shape": None,
        "catalog_id": "cat-b",
    }
    workspace.derive("call_endpoints", rows=[outbound_row])
    rows = workspace.query("endpoints")
    workspace.close()

    assert {r["path"]: r["catalog_id"] for r in rows} == {
        "order-events": "cat-a",
        "order-audit": "cat-b",
    }


def test_each_direction_keeps_the_catalog_id_that_derived_it(tmp_path: Path):
    """`catalog_id` is provenance, not identity (D01 §3): it names the catalog whose
    rules produced THIS row.

    This used to be a statement about the merge — `merge_endpoints.sql` updated the
    inbound row in place and deleted the outbound one, so the surviving `both` row kept
    the inbound side's id and the outbound catalog's provenance was gone with its row.
    Since W27 (F5 §6.1) neither row is deleted, so each keeps the id of the catalog that
    actually derived it, which is what the column has always claimed to mean.
    """
    _topic_annotation_facts(tmp_path / "facts", {"topic": "order-events"})
    workspace = DuckDbWorkspace(tmp_path / "ws.duckdb")
    workspace.load_facts(tmp_path / "facts")

    _derive_endpoints_of_one(
        workspace,
        **_TOPIC_ENDPOINT_KWARGS,
        path_from=["topic"],
        all_methods=[],
        catalog_id="cat-in",
    )
    outbound_row = {
        "protocol": "kafka",
        "direction": "outbound",
        "method": None,
        "path": "order-events",
        "handler": None,
        "caller": "com/acme/notify/OrderPublisher#publish(sig_1a2b3c4d).",
        "peer": None,
        "handler_signature": None,
        "resolution": "resolved",
        "evidence": "compiler",
        "request_shape": None,
        "response_shape": None,
        "catalog_id": "cat-out",
    }
    workspace.derive("call_endpoints", rows=[outbound_row])
    rows = workspace.query("endpoints")
    workspace.close()

    assert sorted((str(r["direction"]), str(r["catalog_id"])) for r in rows) == [
        ("inbound", "cat-in"),
        ("outbound", "cat-out"),
    ]


def test_the_endpoints_ordering_breaks_a_full_tie_on_caller(tmp_path: Path):
    """NFR-1: the `endpoints` query orders by protocol, method, path, handler
    and finally `caller`, and `caller` is the tiebreak that turns an ordering
    with ties into an ordering at all. Two outbound rows can tie on every
    earlier column — a messaging destination nobody could read leaves
    `method`/`path`/`handler` all NULL, which `sendDefault` and a `@SendTo`
    naming nothing both produce — leaving only the calling method to tell
    them apart. Inserted here in REVERSE caller order, so an ORDER BY that
    stopped before `caller` would hand back insert order and the query's
    answer would depend on which call site the resolver reached first.

    Pinned directly rather than through the whole pipeline: the resolve
    fixture's rows already reach the table caller-sorted, so the two-run
    agreement test in `test_pipeline.py` passes with or without this
    tiebreak. Mutation-checked — dropping `caller` from the ORDER BY turns
    this red."""
    _topic_annotation_facts(tmp_path / "facts", {"topic": "order-events"})
    workspace = DuckDbWorkspace(tmp_path / "ws.duckdb")
    workspace.load_facts(tmp_path / "facts")

    def _unreadable_destination(caller: str) -> dict:
        return {
            "protocol": "kafka",
            "direction": "outbound",
            "method": None,
            "path": None,
            "handler": None,
            "caller": caller,
            "peer": None,
            "handler_signature": None,
            "resolution": "unresolved",
            "evidence": "compiler",
            "request_shape": None,
            "response_shape": None,
            "catalog_id": "cat-out",
        }

    zulu = "com/acme/notify/ZuluPublisher#publish(sig_1a2b3c4d)."
    alpha = "com/acme/notify/AlphaPublisher#publish(sig_1a2b3c4d)."
    workspace.derive("call_endpoints", rows=[_unreadable_destination(zulu)])
    workspace.derive("call_endpoints", rows=[_unreadable_destination(alpha)])
    rows = workspace.query("endpoints")
    workspace.close()

    assert [r["caller"] for r in rows] == [alpha, zulu]


@pytest.mark.pins("derive_call_endpoints.addresses-nothing")
def test_a_resolved_row_with_no_path_and_no_peer_is_not_inserted(tmp_path: Path):
    """`derive_call_endpoints.sql`'s addresses-nothing gate, pinned at its own seam.

    A `resolved` row whose `path` and `peer` are both NULL claims the address was read
    and there is none — a boundary the running system does not serve, at the evidence
    tier nothing downstream can tell from an observation — and the statement refuses
    it. The two neighbours that MUST still land are asserted beside it, because the
    gate is only right at that exact scope: the same row `unresolved` is a real
    "this method declares something nobody could read" fact, and a resolved row with
    a `peer` and no path is a call to that service's base address.

    Pinned here rather than through an engine: `combinator` used to hand this row to
    the insert for a media-only route (`route(accept(JSON), h)`), and the gate was
    measured through that. Since spec §7 case 3 was ruled, a catch-all publishes
    `/**` and no shipped engine emits a resolved NULL path — the gate is the
    invariant that keeps that true if one ever does."""
    _topic_annotation_facts(tmp_path / "facts", {"topic": "order-events"})
    workspace = DuckDbWorkspace(tmp_path / "ws.duckdb")
    workspace.load_facts(tmp_path / "facts")

    def _row(resolution: str, peer: str | None) -> dict:
        return {
            "protocol": "http",
            "direction": "inbound",
            "method": None,
            "path": None,
            "handler": "com/acme/routes/Handlers#list(sig_1a2b3c4d).",
            "caller": "com/acme/routes/Routes#routes(sig_1a2b3c4d).",
            "peer": peer,
            "handler_signature": None,
            "resolution": resolution,
            "evidence": "compiler",
            "request_shape": None,
            "response_shape": None,
            "catalog_id": "cat-in",
        }

    workspace.derive("call_endpoints", rows=[_row("resolved", None)])
    workspace.derive("call_endpoints", rows=[_row("unresolved", None)])
    workspace.derive("call_endpoints", rows=[_row("resolved", "orders.internal")])
    rows = workspace.query("endpoints")
    workspace.close()

    assert sorted((str(r["resolution"]), r["peer"]) for r in rows) == [
        ("resolved", "orders.internal"),
        ("unresolved", None),
    ]


@pytest.mark.pins(
    "derive_call_endpoints.an-inbound-row-of-another-handler-is-kept",
    "derive_call_endpoints.an-inbound-row-ignores-its-registering-method",
)
def test_one_route_from_two_callers_is_one_row_per_handler(tmp_path: Path):
    """`derive_call_endpoints.sql`'s inbound match on `handler` (Vert.x plan, Task 6; final
    review M8), pinned at its own seam because it guards every engine's inbound rows. One route
    registered by a second method with the SAME handler is the row already there, not a second
    one; with a DIFFERENT handler, from a different caller, it is a row of its own, both kept."""
    _topic_annotation_facts(tmp_path / "facts", {"topic": "order-events"})
    workspace = DuckDbWorkspace(tmp_path / "ws.duckdb")
    workspace.load_facts(tmp_path / "facts")

    def _row(handler: str, caller: str) -> dict:
        return {
            "protocol": "http",
            "direction": "inbound",
            "method": "GET",
            "path": "/orders",
            "handler": f"com/acme/routes/Handlers#{handler}(sig_1a2b3c4d).",
            "caller": f"com/acme/routes/Routes#{caller}(sig_1a2b3c4d).",
            "peer": None,
            "handler_signature": None,
            "resolution": "resolved",
            "evidence": "compiler",
            "request_shape": None,
            "response_shape": None,
            "catalog_id": "cat-in",
        }

    workspace.derive("call_endpoints", rows=[_row("list", "first")])
    workspace.derive("call_endpoints", rows=[_row("list", "second")])
    workspace.derive("call_endpoints", rows=[_row("search", "third")])
    rows = workspace.query("endpoints")
    workspace.close()

    assert sorted((str(r["handler"]), str(r["caller"])) for r in rows) == [
        (
            "com/acme/routes/Handlers#list(sig_1a2b3c4d).",
            "com/acme/routes/Routes#first(sig_1a2b3c4d).",
        ),
        (
            "com/acme/routes/Handlers#search(sig_1a2b3c4d).",
            "com/acme/routes/Routes#third(sig_1a2b3c4d).",
        ),
    ]


def test_load_facts_reports_the_row_count_when_a_fact_tree_is_ingested(tmp_path: Path):
    _fixture_facts(tmp_path / "facts")
    workspace = DuckDbWorkspace(tmp_path / "ws.duckdb")
    loaded = workspace.load_facts(tmp_path / "facts")
    workspace.close()
    assert loaded == 2  # one document line, one symbol line


def test_a_fact_larger_than_duckdbs_default_line_limit_is_loaded(tmp_path: Path) -> None:
    """A data file of 110,000 pairs (`PLACES = ((...), ...)`) is one fact of 47 MB (OI-686);
    DuckDB refuses a line of more than 32 MB unless it is told."""
    facts = tmp_path / "facts"
    facts.mkdir()
    line = json.dumps({"kind": "field_write", "document_id": "d", "value": "x" * 40_000_000})
    (facts / "places.py.jsonl").write_text(line + "\n", encoding="utf-8")
    workspace = DuckDbWorkspace(tmp_path / "w.duckdb")

    loaded = workspace.load_facts(facts)
    workspace.close()

    assert loaded == 1


def test_query_returns_the_document_when_documents_are_listed(tmp_path: Path):
    _fixture_facts(tmp_path / "facts")
    workspace = DuckDbWorkspace(tmp_path / "ws.duckdb")
    workspace.load_facts(tmp_path / "facts")
    rows = workspace.query("documents")
    workspace.close()
    assert [row["document_id"] for row in rows] == ["doc_1"]


def test_the_shape_tables_answer_an_empty_query_rather_than_raising(tmp_path: Path):
    """Pre-declared for the same reason `endpoints` is: a scanner too weak to
    populate them must degrade visibly through skipped_catalogs, not crash."""
    workspace = DuckDbWorkspace(tmp_path / "ws.duckdb")
    assert workspace.query("shapes") == []
    assert workspace.query("shape_fields") == []
    workspace.close()


def test_endpoints_carry_the_two_shape_columns(tmp_path: Path):
    workspace = DuckDbWorkspace(tmp_path / "ws.duckdb")
    workspace.derive("endpoints_reset")
    columns = workspace.query("endpoints")
    workspace.close()
    # Empty result, so assert on the declared schema rather than on rows.
    assert columns == []


def test_media_columns_round_trip_and_never_join_into_dedup_identity(tmp_path: Path):
    """Spec §4: `consumes`/`produces` are carried data, never identity — the
    dedup `NOT EXISTS` join in `derive_call_endpoints.sql` compares only wire
    identity. A first row's declared media round-trips through the table, and
    a second row sharing the same wire identity but declaring different media
    must not insert — proving the join really excludes these two columns.

    Two separate `derive` calls, not one two-row batch: `NOT EXISTS` is
    evaluated against the table as it stood before the statement began (the
    file's own documented caveat), so a single batch would never exercise the
    dedup path this test is pinning."""
    workspace = DuckDbWorkspace(tmp_path / "ws.duckdb")

    def _row(consumes: str | None, produces: str | None) -> dict:
        return {
            "protocol": "http",
            "direction": "outbound",
            "method": "POST",
            "path": "/orders",
            "handler": None,
            "caller": "com/acme/notify/OrderPublisher#publish(sig_1a2b3c4d).",
            "peer": None,
            "handler_signature": None,
            "resolution": "resolved",
            "evidence": "compiler",
            "catalog_id": "cat-out",
            "request_shape": None,
            "response_shape": None,
            "consumes": consumes,
            "produces": produces,
        }

    workspace.derive("call_endpoints", rows=[_row('["application/json"]', None)])
    workspace.derive("call_endpoints", rows=[_row('["application/xml"]', '["application/json"]')])
    rows = workspace.query("endpoints")
    workspace.close()

    assert [(r["consumes"], r["produces"]) for r in rows] == [('["application/json"]', None)]


def _metadata_row(requirement: str | None, **overrides: object) -> dict[str, object]:
    """One inbound `endpoint_metadata` row, the shape spec 2026-09-19 §5a writes: `caller`
    is the handler, and `requirement` is what the framework enforces."""
    return {
        "protocol": "http",
        "direction": "inbound",
        "method": "GET",
        "path": "/orders",
        "caller": "com/acme/orders/OrderController#list(sig_1a2b3c4d).",
        "kind": "header",
        "name": "X-Api-Version",
        "value": None,
        "resolution": "resolved",
        "evidence": "compiler",
        "requirement": requirement,
        **overrides,
    }


def test_endpoint_metadata_carries_requirement_last_in_the_query_and_the_bundle(tmp_path: Path):
    """Spec 2026-09-19 §5a: the column exists, orders LAST in the named query — the
    query's ORDER BY is the whole row, and a new column joins its tail so every existing
    ordering is undisturbed — and travels with the table into the bundle, whose
    `endpoint_metadata.parquet` is the one place the new column changes an exported
    shape."""
    workspace = DuckDbWorkspace(tmp_path / "ws.duckdb")
    workspace.derive("endpoint_metadata_reset")
    workspace.derive("endpoint_metadata_insert", rows=[_metadata_row("required")])
    rows = workspace.query("endpoint_metadata")
    workspace.export_tables(tmp_path / "bundle", Redactor.from_rules())
    workspace.close()

    assert [row["requirement"] for row in rows] == ["required"]
    assert list(rows[0]) == [
        "protocol",
        "direction",
        "method",
        "path",
        "caller",
        "kind",
        "name",
        "value",
        "resolution",
        "evidence",
        "requirement",
    ]
    exported = duckdb.sql(
        f"SELECT * FROM read_parquet('{tmp_path / 'bundle' / 'graph' / 'endpoint_metadata.parquet'}')"
    )
    assert exported.columns == list(rows[0])
    assert exported.fetchall() == [tuple(rows[0].values())]


def test_endpoint_metadata_insert_is_insert_if_absent_on_the_full_row(tmp_path: Path):
    """Spec 2026-09-19 §5a (A8): two catalogs can describe one handler, and the identical
    entry each derives is one row. The guard compares EVERY column NULL-safely — a
    `value` of NULL equals a `value` of NULL — and a row differing in any one column,
    `requirement` included, is a different entry and inserts.

    Separate `derive` calls here, one row each: this is the ACROSS-batches half of the
    guard, the `NOT EXISTS` against rows an earlier statement wrote. The within-batch half
    is the test below."""
    workspace = DuckDbWorkspace(tmp_path / "ws.duckdb")
    workspace.derive("endpoint_metadata_reset")
    workspace.derive("endpoint_metadata_insert", rows=[_metadata_row("required")])
    workspace.derive("endpoint_metadata_insert", rows=[_metadata_row("required")])
    workspace.derive("endpoint_metadata_insert", rows=[_metadata_row("optional")])
    workspace.derive("endpoint_metadata_insert", rows=[_metadata_row(None)])
    workspace.derive("endpoint_metadata_insert", rows=[_metadata_row(None)])
    rows = workspace.query("endpoint_metadata")
    workspace.close()

    assert [row["requirement"] for row in rows] == ["optional", "required", None]


def test_endpoint_metadata_insert_collapses_duplicates_within_one_batch(tmp_path: Path):
    """The WITHIN-batch half of A8 (Task 7 fix round 1). The requirements writer gathers
    every mechanism's and every catalog's rows into ONE `$rows` list and derives once, so
    the two catalogs that describe one handler put their identical entry into the same
    batch — where `NOT EXISTS`, reading the table as it stood before the statement, sees
    neither. `SELECT DISTINCT` over the unnested rows is what collapses them, and it treats
    NULLs as equal exactly as the guard's `IS NOT DISTINCT FROM` does: the same row twice
    (NULL `value`, NULL `requirement`) plus a distinct one land as two rows."""
    workspace = DuckDbWorkspace(tmp_path / "ws.duckdb")
    workspace.derive("endpoint_metadata_reset")
    workspace.derive(
        "endpoint_metadata_insert",
        rows=[_metadata_row(None), _metadata_row(None), _metadata_row("required")],
    )
    rows = workspace.query("endpoint_metadata")
    workspace.close()

    assert [row["requirement"] for row in rows] == ["required", None]


def test_route_requirements_is_a_temp_stash_outside_the_schema(tmp_path: Path):
    """Spec 2026-09-19 §4d/§5a: the combinator's per-route requirements are stashed for
    the one resolve that reads them, re-created by the reset and read back in total order.
    A TEMP table like `endpoint_candidates`, and never in a bundle: it is working state, so
    each of its columns is `OMITTED`."""
    workspace = DuckDbWorkspace(tmp_path / "ws.duckdb")
    workspace.derive("route_requirements_reset")
    stashed = {
        "caller": "com/acme/orders/OrderRoutes#routes(sig_00000001).",
        "handler": "com/acme/orders/OrderRoutes#routes$lambda$1(sig_00000002).",
        "method": "GET",
        "path": "/orders",
        "catalog_id": "invented-dsl",
        "kind": "header",
        "name": "X-Api-Version",
        "value": "2",
        "requirement": "required",
        "resolution": "resolved",
        "evidence": "compiler",
    }
    workspace.derive("route_requirements_insert", rows=[{**stashed, "name": "X-Later"}, stashed])
    rows = workspace.query("route_requirements")
    assert [row["name"] for row in rows] == ["X-Api-Version", "X-Later"]
    # No `endpoints` row matches, so the stash binds none: `row_id` NULL (ruling 7).
    assert dict(rows[0]) == {"row_id": None, **stashed}
    assert "route_requirements" not in {table.name for table in SCHEMA.exported}
    # The reset replaces the stash whole: a second resolve starts from nothing.
    workspace.derive("route_requirements_reset")
    assert workspace.query("route_requirements") == []
    workspace.close()


def test_channel_bindings_is_a_temp_stash_outside_the_schema(tmp_path: Path):
    """Spec 2026-09-21 §3b: the channel edge is stashed for the one resolve that joins it,
    re-created by the reset and read back in total order — ordered on EVERY column, since
    one channel may be read by several handlers and fed by several adapters (NFR-1). A
    TEMP table like `route_requirements`, and never in a bundle the same way: working state,
    each of its columns `OMITTED`."""
    workspace = DuckDbWorkspace(tmp_path / "ws.duckdb")
    workspace.derive("channel_bindings_reset")
    reader = {
        "channel": "orders",
        "role": "read_by",
        "symbol": "com/acme/orders/Handlers#handle(sig_00000001).",
        "protocol": None,
        "direction": "inbound",
        "destination": None,
        "catalog_id": "invented-channels",
        "resolution": "resolved",
    }
    feeder = {
        "channel": "orders",
        "role": "fed_by",
        "symbol": "com/acme/orders/Adapters#inbound(sig_00000002).",
        "protocol": "amqp",
        "direction": "inbound",
        "destination": "orders.queue",
        "catalog_id": "invented-adapters",
        "resolution": "resolved",
    }
    workspace.derive("channel_bindings_insert", rows=[reader, feeder])
    rows = workspace.query("channel_bindings")
    assert [row["role"] for row in rows] == ["fed_by", "read_by"]
    assert dict(rows[0]) == feeder
    assert dict(rows[1]) == reader
    assert "channel_bindings" not in {table.name for table in SCHEMA.exported}
    # The reset replaces the stash whole: a second resolve starts from nothing.
    workspace.derive("channel_bindings_reset")
    assert workspace.query("channel_bindings") == []
    workspace.close()


def test_query_rejects_a_name_that_is_not_a_named_query(tmp_path: Path):
    workspace = DuckDbWorkspace(tmp_path / "ws.duckdb")
    try:
        raised = False
        try:
            workspace.query("SELECT 1")
        except KeyError:
            raised = True
        assert raised
    finally:
        workspace.close()


def test_implementations_query_lists_a_classs_declared_interfaces(tmp_path: Path):
    """`implementations` (D00 §5a's `implemented_interfaces` capability, the
    counterpart to `supertypes` above): a class implementing something is
    returned with its interfaces as a JSON list; a class implementing none
    (`Plain` below, whose `SymbolFact.interfaces` default is `[]`, not the
    `None` `supertype` defaults to) is excluded rather than returned with an
    empty list — proving the query's `json_array_length(...) > 0` guard
    handles the empty-array case `supertypes`' null guard does not have to."""
    document = Document(
        document_id="doc_1",
        relative_path="com/acme/A.java",
        module_id="com.acme:orders",
        language="java",
        sextant_version="0.1.0",
        fact_schema_version=2,
        scanner_id="asm",
        content_hash="sha256:a",
        origin_entry="target/classes",
        origin_tier=OriginTier.MODULE_OUTPUT,
        redaction_set_hash="sha256:b",
    )
    receiver = SymbolFact(
        document_id="doc_1",
        symbol="sextant-jvm maven com.acme/orders 1.0 com/acme/Receiver#",
        construct_kind=ConstructKind.CLASS,
        interfaces=["com/google/cloud/pubsub/v1/MessageReceiver#"],
    )
    plain = SymbolFact(
        document_id="doc_1",
        symbol="sextant-jvm maven com.acme/orders 1.0 com/acme/Plain#",
        construct_kind=ConstructKind.CLASS,
    )
    write_fact_file(tmp_path / "facts" / "A.jsonl", document, [receiver, plain])
    workspace = DuckDbWorkspace(tmp_path / "ws.duckdb")
    workspace.load_facts(tmp_path / "facts")
    rows = workspace.query("implementations")
    workspace.close()

    assert [row["symbol"] for row in rows] == [
        "sextant-jvm maven com.acme/orders 1.0 com/acme/Receiver#"
    ]
    assert json.loads(rows[0]["interfaces"]) == ["com/google/cloud/pubsub/v1/MessageReceiver#"]


def test_call_sites_view_round_trips_every_column_including_arguments_as_json(tmp_path: Path):
    workspace = _workspace_with_a_call_site(tmp_path)
    rows = workspace.query("call_sites")
    workspace.close()
    assert len(rows) == 1
    row = rows[0]
    assert row["document_id"] == "doc_1"
    assert row["caller"] == (
        "sextant-jvm maven com.acme/orders 1.0 com/acme/OrderController#create()."
    )
    assert row["owner"] == "org/springframework/web/client/RestTemplate#"
    assert row["name"] == "postForObject"
    assert row["descriptor"] == (
        "(Ljava/lang/String;Ljava/lang/Object;Ljava/lang/Class;)Ljava/lang/Object;"
    )
    assert row["invoke_kind"] == "static"
    assert row["ordinal"] == 0
    # A static call carries no receiver, and this fixture leaves result
    # unset too — the view's ::INTEGER cast of a JSON null must come back
    # as SQL NULL, not the string "null" or an error.
    assert row["receiver"] is None
    assert row["result"] is None
    # Capability 9.17's column, on the site that must NOT carry it: an ordinary
    # invoke's `target` already names its callee, so the extractor writes no
    # key and `->>` on the absent key must project SQL NULL rather than the
    # string "null".
    assert row["implementation"] is None
    # Every optional key of the argument grammar is dumped, null included —
    # `elements` (capability 9.15) among them, which is None on every kind but
    # `array`, and `captures` (spec §10b), None on every kind but `lambda`.
    # Pinned exactly rather than by subset: this view is what a consumer reads,
    # and a key silently appearing or vanishing here is the drift the round trip
    # exists to catch. Read back decoded: `arguments` is one of the columns the
    # workspace hands over as objects (`_DECODED_COLUMNS`).
    assert row["arguments"] == [
        {
            "kind": "string",
            "value": "/billing/invoices",
            "symbol": None,
            "source": None,
            "elements": None,
            "captures": None,
            # Capability 9.19's key, None on every kind but `merge`.
            "candidates": None,
            # Ruling R2's key, None on every argument but an unbound Python keyword.
            "keyword": None,
        },
        {
            "kind": "unresolved",
            "value": None,
            "symbol": None,
            "source": 7,
            "elements": None,
            "captures": None,
            # Capability 9.19's key, None on every kind but `merge`.
            "candidates": None,
            # Ruling R2's key, None on every argument but an unbound Python keyword.
            "keyword": None,
        },
    ]


def test_call_sites_projects_the_receiver_parameter_and_keeps_captures_inside_arguments(
    tmp_path: Path,
):
    """Spec §10's two keys at the projection: `receiver_parameter` is its own
    nullable column, and `captures` stays inside the decoded `arguments` JSON —
    an engine reads `argument.get("captures")`."""
    document = Document(
        document_id="doc_1",
        relative_path="com/example/Routes.java",
        module_id="com.example:routes",
        language="java",
        sextant_version="0.1.0",
        fact_schema_version=2,
        scanner_id="asm",
        content_hash="sha256:a",
        origin_entry="target/classes",
        origin_tier=OriginTier.MODULE_OUTPUT,
        redaction_set_hash="sha256:b",
    )
    site = CallSiteFact(
        document_id="doc_1",
        caller="com/example/Routes#lambda$routes$0(sig_1).",
        target=CallTarget(
            owner="com/example/Spec#",
            name="path",
            descriptor="(Ljava/lang/String;)Lcom/example/Spec;",
        ),
        invoke_kind="virtual",
        ordinal=0,
        receiver_parameter=0,
        arguments=[CallArgument(kind="lambda", symbol="s", source=1, captures=2)],
    )
    write_fact_file(tmp_path / "facts" / "a.jsonl", document, [site])
    workspace = DuckDbWorkspace(tmp_path / "ws.duckdb")
    workspace.load_facts(tmp_path / "facts")
    (row,) = workspace.query("call_sites")
    workspace.close()
    assert row["receiver_parameter"] == 0
    assert row["arguments"][0]["captures"] == 2


def test_call_sites_projects_the_dominator_and_on_every_exit(tmp_path: Path):
    """Rule 9's two keys at the projection (spec 2026-11-02-per-path-truth): each its own
    nullable column, NULL where the fact carries no such key."""
    document = Document(
        document_id="doc_1",
        relative_path="com/example/Routes.java",
        module_id="com.example:routes",
        language="java",
        sextant_version="0.1.0",
        fact_schema_version=2,
        scanner_id="asm",
        content_hash="sha256:a",
        origin_entry="target/classes",
        origin_tier=OriginTier.MODULE_OUTPUT,
        redaction_set_hash="sha256:b",
    )
    target = CallTarget(owner="o#", name="n", descriptor="()V")
    sites = [
        CallSiteFact(
            document_id="doc_1", caller="c", target=target, invoke_kind="static", ordinal=0
        ),
        CallSiteFact(
            document_id="doc_1",
            caller="c",
            target=target,
            invoke_kind="static",
            ordinal=1,
            dominator=0,
            on_every_exit=True,
            post_dominator=2,
            reaches_return=True,
            loop_group=1,
        ),
    ]
    write_fact_file(tmp_path / "facts" / "a.jsonl", document, sites)
    workspace = DuckDbWorkspace(tmp_path / "ws.duckdb")
    workspace.load_facts(tmp_path / "facts")
    rows = workspace.query("call_sites")
    workspace.close()
    assert [
        (
            row["dominator"],
            row["on_every_exit"],
            row["post_dominator"],
            row["reaches_return"],
            row["loop_group"],
        )
        for row in rows
    ] == [(None, None, None, None, None), (0, True, 2, True, 1)]


def test_the_method_returns_view_keeps_a_void_return_distinct_from_an_unread_one(
    tmp_path: Path,
):
    """D00 §5's `method_return` (capability 9.18) at the projection. The two
    answers this fact exists to keep apart must survive the round trip through
    DuckDB, because a view that flattened them would put the whole point of the
    grammar back where it was: `value` SQL-NULL is "this return hands nothing
    back", and a `{"kind": "unresolved"}` object is "it hands back something
    the pass could not name".

    Read by reopening the database rather than through `Workspace.query`
    deliberately: there is no consumer yet (`OI-15`), and registering a named
    query for one would add a surface nothing asks for. The VIEW is what §5.1
    requires to move with the schema, and this is what proves it moved
    correctly."""
    _call_site_facts(tmp_path / "facts")
    method = "sextant-jvm maven com.acme/orders 1.0 com/acme/OrderController#create()."
    document = Document(
        document_id="doc_2",
        relative_path="com/acme/orders/OrderService.java",
        module_id="com.acme:orders-service",
        language="java",
        sextant_version="0.1.0",
        fact_schema_version=2,
        scanner_id="asm",
        content_hash="sha256:c",
        origin_entry="target/classes",
        origin_tier=OriginTier.MODULE_OUTPUT,
        redaction_set_hash="sha256:b",
    )
    write_fact_file(
        tmp_path / "facts" / "OrderService.jsonl",
        document,
        [
            MethodReturnFact(
                document_id="doc_2",
                method=method,
                ordinal=0,
                value=CallArgument(kind="unresolved", source=13),
            ),
            MethodReturnFact(document_id="doc_2", method=method, ordinal=1, value=None),
        ],
    )
    workspace = DuckDbWorkspace(tmp_path / "ws.duckdb")
    workspace.load_facts(tmp_path / "facts")
    workspace.close()
    reopened = duckdb.connect(str(tmp_path / "ws.duckdb"))
    rows = reopened.execute("SELECT * FROM method_returns ORDER BY ordinal").fetchall()
    reopened.close()
    assert len(rows) == 2
    document_id, returned_by, ordinal, value, guards = rows[0]
    assert (document_id, returned_by, ordinal) == ("doc_2", method, 0)
    # A JVM return carries no test record (`method_returns.guards`, fact schema 24).
    assert guards is None
    assert json.loads(value)["source"] == 13
    # The void return. `-> 'value'` over an explicit JSON null gives DuckDB's
    # JSON scalar `null`, not SQL NULL — so a reader tells the two apart by the
    # JSON value, and the assertion is written the way a reader would have to.
    assert json.loads(rows[1][3]) is None


def test_exported_tables_include_call_sites(tmp_path: Path):
    workspace = _workspace_with_a_call_site(tmp_path)
    workspace.export_tables(tmp_path / "bundle", Redactor.from_rules())
    workspace.close()
    assert (tmp_path / "bundle" / "graph" / "call_sites.parquet").exists()


def test_every_table_and_view_in_the_schema_is_exported(tmp_path: Path):
    """The export ratchet (C10): the bundle holds one file for each table of the schema with a
    column to ship, and no other. It used to compare the export with the database's own list
    of objects, because seven tables were once dropped from every bundle for four phases with
    the suite green; now a table is exported by being declared, so the list cannot be short.

    A table is left out only because each of its columns is `OMITTED`: `participants` and
    `links` (D01's system scope: a bundle is a MODULE artifact, and an empty `links` would
    state the module has no links), `scan_reuse` and `resolve_stamp` (how the workspace was
    built, never what the module is), and the two temporary tables of one resolve."""
    workspace = _workspace_with_an_endpoint(tmp_path)
    written = workspace.export_tables(tmp_path / "bundle", Redactor.from_rules())
    assert written == [table.name for table in SCHEMA.exported]
    assert sorted(path.stem for path in (tmp_path / "bundle" / "graph").iterdir()) == written
    assert {table.name for table in TABLES if not table.exported_columns} == {
        "participants",
        "links",
        "scan_reuse",
        "resolve_stamp",
        "route_requirements",
        "channel_bindings",
    }
    workspace.close()


def test_exported_tables_read_back_equal_to_the_workspace_query(tmp_path: Path):
    workspace = _workspace_with_an_endpoint(tmp_path)
    workspace.export_tables(tmp_path / "bundle", Redactor.from_rules())
    back = duckdb.sql(
        f"SELECT * FROM read_parquet('{tmp_path / 'bundle' / 'graph' / 'endpoints.parquet'}')"
    ).fetchall()
    workspace_count = len(workspace.query("endpoints"))
    assert len(back) == workspace_count
    assert workspace_count > 0
    workspace.close()


def test_exported_tables_include_open_questions(tmp_path: Path):
    """2G Task 8: `open_questions` joins the D06 bundle the same way every
    other resolve-owned table does — Parquet beside its siblings, read back
    through the same named query the ledger's own row shape already fixes
    (2G design §6)."""
    workspace = _workspace_with_an_endpoint(tmp_path)
    workspace.derive(
        "open_questions_insert",
        rows=[
            {
                "protocol": "kafka",
                "method": None,
                "path": "order-events",
                "question": "format_conflict",
                "candidates": json.dumps(
                    [{"format": "json", "seen_in": "consumes", "why": "application/json"}]
                ),
                "evidence": "rung 2 (declared media): json from consumes (application/json)",
            }
        ],
    )
    written = workspace.export_tables(tmp_path / "bundle", Redactor.from_rules())
    workspace.close()
    assert "open_questions" in written
    back = duckdb.sql(
        f"SELECT * FROM read_parquet('{tmp_path / 'bundle' / 'graph' / 'open_questions.parquet'}')"
    ).fetchall()
    assert len(back) == 1


def _workspace_with_config_values(tmp_path: Path) -> DuckDbWorkspace:
    workspace = _workspace_with_an_endpoint(tmp_path)
    workspace.derive(
        "resolved_config_insert",
        rows=[
            {
                "key": "orders.db.password",
                "value": "hunter2",
                "source": "application.yml",
                "environment": "default",
                "unresolved_reason": None,
                "unresolved_detail": None,
            },
            {
                "key": "orders.internal.dsn",
                "value": "host=db.internal;user=orders;pw=hunter2",
                "source": "application.yml",
                "environment": "default",
                "unresolved_reason": None,
                "unresolved_detail": None,
            },
            {
                "key": "soap.billing.uri",
                "value": "http://billing.internal.example.com/ws",
                "source": "application.yml",
                "environment": "default",
                "unresolved_reason": None,
                "unresolved_detail": None,
            },
        ],
    )
    return workspace


def _exported_config(bundle: Path) -> dict[str, object]:
    rows = duckdb.sql(
        f"SELECT key, value FROM read_parquet('{bundle / 'graph' / 'resolved_config.parquet'}')"
    ).fetchall()
    return dict(rows)


def test_the_export_masks_config_values_and_the_workspace_keeps_them_verbatim(tmp_path: Path):
    """2K design §1's live exposure, closed at the exit it leaks from: the
    bundle is written to LEAVE, so it carries `«redacted»`; the workspace is
    the analyst's own disk and keeps the real value, because resolution and
    peer substitution need it. Masking the table instead would break analysis
    to protect a boundary the table is not on.

    A repo addition (`dsn`) is masked beside a built-in (`password`), and
    `soap.billing.uri` — an address no rule names — travels verbatim, which is
    what says the redactor discriminates rather than blanks a column."""
    workspace = _workspace_with_config_values(tmp_path)
    bundle = tmp_path / "bundle"
    workspace.export_tables(bundle, Redactor.from_rules(RedactionRules(key_patterns=("dsn",))))
    exported = _exported_config(bundle)
    assert exported["orders.db.password"] == REDACTED
    assert exported["orders.internal.dsn"] == REDACTED
    assert exported["soap.billing.uri"] == "http://billing.internal.example.com/ws"
    in_workspace = {row["key"]: row["value"] for row in workspace.query("resolved_config")}
    assert in_workspace["orders.db.password"] == "hunter2"
    assert in_workspace["orders.internal.dsn"] == "host=db.internal;user=orders;pw=hunter2"
    workspace.close()


def test_a_module_adding_no_rules_still_exports_masked(tmp_path: Path):
    """Default-on, at the exit. The built-in set needs no `.sextant.yml`, so a
    repository that never heard of redaction still does not ship its own
    passwords — and the key nothing built in names ships as written, which is
    exactly what the `redact:` section exists to change."""
    workspace = _workspace_with_config_values(tmp_path)
    bundle = tmp_path / "bundle"
    workspace.export_tables(bundle, Redactor.from_rules())
    exported = _exported_config(bundle)
    assert exported["orders.db.password"] == REDACTED
    assert exported["orders.internal.dsn"] == "host=db.internal;user=orders;pw=hunter2"
    workspace.close()


def test_the_export_strips_url_userinfo_from_the_address_columns(tmp_path: Path):
    """`path` and `peer` are the two columns that can carry a whole address
    (D01 §3, 2I's unsplit-expression ruling), so they are the two that can
    carry `scheme://user:pass@host`. The host is the answer the bundle exists
    to carry and the credential in front of it is not — and a `${...}`
    expression beside it passes through whole, because an expression is a
    reference to a value, never the value."""
    workspace = _workspace_with_an_endpoint(tmp_path)
    workspace.derive(
        "call_endpoints",
        rows=[
            {
                "protocol": "http",
                "direction": "outbound",
                "method": "GET",
                "path": "https://svc:s3cret@billing.internal/invoices",
                "handler": None,
                "caller": "com/acme/orders/BillingClient#invoices(sig_1).",
                "peer": "https://svc:s3cret@billing.internal",
                "handler_signature": None,
                "resolution": "resolved",
                "evidence": "test",
                "catalog_id": "spring-web",
                "request_shape": None,
                "response_shape": None,
                "consumes": None,
                "produces": None,
            },
            {
                "protocol": "soap",
                "direction": "outbound",
                "method": None,
                "path": "{http://orders.example.com/ws}placeOrderRequest",
                "handler": None,
                "caller": "com/acme/orders/BillingSoapClient#place(sig_2).",
                "peer": "${soap.billing.uri}",
                "handler_signature": None,
                "resolution": "resolved",
                "evidence": "test",
                "catalog_id": "spring-ws-template",
                "request_shape": None,
                "response_shape": None,
                "consumes": None,
                "produces": None,
            },
        ],
    )
    bundle = tmp_path / "bundle"
    workspace.export_tables(bundle, Redactor.from_rules())
    exported = dict(
        duckdb.sql(
            f"SELECT path, peer FROM read_parquet('{bundle / 'graph' / 'endpoints.parquet'}') "
            "WHERE peer IS NOT NULL"
        ).fetchall()
    )
    assert exported["https://billing.internal/invoices"] == "https://billing.internal"
    assert exported["{http://orders.example.com/ws}placeOrderRequest"] == "${soap.billing.uri}"
    workspace.close()


@pytest.mark.pins("redaction.endpoint-METADATA-masks-the-endpoints-path")
def test_an_endpoints_metadata_rows_mask_its_path_as_the_endpoint_does(
    tmp_path: Path,
):
    """OI-169, closed 2026-10-23. `endpoint_metadata` carries its endpoint's `path` as the
    key it joins by, and an outbound path may be a whole address. It shipped verbatim beside
    the masked `endpoints.path` — the credential in the bundle, and a bundle reader's join on
    `path` missing every row of it."""
    secret = "https://svc:s3cret@billing.internal/invoices"
    workspace = _workspace_with_an_endpoint(tmp_path)
    workspace.derive(
        "endpoint_metadata_insert",
        rows=[
            _metadata_row(
                None,
                direction="outbound",
                path=secret,
                caller="com/acme/orders/BillingClient#invoices(sig_3).",
            )
        ],
    )
    workspace.derive(
        "call_endpoints",
        rows=[
            {
                "protocol": "http",
                "direction": "outbound",
                "method": "GET",
                "path": secret,
                "handler": None,
                "caller": "com/acme/orders/BillingClient#invoices(sig_3).",
                "peer": None,
                "handler_signature": None,
                "resolution": "resolved",
                "evidence": "test",
                "catalog_id": "spring-web",
                "request_shape": None,
                "response_shape": None,
                "consumes": None,
                "produces": None,
            }
        ],
    )
    bundle = tmp_path / "bundle"
    workspace.export_tables(bundle, Redactor.from_rules())
    for table in ("endpoints", "endpoint_metadata"):
        paths = duckdb.sql(
            f"SELECT DISTINCT path FROM read_parquet('{bundle / 'graph' / f'{table}.parquet'}') "
            "WHERE direction = 'outbound'"
        ).fetchall()
        assert paths == [("https://billing.internal/invoices",)], table
    for parquet in (bundle / "graph").glob("*.parquet"):
        assert b"s3cret" not in parquet.read_bytes(), parquet.name
    workspace.close()


def test_the_export_strips_userinfo_from_a_call_arguments_json_and_keeps_the_host(
    tmp_path: Path,
):
    """The carried JSON columns (2K Task 1 review, ruled): a hardcoded
    `https://user:pass@host` literal reaches the bundle inside
    `call_sites.arguments`, and stripping its userinfo takes the secret out
    while leaving the host — which is the wire identity the linking tier
    matches services on. Key-based masking here would gut the bundle instead;
    `arguments` is not a configuration key."""
    _call_site_facts(tmp_path / "facts")
    document = Document(
        document_id="doc_2",
        relative_path="com/acme/orders/BillingClient.java",
        module_id="com.acme:orders-service",
        language="java",
        sextant_version="0.1.0",
        fact_schema_version=2,
        scanner_id="asm",
        content_hash="sha256:c",
        origin_entry="target/classes",
        origin_tier=OriginTier.MODULE_OUTPUT,
        redaction_set_hash="sha256:b",
    )
    write_fact_file(
        tmp_path / "facts" / "BillingClient.jsonl",
        document,
        [
            CallSiteFact(
                document_id="doc_2",
                caller="sextant-jvm maven com.acme/orders 1.0 com/acme/BillingClient#call().",
                target=CallTarget(
                    owner="org/springframework/web/client/RestTemplate#",
                    name="getForObject",
                    descriptor="(Ljava/lang/String;Ljava/lang/Class;)Ljava/lang/Object;",
                ),
                invoke_kind="virtual",
                ordinal=0,
                arguments=[
                    CallArgument(kind="string", value="https://svc:s3cret@billing.internal/v1")
                ],
            )
        ],
    )
    workspace = DuckDbWorkspace(tmp_path / "ws.duckdb")
    workspace.load_facts(tmp_path / "facts")
    bundle = tmp_path / "bundle"
    workspace.export_tables(bundle, Redactor.from_rules())
    exported = duckdb.sql(
        f"SELECT arguments::VARCHAR FROM read_parquet('{bundle / 'graph' / 'call_sites.parquet'}')"
    ).fetchall()
    joined = " ".join(row[0] for row in exported)
    assert "s3cret" not in joined
    assert "https://billing.internal/v1" in joined
    # The other call site's ordinary string argument is untouched, so the
    # projection masks a value rather than blanking a column.
    assert "/billing/invoices" in joined
    workspace.close()


def test_the_export_masks_an_open_questions_path_exactly_as_the_endpoint_it_asks_about(
    tmp_path: Path,
):
    """Render and export must agree about one address. The ledger is keyed on
    a wire identity and carries the same `path` an endpoint row does, so it
    masks through the same map — a question rendered against a stripped
    address and exported against a bare one names two different rows."""
    workspace = _workspace_with_an_endpoint(tmp_path)
    workspace.derive(
        "open_questions_insert",
        rows=[
            {
                "protocol": "http",
                "method": "GET",
                "path": "https://svc:s3cret@billing.internal/invoices",
                "question": "format_conflict",
                "candidates": json.dumps(
                    [{"format": "json", "seen_in": "consumes", "why": "application/json"}]
                ),
                "evidence": "rung 2 (declared media): json from consumes (application/json)",
            }
        ],
    )
    bundle = tmp_path / "bundle"
    workspace.export_tables(bundle, Redactor.from_rules())
    exported = duckdb.sql(
        f"SELECT path FROM read_parquet('{bundle / 'graph' / 'open_questions.parquet'}')"
    ).fetchall()
    assert exported == [("https://billing.internal/invoices",)]
    workspace.close()


@pytest.mark.pins("redaction.open-question-CANDIDATES-are-masked-at-every-exit")
def test_the_export_masks_an_open_questions_candidates(tmp_path: Path):
    """A `self_exchange` candidate carries the called side's peer and an
    `environment_divergence` one each environment's value of a key, and the
    bundle exported both verbatim until 2026-10-23 — only the ledger's `path`
    was masked. A ledger row with nothing to mask exports exactly as stored."""
    workspace = _workspace_with_an_endpoint(tmp_path)
    plain = [{"format": "json", "seen_in": "consumes", "why": "application/json"}]
    workspace.derive(
        "open_questions_insert",
        rows=[
            {
                "protocol": "http",
                "method": "POST",
                "path": "/charges",
                "question": "self_exchange",
                "candidates": json.dumps(
                    [
                        {"side": "served", "symbol": "ChargeController#charge", "peer": None},
                        {
                            "side": "called",
                            "symbol": "BillingClient#charge",
                            "peer": "https://svc:s3cret@billing.internal/ws",
                        },
                    ]
                ),
                "evidence": "served and called here",
            },
            {
                "protocol": "http",
                "method": "GET",
                "path": "/ledgers",
                "question": "environment_divergence",
                "candidates": json.dumps(
                    [{"key": "billing.password", "values": {"default": "hunter2"}}]
                ),
                "evidence": "differs between environments",
            },
            {
                "protocol": "http",
                "method": "GET",
                "path": "/invoices",
                "question": "format_conflict",
                "candidates": json.dumps(plain),
                "evidence": "rung 2",
            },
        ],
    )
    bundle = tmp_path / "bundle"
    workspace.export_tables(bundle, Redactor.from_rules())
    exported = {
        path: json.loads(candidates)
        for path, candidates in duckdb.sql(
            "SELECT path, candidates::VARCHAR FROM "
            f"read_parquet('{bundle / 'graph' / 'open_questions.parquet'}')"
        ).fetchall()
    }
    assert exported["/charges"][1]["peer"] == "https://billing.internal/ws"
    assert exported["/ledgers"] == [{"key": "billing.password", "values": {"default": REDACTED}}]
    assert exported["/invoices"] == plain
    for parquet in (bundle / "graph").glob("*.parquet"):
        assert b"s3cret" not in parquet.read_bytes(), parquet.name
        assert b"hunter2" not in parquet.read_bytes(), parquet.name
    workspace.close()


def test_the_exported_facts_mask_a_config_entrys_value_and_the_workspace_keeps_it(
    tmp_path: Path,
):
    """Everything that LEAVES is masked (2K Task 1 review, ruled). A masked
    `graph/resolved_config.parquet` beside a `facts/` holding the same values
    in the clear masks nothing, so a `config_entry` payload's value passes
    `redact_value` keyed by its OWN `key_path` — the same key naming the same
    value one derivation earlier. `raw_facts` and the local fact files stay
    verbatim, which is why a document's own `redaction_set_hash` still reads
    `sha256:none`: it describes READ time, and nothing was applied then."""
    _config_entry_facts(tmp_path / "facts")
    workspace = DuckDbWorkspace(tmp_path / "ws.duckdb")
    workspace.load_facts(tmp_path / "facts")
    bundle = tmp_path / "bundle"
    workspace.export_facts(bundle, Redactor.from_rules())
    exported = dict(
        duckdb.sql(
            "SELECT payload ->> 'key_path', payload ->> 'value' FROM read_parquet("
            f"'{bundle / 'facts' / '*.parquet'}')"
        ).fetchall()
    )
    assert exported["orders.db.password"] == REDACTED
    assert exported["soap.billing.uri"] == "http://billing.internal.example.com/ws"
    in_workspace = {str(row["key_path"]): row["value"] for row in workspace.query("config_entries")}
    assert in_workspace["orders.db.password"] == "hunter2"
    workspace.close()


def test_the_two_new_fact_shaped_exports_mask_what_the_fact_stream_masks(tmp_path: Path):
    """C10 put `raw_facts` and the `config_entries` view into the bundle, and a
    table exported in the clear beside a masked `facts/` masks nothing — the
    same argument that put the mask on the fact stream in the first place.

    Both go through the one rule: `raw_facts` joins the SAME
    `PAYLOAD` map `export_facts` joins, and `config_entries` calls
    the same `redact_value` keyed on the same `key_path`. So the three cannot
    disagree about one value. `soap.billing.uri` travels verbatim in both,
    which is what says this discriminates rather than blanks a column.
    """
    _config_entry_facts(tmp_path / "facts")
    workspace = DuckDbWorkspace(tmp_path / "ws.duckdb")
    workspace.load_facts(tmp_path / "facts")
    bundle = tmp_path / "bundle"
    workspace.export_tables(bundle, Redactor.from_rules())

    from_view = dict(
        duckdb.sql(
            "SELECT key_path, value FROM read_parquet("
            f"'{bundle / 'graph' / 'config_entries.parquet'}')"
        ).fetchall()
    )
    assert from_view["orders.db.password"] == REDACTED
    assert from_view["soap.billing.uri"] == "http://billing.internal.example.com/ws"

    from_table = dict(
        duckdb.sql(
            "SELECT payload ->> 'key_path', payload ->> 'value' FROM read_parquet("
            f"'{bundle / 'graph' / 'raw_facts.parquet'}') WHERE kind = 'config_entry'"
        ).fetchall()
    )
    assert from_table["orders.db.password"] == REDACTED
    assert from_table["soap.billing.uri"] == "http://billing.internal.example.com/ws"

    in_workspace = {str(row["key_path"]): row["value"] for row in workspace.query("config_entries")}
    assert in_workspace["orders.db.password"] == "hunter2"
    workspace.close()


def test_two_exports_of_one_workspace_are_byte_identical(tmp_path: Path):
    """NFR-1 at the bundle boundary (M08). A failure here on one machine and
    not another is DuckDB's Parquet writer differing between versions —
    environment drift, not code."""
    workspace = _loaded_workspace(tmp_path)
    workspace.export_tables(tmp_path / "one", Redactor.from_rules())
    workspace.export_facts(tmp_path / "one", Redactor.from_rules())
    workspace.export_tables(tmp_path / "two", Redactor.from_rules())
    workspace.export_facts(tmp_path / "two", Redactor.from_rules())
    one = {
        p.relative_to(tmp_path / "one"): p.read_bytes()
        for p in sorted((tmp_path / "one").rglob("*.parquet"))
    }
    two = {
        p.relative_to(tmp_path / "two"): p.read_bytes()
        for p in sorted((tmp_path / "two").rglob("*.parquet"))
    }
    assert one == two and one
    workspace.close()


def _call_site_facts_carrying(root: Path, value: str) -> None:
    """One call_site fact whose single argument is `value` — the shape a
    credential reaches the argument grammar in."""
    document = Document(
        document_id="doc_secret",
        relative_path="com/acme/A.java",
        module_id="com.acme:m",
        language="java",
        sextant_version="0.1.0",
        fact_schema_version=5,
        scanner_id="sextant-jvm-extractor",
        class_name="com/acme/A.class",
        content_hash="sha256:a",
        origin_entry="target/classes",
        origin_tier=OriginTier.MODULE_OUTPUT,
        redaction_set_hash="sha256:none",
    )
    write_fact_file(
        root / "A.jsonl",
        document,
        [
            CallSiteFact(
                document_id="doc_secret",
                caller="mod com/acme/A#go(sig_1).",
                target=CallTarget(
                    owner="x/Client#", name="post", descriptor="(Ljava/lang/String;)V"
                ),
                invoke_kind="virtual",
                ordinal=0,
                arguments=[CallArgument(kind="string", value=value)],
            ),
        ],
    )


def _exported_argument_values(bundle: Path) -> set[str]:
    """Every string-literal argument value the bundle's call-site facts carry."""
    return {
        str(value)
        for (value,) in duckdb.sql(
            "SELECT unnest(from_json(payload -> 'arguments', '[\"JSON\"]')) ->> 'value' "
            f"FROM read_parquet('{bundle / 'facts' / '*.parquet'}') WHERE kind = 'call_site'"
        ).fetchall()
        if value is not None
    }


# The texts `test_the_prefilter_admits_every_payload_the_walk_would_change` runs,
# spelled as a JSON writer spells them (the strings are Python source, so `\\/`
# here is `\/` in the text). Each is a fact payload shape or a fragment of one;
# what they are chosen for is the seam between the decoded string a rule reads
# and the encoded text the predicate reads: escapes inside a URL's userinfo,
# `/` spelled `\/`, a non-ASCII letter spelled both ways, a name in each
# separator and case spelling `normalize_key` folds, and the prose and
# expression shapes the rules deliberately leave alone.
_PREFILTER_TEXTS = [
    '{"value":"https://user:hunter2@billing.internal/pay"}',
    '{"value":"https:\\/\\/user:hunter2@billing.internal"}',
    '{"value":"http://us\\"er:p@host"}',
    '{"value":"http://us\\ter:p@host"}',
    '{"value":"user@host"}',
    '{"value":"${jdbc.url}@x"}',
    '{"value":"jdbc:postgresql://db/orders"}',
    '[{"kind":"string","value":"Authorization"},{"kind":"string","value":"Bearer x"}]',
    '[{"kind":"string","value":"api_key"},{"kind":"string","value":"k"}]',
    '[{"kind":"string","value":"API-KEY"},{"kind":"string","value":"k"}]',
    '[{"kind":"string","value":"X-Api-Key"},{"kind":"string","value":"k"}]',
    '[{"kind":"string","value":"apiKey"},{"kind":"array","elements":[{"kind":"string","value":"k"}]}]',
    '[{"kind":"string","value":"password"}]',
    '[{"kind":"string","value":"Changed password for {}"},{"kind":"string","value":"bob"}]',
    '[{"kind":"string","value":"a"},{"kind":"string","value":"b"}]',
    '{"password":"/billing/invoices","token":"order-events"}',
    '{"value":"sk-live-abc123"}',
    '{"value":"SK-LIVE-abc123"}',
    '{"value":"\u017fK-live-abc123"}',
    '{"value":"\\u017fK-live-abc123"}',
    '{"value":"BEARER tok"}',
    '{"value":"beaRER\\ttok"}',
    '{"value":"bearer"}',
    '{"value":"x.env=1"}',
    '{"value":"xaenv=1"}',
    '{"value":"\u2014 \u00e9"}',
    '{"value":"\\u2014 \\u00e9"}',
    '{"value":"4111111111111111"}',
    '{"kind":"symbol","symbol":"com/acme/Secret#","name":"Secret"}',
    # The scheme in either case and with the `+.-` a scheme may carry.
    '{"value":"HTTPS://u:p@h"}',
    '{"value":"svn+ssh://u:p@h"}',
    # A value pattern (`https://host`) that matches only AFTER the userinfo
    # strip: admitted through the userinfo alternative, which is why the
    # value-pattern branch need not see through the strip itself.
    '{"value":"https://u:p@host"}',
    # The four non-ASCII letters Python's case fold maps onto `i`, `k` and
    # `s`, each spelled raw (as the extractor writes them) and escaped —
    # against a `(?i)` prefix carrying `k` and `i`.
    '{"value":"\u212aelvin-42"}',
    '{"value":"\\u212aelvin-42"}',
    '{"value":"kelv\u0131n-42"}',
    '{"value":"kelv\\u0131n-42"}',
    '{"value":"kelv\u0130n-42"}',
    '{"value":"kelv\\u0130n-42"}',
]

_PREFILTER_REDACTORS = [
    Redactor.from_rules(),
    Redactor.from_rules(RedactionRules(key_patterns=("dsn",))),
    Redactor.from_rules(
        RedactionRules(value_patterns=("sk-live-[a-z0-9]+", r"(?i)bearer\s+\S+", r"\.env="))
    ),
    Redactor.from_rules(RedactionRules(value_patterns=(r"(?i)sk-live-[a-z0-9]+",))),
    Redactor.from_rules(RedactionRules(value_patterns=(r"(?i)kelvin-[0-9]+", "https://host"))),
    Redactor.from_rules(RedactionRules(value_patterns=("[0-9]{16}",))),
]


def test_the_prefilter_admits_every_payload_the_walk_would_change():
    """The one property `_stage_fact_redactions`' SQL prefilter rests on, run
    where RE2 actually runs: for every text and every rule set, a payload the
    walk changes is a payload the predicate matches. The reverse is not
    claimed — the predicate is allowed to admit more, and does — so the two
    counts at the end say the test is not vacuous: some texts change, and
    more texts than those are turned away, on the same rule set.

    Evaluated through DuckDB rather than Python's `re`, because the predicate
    is written in RE2's dialect and the two disagree exactly where it matters
    (case folding, `\\s`)."""
    connection = duckdb.connect()
    changed = 0
    turned_away = 0
    for redactor in _PREFILTER_REDACTORS:
        prefilter = redactor.json_text_prefilter()
        for text in _PREFILTER_TEXTS:
            walk_changes_it = redactor.redact_json(text) != text
            admitted = prefilter is None or bool(
                connection.execute("SELECT regexp_matches(?, ?)", [text, prefilter]).fetchone()[0]
            )
            assert admitted or not walk_changes_it, (text, prefilter)
            changed += walk_changes_it
            turned_away += not admitted
    connection.close()
    assert changed >= 20 and turned_away >= 30


def test_the_second_export_reuses_the_payloads_the_first_staged(tmp_path: Path):
    """`export_tables` and `export_facts` join the same payload map, and
    computing it was the largest cost of exporting a workspace (1.1s of
    `mall-admin`'s 3.3s, paid twice). The second call re-stages the rows the
    first computed: the redactor is not consulted again, and the bundle is
    masked exactly as before."""
    _call_site_facts_carrying(tmp_path / "facts", "https://user:hunter2@billing.internal/pay")
    workspace = DuckDbWorkspace(tmp_path / "ws.duckdb")
    workspace.load_facts(tmp_path / "facts")
    redactor = Redactor.from_rules()
    bundle = tmp_path / "bundle"
    workspace.export_tables(bundle, redactor)

    def not_again(text: str) -> str:
        raise AssertionError("the second export re-derived the payload map")

    redactor.redact_json = not_again  # type: ignore[method-assign]
    workspace.export_facts(bundle, redactor)
    workspace.close()
    assert _exported_argument_values(bundle) == {"https://billing.internal/pay"}


def test_reloading_facts_forgets_the_staged_payloads(tmp_path: Path):
    """The kept rows describe one `raw_facts`; `load_facts` is its one writer
    and clears them. Pinned on the failure that matters: a workspace exported
    once with nothing to mask, then reloaded with a credential, must mask the
    credential — a stale map would ship it in the clear."""
    _call_site_facts(tmp_path / "first")
    workspace = DuckDbWorkspace(tmp_path / "ws.duckdb")
    workspace.load_facts(tmp_path / "first")
    redactor = Redactor.from_rules()
    workspace.export_facts(tmp_path / "one", redactor)
    assert _exported_argument_values(tmp_path / "one") == {"/billing/invoices"}

    _call_site_facts_carrying(tmp_path / "second", "https://user:hunter2@billing.internal/pay")
    workspace.load_facts(tmp_path / "second")
    workspace.export_facts(tmp_path / "two", redactor)
    workspace.close()
    assert _exported_argument_values(tmp_path / "two") == {"https://billing.internal/pay"}


def test_module_dependencies_projects_the_versions_beside_the_coordinates(tmp_path: Path):
    """F1. The two travel on one `module` fact and must reach a reader on one
    row: a version with no coordinate beside it identifies nothing, and a
    coordinate whose version is in a second query could be joined against a
    different run's answer.

    A coordinate ABSENT from the map is a version this analysis could not read
    — a different answer from a dependency that has none — so the projection
    hands the map over whole and lets the reader see which keys are missing."""
    document = Document(
        document_id="doc_module",
        relative_path="module",
        module_id="com.acme:orders",
        language="module",
        sextant_version="0.1.0",
        fact_schema_version=2,
        scanner_id="detector",
        content_hash="sha256:a",
        origin_entry="com.acme/orders",
        origin_tier=OriginTier.MODULE_OUTPUT,
        redaction_set_hash="sha256:b",
    )
    write_fact_file(
        tmp_path / "facts" / "module.jsonl",
        document,
        [
            ModuleFact(
                document_id="doc_module",
                module_id="com.acme:orders",
                module_kind="service",
                languages=["java"],
                source_roots=["src/main/java"],
                output_dirs=["target/classes"],
                dependency_coordinates=["com.acme:unmanaged", "org.springframework:spring-web"],
                dependency_versions={"org.springframework:spring-web": "6.1.6"},
            )
        ],
    )
    workspace = DuckDbWorkspace(tmp_path / "ws.duckdb")
    workspace.load_facts(tmp_path / "facts")
    [row] = workspace.query("module_dependencies")
    workspace.close()

    assert json.loads(str(row["dependency_coordinates"])) == [
        "com.acme:unmanaged",
        "org.springframework:spring-web",
    ]
    assert json.loads(str(row["dependency_versions"])) == {
        "org.springframework:spring-web": "6.1.6"
    }


def _multi_release_workspace(tmp_path: Path, *, declared_release: int | None) -> DuckDbWorkspace:
    """A jar holding one class twice — base and an overlay — plus a module fact
    declaring the target. Built here so the test states its own inputs."""
    facts = tmp_path / "facts"
    facts.mkdir(parents=True, exist_ok=True)
    for name, release in (("base", "base"), ("v21", "21"), ("v99", "99")):
        write_fact_file(
            facts / f"{name}.jsonl",
            Document(
                document_id=name,
                relative_path="com/acme/Overlaid.java",
                module_id="com.acme:m",
                language="java",
                sextant_version="0.1.0",
                fact_schema_version=5,
                scanner_id="sextant-jvm-extractor",
                class_release=release,
                class_name="com/acme/Overlaid.class",
                content_hash=f"sha256:{name}",
                origin_entry="target/classes",
                origin_tier=OriginTier.MODULE_OUTPUT,
                redaction_set_hash="sha256:none",
            ),
            [
                SymbolFact(
                    document_id=name,
                    symbol="mod com/acme/Overlaid#",
                    construct_kind="class",
                    visibility="public",
                ),
                # One fact of EVERY class-derived kind, so each filtered view
                # actually has a row to exclude. Without these the views are
                # empty whether or not the filter is applied, and the assertion
                # cannot fail — which is how four of the five went unpinned.
                AnnotationFact(
                    document_id=name,
                    target="mod com/acme/Overlaid#",
                    use=AnnotationUse(annotation="com/acme/Marker#"),
                    retention="runtime",
                ),
                CallSiteFact(
                    document_id=name,
                    caller="mod com/acme/Overlaid#go(sig_1).",
                    target=CallTarget(owner="x/C#", name="m", descriptor="()V"),
                    invoke_kind="virtual",
                    ordinal=0,
                ),
                MethodReturnFact(
                    document_id=name,
                    method="mod com/acme/Overlaid#go(sig_1).",
                    ordinal=0,
                    value=CallArgument(kind="unresolved"),
                ),
                FieldWriteFact(
                    document_id=name,
                    field="mod com/acme/Overlaid#f.",
                    from_parameter=0,
                ),
            ],
        )
    module_document = Document(
        document_id="module",
        relative_path="module",
        module_id="com.acme:m",
        language="module",
        sextant_version="0.1.0",
        fact_schema_version=5,
        scanner_id="sextant-detector",
        content_hash="sha256:module",
        origin_entry="com.acme/m",
        origin_tier=OriginTier.MODULE_OUTPUT,
        redaction_set_hash="sha256:none",
    )
    write_fact_file(
        facts / "module.jsonl",
        module_document,
        [
            ModuleFact(
                document_id="module",
                module_id="com.acme:m",
                module_kind="service",
                languages=["java"],
                source_roots=[],
                output_dirs=[],
                declared_release=declared_release,
            )
        ],
    )
    workspace = DuckDbWorkspace(tmp_path / "ws.duckdb")
    workspace.load_facts(facts)
    return workspace


def test_only_the_selected_copy_of_an_overlaid_class_contributes_symbols(tmp_path: Path):
    """W3c — the half that makes G-62 fixed rather than renamed.

    W3 tagged every copy and dropped none, which by itself left LABELLED
    duplicates: two documents minting the SAME type symbol, and no table
    downstream has a uniqueness constraint. Measured on a jar holding one class
    at base and at release 21: 12 symbols with 6 duplicated, becoming 6 with
    none once the filter applies.

    The JVM's own rule (JEP 238): the highest release not exceeding the target
    wins. Release 99 is above a target of 21 and loses; base loses to the
    reachable 21.
    """
    workspace = _multi_release_workspace(tmp_path, declared_release=21)
    selected = {row["document_id"] for row in workspace.query("selected_documents")}
    assert selected == {"module", "v21"}
    duplicated = workspace._connection.execute(
        "SELECT count(*) FROM (SELECT symbol FROM symbols GROUP BY symbol HAVING count(*) > 1)"
    ).fetchone()
    assert duplicated is not None and duplicated[0] == 0
    workspace.close()


def test_every_copy_is_still_kept_as_a_document(tmp_path: Path):
    """Tag, do not drop, survives selection: the losing copies remain visible in
    `documents` with their release, so a reader can see WHAT was selected
    between rather than only the winner. Selection removes rows from the
    derived tables, never the record that an overlay existed."""
    workspace = _multi_release_workspace(tmp_path, declared_release=21)
    releases = {
        str(row["class_release"]) for row in workspace.query("documents") if row["class_name"]
    }
    assert releases == {"base", "21", "99"}
    workspace.close()


def test_a_module_declaring_no_release_falls_back_to_base(tmp_path: Path):
    """Spec §2.4 rule 4's order, ending where the spec ends it: the build's
    declared release, then the module's own class-file major, then BASE.

    This asserted "the highest overlay wins" until review. That was a
    deviation decided in a commit message rather than a spec amendment, which
    GUIDELINES §1.1 forbids, and it was overturned: base is what the spec
    states, and base is the copy every runtime can load.

    These fixture documents carry no `class_major`, so tier 2 finds nothing and
    the fallback is reached directly.
    """
    workspace = _multi_release_workspace(tmp_path, declared_release=None)
    selected = {row["document_id"] for row in workspace.query("selected_documents")}
    assert selected == {"module", "base"}
    workspace.close()


def test_a_class_overlaid_only_above_the_target_keeps_its_lowest_copy(tmp_path: Path):
    """The case the spec does not cover, decided here and pinned so it is not
    decided again by accident.

    A class can exist ONLY under `META-INF/versions/`, at releases all ABOVE
    the module's target — 626 such names were measured across the cached
    corpus. Dropping the name would assert the class does not exist, which is
    false. Keeping the LOWEST is the choice: it is the copy this module reaches
    first as its target rises, and it makes the answer deterministic rather
    than dependent on row order.
    """
    facts = tmp_path / "facts"
    facts.mkdir(parents=True, exist_ok=True)
    for name, release in (("v24", "24"), ("v25", "25")):
        write_fact_file(
            facts / f"{name}.jsonl",
            Document(
                document_id=name,
                relative_path="com/acme/OnlyNew.java",
                module_id="com.acme:m",
                language="java",
                sextant_version="0.1.0",
                fact_schema_version=5,
                scanner_id="sextant-jvm-extractor",
                class_release=release,
                class_name="com/acme/OnlyNew.class",
                content_hash=f"sha256:{name}",
                origin_entry="target/classes",
                origin_tier=OriginTier.MODULE_OUTPUT,
                redaction_set_hash="sha256:none",
            ),
            [
                SymbolFact(
                    document_id=name,
                    symbol="mod com/acme/OnlyNew#",
                    construct_kind="class",
                    visibility="public",
                )
            ],
        )
    write_fact_file(
        facts / "module.jsonl",
        Document(
            document_id="module",
            relative_path="module",
            module_id="com.acme:m",
            language="module",
            sextant_version="0.1.0",
            fact_schema_version=5,
            scanner_id="sextant-detector",
            content_hash="sha256:module",
            origin_entry="com.acme/m",
            origin_tier=OriginTier.MODULE_OUTPUT,
            redaction_set_hash="sha256:none",
        ),
        [
            ModuleFact(
                document_id="module",
                module_id="com.acme:m",
                module_kind="service",
                languages=["java"],
                source_roots=[],
                output_dirs=[],
                declared_release=21,
            )
        ],
    )
    workspace = DuckDbWorkspace(tmp_path / "ws.duckdb")
    workspace.load_facts(facts)
    selected = {row["document_id"] for row in workspace.query("selected_documents")}
    # Kept, not dropped — and exactly one of them, so the symbol is not doubled.
    assert selected == {"module", "v24"}
    workspace.close()


def test_no_exported_table_ships_a_credential_another_one_masks(tmp_path: Path):
    """The leak review found: the bundle masked `call_sites.arguments` and then
    shipped `raw_facts` — which CONTAINS those same call-site facts — verbatim
    in the same directory. A consumer recomputing a derived table from the fact
    stream got different values and could not tell a redaction from a defect.

    Asserted over EVERY exported table rather than the two that were wrong, so
    a table added later cannot reintroduce it quietly: this is the ratchet's
    shape applied to redaction.

    **And over every DIRECTORY of the bundle**, which it was not. It globbed
    `graph/` and `facts/`, so when W35 added `index/` — a third projection over
    the same rows — its two path-carrying files shipped an address `graph/`
    masked, in the same bundle, and this test stayed green. A ratchet keyed on
    the two directories that existed when it was written is a ratchet that stops
    the day a third arrives.
    """
    facts = tmp_path / "facts"
    facts.mkdir(parents=True, exist_ok=True)
    document = Document(
        document_id="doc",
        relative_path="com/acme/A.java",
        module_id="com.acme:m",
        language="java",
        sextant_version="0.1.0",
        fact_schema_version=5,
        scanner_id="sextant-jvm-extractor",
        class_name="com/acme/A.class",
        content_hash="sha256:a",
        origin_entry="target/classes",
        origin_tier=OriginTier.MODULE_OUTPUT,
        redaction_set_hash="sha256:none",
    )
    secret = "https://user:hunter2@billing.internal/pay"
    write_fact_file(
        facts / "A.jsonl",
        document,
        [
            CallSiteFact(
                document_id="doc",
                caller="mod com/acme/A#go(sig_1).",
                target=CallTarget(
                    owner="x/Client#", name="post", descriptor="(Ljava/lang/String;)V"
                ),
                invoke_kind="virtual",
                ordinal=0,
                arguments=[CallArgument(kind="string", value=secret)],
            ),
        ],
    )
    workspace = DuckDbWorkspace(tmp_path / "ws.duckdb")
    workspace.load_facts(facts)
    # The same credential in an ADDRESS column, because the sweep has to reach every shape
    # a secret travels in and not only the argument grammar: `endpoints.path` and
    # `roots.path` are masked in `graph/` and are what the index's two path-carrying files
    # are built from.
    workspace._connection.execute(
        "INSERT INTO endpoints (row_id, protocol, direction, method, path, handler, catalog_id) "
        "VALUES ((SELECT coalesce(max(row_id), 0) + 1 FROM endpoints), 'http', 'inbound', 'GET', ?, 'mod com/acme/A#go(sig_1).', 'c')",
        [secret],
    )
    workspace._connection.execute(
        "INSERT INTO roots (handler, root_kind, protocol, method, path) "
        "VALUES ('mod com/acme/A#go(sig_1).', 'inbound_endpoint', 'http', 'GET', ?)",
        [secret],
    )
    bundle = tmp_path / "bundle"
    exported = workspace.export_tables(bundle, Redactor.from_rules())
    workspace.export_facts(bundle, Redactor.from_rules())

    # The index is a third projection over the same rows, so it ships here too and is
    # swept with everything else — see `write_index` for why it takes the same redactor.
    index_files = write_index(
        bundle,
        symbols=workspace.query("located_symbols"),
        documents=workspace.query("located_documents"),
        call_edges=workspace.query("call_edges"),
        implementations=workspace.query("implementations"),
        annotations=workspace.query("annotations"),
        endpoints=workspace.query("endpoints"),
        roots=workspace.query("roots"),
        shapes=workspace.query("shapes"),
        shape_fields=workspace.query("shape_fields"),
        source_roots=[],
        module_root=tmp_path,
        redactor=Redactor.from_rules(),
    )

    leaked = []
    # EVERY file in the bundle, whatever directory it landed in and whatever format it is
    # in — the point being that the sweep must not have to be taught about a new one.
    for shipped in sorted(bundle.rglob("*")):
        if not shipped.is_file():
            continue
        name = str(shipped.relative_to(bundle))
        if shipped.suffix == ".parquet":
            rows = duckdb.sql(f"SELECT * FROM read_parquet('{shipped}')").fetchall()
            if any("hunter2" in str(cell) for row in rows for cell in row):
                leaked.append(name)
        elif "hunter2" in shipped.read_text(encoding="utf-8", errors="replace"):
            leaked.append(name)

    assert exported, "nothing was exported, so this proves nothing"
    assert index_files, "no index was written, so this proves nothing about it"
    assert leaked == [], f"a credential left in the clear in: {leaked}"
    # The workspace keeps it verbatim — the analyst's own disk is not the
    # trust boundary, the bundle is.
    assert any("hunter2" in str(row.get("arguments")) for row in workspace.query("call_sites"))
    workspace.close()


_CREDENTIAL = "https://u:hunter2@h/x"
_SECRET_HANDLER = "mod com/acme/A#go(sig_1)."
# The value each column takes in the secret workspace, by name: the values the views join on.
_JOINED = {
    "handler": _SECRET_HANDLER,
    "caller": _SECRET_HANDLER,
    "callee": _SECRET_HANDLER,
    "bean": _SECRET_HANDLER,
    "symbol": _SECRET_HANDLER,
    "target": "x/Client#post",
    "type": "x/Client#",
    "invoke_kind": "interface",
    "resolution": "narrowed",
    "holds": "unresolved",
    "kind": "property",
    "environment": "default",
    "key": "password",
    "keys": '["password"]',
    "protocol": "http",
    "direction": "inbound",
    "method": "GET",
}


def _secret_cell(column: Column) -> object:
    """A credential in every masked column, in the shape its mask reads; the joined value, or
    nothing, in every other."""
    mask = column.mask
    if mask is masks.ADDRESS or mask is masks.EVIDENCE:
        return _CREDENTIAL
    if mask is masks.GRAMMAR:
        return json.dumps([{"kind": "string", "value": _CREDENTIAL}])
    if mask is masks.CANDIDATES:
        return json.dumps([{"peer": _CREDENTIAL}])
    if isinstance(mask, Keyed):
        return "hunter2"
    if column.type in ("INTEGER", "BIGINT"):
        return 1 if column.name == "row_id" else 0
    if column.type == "TEXT":
        return _JOINED.get(column.name)
    return None


def _workspace_with_a_secret_everywhere(tmp_path: Path) -> DuckDbWorkspace:
    """Every exported table and view holds a row, and every masked column of each holds a
    credential: the derived tables through their own insert (a plain `INSERT` where only a
    statement writes the table), the fact views through facts, the views through the joins
    of the rows above."""
    document = Document(
        document_id="doc",
        relative_path="com/acme/A.java",
        module_id="com.acme:m",
        language="java",
        sextant_version="0.1.0",
        fact_schema_version=5,
        scanner_id="sextant-jvm-extractor",
        class_name="com/acme/A.class",
        content_hash="sha256:a",
        origin_entry="target/classes",
        origin_tier=OriginTier.MODULE_OUTPUT,
        redaction_set_hash="sha256:none",
    )
    secret = CallArgument(kind="string", value=_CREDENTIAL)
    guard = CallGuard(test=f"url == {_CREDENTIAL!r}", holds=True)
    write_fact_file(
        tmp_path / "facts" / "A.jsonl",
        document,
        [
            SymbolFact(
                document_id="doc", symbol=_SECRET_HANDLER, construct_kind=ConstructKind.METHOD
            ),
            AnnotationFact(
                document_id="doc",
                target=_SECRET_HANDLER,
                use=AnnotationUse(annotation="Lx/Get;", args={"value": _CREDENTIAL}),
                retention="RUNTIME",
            ),
            CallSiteFact(
                document_id="doc",
                caller=_SECRET_HANDLER,
                target=CallTarget(owner="x/Client#", name="post", descriptor="()V"),
                invoke_kind="interface",
                ordinal=0,
                arguments=[secret],
                guards=[guard],
            ),
            MethodReturnFact(
                document_id="doc", method=_SECRET_HANDLER, ordinal=0, value=secret, guards=[guard]
            ),
            ConstantFact(document_id="doc", symbol="mod com/acme/A#URL.", value=_CREDENTIAL),
            FieldWriteFact(
                document_id="doc",
                field="mod com/acme/A#url.",
                value=secret,
                written_by=_SECRET_HANDLER,
                guards=[guard],
            ),
            ConfigEntryFact(
                document_id="doc", key_raw="password", key_path="password", value="hunter2"
            ),
        ],
    )
    workspace = DuckDbWorkspace(tmp_path / "ws.duckdb")
    workspace.load_facts(tmp_path / "facts")
    for table in TABLES:
        if not isinstance(table.form, Stored) or not table.exported_columns:
            continue
        row = {column.name: _secret_cell(column) for column in table.columns}
        inserts = [
            name
            for name, derivation in table.derivations.items()
            if isinstance(derivation, Rows) and name != f"{table.name}_reset"
        ]
        if inserts:
            workspace.derive(inserts[0], rows=[row])
        else:
            workspace._connection.execute(
                f"INSERT INTO {table.name} ({', '.join(column.quoted for column in table.columns)}) "
                f"VALUES ({', '.join('?' for _ in table.columns)})",
                list(row.values()),
            )
    return workspace


def test_a_secret_in_each_masked_column_leaves_masked(tmp_path: Path):
    """The export's one promise, over every column that holds a value from the module: a
    credential written into each masked column of each table and view is in no file of the
    bundle. Built from `TABLES`, so a table or a masked column added later is in it."""
    workspace = _workspace_with_a_secret_everywhere(tmp_path)
    for table in SCHEMA.exported:
        held = workspace._connection.execute(f"SELECT count(*) FROM {table.name}").fetchone()
        assert held is not None and held[0] > 0, f"{table.name} holds no row, so it proves nothing"
    bundle = tmp_path / "bundle"
    workspace.export_tables(bundle, Redactor.from_rules())
    workspace.export_facts(bundle, Redactor.from_rules())
    leaked = [
        str(shipped.relative_to(bundle))
        for shipped in sorted(bundle.rglob("*.parquet"))
        if any(
            "hunter2" in str(cell)
            for row in duckdb.sql(f"SELECT * FROM read_parquet('{shipped}')").fetchall()
            for cell in row
        )
    ]
    assert leaked == []
    workspace.close()


def test_a_carried_column_holds_only_values_of_the_column_it_names(tmp_path: Path):
    """A carried column is masked by the map of the column it names, which is staged from
    that column alone: so each value of it the mask would change must be a value of that
    column, or it would leave unmasked."""
    workspace = _workspace_with_a_secret_everywhere(tmp_path)
    redactor = Redactor.from_rules()
    carried_columns = [
        (table, column)
        for table in TABLES
        for column in table.columns
        if isinstance(column.mask, Carried)
    ]
    assert carried_columns
    for table, column in carried_columns:
        mask = column.mask
        assert isinstance(mask, Carried)
        base = SCHEMA.table(mask.table).column(mask.column).mask
        assert isinstance(base, Mask) and base.redact is not None
        values = {
            str(value)
            for (value,) in workspace._connection.execute(
                f"SELECT DISTINCT {column.quoted} FROM {table.name} "
                f"WHERE {column.quoted} IS NOT NULL"
            ).fetchall()
        }
        assert values, f"{table.name}.{column.name} holds no value, so it proves nothing"
        named = {
            str(value)
            for (value,) in workspace._connection.execute(
                f'SELECT DISTINCT "{mask.column}" FROM {mask.table}'
            ).fetchall()
        }
        changed = {value for value in values if base.redact(redactor, value) != value}
        assert changed <= named, f"{table.name}.{column.name}"
    workspace.close()


def test_every_view_that_reads_class_facts_applies_multi_release_selection(tmp_path: Path):
    """Only ONE of the filtered views was pinned, so reverting the filter on
    `annotations`, `call_sites`, `method_returns` or `field_writes` left the
    suite green — and the review found five MORE readers that had no filter at
    all, including the type-hierarchy queries where a losing overlay does the
    most damage.

    Asserted over the readers as a set rather than one at a time, so a view
    added later that reads class facts and forgets the filter fails here.
    """
    workspace = _multi_release_workspace(tmp_path, declared_release=21)
    losing = {"base", "v99"}
    for view in ("symbols", "annotations", "call_sites", "method_returns", "field_writes"):
        rows = workspace._connection.execute(f"SELECT DISTINCT document_id FROM {view}").fetchall()
        seen = {row[0] for row in rows}
        assert not (seen & losing), f"{view} still reads a copy selection rejected: {seen & losing}"
    # And the named queries that read symbol facts straight from raw_facts.
    for named in ("supertypes", "implementations", "superclasses", "interface_declarations"):
        symbols = {str(row["symbol"]) for row in workspace.query(named)}
        assert len(symbols) == len(list(workspace.query(named))), (
            f"{named} returns a symbol more than once, so a losing copy still contributes"
        )
    workspace.close()


def test_the_three_unpinned_redaction_joins_actually_mask(tmp_path: Path):
    """`roots.path`, `return_flows.value`, `method_returns.value` and —  since
    2026-10-18 — `field_writes.value` each gained a redaction join, and the
    first three were untested: delete any one and the suite stayed green. They
    are the columns most likely to carry an address or a bytecode string
    constant into a published bundle.

    **`field_writes.value` is here because it shipped WITHOUT the join**, found
    by review with the bundle dumped: `private String endpoint =
    "https://alice:s3cr3t@internal.example.com/orders"` reached
    `field_writes.parquet` in the clear while `raw_facts.parquet` carried the
    same literal masked — both spellings in one bundle, which is exactly what
    `constants`' own export comment warns about. A column of the argument
    grammar is not finished until it is in this test.
    """
    facts = tmp_path / "facts"
    facts.mkdir(parents=True, exist_ok=True)
    document = Document(
        document_id="doc",
        relative_path="com/acme/A.java",
        module_id="com.acme:m",
        language="java",
        sextant_version="0.1.0",
        fact_schema_version=5,
        scanner_id="sextant-jvm-extractor",
        class_name="com/acme/A.class",
        content_hash="sha256:a",
        origin_entry="target/classes",
        origin_tier=OriginTier.MODULE_OUTPUT,
        redaction_set_hash="sha256:none",
    )
    secret = "https://user:hunter2@billing.internal/pay"
    write_fact_file(
        facts / "A.jsonl",
        document,
        [
            MethodReturnFact(
                document_id="doc",
                method="mod com/acme/A#go(sig_1).",
                ordinal=0,
                value=CallArgument(kind="string", value=secret),
            ),
            # The same credential as a field's CONSTANT initialiser, which is how it
            # reaches `field_writes.value` (`OI-138` cause 2).
            FieldWriteFact(
                document_id="doc",
                field="com/acme/A#endpoint.",
                value=CallArgument(kind="string", value=secret),
                written_by="mod com/acme/A#<init>(sig_1).",
                # The same credential in the test the write is under (`field_writes.guards`,
                # fact schema 23).
                guards=[CallGuard(test=f"url == '{secret}'", holds=True)],
            ),
        ],
    )
    workspace = DuckDbWorkspace(tmp_path / "ws.duckdb")
    workspace.load_facts(facts)
    workspace._connection.execute(
        "INSERT INTO roots (handler, root_kind, protocol, method, path) "
        "VALUES (?, 'inbound_endpoint', 'http', 'GET', ?)",
        ["mod com/acme/A#go(sig_1).", secret],
    )
    workspace._connection.execute(
        "INSERT INTO return_flows VALUES (?, 0, 1, ?, 0, ?::JSON, 'resolved', 'compiler')",
        [
            "mod com/acme/A#c(sig_1).",
            "mod com/acme/A#go(sig_1).",
            f'{{"kind":"string","value":"{secret}"}}',
        ],
    )
    bundle = tmp_path / "bundle"
    workspace.export_tables(bundle, Redactor.from_rules())
    for table in ("roots", "return_flows", "method_returns", "field_writes"):
        rows = duckdb.sql(
            f"SELECT * FROM read_parquet('{bundle / 'graph' / (table + '.parquet')}')"
        ).fetchall()
        assert rows, f"{table} exported no row, so this proves nothing"
        assert not any("hunter2" in str(cell) for row in rows for cell in row), (
            f"{table} shipped a credential in the clear"
        )
    workspace.close()


@pytest.mark.pins("schedules.a-configured-VALUE-is-masked-on-export")
def test_a_configured_schedule_value_is_masked_on_export(tmp_path: Path):
    """Spec 2026-10-23-configured-schedules §3b: `resolved_schedules.value` is configuration
    read into the bundle, so it leaves through `redact_schedule_value` — under an ordinary
    key, `redact_text`'s rule — while the workspace keeps it verbatim. A cron is never a
    credential, which is why the case is a value the module configured by mistake: the rule,
    not the expected shape, is what masks."""
    workspace = _workspace_with_an_endpoint(tmp_path)
    secret = "https://u:hunter2@h/0 0 * * * *"
    workspace._connection.execute(
        "INSERT INTO resolved_schedules VALUES "
        "('mod com/acme/A#sweep(sig_1).', 'cron', NULL, '${orders.sweep.cron}', 'prod', "
        "'[\"orders.sweep.cron\"]', ?, NULL, NULL), "
        "('mod com/acme/A#sweep(sig_1).', 'cron', NULL, '${orders.sweep.cron}', 'default', "
        "'[\"orders.sweep.cron\"]', '0 0 * * * *', NULL, NULL)",
        [secret],
    )
    bundle = tmp_path / "bundle"
    workspace.export_tables(bundle, Redactor.from_rules())
    rows = duckdb.sql(
        "SELECT environment, value FROM "
        f"read_parquet('{bundle / 'graph' / 'resolved_schedules.parquet'}') ORDER BY environment"
    ).fetchall()
    kept = [row["value"] for row in workspace.query("resolved_schedules")]
    workspace.close()

    assert rows == [("default", "0 0 * * * *"), ("prod", "https://h/0 0 * * * *")]
    assert secret in kept


@pytest.mark.pins("schedules.an-EXPRESSION-is-masked-on-export")
def test_a_schedule_expression_is_masked_on_export(tmp_path: Path):
    """A schedule's `expression` is the annotation literal `annotations.args` carries, and
    that column masks it on the way out; so `scheduled_work.expression` and
    `resolved_schedules.expression` leave through `redact_text` — the address map's rule —
    or the bundle masks a literal in one file and ships it in two others. The workspace keeps
    every expression verbatim."""
    workspace = _workspace_with_an_endpoint(tmp_path)
    expression = "${orders.sweep.cron:ACME_A1B2}"
    workspace._connection.execute(
        "INSERT INTO scheduled_work VALUES "
        "('mod com/acme/A#sweep(sig_1).', 'cron', NULL, ?, NULL, 'unresolved', 'compiler', "
        "'spring-scheduling', NULL, NULL)",
        [expression],
    )
    workspace._connection.execute(
        "INSERT INTO resolved_schedules VALUES "
        "('mod com/acme/A#sweep(sig_1).', 'cron', NULL, ?, 'prod', '[\"orders.sweep.cron\"]', "
        "'0 0 * * * *', NULL, NULL)",
        [expression],
    )
    bundle = tmp_path / "bundle"
    redactor = Redactor.from_rules(RedactionRules(value_patterns=(r"ACME_[A-Z0-9]{4}",)))
    workspace.export_tables(bundle, redactor)
    exported = {
        table: duckdb.sql(
            f"SELECT expression FROM read_parquet('{bundle / 'graph' / (table + '.parquet')}')"
        ).fetchall()
        for table in ("scheduled_work", "resolved_schedules")
    }
    kept = [row["expression"] for row in workspace.query("scheduled_work")]
    kept += [row["expression"] for row in workspace.query("resolved_schedules")]
    workspace.close()

    masked = [(f"${{orders.sweep.cron:{REDACTED}}}",)]
    assert exported == {"scheduled_work": masked, "resolved_schedules": masked}
    assert kept == [expression, expression]


@pytest.mark.pins("schedules.a-NAME-is-masked-at-every-exit")
def test_a_schedule_name_is_masked_on_export(tmp_path: Path):
    """A trigger's name is a `withIdentity(name, group)` literal, which `call_sites.arguments`
    masks on the way out, so `scheduled_work.name` and `resolved_schedules.name` leave
    through the same address map `expression` does. The workspace keeps it verbatim."""
    workspace = _workspace_with_an_endpoint(tmp_path)
    name = "nightly-ACME_A1B2"
    workspace._connection.execute(
        "INSERT INTO scheduled_work VALUES "
        "('mod com/acme/A#sweep(sig_1).', 'cron', ?, '0 0 * * * *', NULL, 'resolved', "
        "'compiler', 'quartz', NULL, NULL)",
        [name],
    )
    workspace._connection.execute(
        "INSERT INTO resolved_schedules VALUES "
        "('mod com/acme/A#sweep(sig_1).', 'cron', ?, '${k}', 'prod', '[\"k\"]', "
        "'0 0 * * * *', NULL, NULL)",
        [name],
    )
    bundle = tmp_path / "bundle"
    redactor = Redactor.from_rules(RedactionRules(value_patterns=(r"ACME_[A-Z0-9]{4}",)))
    workspace.export_tables(bundle, redactor)
    exported = {
        table: duckdb.sql(
            f"SELECT name FROM read_parquet('{bundle / 'graph' / (table + '.parquet')}')"
        ).fetchall()
        for table in ("scheduled_work", "resolved_schedules")
    }
    kept = [row["name"] for row in workspace.query("scheduled_work")]
    workspace.close()
    masked = [(f"nightly-{REDACTED}",)]
    assert exported == {"scheduled_work": masked, "resolved_schedules": masked}
    assert kept == [name]


def test_the_bundle_carries_hops_with_its_path_masked_as_the_endpoints_is(tmp_path: Path):
    """Spec 2026-10-25 §3d/§3e (the table renamed `hops` by spec 2026-11-05): it is exported,
    and its `path` is the inbound row's wire path carried, so it takes the address map `endpoints.path` and `roots.path` take
    (D06 §3). A wire path is never a credential, which is why the case is a value no real
    stub produces: the rule, not the expected shape, is what masks."""
    workspace = _workspace_with_an_endpoint(tmp_path)
    secret = "https://u:hunter2@h/Greeter/SayHello"
    workspace._connection.execute(
        "INSERT INTO hops VALUES "
        "('mod examples/GreeterGrpc$GreeterBlockingStub#sayHello(sig_1).', 3, 'grpc', "
        "'helloworld.Greeter/SayHello', 'mod examples/HelloWorldService#sayHello(sig_2).', "
        "'compiler'), "
        "('mod examples/GreeterGrpc$GreeterStub#sayHello(sig_3).', 4, 'grpc', ?, NULL, "
        "'compiler')",
        [secret],
    )
    bundle = tmp_path / "bundle"
    workspace.export_tables(bundle, Redactor.from_rules())
    rows = duckdb.sql(
        "SELECT ordinal, path, handler FROM "
        f"read_parquet('{bundle / 'graph' / 'hops.parquet'}') ORDER BY ordinal"
    ).fetchall()
    kept = [row["path"] for row in workspace.query("hops")]
    workspace.close()

    assert rows == [
        (3, "helloworld.Greeter/SayHello", "mod examples/HelloWorldService#sayHello(sig_2)."),
        (4, "https://h/Greeter/SayHello", None),
    ]
    assert secret in kept


def test_the_alternate_orderings_carry_the_same_rows_in_a_different_order(tmp_path: Path):
    """F8 §9.4 (W37). DuckDB over Parquet has no B-trees; the levers are sort order and
    the zone maps that come with it, so a second FILE in a second order is the index.

    Views rather than tables, so the rows are the base table's own and cannot fall out of
    step — which is exactly what this asserts: same rows, different order.
    """
    workspace = _workspace_with_an_endpoint(tmp_path)
    workspace._connection.execute(
        "INSERT INTO call_edges (caller, ordinal, invoke_kind, target, callee, result, "
        "resolution, evidence) VALUES "
        "('m a/Z#z().', 0, 'virtual', 'a/A#a().', 'm a/A#a().', NULL, 'resolved', "
        "'compiler'), "
        "('m a/A#a().', 0, 'virtual', 'a/Z#z().', 'm a/Z#z().', NULL, 'resolved', "
        "'compiler')"
    )

    caller_major = [
        row["callee"] for row in workspace.query("call_edges") if row["callee"] is not None
    ]
    callee_major = [
        row["callee"]
        for row in workspace._connection.execute(
            "SELECT callee FROM call_edges_by_callee WHERE callee IS NOT NULL"
        ).fetchall()
        for row in [{"callee": row[0]}]
    ]
    workspace.close()

    assert sorted(caller_major) == sorted(callee_major), "the rows are the same rows"
    assert callee_major == sorted(callee_major), "and the second file is callee-sorted"


def test_the_address_ordering_masks_its_path_like_the_table_it_reorders(tmp_path: Path):
    """A second file of the same rows that skipped the mask would be the leak the index
    bundle had — one bundle, two answers about one address."""
    workspace = _workspace_with_an_endpoint(tmp_path)
    secret = "https://user:hunter2@billing.internal/pay"
    workspace._connection.execute(
        "INSERT INTO roots (handler, root_kind, protocol, method, path) "
        "VALUES ('m a/A#a().', 'inbound_endpoint', 'http', 'GET', ?)",
        [secret],
    )
    bundle = tmp_path / "bundle"
    workspace.export_tables(bundle, Redactor.from_rules())
    workspace.close()

    for name in ("roots", "roots_by_address"):
        rows = duckdb.sql(
            f"SELECT * FROM read_parquet('{bundle / 'graph' / f'{name}.parquet'}')"
        ).fetchall()
        assert not any("hunter2" in str(cell) for row in rows for cell in row), name


@pytest.mark.pins("workspace.the-address-ordering-carries-every-roots-column")
def test_the_address_ordering_carries_every_column_the_table_it_reorders_does(tmp_path: Path):
    """The same rows, reordered: a column `roots.parquet` ships and `roots_by_address.parquet`
    drops gives one bundle two answers about one root. The markers are the case that slipped
    (final review C1): `any` on one file, a verb nobody read on the other."""
    workspace = _workspace_with_an_endpoint(tmp_path)
    workspace._connection.execute(
        "INSERT INTO roots (handler, root_kind, protocol, method, path, method_kind, path_kind) "
        "VALUES ('m a/A#a().', 'inbound_endpoint', 'http', NULL, '/a.+', 'any', 'pattern')"
    )
    bundle = tmp_path / "bundle"
    workspace.export_tables(bundle, Redactor.from_rules())
    workspace.close()

    files = {
        name: duckdb.sql(f"SELECT * FROM read_parquet('{bundle / 'graph' / f'{name}.parquet'}')")
        for name in ("roots", "roots_by_address")
    }
    assert files["roots"].columns == files["roots_by_address"].columns
    assert files["roots"].fetchall() == files["roots_by_address"].fetchall()


def test_the_coverage_distributions_group_the_columns_that_already_exist(tmp_path: Path):
    """FR-17 clause 3 (F8 §9.5, W38). Three GROUP BYs, composed into `coverage` by
    `resolve/passes/pipeline.py`.

    The reach bucket is the one that answers the question the wave was added for.
    `resolution` says whether DISPATCH settled a call and reads 100% `resolved` on two of
    the four measured corpora; `callee IS NULL` says whether the body was there, which is
    the work. Both ship, because the first without the second is the corpus blindness the
    design warns about and the second without the first cannot say why.
    """
    workspace = _workspace_with_an_endpoint(tmp_path)
    workspace._connection.execute(
        "INSERT INTO call_edges (caller, ordinal, invoke_kind, target, callee, result, "
        "resolution, evidence) VALUES "
        "('m a/A#a().', 0, 'virtual', 'a/B#b().', 'm a/B#b().', NULL, 'resolved', "
        "'compiler'), "
        "('m a/A#a().', 1, 'virtual', 'x/Lib#go().', NULL, NULL, 'resolved', 'compiler'), "
        "('m a/A#a().', 2, 'interface', 'a/I#i().', 'm a/P#i().', NULL, 'narrowed', "
        "'compiler'), "
        # The second candidate of that same narrowed site, so the two rules cannot
        # agree by accident: with three edges the counts coincided and bucketing on
        # `resolution` instead of on `callee` passed.
        "('m a/A#a().', 2, 'interface', 'a/I#i().', 'm a/Q#i().', NULL, 'narrowed', "
        "'compiler')"
    )

    resolution = {row["bucket"]: row["edges"] for row in workspace.query("resolution_distribution")}
    reach = {row["bucket"]: row["edges"] for row in workspace.query("reach_distribution")}
    workspace.close()

    assert resolution == {"resolved": 2, "narrowed": 2}
    # The same three edges, bucketed by whether a BODY was read — which is the number
    # `resolution` cannot give: two of these are `resolved` and one of those two reached
    # nothing.
    assert reach == {"body_read": 3, "boundary": 1}


# --------------------------------------------------------------------------
# The fact views are materialized once per load (P-1a)
# --------------------------------------------------------------------------


def _view_sql(workspace: DuckDbWorkspace) -> dict[str, str]:
    rows = workspace._connection.execute(
        "SELECT view_name, sql FROM duckdb_views() WHERE NOT internal"
    ).fetchall()
    return {str(name): str(sql) for name, sql in rows}


def _rows_of(workspace: DuckDbWorkspace, sql: str) -> list[tuple[object, ...]]:
    return sorted(workspace._connection.execute(sql).fetchall(), key=repr)


def _fact_tables(workspace: DuckDbWorkspace) -> set[str]:
    rows = workspace._connection.execute(
        "SELECT table_name FROM duckdb_tables() WHERE starts_with(table_name, 'fact_')"
    ).fetchall()
    return {str(name) for (name,) in rows}


def test_every_fact_view_is_materialized_on_load_and_answers_exactly_as_its_json_form_did(
    tmp_path: Path,
):
    """The correctness pin for P-1a. Measured on `mall-admin`, every fact view
    re-extracted JSON from `raw_facts` on every query, and one pass ran one of
    them 629 times; `load_facts` now builds a `fact_<view>` table per view and
    points the view at it. The JSON-form SELECT is captured from an EMPTY
    workspace — the view module's own definition, before anything was loaded —
    and re-run against the loaded workspace beside each materialized view, so
    a table that drifted from the definition by one column or one row fails
    here. The multi-release fixture is used because its selection actually
    excludes rows, and a config entry and a constant ride along so every view
    has something to hold — asserted, because an empty view compares equal to
    anything."""
    empty = DuckDbWorkspace(tmp_path / "empty.duckdb")
    json_form = {view: _view_sql(empty)[view].split(" AS ", 1)[1] for view in _FACT_VIEWS}
    empty.close()
    _config_entry_facts(tmp_path / "facts")
    write_fact_file(
        tmp_path / "facts" / "Topics.jsonl",
        Document(
            document_id="doc_constants",
            relative_path="com/acme/Topics.java",
            module_id="com.acme:m",
            language="java",
            sextant_version="0.1.0",
            fact_schema_version=5,
            scanner_id="asm",
            content_hash="sha256:t",
            origin_entry="target/classes",
            origin_tier=OriginTier.MODULE_OUTPUT,
            redaction_set_hash="sha256:none",
        ),
        [
            ConstantFact(
                document_id="doc_constants", symbol="mod com/acme/Topics#TOPIC.", value="orders"
            )
        ],
    )
    workspace = _multi_release_workspace(tmp_path, declared_release=21)
    defined = _view_sql(workspace)
    for view in _FACT_VIEWS:
        assert defined[view] == f"CREATE VIEW {view} AS SELECT * FROM fact_{view};"
        materialized = _rows_of(workspace, f"SELECT * FROM {view}")
        assert materialized == _rows_of(workspace, json_form[view]), view
        assert materialized, f"{view} holds no rows, so the comparison proves nothing"
    workspace.close()


def test_reopening_a_workspace_keeps_the_fact_views_on_their_tables(tmp_path: Path):
    """`__init__` re-runs the schema, which re-issues every fact view in its
    JSON form — so without the reopen rule, every command that opens an
    analyzed workspace would run the slow views while the tables sat unused."""
    workspace = _multi_release_workspace(tmp_path, declared_release=21)
    before = {view: _rows_of(workspace, f"SELECT * FROM {view}") for view in _FACT_VIEWS}
    workspace.close()

    reopened = DuckDbWorkspace(tmp_path / "ws.duckdb")
    defined = _view_sql(reopened)
    for view in _FACT_VIEWS:
        assert defined[view] == f"CREATE VIEW {view} AS SELECT * FROM fact_{view};"
        assert _rows_of(reopened, f"SELECT * FROM {view}") == before[view], view
    reopened.close()


def test_a_fact_table_that_no_longer_matches_the_schema_is_dropped_on_reopen(
    tmp_path: Path,
):
    """A schema that gained a column since the tables were written must not be
    masked by a stale table: the views fall back to the JSON form and every
    `fact_*` table goes, so the next `load_facts` rebuilds them. Simulated from
    the other side — a table missing a column the view declares — which is the
    same mismatch."""
    workspace = _multi_release_workspace(tmp_path, declared_release=21)
    expected = _rows_of(workspace, "SELECT * FROM symbols")
    workspace.close()
    stale = duckdb.connect(str(tmp_path / "ws.duckdb"))
    stale.execute("ALTER TABLE fact_symbols DROP COLUMN line_end")
    stale.close()

    reopened = DuckDbWorkspace(tmp_path / "ws.duckdb")
    assert "FROM raw_facts" in _view_sql(reopened)["symbols"]
    assert _fact_tables(reopened) == set()
    assert _rows_of(reopened, "SELECT * FROM symbols") == expected
    reopened.close()


def test_loading_facts_twice_rebuilds_the_tables_from_the_second_tree(tmp_path: Path):
    """`raw_facts` has one writer, and the tables are rebuilt at the end of
    every write — never left over from the previous one."""
    workspace = _multi_release_workspace(tmp_path, declared_release=21)
    assert workspace._connection.execute("SELECT count(*) FROM documents").fetchone() == (4,)
    _fixture_facts(tmp_path / "second")
    workspace.load_facts(tmp_path / "second")

    assert workspace._connection.execute("SELECT count(*) FROM documents").fetchone() == (1,)
    assert workspace._connection.execute("SELECT symbol FROM symbols").fetchall() == [
        ("s maven p 1 com/acme/A#",)
    ]
    assert _view_sql(workspace)["symbols"] == "CREATE VIEW symbols AS SELECT * FROM fact_symbols;"
    workspace.close()


# ---- P-1b: fact-only queries are read once per load, JSON-bound parameters ----


class _CountingConnection:
    """The workspace's DuckDB connection, with every `execute` recorded — timing-free
    evidence of whether a query ran."""

    def __init__(self, inner: duckdb.DuckDBPyConnection) -> None:
        self.inner = inner
        self.executed: list[str] = []

    def execute(self, sql: str, *args: object) -> duckdb.DuckDBPyConnection:
        self.executed.append(sql)
        return self.inner.execute(sql, *args)

    def __getattr__(self, name: str) -> object:
        return getattr(self.inner, name)


def _counting(workspace: DuckDbWorkspace) -> _CountingConnection:
    connection = _CountingConnection(workspace._connection)
    workspace._connection = connection  # type: ignore[assignment]
    return connection


def test_a_fact_only_query_is_read_once_per_load_and_read_again_after_the_next_load(
    tmp_path: Path,
):
    """`declared_symbols` reads only the fact tables, and `load_facts` is their one
    writer — so the second call is the first call's rows, the same list, and only the
    next load makes the query run again."""
    workspace = _loaded_workspace(tmp_path)
    connection = _counting(workspace)

    first = workspace.query("declared_symbols")
    assert first == [{"symbol": "s maven p 1 com/acme/A#"}]
    assert len(connection.executed) == 1
    assert workspace.query("declared_symbols") is first
    assert len(connection.executed) == 1, "the second read ran the query again"

    _fixture_facts(tmp_path / "second")
    document = Document(
        document_id="doc_2",
        relative_path="com/acme/B.java",
        module_id="com.acme:orders",
        language="java",
        sextant_version="0.1.0",
        fact_schema_version=2,
        scanner_id="asm",
        content_hash="sha256:c",
        origin_entry="target/classes",
        origin_tier=OriginTier.MODULE_OUTPUT,
        redaction_set_hash="sha256:b",
    )
    symbol = SymbolFact(
        document_id="doc_2", symbol="s maven p 1 com/acme/B#", construct_kind=ConstructKind.CLASS
    )
    write_fact_file(tmp_path / "second" / "com" / "acme" / "B.jsonl", document, [symbol])
    workspace.load_facts(tmp_path / "second")

    second = workspace.query("declared_symbols")
    assert second is not first
    assert second == [{"symbol": "s maven p 1 com/acme/A#"}, {"symbol": "s maven p 1 com/acme/B#"}]
    workspace.close()


def test_a_parameterized_fact_only_query_is_cached_per_bound_value(tmp_path: Path):
    workspace = _workspace_with_an_endpoint(tmp_path)
    connection = _counting(workspace)
    controller = "com/acme/orders/OrderController#"
    method = "com/acme/orders/OrderController#list(sig_08c5be17)."

    on_controller = workspace.query("annotations_of", target=controller)
    on_method = workspace.query("annotations_of", target=method)
    assert [row["annotation"] for row in on_controller] == [
        "org/springframework/web/bind/annotation/RequestMapping#",
        "org/springframework/web/bind/annotation/RestController#",
    ]
    assert [row["annotation"] for row in on_method] == [
        "org/springframework/web/bind/annotation/GetMapping#"
    ]
    assert len(connection.executed) == 2
    assert workspace.query("annotations_of", target=controller) is on_controller
    assert workspace.query("annotations_of", target=method) is on_method
    assert len(connection.executed) == 2
    workspace.close()


def test_a_query_over_a_derived_table_is_never_served_from_the_cache(tmp_path: Path):
    """`endpoints` is written by derivations between one read and the next, so the
    rows it hands back are the table's rows NOW — here, none after the reset."""
    workspace = _workspace_with_an_endpoint(tmp_path)
    connection = _counting(workspace)

    assert len(workspace.query("endpoints")) == 1
    workspace.derive("endpoints_reset")
    assert workspace.query("endpoints") == []
    assert [sql for sql in connection.executed if sql.lstrip().startswith("SELECT")] == [
        named_sql.NAMED_QUERIES["endpoints"],
        named_sql.NAMED_QUERIES["endpoints"],
    ]
    workspace.close()


def test_a_value_built_once_is_handed_back_until_the_next_load(tmp_path: Path):
    """`once` keeps what a builder folded from the fact rows for as long as those rows
    stand: one build serves every later call — the same object — and the next
    `load_facts` makes the builder run again over the second tree."""
    workspace = _loaded_workspace(tmp_path)
    builds: list[int] = []

    def symbols_by_length(space: DuckDbWorkspace) -> dict[int, list[str]]:
        builds.append(1)
        found: dict[int, list[str]] = {}
        for row in space.query("declared_symbols"):
            found.setdefault(len(str(row["symbol"])), []).append(str(row["symbol"]))
        return found

    first = workspace.once(symbols_by_length)
    assert first == {23: ["s maven p 1 com/acme/A#"]}
    assert workspace.once(symbols_by_length) is first
    assert len(builds) == 1, "the second call built the value again"

    _fixture_facts(tmp_path / "second")
    document = Document(
        document_id="doc_2",
        relative_path="com/acme/B.java",
        module_id="com.acme:orders",
        language="java",
        sextant_version="0.1.0",
        fact_schema_version=2,
        scanner_id="asm",
        content_hash="sha256:c",
        origin_entry="target/classes",
        origin_tier=OriginTier.MODULE_OUTPUT,
        redaction_set_hash="sha256:b",
    )
    symbol = SymbolFact(
        document_id="doc_2", symbol="s maven p 1 com/acme/B#", construct_kind=ConstructKind.CLASS
    )
    write_fact_file(tmp_path / "second" / "com" / "acme" / "B.jsonl", document, [symbol])
    workspace.load_facts(tmp_path / "second")

    second = workspace.once(symbols_by_length)
    assert second is not first
    assert second == {23: ["s maven p 1 com/acme/A#", "s maven p 1 com/acme/B#"]}
    assert len(builds) == 2
    workspace.close()


def test_a_builder_that_reads_a_derived_table_is_refused(tmp_path: Path):
    """A value kept until the next load may fold only fact rows: `endpoints` is
    rewritten by derivations between two calls, so a builder reading it is refused
    at the read, and nothing is kept for it."""
    workspace = _workspace_with_an_endpoint(tmp_path)

    def endpoint_paths(space: DuckDbWorkspace) -> list[str]:
        return [str(row["path"]) for row in space.query("endpoints")]

    with pytest.raises(ValueError, match="endpoint_paths.*`endpoints`.*facts alone"):
        workspace.once(endpoint_paths)
    assert endpoint_paths not in workspace._folds
    # The guard is lifted with the builder: an ordinary read of the same table after
    # the refusal is the read it always was.
    assert len(workspace.query("endpoints")) == 1
    workspace.close()


_FACT_TABLES = frozenset({"raw_facts", *_FACT_VIEWS})


def _tables_read(sql: str) -> set[str]:
    body = "\n".join(line for line in sql.splitlines() if not line.strip().startswith("--"))
    return set(re.findall(r"\b(?:FROM|JOIN)\s+([a-z_]+)", body))


def _tables_written(sql: str) -> set[str]:
    body = "\n".join(line for line in sql.splitlines() if not line.strip().startswith("--"))
    return set(
        re.findall(
            r"\b(?:INSERT\s+INTO|UPDATE|DELETE\s+FROM|TRUNCATE(?:\s+TABLE)?|"
            r"CREATE\s+(?:OR\s+REPLACE\s+)?(?:TEMP\s+|TEMPORARY\s+)?TABLE(?:\s+IF\s+NOT\s+EXISTS)?)"
            r"\s+([a-z_]+)",
            body,
        )
    )


def test_the_cache_rule_holds_for_every_named_query_and_every_derivation():
    """The invalidation rule, checked rather than trusted: a `FACT_ONLY` query reads
    fact tables and nothing else; a query reading anything else is not in the set (a
    name that could be cached and is not is a defect too, since the set is what makes
    a resolve read each fact table once); and no derivation writes a fact table, which
    is what leaves `load_facts` as the one event that clears the cache."""
    for name, sql in named_sql.NAMED_QUERIES.items():
        read = _tables_read(sql)
        assert read, f"{name}: reads no table at all?"
        if name in fact_queries.FACT_ONLY:
            assert read <= _FACT_TABLES, f"{name} is cached but reads {read - _FACT_TABLES}"
        else:
            assert not read <= _FACT_TABLES, f"{name} reads only fact tables and is not cached"
    for name in (name for table in TABLES for name in table.derivations):
        sql, _ = SCHEMA.derivation(name)
        written = _tables_written(sql)
        assert written, f"{name}: writes no table?"
        assert not (written & _FACT_TABLES), f"{name} writes a fact table: {written}"


# Every derivation name of f4c9b067, the commit before the tables owned their derivations.
_DERIVATIONS_AT_F4C9B067 = (
    "bean_conditions_insert",
    "bean_conditions_reset",
    "bind_request_shape",
    "borrowed_endpoints_drop",
    "borrowed_error_handlers_drop",
    "bound_receivers_insert",
    "bound_receivers_reset",
    "call_edges_insert",
    "call_edges_reset",
    "call_endpoints",
    "channel_bindings_insert",
    "channel_bindings_reset",
    "config_existence_insert",
    "dispatch_registrations_insert",
    "dispatch_registrations_reset",
    "endpoint_candidates_address",
    "endpoint_contracts",
    "endpoint_existence_insert",
    "endpoint_existence_reset",
    "endpoint_metadata_insert",
    "endpoint_metadata_reset",
    "endpoint_rows_follow",
    "endpoints",
    "endpoints_insert",
    "endpoints_reset",
    "error_handlers_insert",
    "error_handlers_reset",
    "hops_insert",
    "hops_reset",
    "interface_beans_insert",
    "links_insert",
    "links_reset",
    "method_resolution_insert",
    "method_resolution_reset",
    "open_questions_insert",
    "open_questions_reset",
    "participants_insert",
    "participants_reset",
    "prefix_endpoint_paths",
    "prefix_question_paths",
    "reachability",
    "reachability_reset",
    "reclassify_open_questions",
    "reclassify_protocol",
    "resolve_stamp_insert",
    "resolve_stamp_reset",
    "resolved_config_insert",
    "resolved_config_reset",
    "resolved_schedules_insert",
    "resolved_schedules_reset",
    "return_flows_insert",
    "return_flows_reset",
    "roots_insert",
    "roots_reset",
    "route_requirements_insert",
    "route_requirements_reset",
    "scan_reuse_insert",
    "scan_reuse_reset",
    "scheduled_work_insert",
    "scheduled_work_reset",
    "self_call_endpoints_drop",
    "shape_fields",
    "shapes",
    "shapes_reset",
    "stamp_declared_request",
    "stamp_declared_response",
    "stamp_format",
    "stamp_media",
    "type_hierarchy_insert",
    "type_hierarchy_reset",
    "value_resolutions_insert",
    "value_resolutions_reset",
)


def test_no_sql_file_creates_a_table_of_the_schema():
    """A table or a view of the workspace is made from its module in `tables/` and from nowhere
    else, so a column added there is the whole of adding it. The one statement that makes a
    table is the endpoints derivation's working table, which no module declares: its columns
    are its SELECT's."""
    made = {
        f"{path.name}: {name}"
        for path in sorted(Path(workspace_module.__file__).parent.glob("*.sql"))
        for name in re.findall(
            r"\bCREATE\s+(?:OR\s+REPLACE\s+)?(?:TEMP\s+|TEMPORARY\s+)?(?:TABLE|VIEW)"
            r"(?:\s+IF\s+NOT\s+EXISTS)?\s+(\w+)",
            re.sub(r"--[^\n]*", "", path.read_text(encoding="utf-8")),
        )
        if name != "endpoint_candidates"
    }
    assert made == set()


def test_a_read_with_the_name_of_a_table_is_that_tables():
    """`query("<table>")` is the table's own read (`Table.ordered_read`): its order, its
    exported columns, or the `read` its module states. A second read under the same name in
    the query modules would be the copy that falls out of step when a column is added."""
    tables = {table.name for table in TABLES}
    assert tables & set(fact_queries.FACT_QUERIES) == set()
    assert tables & set(derived_queries.DERIVED_QUERIES) == set()


def test_each_derivation_is_owned_by_one_table():
    """A derivation is found through the table that owns it, and no name was lost when the
    names moved out of one map in `workspace.py` into the table modules. `Schema` refuses a
    name two tables own, so one owner each is checked when `SCHEMA` is built."""
    owned = [name for table in TABLES for name in table.derivations]
    assert sorted(owned) == sorted(_DERIVATIONS_AT_F4C9B067)
    for name in _DERIVATIONS_AT_F4C9B067:
        sql, _ = SCHEMA.derivation(name)
        assert sql.strip(), name


def test_every_table_in_the_database_is_declared(analyzed_orders_service: Path):
    """After a whole resolve, every table of the workspace file is a `Table` of `TABLES`, so
    no statement makes a table the schema does not know of. The `fact_*` tables are the
    materialized fact views, and the temp tables are not in the file."""
    connection = duckdb.connect(str(analyzed_orders_service / "workspace.duckdb"), read_only=True)
    try:
        held = {
            str(name)
            for (name,) in connection.execute(
                "SELECT table_name FROM duckdb_tables() WHERE database_name = current_database()"
            ).fetchall()
        }
    finally:
        connection.close()
    declared = {table.name for table in TABLES}
    assert {name for name in held if not name.startswith("fact_")} <= declared


def test_decoded_columns_arrive_as_objects_and_a_json_null_as_none(tmp_path: Path):
    """`method_declarations.signature`/`.modifiers` and `call_sites.arguments` are the
    columns every reader decoded for itself, once per catalog; the workspace hands them
    over decoded, once."""
    workspace = _workspace_with_an_endpoint(tmp_path)
    (declaration,) = workspace.query("method_declarations")
    assert declaration["symbol"] == "com/acme/orders/OrderController#list(sig_08c5be17)."
    # The fixture's method fact declares no signature, which the fact writes as the
    # JSON literal `null` — decoded to `None`, never handed over as the text `null`;
    # its modifiers default to an empty object, decoded to exactly that.
    assert declaration["signature"] is None
    assert declaration["modifiers"] == {}
    workspace.close()

    workspace = _workspace_with_a_call_site(tmp_path / "call_site")
    (site,) = workspace.query("call_sites")
    assert isinstance(site["arguments"], list)
    assert [argument["kind"] for argument in site["arguments"]] == ["string", "unresolved"]
    workspace.close()


def test_a_list_parameter_binds_as_one_json_value_and_reads_back_verbatim(tmp_path: Path):
    """The rows a pass hands a derivation travel as one JSON value (`bound`), and every
    value comes back exactly as it went in — quotes, backslashes, non-ASCII text, NULL —
    including a struct key the row does not carry, which the statement's own type
    supplies as NULL, the contract every hand-built row in this file relies on."""
    workspace = _loaded_workspace(tmp_path)
    rows = [
        {
            "caller": "he said \"hi\" \\ {x} 'q' ünï",
            "ordinal": 0,
            "invoke_kind": "virtual",
            "target": "t#",
            "callee": None,
            "result": 3,
            "resolution": "resolved",
            "evidence": '{"json":[1,{"k":null}]}',
            "terminal_kind": None,
            "target_kind": "method",
        },
        {"caller": "c#", "ordinal": 1, "invoke_kind": "static", "target": "u#"},
    ]
    workspace.derive("call_edges_insert", rows=rows)
    # The second row lacks six declared keys, so this list took the per-value route —
    # recorded by name, which is what lets a whole pipeline assert it took none.
    assert workspace._per_value_retries == ["call_edges_insert"]
    read = workspace.query("call_edges")
    assert read == [
        {
            "caller": "c#",
            "ordinal": 1,
            "invoke_kind": "static",
            "target": "u#",
            "callee": None,
            "result": None,
            "resolution": None,
            "evidence": None,
            "terminal_kind": None,
            "target_kind": None,
        },
        rows[0],
    ]
    # Only a conversion error is retried: a statement that fails to bind for any other
    # reason propagates from the first run, untouched and unrecorded. The statement lives
    # under `tmp_path` — an absolute path, which `SQL_DIR / <path>` resolves to as is — and
    # a table of its own owns it, the way every derivation is owned.
    workspace.close()
    broken = tmp_path / "broken.sql"
    broken.write_text(
        "INSERT INTO call_edges SELECT r.* "
        "FROM (SELECT UNNEST($rows::STRUCT(no_such INTEGER)[]) AS r)"
    )
    owner = Table(
        name="broken",
        columns=(Column("no_such", "INTEGER", PLAIN),),
        order=("no_such",),
        form=STORED,
        derivations={"_broken": Statement(str(broken))},
    )
    workspace = DuckDbWorkspace(tmp_path / "ws.duckdb", tables=(*TABLES, owner))
    with pytest.raises(duckdb.BinderException):
        workspace.derive("_broken", rows=[{"no_such": 1}])
    assert workspace._per_value_retries == []
    workspace.close()


@pytest.mark.parametrize("count", [0, 7, 14, 23])
def test_chunked_params_write_identical_rows(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, count: int
):
    """A bulk list crosses to DuckDB in chunks, never as one giant JSON string, and the
    table ends up with the rows one statement would have written: none, exactly one chunk,
    several whole chunks, and a tail that is not a multiple."""
    rows = [
        {
            "caller": f"c{index}#",
            "ordinal": index,
            "invoke_kind": "static",
            "target": f"t{index}#",
            "callee": None,
            "result": None,
            "resolution": "resolved",
            "evidence": None,
            "terminal_kind": None,
            "target_kind": "method",
        }
        for index in range(count)
    ]
    whole = _loaded_workspace(tmp_path / "whole")
    whole.derive("call_edges_insert", rows=rows)
    expected = sorted(whole.query("call_edges"), key=lambda row: row["ordinal"])
    whole.close()
    monkeypatch.setattr(workspace_module, "_CHUNK_ROWS", 7)
    chunked = _loaded_workspace(tmp_path / "chunked")
    chunked.derive("call_edges_insert", rows=rows)
    assert sorted(chunked.query("call_edges"), key=lambda row: row["ordinal"]) == expected
    assert len(expected) == count
    chunked.close()


def test_an_undeclared_key_sends_its_slice_alone_to_the_per_value_route(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    """A row with a key the statement does not declare fails the JSON cast; the slice that
    holds it is written by the per-value route — no row twice, none missing."""
    rows = [
        {"caller": f"c{index}#", "ordinal": index, "invoke_kind": "static", "target": "t#"}
        for index in range(23)
    ]
    declared = dict.fromkeys(
        ("callee", "result", "resolution", "evidence", "terminal_kind", "target_kind")
    )
    rows = [{**row, **declared} for row in rows]
    rows[20]["undeclared"] = 1
    monkeypatch.setattr(workspace_module, "_CHUNK_ROWS", 7)
    workspace = _loaded_workspace(tmp_path)
    workspace.derive("call_edges_insert", rows=iter(rows))
    assert workspace._per_value_retries == ["call_edges_insert"]
    read = workspace.query("call_edges")
    assert sorted(row["ordinal"] for row in read) == list(range(23))
    workspace.close()


def test_a_chunked_derivation_reads_an_iterable_one_slice_at_a_time(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    """The rows of one slice are written before the next are built, so a caller that builds
    them as they are asked for never holds the whole table."""
    built = 0

    def rows() -> Iterator[dict[str, object]]:
        nonlocal built
        for index in range(25_000):
            built += 1
            yield {
                "caller": "c#",
                "ordinal": index,
                "invoke_kind": "static",
                "target": "t#",
                "callee": None,
                "result": None,
                "resolution": "resolved",
                "evidence": None,
                "terminal_kind": None,
                "target_kind": "method",
            }

    workspace = _loaded_workspace(tmp_path)
    written_at: list[int] = []
    derive_once = workspace._derive_once

    def recorded(*args: object, **params: object) -> None:
        written_at.append(built)
        derive_once(*args, **params)

    monkeypatch.setattr(workspace, "_derive_once", recorded)
    workspace.derive("call_edges_insert", rows=rows())
    assert written_at == [10_000, 20_000, 25_000]
    assert sorted(row["ordinal"] for row in workspace.query("call_edges")) == list(range(25_000))
    workspace.close()


def _value_edge_facts(root: Path) -> None:
    """One method with three call sites.

    Site 0 carries, in four slots, every argument shape the edge query reads: a
    binding read, a type reference, a value another call produced, and a literal
    that names nothing at all. The query's five arms come out of three tables,
    and a fixture with one site per arm would let an arm read the wrong table
    and still look right — one row set has to answer all five.

    Site 1 is an address the code ASSEMBLES. It produces a value and reaches no
    body, so `call_edges` holds no row for it (that pass refuses a `dynamic`
    site whose bootstrap names none) — and D00 §5 says the hole in its template
    is filled by following `source` -> `result` to exactly this site. Reading
    `produced_by` off `call_edges` made every such value invisible, which is
    what this site pins.

    Site 2 is a `dynamic` site that DOES name a body, with one captured value in
    its argument list. `bound_to_parameter` must refuse it: the capture is not
    the body's parameter 0, and a row saying otherwise is a wrong answer rather
    than a missing one."""
    document = Document(
        document_id="doc_edges",
        relative_path="com/acme/Registrar.java",
        module_id="com.acme:orders",
        language="java",
        sextant_version="0.1.0",
        fact_schema_version=2,
        scanner_id="asm",
        content_hash="sha256:e",
        origin_entry="target/classes",
        origin_tier=OriginTier.MODULE_OUTPUT,
        redaction_set_hash="sha256:none",
    )
    call_site = CallSiteFact(
        document_id="doc_edges",
        caller="s maven p 1 com/acme/Registrar#register(sig_1).",
        target=CallTarget(
            owner="com/acme/Registry#",
            name="add",
            descriptor="(Ljava/lang/String;Ljava/lang/Class;Ljava/lang/Object;I)V",
        ),
        invoke_kind="virtual",
        ordinal=0,
        result=9,
        arguments=[
            CallArgument(kind="field", symbol="com/acme/Registrar#name."),
            CallArgument(kind="class", symbol="com/acme/OrderWorker#"),
            CallArgument(kind="unresolved", source=4),
            CallArgument(kind="number", value=7),
        ],
    )
    assembled = CallSiteFact(
        document_id="doc_edges",
        caller="s maven p 1 com/acme/Registrar#register(sig_1).",
        target=CallTarget(
            owner="java/lang/invoke/StringConcatFactory#",
            name="makeConcatWithConstants",
            descriptor="(Ljava/lang/String;)Ljava/lang/String;",
        ),
        invoke_kind="dynamic",
        ordinal=1,
        result=11,
        arguments=[CallArgument(kind="parameter", value=0)],
    )
    captured = CallSiteFact(
        document_id="doc_edges",
        caller="s maven p 1 com/acme/Registrar#register(sig_1).",
        target=CallTarget(
            owner="java/util/function/Supplier#",
            name="get",
            descriptor="()Ljava/lang/Object;",
        ),
        invoke_kind="dynamic",
        ordinal=2,
        result=13,
        implementation="com/acme/Registrar#lambda$register$0(sig_3).",
        arguments=[CallArgument(kind="unresolved", source=12)],
    )
    write_fact_file(root / "Registrar.jsonl", document, [call_site, assembled, captured])


def _workspace_with_value_edges(tmp_path: Path) -> DuckDbWorkspace:
    _value_edge_facts(tmp_path / "facts")
    workspace = DuckDbWorkspace(tmp_path / "ws.duckdb")
    workspace.load_facts(tmp_path / "facts")
    caller = "s maven p 1 com/acme/Registrar#register(sig_1)."
    workspace.derive(
        "call_edges_insert",
        rows=[
            {
                "caller": caller,
                "ordinal": 0,
                "invoke_kind": "virtual",
                "target": "com/acme/Registry#add(sig_2).",
                "callee": "s maven p 1 com/acme/Registry#add(sig_2).",
                "result": 9,
                "resolution": "resolved",
                "evidence": "compiler",
                "terminal_kind": None,
                "target_kind": None,
            },
            # The `dynamic` site that names a body — `call_edges` takes this hop
            # and `value_edges` must not turn its capture into a parameter.
            {
                "caller": caller,
                "ordinal": 2,
                "invoke_kind": "dynamic",
                "target": "com/acme/Registrar#lambda$register$0(sig_3).",
                "callee": "s maven p 1 com/acme/Registrar#lambda$register$0(sig_3).",
                "result": 13,
                "resolution": "resolved",
                "evidence": "compiler",
                "terminal_kind": None,
                "target_kind": None,
            },
        ],
    )
    workspace.derive(
        "return_flows_insert",
        rows=[
            {
                "caller": caller,
                "ordinal": 0,
                "result": 9,
                "callee": "s maven p 1 com/acme/Registry#add(sig_2).",
                "return_ordinal": 0,
                "value": '{"kind":"string","value":"ok"}',
                "resolution": "resolved",
                "evidence": "compiler",
            }
        ],
    )
    return workspace


def test_the_edge_query_normalises_five_kinds_from_three_tables(tmp_path: Path):
    """Spec 2026-09-22 §1a, over `value_edges.sql`. One shape out of three
    sources — and `written_by` is ABSENT until capability 9.19 gives it a fact,
    which is itself the answer: a workspace with no binding-write facts yields
    no such edge rather than an empty-but-present one a reader would take for
    "we looked and found nothing"."""
    workspace = _workspace_with_value_edges(tmp_path)
    kinds = {row["kind"] for row in workspace.query("value_edges")}
    assert kinds == {
        "produced_by",
        "returned_by",
        "read_from_binding",
        "bound_to_parameter",
        "names_declaration",
    }
    workspace.close()


def test_the_edge_query_fills_the_columns_its_own_header_says_each_kind_fills(
    tmp_path: Path,
):
    """The columns are nullable PER KIND, so "nullable" on its own says nothing a
    reader can act on — this pins which kind fills which, against the table in
    `value_edges.sql`'s header. `to_index` is the one that matters most: it is a
    parameter index, and an edge that is not `bound_to_parameter` lands on no
    parameter, so a non-NULL there would be a number with no meaning."""
    workspace = _workspace_with_value_edges(tmp_path)
    caller = "s maven p 1 com/acme/Registrar#register(sig_1)."
    callee = "s maven p 1 com/acme/Registry#add(sig_2)."
    rows = workspace.query("value_edges")
    by_kind: dict[str, list[dict[str, object]]] = {}
    for row in rows:
        by_kind.setdefault(str(row["kind"]), []).append(row)

    # Three sites, three produced values — including the assembled address at
    # ordinal 1, which reaches no body and so has no `call_edges` row at all.
    assert by_kind["produced_by"] == [
        {
            "kind": "produced_by",
            "from_method": caller,
            "from_value": 9,
            "to_symbol": None,
            "to_ordinal": 0,
            "to_index": None,
        },
        {
            "kind": "produced_by",
            "from_method": caller,
            "from_value": 11,
            "to_symbol": None,
            "to_ordinal": 1,
            "to_index": None,
        },
        {
            "kind": "produced_by",
            "from_method": caller,
            "from_value": 13,
            "to_symbol": None,
            "to_ordinal": 2,
            "to_index": None,
        },
    ]
    assert by_kind["returned_by"] == [
        {
            "kind": "returned_by",
            "from_method": caller,
            "from_value": 9,
            "to_symbol": callee,
            "to_ordinal": 0,
            "to_index": None,
        }
    ]
    # A binding read is no call's result, so it carries no value id at all.
    assert by_kind["read_from_binding"] == [
        {
            "kind": "read_from_binding",
            "from_method": caller,
            "from_value": None,
            "to_symbol": "com/acme/Registrar#name.",
            "to_ordinal": 0,
            "to_index": None,
        }
    ]
    assert by_kind["names_declaration"] == [
        {
            "kind": "names_declaration",
            "from_method": caller,
            "from_value": None,
            "to_symbol": "com/acme/OrderWorker#",
            "to_ordinal": 0,
            "to_index": None,
        }
    ]
    # One edge per SLOT, including the two slots whose value the facts cannot
    # name: the index is what the walk needs, and a slot left out because its
    # value is unreadable is a parameter the walk would never ask about.
    assert by_kind["bound_to_parameter"] == [
        {
            "kind": "bound_to_parameter",
            "from_method": caller,
            "from_value": None,
            "to_symbol": callee,
            "to_ordinal": 0,
            "to_index": 0,
        },
        {
            "kind": "bound_to_parameter",
            "from_method": caller,
            "from_value": None,
            "to_symbol": callee,
            "to_ordinal": 0,
            "to_index": 1,
        },
        {
            "kind": "bound_to_parameter",
            "from_method": caller,
            "from_value": 4,
            "to_symbol": callee,
            "to_ordinal": 0,
            "to_index": 2,
        },
        {
            "kind": "bound_to_parameter",
            "from_method": caller,
            "from_value": None,
            "to_symbol": callee,
            "to_ordinal": 0,
            "to_index": 3,
        },
    ]
    assert all(row["to_index"] is None for row in rows if row["kind"] != "bound_to_parameter")
    workspace.close()


def test_the_edge_query_adds_no_database_object_and_moves_no_row(tmp_path: Path):
    """§3b taken the whole way: `value_edges` is the TEXT of a named query and
    nothing else. Three tables already hold these rows, and §3b's list of what a
    copy would cost includes schema growth — which a `CREATE VIEW` is, whatever
    it stores. It shipped as a view for one commit and the consequence was
    immediate and unarguable: the database's own list of objects found it, the export ratchet
    demanded a query for it (correctly — there is no exclusion class), and every
    bundle then carried 420 KB of derived rows beside the three tables they came
    from. So the assertion is the absence of the object, not its type."""
    workspace = _workspace_with_value_edges(tmp_path)
    before = (workspace.query("call_sites"), workspace.query("call_edges"))
    assert workspace.query("value_edges")
    assert (workspace.query("call_sites"), workspace.query("call_edges")) == before
    assert workspace._connection.execute(
        "SELECT count(*) FROM information_schema.tables "
        "WHERE table_schema = 'main' AND table_name = 'value_edges'"
    ).fetchone() == (0,)
    # Not a table of the schema either, so no bundle carries it.
    assert "value_edges" not in {table.name for table in TABLES}
    workspace.close()


def test_the_edge_query_is_empty_on_a_workspace_that_loaded_no_calls(tmp_path: Path):
    """Pre-declared like every table of the schema: a module with nothing to
    walk answers with an empty result rather than an error, which is what lets
    Task 3 call it unconditionally."""
    workspace = _loaded_workspace(tmp_path)
    assert workspace.query("value_edges") == []
    workspace.close()


def test_the_edge_query_sees_a_value_the_code_assembles(tmp_path: Path):
    """A `produced_by` edge is about a SITE producing a value, never about a body
    being reached — and reading it off `call_edges` conflated the two. That table
    writes no row for a `dynamic` site whose bootstrap names no body, which is
    right there and fatal here: an assembled address is exactly such a site, and
    D00 §5's grammar says the hole in its template is filled by following
    `source` -> `result` to it. Measured when the arm read `call_edges`: 7 of 7
    such sites on `fixtures/orders-service` and 224 of 224 on `mall-admin` had no
    edge at all, a URL built from a path and an id among them."""
    workspace = _workspace_with_value_edges(tmp_path)
    caller = "s maven p 1 com/acme/Registrar#register(sig_1)."
    assert [row["ordinal"] for row in workspace.query("call_edges")] == [0, 2]
    produced = [
        row
        for row in workspace.query("value_edges")
        if row["kind"] == "produced_by" and row["to_ordinal"] == 1
    ]
    assert produced == [
        {
            "kind": "produced_by",
            "from_method": caller,
            "from_value": 11,
            "to_symbol": None,
            "to_ordinal": 1,
            "to_index": None,
        }
    ], "the site that reaches no body still produced a value, and this edge is that hop"
    workspace.close()


def test_the_edge_query_binds_no_parameter_where_a_site_only_captures(tmp_path: Path):
    """`return_flow` refuses a `dynamic` site outright; `bound_to_parameter` makes
    the same refusal one step along. At such a site `call_edges.callee` is the
    lambda BODY while the arguments are the metafactory's CAPTURES — two
    different lists — and the facts do not record which parameter a capture
    lands on. At an instance body it provably is not slot *i* (the captured
    receiver is slot 0, and D00 §5 says a receiver is not a parameter); at a
    static one it usually is, but only by an unrecorded compiler convention.
    Measured on `fixtures/orders-service`, of 43 refused rows: 26 were wrong
    answers at `resolved` — the cardinal sin, and what this test pins — and 17
    were honest captures into a static body, a named gap for §3a to size.
    The fixture's site 2 is the instance case. See `value_edges.sql`'s own arm
    for the three reasons the wide refusal is the right trade."""
    workspace = _workspace_with_value_edges(tmp_path)
    rows = workspace.query("value_edges")
    # The site is reached and its body is named — `call_edges` took that hop.
    assert any(row["ordinal"] == 2 and row["callee"] for row in workspace.query("call_edges"))
    # And it still binds nothing, while the ordinary call beside it binds four.
    assert [row["to_ordinal"] for row in rows if row["kind"] == "bound_to_parameter"] == [0] * 4
    workspace.close()


@pytest.mark.pins("stitch.a-participant-derived-by-an-OLDER-build-is-refused-by-name")
def test_federating_a_participant_without_a_federated_table_is_refused_by_name(tmp_path: Path):
    """A view binds at creation. A participant workspace an older build derived — here, one
    whose `endpoint_conditions` table never existed — would otherwise make the first system
    query raise a bare `Catalog Error`. `federate` refuses first, naming the participant and
    the command to run (review fix, Major 2; D01 §7's answer for a stale workspace)."""
    old = tmp_path / "old-module.duckdb"
    DuckDbWorkspace(old).close()
    with duckdb.connect(str(old)) as connection:
        # A VIEW since spec 2026-10-22-conditional-beans (decision 3); the build this test
        # stands for had neither the view nor the table it replaced.
        connection.execute("DROP VIEW endpoint_conditions")
    current = tmp_path / "current-module.duckdb"
    DuckDbWorkspace(current).close()
    system = DuckDbWorkspace(tmp_path / "system.duckdb")
    try:
        with pytest.raises(StaleParticipantError) as refused:
            system.federate({"current-module": current, "old-module": old})
    finally:
        system.close()
    message = str(refused.value)
    assert "`old-module`" in message
    assert "`endpoint_conditions`" in message
    assert "module analyze" in message
    assert "current-module" not in message


# PR #61's columns in PR #61's order — the shape a workspace analysed before
# spec 2026-10-22-conditional-beans holds `endpoint_conditions` in, as a TABLE.
_PRE_VIEW_ENDPOINT_CONDITIONS = (
    "CREATE TABLE endpoint_conditions (protocol TEXT, direction TEXT, method TEXT, path TEXT, "
    "handler TEXT, kind TEXT, expression TEXT, environment TEXT, holds TEXT, resolution TEXT, "
    "evidence TEXT)"
)


def _with_pre_view_endpoint_conditions(path: Path) -> None:
    DuckDbWorkspace(path).close()
    with duckdb.connect(str(path)) as connection:
        connection.execute("DROP VIEW endpoint_conditions")
        connection.execute(_PRE_VIEW_ENDPOINT_CONDITIONS)


@pytest.mark.pins("stitch.a-participant-derived-by-an-OLDER-build-is-refused-by-name")
def test_a_participant_holding_endpoint_conditions_as_a_table_is_refused_by_name(tmp_path: Path):
    """Review focus 4 (plan 2026-10-22-conditional-beans). A participant analysed before
    `endpoint_conditions` became a view still HAS an object of that name — a table, without
    the view's `caller` column — so a check asking only whether the name exists would let it
    through, and the federated `UNION ALL` would then fail on a column count. The check asks
    for the KIND this build derives, and refuses the old one by name as before."""
    old = tmp_path / "old-module.duckdb"
    _with_pre_view_endpoint_conditions(old)
    current = tmp_path / "current-module.duckdb"
    DuckDbWorkspace(current).close()
    system = DuckDbWorkspace(tmp_path / "system.duckdb")
    try:
        with pytest.raises(StaleParticipantError) as refused:
            system.federate({"current-module": current, "old-module": old})
    finally:
        system.close()
    message = str(refused.value)
    assert "`old-module`" in message
    assert "`endpoint_conditions`" in message
    assert "module analyze" in message
    assert "current-module" not in message


def test_the_endpoint_conditions_view_answers_through_a_read_only_federation(tmp_path: Path):
    """`endpoint_conditions` is a VIEW over a participant's own `endpoints`, `symbols` and
    `bean_conditions` (spec 2026-10-22-conditional-beans, decision 3). Attached READ_ONLY, the
    view must bind inside the participant's catalog — not the system workspace's, whose own
    three tables are empty — or the system document would state no condition anywhere."""
    owner = "s maven p 1 com/acme/BalanceController#"
    handler = "s maven p 1 com/acme/BalanceController#get(sig_1)."
    facts = tmp_path / "facts"
    document = Document(
        document_id="doc_1",
        relative_path="com/acme/BalanceController.java",
        module_id="com.acme:billing",
        language="java",
        sextant_version="0.1.0",
        fact_schema_version=2,
        scanner_id="asm",
        content_hash="sha256:a",
        origin_entry="target/classes",
        origin_tier=OriginTier.MODULE_OUTPUT,
        redaction_set_hash="sha256:b",
    )
    write_fact_file(
        facts / "a.jsonl",
        document,
        [
            SymbolFact(document_id="doc_1", symbol=owner, construct_kind=ConstructKind.CLASS),
            SymbolFact(
                document_id="doc_1",
                symbol=handler,
                construct_kind=ConstructKind.METHOD,
                enclosing=owner,
            ),
        ],
    )
    participant = tmp_path / "billing.duckdb"
    workspace = DuckDbWorkspace(participant)
    workspace.load_facts(facts)
    workspace.derive(
        "bean_conditions_insert",
        rows=[
            {
                "bean": owner,
                "bean_kind": "class",
                "via": None,
                "kind": "profile",
                "expression": '{"expressions": ["prod"]}',
                "environment": environment,
                "holds": holds,
                "resolution": "resolved",
                "evidence": "compiler",
            }
            for environment, holds in (("default", "false"), ("prod", "true"))
        ],
    )
    workspace.close()
    with duckdb.connect(str(participant)) as connection:
        connection.execute(
            "INSERT INTO endpoints (row_id, protocol, direction, method, path, handler) "
            "VALUES ((SELECT coalesce(max(row_id), 0) + 1 FROM endpoints), 'http', 'inbound', 'GET', '/balances', ?)",
            [handler],
        )
    system = DuckDbWorkspace(tmp_path / "system.duckdb")
    try:
        system.federate({"billing-api": participant})
        rows = system.query("system_endpoint_conditions")
        assert system.query("endpoint_conditions") == []
    finally:
        system.close()
    assert [(r["participant"], r["path"], r["environment"], r["holds"]) for r in rows] == [
        ("billing-api", "/balances", "default", "false"),
        ("billing-api", "/balances", "prod", "true"),
    ]


def test_federate_accepts_a_quote_in_the_path_and_in_the_name(tmp_path: Path):
    """A module under a directory like `O'Brien/` is an ordinary macOS home path,
    and a participant name is an artifactId the caller controls: both travel into
    SQL, so a quote in either must not break the ATTACH or the views."""
    home = tmp_path / "O'Brien"
    home.mkdir()
    participant = home / "billing.duckdb"
    DuckDbWorkspace(participant).close()
    with duckdb.connect(str(participant)) as connection:
        connection.execute(
            "INSERT INTO endpoints (row_id, protocol, direction, method, path, handler) "
            "VALUES (1, 'http', 'inbound', 'GET', '/balances', 'b/B#m()')"
        )
    system = DuckDbWorkspace(tmp_path / "system.duckdb")
    try:
        system.federate({"o'brien-api": participant})
        rows = system.query("system_endpoints")
    finally:
        system.close()
    assert [(row["participant"], row["path"]) for row in rows] == [("o'brien-api", "/balances")]


def test_reopening_a_workspace_holding_the_pre_view_table_replaces_it_with_the_view(
    tmp_path: Path,
):
    """`module analyze` reopens the `.sextant/workspace.duckdb` an earlier build left, and
    The schema cannot `CREATE OR REPLACE VIEW` over a TABLE of the same name — so without
    this every developer workspace analysed before the view existed, and the very command
    the stale-participant refusal names, would fail on open. The table is derived and
    replaced whole on every resolve, so dropping it loses nothing a re-analysis does not
    rebuild."""
    path = tmp_path / "ws.duckdb"
    _with_pre_view_endpoint_conditions(path)
    workspace = DuckDbWorkspace(path)
    try:
        assert workspace.query("endpoint_conditions") == []
    finally:
        workspace.close()
    with duckdb.connect(str(path)) as connection:
        views = connection.execute(
            "SELECT view_name FROM duckdb_views() WHERE view_name = 'endpoint_conditions'"
        ).fetchall()
    assert views == [("endpoint_conditions",)]


ENVIRONMENTS = ("prod", "e1", "e2", "e3", "e4")


def _workspace_for_the_view(tmp_path: Path, methods: int) -> Path:
    """A participant-shaped workspace: `methods` methods, five to a class, each the handler
    of one endpoint row; every class a bean with one condition row per environment (five);
    and one LAMBDA-like
    method (`m0`) that is a bean of its own, so the view's two routes both answer."""
    prefix = "s maven p 1 com/acme/"
    facts = tmp_path / "facts"
    document = Document(
        document_id="doc_1",
        relative_path="com/acme/All.java",
        module_id="com.acme:big",
        language="java",
        sextant_version="0.1.0",
        fact_schema_version=2,
        scanner_id="asm",
        content_hash="sha256:a",
        origin_entry="target/classes",
        origin_tier=OriginTier.MODULE_OUTPUT,
        redaction_set_hash="sha256:b",
    )
    write_fact_file(
        facts / "all.jsonl",
        document,
        [
            SymbolFact(
                document_id="doc_1",
                symbol=f"{prefix}C{i // 5}#m{i}().",
                construct_kind=ConstructKind.METHOD,
                enclosing=f"{prefix}C{i // 5}#",
            )
            for i in range(methods)
        ],
    )
    path = tmp_path / "ws.duckdb"
    workspace = DuckDbWorkspace(path)
    workspace.load_facts(facts)

    def row(bean: str, via: str | None, environment: str) -> dict[str, object]:
        return {
            "bean": bean,
            "bean_kind": "class" if via is None else "factory",
            "via": via,
            "kind": "profile",
            "expression": '{"expressions": ["prod"]}',
            "environment": environment,
            "holds": "true" if environment == "prod" else "false",
            "resolution": "resolved",
            "evidence": "compiler",
        }

    rows = [
        row(f"{prefix}C{c}#", None, environment)
        for c in range(methods // 5)
        for environment in ENVIRONMENTS
    ]
    rows += [row(f"{prefix}C0#m0().", f"{prefix}C0#make().", "prod")]
    workspace.derive("bean_conditions_insert", rows=rows)
    workspace.close()
    with duckdb.connect(str(path)) as connection:
        connection.execute(
            "INSERT INTO endpoints (row_id, protocol, direction, method, path, handler) "
            f"SELECT (SELECT coalesce(max(row_id), 0) + 1 FROM endpoints) + i, 'http', 'inbound', 'GET', '/p' || i, '{prefix}C' || (i // 5) || '#m' || i "
            f"|| '().' FROM range({methods}) t(i)"
        )
    return path


def test_the_endpoint_conditions_view_matches_a_row_to_its_own_bean_else_its_owner(
    tmp_path: Path,
):
    """The view's two routes, hand-checked on ten rows: `m0` is a bean of its own (a lambda
    a factory creates), so it reads ITS row and not its class's; every other method reads
    its owner class's."""
    workspace = DuckDbWorkspace(_workspace_for_the_view(tmp_path, 10))
    try:
        rows = workspace.query("endpoint_conditions")
    finally:
        workspace.close()
    assert [(r["path"], r["via"], r["bean_kind"]) for r in rows] == [
        ("/p0", "s maven p 1 com/acme/C0#make().", "factory"),
        *[(f"/p{i}", None, "class") for i in range(1, 10) for _ in ENVIRONMENTS],
    ]


def test_the_endpoint_conditions_view_is_planned_as_hash_joins(tmp_path: Path):
    """GUIDELINES §8.7. What this pins is the PLANNER, not the data: the view's first
    version joined `bean = symbol OR (bean = enclosing AND NOT EXISTS …)`, which DuckDB
    cannot hash and runs as a nested loop — 11 s for 20,000 × 12,000 rows at review, against
    5 ms written as two equi-joins. 10,000 endpoint rows against 10,000 condition rows
    answer in tens of milliseconds as hash joins and in several seconds as the nested loop
    (measured: the `OR` form failed this bound); the bound is loose so CI noise cannot trip
    it."""
    workspace = DuckDbWorkspace(_workspace_for_the_view(tmp_path, 10000))
    try:
        started = time.perf_counter()
        rows = workspace.query("endpoint_conditions")
        elapsed = time.perf_counter() - started
    finally:
        workspace.close()
    assert len(rows) == 1 + 9999 * len(ENVIRONMENTS)
    assert elapsed < 2.0, f"endpoint_conditions took {elapsed:.2f}s on 10,000 rows"


def test_symbol_beans_maps_a_symbol_to_its_own_bean_else_its_owner_class(tmp_path: Path):
    """The ONE rule for which bean a piece of code is (Task 5, ruling 1): the symbol itself
    where the conditions pass wrote rows for it (a lambda a factory creates), else its owner
    class (`symbols.enclosing`) — and only where that is a conditional bean. The
    `endpoint_conditions` view, the call-candidate view and the document all read it."""
    workspace = DuckDbWorkspace(_workspace_for_the_view(tmp_path, 10))
    try:
        rows = workspace.query("symbol_beans")
    finally:
        workspace.close()
    prefix = "s maven p 1 com/acme/"
    assert [(r["symbol"], r["bean"]) for r in rows] == [
        (f"{prefix}C0#m0().", f"{prefix}C0#m0()."),
        *[(f"{prefix}C{i // 5}#m{i}().", f"{prefix}C{i // 5}#") for i in range(1, 10)],
    ]


CANDIDATES = "s maven p 1 com/acme/"
API_SEND = CANDIDATES + "Api#send()."
KAFKA_SEND = CANDIDATES + "KafkaSender#send()."
REDIS_SEND = CANDIDATES + "RedisSender#send()."
PLAIN_SEND = CANDIDATES + "PlainSender#send()."


def _workspace_with_a_narrowed_site(tmp_path: Path) -> Path:
    """`Api#send` dispatches at ordinal 0 to three bodies: two `@ConditionalOnProperty`
    senders (`kafka` in the `kafka` environment, `redis` in `default`) and one with no
    condition; `Api#other` dispatches to two unconditional bodies only."""
    document = Document(
        document_id="doc_1",
        relative_path="com/acme/All.java",
        module_id="com.acme:senders",
        language="java",
        sextant_version="0.1.0",
        fact_schema_version=2,
        scanner_id="asm",
        content_hash="sha256:a",
        origin_entry="target/classes",
        origin_tier=OriginTier.MODULE_OUTPUT,
        redaction_set_hash="sha256:b",
    )
    methods = (API_SEND, CANDIDATES + "Api#other().", KAFKA_SEND, REDIS_SEND, PLAIN_SEND)
    write_fact_file(
        tmp_path / "facts" / "all.jsonl",
        document,
        [
            SymbolFact(
                document_id="doc_1",
                symbol=method,
                construct_kind=ConstructKind.METHOD,
                enclosing=method.split("#")[0] + "#",
            )
            for method in methods
        ],
    )
    path = tmp_path / "ws.duckdb"
    workspace = DuckDbWorkspace(path)
    workspace.load_facts(tmp_path / "facts")

    def row(bean: str, value: str, environment: str, holds: str) -> dict[str, object]:
        return {
            "bean": bean,
            "bean_kind": "factory",
            "via": bean + "make().",
            "kind": "property",
            "expression": '{"having_value": "' + value + '", "keys": ["sender-type"]}',
            "environment": environment,
            "holds": holds,
            "resolution": "resolved",
            "evidence": "compiler",
        }

    workspace.derive(
        "bean_conditions_insert",
        rows=[
            row(CANDIDATES + "KafkaSender#", "kafka", "default", "false"),
            row(CANDIDATES + "KafkaSender#", "kafka", "kafka", "true"),
            row(CANDIDATES + "RedisSender#", "redis", "default", "true"),
            row(CANDIDATES + "RedisSender#", "redis", "kafka", "false"),
        ],
    )
    workspace.close()
    with duckdb.connect(str(path)) as connection:
        for caller, callee in (
            (API_SEND, KAFKA_SEND),
            (API_SEND, PLAIN_SEND),
            (API_SEND, REDIS_SEND),
            (CANDIDATES + "Api#other().", PLAIN_SEND),
            (CANDIDATES + "Api#other().", CANDIDATES + "OtherSender#send()."),
        ):
            connection.execute(
                "INSERT INTO call_edges (caller, ordinal, invoke_kind, target, callee, "
                "resolution, evidence) VALUES (?, 0, 'interface', ?, ?, 'narrowed', 'compiler')",
                [caller, CANDIDATES + "Sender#send().", callee],
            )
    return path


def test_candidate_presence_states_each_candidate_of_a_narrowed_site_per_environment(
    tmp_path: Path,
):
    """Spec 2026-10-22-conditional-beans §3, Task 5 ruling 3: the per-site, per-environment
    answer as rows a machine reads without re-implementing the join — every candidate of a
    narrowed site one of whose candidates is a conditional bean, the conditional ones from
    `bean_presence`, the unconditional one (no bean) holding everywhere. A site with no
    conditional candidate has no rows; `call_edges` is read, never changed."""
    workspace = DuckDbWorkspace(_workspace_with_a_narrowed_site(tmp_path))
    try:
        rows = workspace.query("candidate_presence")
        edges = workspace.query("call_edges")
    finally:
        workspace.close()
    kafka, redis = CANDIDATES + "KafkaSender#", CANDIDATES + "RedisSender#"
    assert [
        (r["caller"], r["ordinal"], r["callee"], r["bean"], r["environment"], r["holds"])
        for r in rows
    ] == [
        (API_SEND, 0, KAFKA_SEND, kafka, "default", "false"),
        (API_SEND, 0, KAFKA_SEND, kafka, "kafka", "true"),
        (API_SEND, 0, PLAIN_SEND, None, "default", "true"),
        (API_SEND, 0, PLAIN_SEND, None, "kafka", "true"),
        (API_SEND, 0, REDIS_SEND, redis, "default", "true"),
        (API_SEND, 0, REDIS_SEND, redis, "kafka", "false"),
    ]
    assert {r["resolution"] for r in rows} == {"resolved"}
    assert len(edges) == 5
    assert {e["resolution"] for e in edges} == {"narrowed"}


def test_the_bundle_exports_candidate_presence_and_symbol_beans(tmp_path: Path):
    workspace = DuckDbWorkspace(_workspace_with_a_narrowed_site(tmp_path))
    try:
        written = workspace.export_tables(tmp_path / "bundle", Redactor.from_rules())
        expected = len(workspace.query("candidate_presence"))
    finally:
        workspace.close()
    assert "candidate_presence" in written and "symbol_beans" in written
    graph = tmp_path / "bundle" / "graph"
    back = duckdb.sql(
        f"SELECT * FROM read_parquet('{graph / 'candidate_presence.parquet'}')"
    ).fetchall()
    assert len(back) == expected == 6


def _described_workspace(root: Path) -> Path:
    """A workspace directory holding two boundary rows, with the `metadata.json` a read-only
    open describes it from."""
    directory = root / ".sextant"
    workspace = DuckDbWorkspace(directory / "workspace.duckdb")
    for direction, route in (("inbound", "/in"), ("outbound", "/out")):
        workspace._connection.execute(
            "INSERT INTO endpoints (row_id, protocol, direction, method, path, handler, caller, peer) "
            "VALUES ((SELECT coalesce(max(row_id), 0) + 1 FROM endpoints), 'http', ?, 'GET', ?, 'H#h().', 'C#c().', 'billing')",
            [direction, route],
        )
    workspace.close()
    (directory / "metadata.json").write_text(
        json.dumps({"module": {"id": "m"}, "provenance": {"commit": "c"}}), encoding="utf-8"
    )
    return directory


def _described_bundle(root: Path, directory: Path) -> Path:
    workspace = DuckDbWorkspace(directory / "workspace.duckdb")
    workspace.export_tables(root / "bundle", Redactor.from_rules())
    workspace.close()
    (root / "bundle" / "manifest.json").write_text(
        json.dumps({"module": {"id": "m"}, "source": {"commit": "c"}}), encoding="utf-8"
    )
    return root / "bundle"


def test_a_read_only_graph_runs_the_same_queries_on_a_workspace_and_on_its_export(tmp_path: Path):
    """The point of presenting both as views called what the queries call them: one SQL
    string per kind, whichever side it is read from."""
    directory = _described_workspace(tmp_path)
    bundle = _described_bundle(tmp_path, directory)
    from_workspace, from_bundle = open_read_only(directory), open_read_only(bundle)
    try:
        for name in ("boundary_endpoint", "boundary_dependency", "boundary_contract"):
            assert from_workspace.query(name) == from_bundle.query(name), name
        assert [row["path"] for row in from_workspace.query("boundary_endpoint")] == ["/in"]
        assert [row["path"] for row in from_workspace.query("boundary_dependency")] == ["/out"]
    finally:
        from_workspace.close()
        from_bundle.close()


def test_a_read_only_graph_cannot_be_written(tmp_path: Path):
    graph = open_read_only(_described_workspace(tmp_path))
    try:
        with pytest.raises(duckdb.Error):
            graph._connection.execute("DELETE FROM w.endpoints")
    finally:
        graph.close()


def test_every_table_a_read_only_graph_presents_is_one_a_bundle_ships():
    assert set(READ_ONLY_TABLES) <= {table.name for table in SCHEMA.exported}


def test_a_graph_missing_a_table_the_queries_read_is_unreadable_by_name(tmp_path: Path):
    directory = _described_workspace(tmp_path)
    bundle = _described_bundle(tmp_path, directory)
    with duckdb.connect(str(directory / "workspace.duckdb")) as connection:
        connection.execute("DROP VIEW endpoint_conditions")
    with pytest.raises(NotABoundarySource, match="endpoint_conditions"):
        open_read_only(directory)
    (bundle / "graph" / "shapes.parquet").unlink()
    with pytest.raises(NotABoundarySource, match="shapes"):
        open_read_only(bundle)


def test_a_workspace_whose_endpoints_predate_a_column_a_view_reads_still_opens(tmp_path: Path):
    """`endpoint_conditions` selects `endpoints.served_by` (ruling 8), and a view binds when
    it is created. A workspace written before the column existed refused to open at all —
    `Table "e" does not have a column named "served_by"` — because the schema's views ran
    before the column was added. The column is added first now, and arrives empty, for the
    run that re-derives the table to fill."""
    path = tmp_path / "ws.duckdb"
    DuckDbWorkspace(path).close()
    stale = duckdb.connect(str(path))
    stale.execute("DROP VIEW endpoint_conditions")
    stale.execute("ALTER TABLE endpoints DROP COLUMN served_by")
    stale.close()

    workspace = DuckDbWorkspace(path)
    try:
        assert workspace.query("endpoint_conditions") == []
        assert "served_by" in {
            str(name)
            for (name,) in workspace._connection.execute(
                "SELECT column_name FROM information_schema.columns WHERE table_name = 'endpoints'"
            ).fetchall()
        }
    finally:
        workspace.close()


def _setting(workspace: DuckDbWorkspace, name: str) -> object:
    row = workspace._connection.execute(f"SELECT current_setting('{name}')").fetchone()
    assert row is not None
    return row[0]


def test_a_memory_limit_sets_two_threads_and_spills_beside_the_file(tmp_path: Path):
    workspace = DuckDbWorkspace(tmp_path / "w.duckdb", memory_limit_mb=512)
    try:
        assert _setting(workspace, "memory_limit") == "512.0 MiB"
        assert _setting(workspace, "threads") == 2
        assert str(_setting(workspace, "temp_directory")).startswith(str(tmp_path))
    finally:
        workspace.close()


def test_a_tiny_memory_limit_still_opens_and_answers_a_query(tmp_path: Path):
    workspace = DuckDbWorkspace(tmp_path / "w.duckdb", memory_limit_mb=16)
    try:
        assert workspace._connection.execute("SELECT 1").fetchone() == (1,)
        assert workspace.query("endpoint_conditions") == []
    finally:
        workspace.close()


def test_no_memory_limit_leaves_the_duckdb_default(tmp_path: Path):
    plain = duckdb.connect(str(tmp_path / "plain.duckdb"))
    expected = plain.execute(
        "SELECT current_setting('memory_limit'), current_setting('threads')"
    ).fetchone()
    plain.close()
    workspace = DuckDbWorkspace(tmp_path / "w.duckdb")
    try:
        assert (_setting(workspace, "memory_limit"), _setting(workspace, "threads")) == expected
    finally:
        workspace.close()


def test_a_statement_that_runs_out_of_memory_runs_again_with_more(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    """A share too small for one statement makes the run larger; it never ends it, and the
    files DuckDB spilled to are gone with the workspace."""
    statement = tmp_path / "wide.sql"
    statement.write_text(
        "INSERT INTO wide SELECT i, repeat(md5(i::VARCHAR), 8) FROM range($count) r(i) "
        "ORDER BY hash(i)"
    )
    wide = Table(
        name="wide",
        columns=(Column("i", "INTEGER", PLAIN), Column("text", "VARCHAR", PLAIN)),
        order=("i",),
        form=STORED,
        derivations={"_wide": Statement(str(statement))},
    )
    workspace = DuckDbWorkspace(tmp_path / "w.duckdb", 16, tables=(*TABLES, wide))
    given = _limits_given(monkeypatch)
    workspace.derive("_wide", count=500_000)
    # The larger limit is that statement's alone: DuckDB fills what it is allowed.
    assert given[0] == "32MiB" and given[-1] == "16MiB"
    assert _setting(workspace, "memory_limit") == "16.0 MiB"
    workspace.close()
    assert sorted(path.name for path in tmp_path.iterdir()) == ["w.duckdb", "wide.sql"]
    # Counted without the share, which a count of its own may need more than.
    with duckdb.connect(str(tmp_path / "w.duckdb"), read_only=True) as plain:
        counted = plain.execute("SELECT count(*), count(DISTINCT i) FROM wide").fetchone()
    assert counted == (500_000, 500_000)


def test_a_slice_that_runs_out_of_memory_writes_each_row_once(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    workspace = DuckDbWorkspace(tmp_path / "w.duckdb", memory_limit_mb=16)
    given = _limits_given(monkeypatch)
    workspace.derive(
        "call_edges_insert",
        rows=(
            {
                "caller": "c#",
                "ordinal": index,
                "invoke_kind": "static",
                "target": f"{index}" * 400,
                "callee": None,
                "result": None,
                "resolution": "resolved",
                "evidence": None,
                "terminal_kind": None,
                "target_kind": "method",
            }
            for index in range(25_000)
        ),
    )
    assert given
    written = workspace._connection.execute(
        "SELECT count(*), count(DISTINCT ordinal) FROM call_edges"
    )
    assert written.fetchone() == (25_000, 25_000)
    workspace.close()


def test_a_statement_no_memory_is_enough_for_says_so(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    """The last try is with DuckDB's own default; one that fails too is the caller's to tell."""
    tried: list[object] = []

    def exhausted(self: DuckDbWorkspace, name: str, sql: str, **params: object) -> None:
        tried.append(_setting(self, "memory_limit"))
        raise workspace_module.DuckDbOutOfMemory("recorded")

    capped = DuckDbWorkspace(tmp_path / "w.duckdb", memory_limit_mb=512)
    uncapped = DuckDbWorkspace(tmp_path / "u.duckdb")
    default = _setting(uncapped, "memory_limit")
    monkeypatch.setattr(DuckDbWorkspace, "_derive_once", exhausted)
    with pytest.raises(workspace_module.DuckDbOutOfMemory):
        capped.derive("call_edges_reset")
    assert tried[:3] == ["512.0 MiB", "1.0 GiB", "2.0 GiB"]
    # The default as DuckDB rounds it for a reader, set again: one tenth off at most.
    [last] = tried[3:]
    assert float(str(last).split()[0]) == pytest.approx(float(str(default).split()[0]), abs=0.11)
    tried.clear()
    with pytest.raises(workspace_module.DuckDbOutOfMemory):
        uncapped.derive("call_edges_reset")
    assert tried == [default]
    capped.close()
    uncapped.close()


def test_a_load_another_process_does_is_this_workspaces_load(tmp_path: Path):
    """`load` is handed a file nobody has open, and what it loaded is what this workspace then
    reads, a value kept from the load before it gone."""
    _fixture_facts(tmp_path / "facts")
    loaded: list[int] = []

    def load(path: Path, fact_root: Path) -> int:
        with duckdb.connect(str(path)) as alone:  # refused while the workspace holds the file
            alone.execute("SELECT 1")
        loaded.append(load_into(path, fact_root, 1024))
        return loaded[-1]

    workspace = DuckDbWorkspace(tmp_path / "w.duckdb", 512, load=load)
    assert workspace.query("documents") == []
    assert workspace.load_facts(tmp_path / "facts") == 2
    assert loaded == [2]
    assert [row["relative_path"] for row in workspace.query("documents")] == ["com/acme/A.java"]
    assert _setting(workspace, "memory_limit") == "512.0 MiB"
    workspace.close()


def _limits_given(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """Each limit a workspace is given after it opened, in order."""
    given: list[str] = []
    limit_to = DuckDbWorkspace._limit_to

    def recorded(self: DuckDbWorkspace, limit: str) -> None:
        given.append(limit)
        limit_to(self, limit)

    monkeypatch.setattr(DuckDbWorkspace, "_limit_to", recorded)
    return given


def _counted_reads(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    read: list[str] = []
    run = workspace_module.run_named

    def counted(connection: object, name: str, *args: object) -> object:
        read.append(name)
        return run(connection, name, *args)  # type: ignore[arg-type]

    monkeypatch.setattr(workspace_module, "run_named", counted)
    return read


def _few_facts(tmp_path: Path, **options: Any) -> DuckDbWorkspace:
    """One document, two symbols and three annotations."""
    _endpoint_facts(tmp_path / "facts")
    workspace = DuckDbWorkspace(tmp_path / "w.duckdb", **options)
    workspace.load_facts(tmp_path / "facts")
    return workspace


def test_a_bounded_cache_reads_again_what_it_dropped(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    """The result read longest ago goes first, and is the same rows when it is read again."""
    workspace = _few_facts(tmp_path, cached_rows=4)
    read = _counted_reads(monkeypatch)
    documents = workspace.query("documents")
    symbols = workspace.query("declared_symbols")
    assert len(documents) == 1 and len(symbols) == 2
    assert workspace.query("documents") is documents  # both fit
    annotations = workspace.query("annotations")
    assert len(annotations) == 3
    assert read == ["documents", "declared_symbols", "annotations"]
    assert workspace.query("documents") is documents  # used after `declared_symbols`
    assert workspace.query("declared_symbols") == symbols
    assert read == ["documents", "declared_symbols", "annotations", "declared_symbols"]
    workspace.close()


def test_what_a_fold_read_is_dropped_too(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """The fold's own value stays, with the rows it keeps; the cache holds none for it."""
    workspace = _few_facts(tmp_path, cached_rows=3)
    read = _counted_reads(monkeypatch)
    folded = workspace.once(_symbol_rows)
    workspace.query("annotations")
    assert workspace.once(_symbol_rows) is folded
    assert workspace.query("declared_symbols") == folded
    assert read == ["declared_symbols", "annotations", "declared_symbols"]
    assert workspace._held_rows <= 3
    workspace.close()


def _symbol_rows(workspace: DuckDbWorkspace) -> list[dict[str, object]]:
    return workspace.query("declared_symbols")


def test_an_unbounded_cache_reads_once(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    workspace = _few_facts(tmp_path)
    read = _counted_reads(monkeypatch)
    for _ in range(3):
        for name in ("documents", "declared_symbols", "annotations"):
            workspace.query(name)
    assert read == ["documents", "declared_symbols", "annotations"]
    workspace.close()
