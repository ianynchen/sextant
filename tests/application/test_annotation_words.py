"""What an `annotation_driven` catalog says, read into one record
(`engines/annotation_driven/words.py`), and what the derivation binds of it."""

from pathlib import Path
from typing import Any

import pytest

from sextant.application.ports.catalogs import Catalog, CatalogError
from sextant.application.resolve.base.run import Resolve
from sextant.application.resolve.engines.annotation_driven.engine import params_for
from sextant.application.resolve.engines.annotation_driven.words import (
    AnnotationWords,
    QualifyingAttribute,
    Reply,
    metadata_words,
    words_of,
)
from sextant.application.resolve.passes.declared_catalogs import declared_catalogs
from sextant.application.resolve.rules.mapping_words import mapping_words
from sextant.ingress.catalogs.yaml_source import YamlCatalogSource
from sextant.resources import catalogs_dir
from sextant.storage.duckdb.workspace import DuckDbWorkspace

MAPPING: dict[str, Any] = {
    "annotations": [{"fqn": "com.acme.Get"}],
    "prefix_annotation": None,
    "path_from": ["value"],
    "prefix_from": [],
    "method_from": None,
    "all_methods": [],
}
# What a catalog that states registrations writes of it.
REGISTERING = {key: MAPPING[key] for key in ("annotations", "prefix_annotation")}
DISPATCH = {"key": "type", "match": "all", "mechanism": "invented"}


def _written(
    matches: dict[str, Any], *, dispatch: dict[str, Any] | None = None, **stated: Any
) -> Catalog:
    return Catalog(
        **{
            "id": "invented",
            "style": "annotation_driven",
            "protocol": None if dispatch else "http",
            "direction": None if dispatch else "outbound",
            "requires": ("annotation_args",),
            "matches": matches,
            "source": Path("tests/invented.yml"),
            "dispatch": dispatch,
            **stated,
        }
    )


@pytest.fixture(scope="module")
def shipped() -> dict[str, Catalog]:
    return {catalog.id: catalog for catalog in YamlCatalogSource(catalogs_dir()).load()}


# --- the params of the derivation -------------------------------------------

# A catalog that declares none of these binds them so.
_NOTHING: dict[str, Any] = {
    "declared_on": None,
    "locally_implemented": [],
    "path_from_siblings": [],
    "produces_from_siblings": [],
    "consumes_from_siblings": [],
    "type_media_from_siblings": [],
    "peer_from": [],
    "verbless_serves": None,
    "pattern_from": [],
    "consumes_from": [],
    "produces_from": [],
    "path_fallback": None,
    "path_fallback_prefixes": [],
    "fallback_prefix_attr": None,
    "fallback_scope_separator": None,
    "qualifier_from": [],
    "qualifier_separator": None,
    "qualifier_format": None,
    "namespace_template": None,
    "members": None,
    "path_prefix": None,
    "flip_direction": None,
    "flip_owners": [],
    "flip_handlers": [],
    "flip_canonical_path": False,
}


def _annotated(package: str, **methods: list[str] | None) -> list[dict[str, Any]]:
    return [
        {
            "fqn": f"{package}/{name}#",
            "methods": served,
            "requires_qualifier": False,
            "unless_attribute": None,
            "unless_equals": None,
            "path_fallback": None,
            "path_fallback_prefixes": [],
        }
        for name, served in methods.items()
    ]


