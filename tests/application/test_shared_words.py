"""What the blocks of a catalog that several readers share say, each read by its one owner: the
answer for each spelling of nothing."""

from collections.abc import Callable
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any

import pytest
from resolving import derive_endpoint_shapes, derive_endpoints
from test_shapes import _MODULE, _annotation, _document, _signature, _string, _type, _write

from sextant.application.ports.catalogs import Catalog, CatalogError
from sextant.application.resolve.base.run import Resolve
from sextant.application.resolve.passes.declared_catalogs import declared_catalogs
from sextant.application.resolve.passes.request_requirements import record_request_requirements
from sextant.application.resolve.rules import request_reads as request_reads_module
from sextant.application.resolve.rules.client_keys import ClientKeys, client_keys_of
from sextant.application.resolve.rules.request_params import (
    AnnotatedParam,
    CallParam,
    RequestParams,
    Spelling,
    UnmarkedParam,
    WrittenAs,
    request_params_of,
)
from sextant.application.resolve.rules.request_reads import (
    RequestRead,
    Then,
    request_reads,
    request_reads_of,
)
from sextant.application.resolve.shapes import contracts
from sextant.application.resolve.shapes.call_words import field_sources_of, type_carriers_of
from sextant.application.resolve.shapes.chain_entries import chain_words
from sextant.application.resolve.shapes.client_base_key import client_base_of
from sextant.application.resolve.shapes.inbound_routes import (
    WORDS,
    path_join_of,
    verbless_serves_of,
)
from sextant.application.resolve.shapes.made_by import made_by_of
from sextant.application.resolve.shapes.marker_keys import RequiredWhen
from sextant.application.resolve.shapes.mount_rules import MountRules, mount_rules_of
from sextant.application.resolve.shapes.pass_through import pass_through_of
from sextant.application.resolve.shapes.request_body import RequestBody, request_body_of
from sextant.ingress.catalogs.yaml_source import YamlCatalogSource
from sextant.resources import catalogs_dir
from sextant.storage.duckdb.workspace import DuckDbWorkspace


def _mount_rules(catalog: Catalog) -> MountRules | None:
    """`mount_rules_of` with the catalog's own chain, as `fluent` asks it."""
    return mount_rules_of(catalog, chain_words(catalog))


def _path_join(catalog: Catalog) -> str | None:
    """`path_join` as `fluent` reads it: from the mount rules where the catalog mounts."""
    rules = _mount_rules(catalog)
    return rules.path_join if rules else path_join_of(catalog, mounts=False)


def _written(**matches: Any) -> Catalog:
    return Catalog(
        id="invented",
        style="fluent",
        protocol="http",
        direction="inbound",
        requires=(),
        matches=matches,
        source=Path("tests/invented.yml"),
    )


@dataclass(frozen=True)
class Refused:
    """The refusal of the file, or an error of Python's own, which no shipped catalog meets."""

    text: str
    error: type[Exception] = CatalogError


ABSENT = object()
MOUNTS: dict[str, Any] = {
    "router_type": "com.acme.Router",
    "mount": [{"owner": "com.acme.Router", "method": "mount", "router_arg": 0}],
}


def _held(catalog: Catalog) -> object:
    """`served_only_mounted`, a word of one `router_holds` entry."""
    entry = {"owner": "com.acme.Router", "method": "<init>", "prefix_arg": 0, **catalog.matches}
    rules = _mount_rules(_written(**MOUNTS, router_holds=[entry]))
    assert rules is not None
    return rules.holds[0].only_mounted


NO_MOUNT = Refused("`router_type` without `mount`")
NO_ROUTER_TYPE = Refused("`mount` without `router_type`")
PASSES_ON = {"passes_on": [{"owner": "com.acme.Context", "method": "next"}]}
NO_NAMES = Refused("is a list of names")
VERBATIM = Refused("leave it out for verbatim")
NOT_ONE_TYPE = Refused("must name one type")
ONLY_A_FLAG = Refused("`served_only_mounted` is `true` or `false`")


def _body_words(catalog: Catalog) -> tuple[Any, ...] | None:
    body = request_body_of(catalog)
    if body is None:
        return None
    return body.annotation, body.fallback, body.marker_calls, body.implicit_bindings


# Taken from the readers as they were before each block had one owner. Each row: the word, the
# words it is written beside, the read, and the answer where the word is absent, `null`, `[]`
# and `{}`.
@pytest.mark.parametrize(
    "word, beside, read, answers",
    [
        (
            "mount",
            {"router_type": "com.acme.Router"},
            _mount_rules,
            (NO_MOUNT, NO_MOUNT, *[Refused("`mount` must be a non-empty list")] * 2),
        ),
        (
            "router_type",
            {"mount": MOUNTS["mount"]},
            _mount_rules,
            (
                NO_ROUTER_TYPE,
                NO_ROUTER_TYPE,
                Refused("names an EMPTY list"),
                Refused("must name a type or a list of them"),
            ),
        ),
        (
            "router_holds",
            MOUNTS,
            lambda catalog: _mount_rules(catalog).holds,
            ((), NO_LIST := Refused("`router_holds` must be a list"), (), NO_LIST),
        ),
        (
            "root_setting",
            MOUNTS,
            lambda catalog: _mount_rules(catalog).root_setting,
            (None, None, *[Refused("`root_setting` is the name of a setting")] * 2),
        ),
        ("served_only_mounted", {}, _held, (False, *[ONLY_A_FLAG] * 3)),
        ("path_join", {}, _path_join, (None, None, *[VERBATIM] * 2)),
        ("path_join", MOUNTS, _path_join, (None, *[VERBATIM] * 3)),
        (
            "verbless_serves",
            {},
            lambda catalog: verbless_serves_of(catalog.matches, catalog.source, "fluent"),
            (None, None, *[Refused("`verbless_serves` is `any`")] * 2),
        ),
        (
            "field_sources",
            {},
            field_sources_of,
            (None, None, *[Refused("`field_sources` must be")] * 2),
        ),
        (
            "type_carriers",
            {},
            type_carriers_of,
            ((), Refused("not iterable", TypeError), (), ()),
        ),
        (
            "client_base",
            {},
            client_base_of,
            (
                None,
                None,
                Refused("`client_base` is a mapping of"),
                Refused("`client_base` declares"),
            ),
        ),
        (
            "made_by",
            {},
            made_by_of,
            (
                None,
                None,
                Refused("list indices must be integers", TypeError),
                Refused("steps", KeyError),
            ),
        ),
        (
            "request_body",
            {},
            _body_words,
            (
                None,
                None,
                Refused("`request_body` must be a mapping of"),
                (None, None, frozenset(), frozenset()),
            ),
        ),
        (
            "passes_on",
            {},
            pass_through_of,
            (None, None, *[Refused("`passes_on` is a non-empty list")] * 2),
        ),
        (
            "framework_handlers",
            PASSES_ON,
            lambda catalog: pass_through_of(catalog).framework,
            ((), NO_NAMES, (), NO_NAMES),
        ),
        (
            "handler_methods",
            PASSES_ON,
            lambda catalog: pass_through_of(catalog).handler_methods,
            (frozenset(), NO_NAMES, frozenset(), NO_NAMES),
        ),
        *[
            (
                "request_params",
                {},
                lambda catalog, style=style: request_params_of(replace(catalog, style=style)),
                (
                    None,
                    None,
                    RequestParams(annotated={}, calls={}, unmarked=None),
                    Refused("`request_params` must be a list of entries"),
                ),
            )
            for style in ("fluent", "annotation_driven")
        ],
        (
            "request_reads",
            {},
            request_reads_of,
            ((), (), (), Refused("`request_reads` must be a list of entries")),
        ),
        ("client_stub_supertype", {}, client_keys_of, (None, *[NOT_ONE_TYPE] * 3)),
        (
            "client_call_owner",
            {"client_stub_supertype": "com.acme.Stub"},
            client_keys_of,
            (NOT_ONE_TYPE,) * 4,
        ),
    ],
)
def test_absent_null_and_empty_read_as_today(
    word: str, beside: dict[str, Any], read: Callable[[Catalog], object], answers: tuple[Any, ...]
):
    for spelled, answer in zip((ABSENT, None, [], {}), answers, strict=True):
        catalog = _written(**beside, **({} if spelled is ABSENT else {word: spelled}))
        if not isinstance(answer, Refused):
            assert read(catalog) == answer
            continue
        with pytest.raises(answer.error, match=answer.text):
            read(catalog)