_SPRING = "org/springframework/web/bind/annotation"
_ORDERS = "sextant-jvm maven com.acme/orders-service 1.0.0 com/acme/orders"
_COMPOSED = (
    "RequestMapping#",
    f'{{"method": ["{_SPRING}/RequestMethod#GET."], "path": ["/composed"]}}',
)
_PARAMS: dict[str, dict[str, Any]] = {
    "spring-mvc": _NOTHING
    | {
        "catalog_id": "spring-mvc",
        "protocol": "http",
        "direction": "inbound",
        "type_annotation": ["org/springframework/stereotype/Controller#"],
        "prefix_annotation": [f"{_SPRING}/RequestMapping#"],
        "peer_annotation": [f"{_SPRING}/RequestMapping#"],
        "class_level": "prefix",
        "mapping_annotations": _annotated(
            _SPRING,
            RequestMapping=None,
            GetMapping=["GET"],
            PostMapping=["POST"],
            PutMapping=["PUT"],
            DeleteMapping=["DELETE"],
            PatchMapping=["PATCH"],
        ),
        "path_from": ["value", "path"],
        "prefix_from": ["value", "path"],
        "method_from": "method",
        "all_methods": ["GET", "HEAD", "POST", "PUT", "PATCH", "DELETE", "OPTIONS", "TRACE"],
        "consumes_from": ["consumes"],
        "produces_from": ["produces"],
        "path_separator": "/",
        "canonical_path": True,
        "synthetic_annotations": [
            {
                "target": f"{_ORDERS}/{target}",
                "annotation": f"{_SPRING}/{annotation}",
                "args": args,
                "inherited": inherited,
                "gate_type": None,
            }
            for target, (annotation, args), inherited in (
                ("composed/ComposedController#composed(sig_d5afb768).", _COMPOSED, False),
                ("openapi/OrdersApi#composed(sig_d5afb768).", _COMPOSED, False),
                (
                    "openapi/OrdersApiController#",
                    ("RequestMapping#", '{"value": ["/api"]}'),
                    True,
                ),
                ("openapi/OrdersApiController#composed(sig_d5afb768).", _COMPOSED, True),
                (
                    "openapi/OrdersApiController#find(sig_95a78dff).",
                    ("GetMapping#", '{"value": ["/orders/{id}"]}'),
                    True,
                ),
                (
                    "openapi/OrdersApiController#list(sig_3f061508).",
                    ("GetMapping#", '{"value": ["/orders"]}'),
                    True,
                ),
            )
        ],
    },
    "quarkus-rest": _NOTHING
    | {
        "catalog_id": "quarkus-rest",
        "protocol": "http",
        "direction": "inbound",
        "type_annotation": ["jakarta/ws/rs/Path#"],
        "declared_on": "class",
        "prefix_annotation": ["jakarta/ws/rs/Path#"],
        "peer_annotation": ["jakarta/ws/rs/Path#"],
        "class_level": "prefix",
        "mapping_annotations": _annotated(
            "jakarta/ws/rs",
            GET=["GET"],
            POST=["POST"],
            PUT=["PUT"],
            DELETE=["DELETE"],
            PATCH=["PATCH"],
            HEAD=["HEAD"],
            OPTIONS=["OPTIONS"],
        ),
        "path_from": [],
        "path_from_siblings": [{"ordinal": 1, "annotation": "jakarta/ws/rs/Path#", "arg": "value"}],
        "produces_from_siblings": [
            {"ordinal": 1, "annotation": "jakarta/ws/rs/Produces#", "arg": "value"}
        ],
        "consumes_from_siblings": [
            {"ordinal": 1, "annotation": "jakarta/ws/rs/Consumes#", "arg": "value"}
        ],
        "type_media_from_siblings": [
            {
                "column": "produces",
                "ordinal": 1,
                "annotation": "jakarta/ws/rs/Produces#",
                "arg": "value",
            },
            {
                "column": "consumes",
                "ordinal": 1,
                "annotation": "jakarta/ws/rs/Consumes#",
                "arg": "value",
            },
        ],
        "prefix_from": ["value"],
        "method_from": "method",
        "all_methods": [],
        "path_separator": "/",
        "canonical_path": True,
        "synthetic_annotations": [],
    },
}


@pytest.fixture(scope="module")
def orders(fixture_facts: Path, tmp_path_factory: pytest.TempPathFactory) -> DuckDbWorkspace:
    workspace = DuckDbWorkspace(tmp_path_factory.mktemp("annotation_words") / "ws.duckdb")
    workspace.load_facts(fixture_facts)
    return workspace


@pytest.mark.parametrize("catalog_id", sorted(_PARAMS))
def test_params_are_the_same_dictionary(
    catalog_id: str, shipped: dict[str, Catalog], orders: DuckDbWorkspace
):
    catalog = shipped[catalog_id]

    assert params_for(orders, catalog, words_of(catalog)) == _PARAMS[catalog_id]


def test_what_one_annotation_says_is_bound_beside_it(orders: DuckDbWorkspace):
    """The two words no `orders-service` catalog above writes: the filter, and a fallback that
    strips a prefix."""
    entry = {
        "fqn": "com.acme.Get",
        "requires_qualifier": True,
        "unless": {"attribute": "exclude", "equals": True},
        "path_fallback": "read_accessor_property",
    }
    catalog = _written({"mapping": {**MAPPING, "annotations": [entry]}}, direction="inbound")

    assert params_for(orders, catalog, words_of(catalog))["mapping_annotations"] == [
        {
            "fqn": "com/acme/Get#",
            "methods": None,
            "requires_qualifier": True,
            "unless_attribute": "exclude",
            "unless_equals": "true",
            "path_fallback": "read_accessor_property",
            "path_fallback_prefixes": ["get", "is"],
        }
    ]


# --- the record --------------------------------------------------------------


def test_the_words_are_held_as_the_facts_write_them():
    catalog = _written(
        {
            "mapping": MAPPING,
            "type_annotation": ["com.acme.Client", "org.acme.Client"],
            "declared_on": "interface",
            "reply": {"annotation": "com.acme.SendTo", "destination_from": "value"},
            "corroborates": {"class_annotations": ["com.acme.Service"]},
        },
        resolves={
            "direction": [
                {
                    "when": {"owner_implemented_by_type_annotated": ["com.acme.Controller"]},
                    "then": "inbound",
                }
            ]
        },
    )
    assert words_of(catalog) == AnnotationWords(
        mapping=mapping_words(catalog),
        type_gate=("com/acme/Client#", "org/acme/Client#"),
        declared_on="interface",
        reply=Reply(("com/acme/SendTo#",), "value"),
        corroborates=("com/acme/Service#",),
        made_by=None,
        request_body=None,
        direction_rule=("inbound", ("com/acme/Controller#",)),
    )


def test_a_catalog_that_only_corroborates_has_no_mapping():
    corroborates = {"class_annotations": ["com.acme.Service"]}

    assert words_of(_written({"corroborates": corroborates})).mapping is None
    # An empty block is a mapping that nobody finished.
    with pytest.raises(KeyError, match="annotations"):
        words_of(_written({"corroborates": corroborates, "mapping": {}}))


@pytest.mark.parametrize(
    "words",
    [
        {"path_fallback": "payload_type"},
        {"path_prefix": "/api"},
        {"qualifier_from": ["parent"]},
        {"fallback_prefix_attr": "prefix"},
        {"members": "public_methods"},
    ],
)
def test_a_catalog_that_registers_composes_no_address(words: dict[str, Any]):
    """Each is refused where an address is composed, because it needs another word beside it. A
    registration has none, and a word that does nothing there stops no run."""
    registering = _written({"mapping": {**REGISTERING, **words}}, dispatch=DISPATCH)
    assert words_of(registering).mapping is not None

    with pytest.raises(CatalogError, match="tests/invented.yml"):
        words_of(_written({"mapping": {**MAPPING, **words}}))


def test_what_adds_to_derived_rows_is_not_read_where_there_are_none():
    """`reply` with no `annotation` stops a catalog that derives rows, and no other."""
    with pytest.raises(KeyError, match="annotation"):
        words_of(_written({"mapping": MAPPING, "reply": {}}))

    registering = _written({"mapping": REGISTERING, "reply": {}}, dispatch=DISPATCH)
    assert words_of(registering).reply is None


@pytest.mark.parametrize("left_out", sorted(MAPPING))
def test_a_derivation_demands_the_words_it_cannot_do_without(left_out: str):
    mapping = {key: value for key, value in MAPPING.items() if key != left_out}

    with pytest.raises(KeyError, match=left_out):
        words_of(_written({"mapping": mapping}))


def test_a_list_with_no_value_stops_a_derivation():
    with pytest.raises(TypeError):
        words_of(_written({"mapping": {**MAPPING, "path_from": None}}))


# --- refused before a table is emptied ---------------------------------------


@pytest.mark.parametrize(
    ("matches", "refused"),
    [
        ({"mapping": {**MAPPING, "path_fallback": "construct"}}, "is not one of construct_name"),
        ({"mapping": MAPPING, "declared_on": "record"}, "`declared_on: record` is not one of"),
        ({"mapping": MAPPING, "corroborates": ["com.acme.A"]}, "`corroborates.class_annotations`"),
        ({"mapping": MAPPING, "request_params": ["value"]}, "`request_params`"),
        ({"mapping": MAPPING, "metadata_from": "queue"}, "`metadata_from` must be a non-empty"),
    ],
)
def test_a_broken_word_is_refused_before_an_engine_runs(matches: dict[str, Any], refused: str):
    """The run has no workspace, and its catalog needs a capability that nothing earned."""
    broken = _written(matches, requires=("not_there",))

    with pytest.raises(CatalogError, match=refused):
        declared_catalogs(Resolve(None, [broken]))


def test_the_attributes_of_a_catalog_of_any_style_are_read():
    entry = {"annotation": "com.acme.Listener", "attribute": "group", "kind": "consumer_group"}
    catalog = _written({"metadata_from": [entry]}, style="single_call", direction="inbound")

    assert metadata_words(catalog) == (
        QualifyingAttribute("com/acme/Listener#", "group", "consumer_group", None),
    )
    with pytest.raises(CatalogError, match="belongs to the side of the wire that declares it"):
        metadata_words(_written({"metadata_from": [entry]}, style="single_call"))