ANNOTATED = {
    "annotation": "com.acme.Query",
    "kind": "query",
    "name_attrs": ["value", "name"],
    "requirement": "binder",
}


def test_an_annotated_parameter_is_held_as_the_facts_write_it():
    whole = {
        **ANNOTATED,
        "annotation": "com.acme.Header",
        "kind": "header",
        "required_attr": "required",
        "default_attr": "defaultValue",
        "default_annotation": "com.acme.Default",
        "optional_types": ["java.util.Optional"],
        "skip_types": ["java.util.Map"],
        "skip_path_variables": True,
        "fallback_spelling": "hyphenated",
    }
    catalog = replace(_written(request_params=[ANNOTATED, whole]), style="annotation_driven")

    assert request_params_of(catalog) == RequestParams(
        annotated={
            "com/acme/Query#": AnnotatedParam(
                kind="query",
                name_attrs=("value", "name"),
                requirement="binder",
                required_attr=None,
                default_attr=None,
                optional_types=frozenset(),
                skip_types=frozenset(),
                skip_path_variables=False,
                fallback_spelling=None,
            ),
            "com/acme/Header#": AnnotatedParam(
                kind="header",
                name_attrs=("value", "name"),
                requirement="binder",
                required_attr="required",
                default_attr="defaultValue",
                optional_types=frozenset({"java/util/Optional#"}),
                skip_types=frozenset({"java/util/Map#"}),
                skip_path_variables=True,
                fallback_spelling="hyphenated",
            ),
        },
        calls={},
        unmarked=None,
    )


def test_a_parameter_a_call_marks_is_held_as_the_facts_write_it():
    plain = {
        "owner": "com.acme.params",
        "method": "Query",
        "kind": "query",
        "name_arg": 0,
        "requirement": "required",
    }
    whole = {
        **plain,
        "method": "Header",
        "kind": "header",
        "required_arg": {"keyword": "required"},
        "default_arg": [1, {"keyword": "default"}],
        "flag_arg": 0,
        "optional_when": {"arg": {"keyword": "nargs"}, "equals": -1},
        "required_when": {"arg": 1, "equals_field": "builtins.Ellipsis"},
        "annotated_default": "parameter",
        "spelling": {"replace": {"_": "-"}, "unless": {"arg": 2, "equals": False}},
    }
    unmarked = {"unmarked": True, "kind": "query", "requirement": "required", "scalar_only": True}

    assert request_params_of(_written(request_params=[plain, whole, unmarked])) == RequestParams(
        annotated={},
        calls={
            ("com/acme/params#", "Query"): CallParam(
                kind="query",
                name_arg=0,
                requirement="required",
                required_arg=None,
                default_arg=(),
                flag_arg=None,
                optional_when=None,
                required_when=None,
                annotated_default=False,
                spelling=None,
            ),
            ("com/acme/params#", "Header"): CallParam(
                kind="header",
                name_arg=0,
                requirement="required",
                required_arg={"keyword": "required"},
                default_arg=(1, {"keyword": "default"}),
                flag_arg=0,
                optional_when=WrittenAs({"keyword": "nargs"}, -1),
                required_when=RequiredWhen(1, "builtins#Ellipsis."),
                annotated_default=True,
                spelling=Spelling({"_": "-"}, WrittenAs(2, False)),
            ),
        },
        unmarked=UnmarkedParam("query", "required", scalar_only=True),
    )


def test_two_entries_for_the_parameter_that_nothing_marks_are_refused():
    unmarked = {"unmarked": True, "kind": "query", "requirement": "required"}

    with pytest.raises(CatalogError, match="`request_params` declares `unmarked` twice"):
        request_params_of(_written(request_params=[unmarked, {**unmarked, "kind": "header"}]))


def test_the_parameters_of_a_chain_catalog_are_not_read_for_annotations(tmp_path: Path):
    """The pass leaves them to the engine, which reads an inbound catalog's alone: an outbound
    one is not refused for an entry in the form of another style."""
    client = {"owner": "com.acme.Client", "method": "<init>"}
    written = _written(roots=[client], request_params=[ANNOTATED])
    catalog = replace(written, direction="outbound")
    workspace = DuckDbWorkspace(tmp_path / "ws.duckdb")
    for table in ("endpoint_metadata", "route_requirements"):
        workspace.derive(f"{table}_reset")
    record_request_requirements(Resolve(workspace, [catalog]))
    derive_endpoints(workspace, [catalog], capabilities=set())
    workspace.close()


READ: dict[str, Any] = {"method": "param", "arity": 1, "name_arg": 0, "kind": "query"}


def test_a_request_read_is_held_as_the_facts_write_it():
    plain = {**READ, "owner": "com.acme.Request"}
    through = {
        **READ,
        "via": {"owner": "com.acme.Call", "method": "getQuery"},
        "requirement": "optional",
        "then": {"method": "get", "requirement": "required"},
        "required_when_thrown": "com.acme.Missing",
        "skip_path_variables": True,
    }
    of_the_method = {"owner": "com.acme.Request", "method": "verb", "arity": 0, "kind": "method"}

    assert request_reads_of(_written(request_reads=[plain, through, of_the_method])) == (
        RequestRead(
            method="param",
            arity=1,
            kind="query",
            owner="com/acme/Request#",
            via=None,
            name_arg=0,
            requirement=None,
            then=None,
            required_when_thrown=None,
            skip_path_variables=False,
        ),
        RequestRead(
            method="param",
            arity=1,
            kind="query",
            owner=None,
            via=("com/acme/Call#", "getQuery"),
            name_arg=0,
            requirement="optional",
            then=Then("get", "required"),
            required_when_thrown="com/acme/Missing#",
            skip_path_variables=True,
        ),
        RequestRead(
            method="verb",
            arity=0,
            kind="method",
            owner="com/acme/Request#",
            via=None,
            name_arg=None,
            requirement=None,
            then=None,
            required_when_thrown=None,
            skip_path_variables=False,
        ),
    )


@pytest.mark.parametrize("style", ["fluent", ""])
def test_a_broken_request_read_of_a_skipped_catalog_is_refused(style: str):
    """Before a table is emptied: the run has no workspace. A catalog with no style is read by
    no engine, and its reads are the pass's all the same."""
    skipped = replace(
        _written(request_reads=[{**READ, "owner": "com.acme.Request", "kind": "body"}]),
        style=style,
        requires=("not_there",),
    )

    with pytest.raises(CatalogError, match="`kind` must be one of"):
        declared_catalogs(Resolve(None, [skipped]))


def test_the_request_reads_are_read_once(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """What the run kept as it read its catalogs serves the pass that writes the rows."""
    reads: list[str] = []

    def counted(catalog: Catalog) -> tuple[RequestRead, ...]:
        reads.append(catalog.id)
        return request_reads_of(catalog)

    monkeypatch.setattr(request_reads_module, "request_reads_of", counted)
    catalog = _written(roots=[], request_reads=[{**READ, "owner": "com.acme.Request"}])
    workspace = DuckDbWorkspace(tmp_path / "ws.duckdb")
    resolve = Resolve(workspace, [catalog])
    resolve.kept(declared_catalogs)
    for table in ("endpoint_metadata", "route_requirements"):
        workspace.derive(f"{table}_reset")
    record_request_requirements(resolve)
    workspace.close()

    assert reads == ["invented"]
    assert resolve.kept(request_reads)[0][0] == "invented"


def test_the_client_side_is_held_as_the_facts_write_it():
    words = {"client_stub_supertype": "com.acme.Stub", "client_call_owner": "com.acme.Calls"}
    assert client_keys_of(_written(**words)) == ClientKeys("com/acme/Stub#", "com/acme/Calls#")


def test_the_router_holds_need_the_type_of_the_router():
    with pytest.raises(CatalogError, match="`router_holds` without `router_type`"):
        _mount_rules(_written(router_holds=[]))


@pytest.mark.parametrize("word", ["framework_handlers", "handler_methods"])
def test_what_the_handlers_are_is_read_only_beside_what_passes_on(word: str):
    with pytest.raises(CatalogError, match=f"`{word}` is read only beside `passes_on`"):
        pass_through_of(_written(**{word: []}))


def test_a_catalog_of_commands_joins_its_words_with_a_space():
    commands = replace(_written(**MOUNTS), root_kind="entry_point")
    rules = _mount_rules(commands)
    assert rules is not None
    assert rules.path_join == WORDS

    with pytest.raises(CatalogError, match="declares no `path_join`"):
        _mount_rules(replace(commands, matches={**MOUNTS, "path_join": "concatenate"}))


def test_a_catalog_of_commands_with_no_mount_may_say_how_a_path_is_joined():
    """No prefix is joined there, so the word has no effect and is no mistake."""
    commands = replace(_written(path_join="leading_slash"), root_kind="entry_point")
    assert _path_join(commands) == "leading_slash"
    assert _mount_rules(commands) is None


def test_only_a_fluent_catalog_joins_by_another_rule_than_the_leading_slash():
    routes = _written(path_join="single_slash")
    assert _path_join(routes) == "single_slash"

    with pytest.raises(CatalogError, match="the only value is `leading_slash`"):
        _path_join(replace(routes, style="combinator"))
    with pytest.raises(CatalogError, match="the only value is `leading_slash`"):
        _path_join(replace(_written(path_join=None), style="combinator"))


def test_two_steps_of_the_object_that_nothing_tells_apart_are_refused_as_the_file_is_read():
    """Before, only a module that made such an object was told."""
    step = {"owner": "com.acme.Builder", "method": "baseUrl", "captures": {"base": "arg0"}}
    made = {"owner": "com.acme.Retrofit", "method": "create", "class_arg": 0}

    read = made_by_of(_written(made_by={**made, "steps": [step]}))
    assert read is not None
    assert [each.method for each in read.chain.steps] == ["baseUrl"]
    with pytest.raises(CatalogError, match="steps named `baseUrl` need distinct"):
        made_by_of(_written(made_by={**made, "steps": [step, step]}))


def test_request_body_is_read_once(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """One reading for the catalog, whatever the number of its handlers."""
    controller = "com/acme/orders/OrdersController#"
    facts = [
        _type("doc_orders", controller),
        _annotation(
            "doc_orders",
            _MODULE + controller,
            "org/springframework/web/bind/annotation/RestController#",
            {},
        ),
    ]
    for name in ("create", "replace", "amend"):
        handler = f"{_MODULE}{controller}{name}(sig_00000000)."
        body = {
            "name": "order",
            "annotations": [
                {"annotation": "org/springframework/web/bind/annotation/RequestBody#", "args": {}}
            ],
            "type": _string(),
            "type_annotations": [],
        }
        facts += [
            {
                "kind": "symbol",
                "document_id": "doc_orders",
                "symbol": handler,
                "construct_kind": "method",
                "enclosing": _MODULE + controller,
                "visibility": "public",
                "line_start": 0,
                "line_end": 0,
                "signature": _signature(_string(), (body,)),
            },
            _annotation(
                "doc_orders",
                handler,
                "org/springframework/web/bind/annotation/PostMapping#",
                {"value": [f"/{name}"]},
            ),
        ]
    _write(
        tmp_path / "facts" / "OrdersController.jsonl",
        _document("doc_orders", "com/acme/orders/OrdersController.java"),
        facts,
    )
    read: list[str] = []

    def counted(catalog: Catalog) -> RequestBody | None:
        read.append(catalog.id)
        return request_body_of(catalog)

    monkeypatch.setattr(contracts, "request_body_of", counted)
    spring = next(c for c in YamlCatalogSource(catalogs_dir()).load() if c.id == "spring-web")
    workspace = DuckDbWorkspace(tmp_path / "ws.duckdb")
    workspace.load_facts(tmp_path / "facts")
    derive_endpoints(workspace, [spring], capabilities=set(spring.requires))
    derive_endpoint_shapes(workspace, [spring], capabilities=set(spring.requires))
    shapes = [row["request_shape"] for row in workspace.query("endpoints")]
    workspace.close()

    assert len(shapes) == 3 and None not in shapes
    assert read == ["spring-web"]
