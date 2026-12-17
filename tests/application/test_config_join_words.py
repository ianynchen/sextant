"""What a `config_join` catalog says, read into one record (`engines/config_join/words.py`)."""

from dataclasses import replace
from typing import Any

import pytest

from sextant.application.ports.catalogs import Catalog, CatalogError
from sextant.application.resolve.engines import config_join
from sextant.application.resolve.engines.config_join.words import (
    AddressFromConfig,
    BeanBinding,
    Booleans,
    BooleanSetting,
    ChannelBinding,
    ChannelRule,
    ConfigJoinWords,
    Connector,
    Indexed,
    InjectedRule,
    MediaFromConfig,
    MediaRule,
    Orphans,
    PredicateRule,
    Quote,
    RequirementPredicate,
    SuffixBinding,
    SuffixRule,
    UnreadRule,
    Wire,
    words_of,
)
from sextant.application.resolve.engines.engine import CHANNEL_NAMES, LATE, STAMPS, Turn
from sextant.ingress.catalogs.yaml_source import YamlCatalogSource
from sextant.resources import catalogs_dir

_INTEGRATION = "org/springframework/integration/annotation/"
_MICROPROFILE = "org/eclipse/microprofile/reactive/messaging/"
_SMALLRYE = "io/smallrye/reactive/messaging/"
_SERIALIZER = "org.springframework.kafka.support.serializer.JsonSerializer"


@pytest.fixture(scope="module")
def shipped() -> dict[str, Catalog]:
    return {one.id: one for one in YamlCatalogSource(catalogs_dir()).load()}


def _says(catalog: Catalog, block: str, **words: Any) -> Catalog:
    said = {**catalog.matches[block], **words}
    return replace(catalog, matches={**catalog.matches, block: said})


def _turn(catalog: Catalog) -> Turn:
    return config_join.ENGINE.turn(catalog, words_of(catalog))


def test_the_bean_names_of_spring_cloud_stream(shipped: dict[str, Catalog]):
    """`Function` is both halves at once: one suffix, direction and payload position each."""
    consumed = SuffixBinding("-in-0", "inbound", 0)
    assert words_of(shipped["spring-cloud-stream"]) == ConfigJoinWords(
        address=AddressFromConfig(
            binding=BeanBinding(
                key="spring.cloud.stream.bindings.{binding}.destination",
                suffix=(
                    SuffixRule(("java/util/function/Consumer#",), (consumed,)),
                    SuffixRule(
                        ("java/util/function/Supplier#",),
                        (SuffixBinding("-out-0", "outbound", 0),),
                    ),
                    SuffixRule(
                        ("java/util/function/Function#",),
                        (consumed, SuffixBinding("-out-0", "outbound", 1)),
                    ),
                ),
                selected_by="spring.cloud.function.definition",
                selection_separator=";",
                composition_separator="|",
                binds_only_a_sole=True,
            ),
            wiring=None,
            binder_key="spring.cloud.stream.bindings.{binding}.binder",
            default_binder_key="spring.cloud.stream.default-binder",
            binder_protocols={"kafka": "kafka", "rabbit": "amqp", "sqs": "sqs", "pubsub": "pubsub"},
        ),
        indexed=None,
        media=None,
        all_methods=(),
    )


def test_the_channels_of_spring_integration(shipped: dict[str, Catalog]):
    """The channel index: names alone, with no key and no wiring to ask for a destination."""
    words = words_of(shipped["spring-integration"])

    assert words.address is not None
    binding = words.address.binding
    assert isinstance(binding, ChannelBinding)
    activator = (f"{_INTEGRATION}ServiceActivator#",)
    assert binding.channels[:2] == (
        ChannelRule(activator, "inputChannel", "inbound", None),
        ChannelRule(activator, "outputChannel", "outbound", None),
    )
    assert len(binding.channels) == 15
    assert (binding.key, binding.states_key, binding.injected) == (None, False, ())
    assert words.address == AddressFromConfig(binding, None, None, None, {})
    assert (words.indexed, words.media) == (None, None)


def test_the_wired_channels_of_smallrye(shipped: dict[str, Catalog]):
    address = words_of(shipped["smallrye-reactive-messaging"]).address
    assert address is not None
    emitter = f"{_MICROPROFILE}Emitter#"
    assert isinstance(address.binding, ChannelBinding)
    assert address.binding.channels == tuple(
        ChannelRule(
            (f"{_MICROPROFILE}{name}#",), "value", direction, f"{_SMALLRYE}annotations/{name}s#"
        )
        for name, direction in (("Incoming", "inbound"), ("Outgoing", "outbound"))
    )
    (injected,) = address.binding.injected
    assert injected == InjectedRule(
        (f"{_MICROPROFILE}Channel#", f"{_SMALLRYE}annotations/Channel#"),
        "value",
        "inbound",
        injected.direction_by_type,
    )
    assert injected.direction_by_type[emitter] == "outbound"
    assert len(injected.direction_by_type) == 6

    wiring = address.wiring
    assert wiring is not None
    assert wiring.keys["inbound"] == (
        "mp.messaging.incoming.{binding}.{attribute}",
        "quarkus.messaging.incoming.{binding}.{attribute}",
    )
    assert (wiring.connector_attribute, wiring.ignoring_case) == ("connector", True)
    assert wiring.quote == Quote(containing=".", mark='"')
    assert wiring.disabled_when == BooleanSetting("enabled", False)
    assert wiring.orphans == Orphans(
        BooleanSetting("quarkus.messaging.auto-connector-attachment", False)
    )
    assert wiring.booleans.ignoring_case and wiring.booleans.trimmed
    assert wiring.booleans.true_values[:2] == ("TRUE", "1")


def test_a_connector_is_read_or_only_counted(shipped: dict[str, Catalog]):
    address = words_of(shipped["smallrye-reactive-messaging"]).address
    assert address is not None and address.wiring is not None
    connectors = {one.name: one for one in address.wiring.connectors}

    assert connectors["smallrye-kafka"] == Connector(
        name="smallrye-kafka",
        coordinates=(
            "io.quarkus:quarkus-messaging-kafka",
            "io.smallrye.reactive:smallrye-reactive-messaging-kafka",
        ),
        directions=("inbound", "outbound"),
        wire=Wire(
            protocol="kafka",
            destination={"inbound": "topic", "outbound": "topic"},
            default="{binding}",
            unread_when={"inbound": (UnreadRule("topics", None), UnreadRule("pattern", True))},
        ),
    )
    assert connectors["smallrye-mqtt"].directions == ("inbound", "outbound")
    assert [name for name, one in connectors.items() if one.wire is None] == [
        "smallrye-mqtt",
        "smallrye-camel",
        "smallrye-in-memory",
        "smallrye-gcp-pubsub",
    ]


def test_the_routes_of_the_gateway_properties(shipped: dict[str, Catalog]):
    words = words_of(shipped["spring-cloud-gateway-properties"])

    assert words.indexed == Indexed(
        prefix="spring.cloud.gateway.server.webflux.routes",
        predicates_field="predicates",
        positional="_genkey_",
        path=PredicateRule("Path", ("patterns", "matchTrailingSlash"), "list_tail_flag"),
        method=PredicateRule("Method", ("methods",), "list"),
        requirements={
            "Header": RequirementPredicate("header", ("header", "regexp"), None),
            "Query": RequirementPredicate("query", ("param", "regexp", "predicate"), None),
            "Cookie": RequirementPredicate("cookie", ("name", "regexp"), None),
        },
        pass_through=frozenset(
            {
                "Host",
                "After",
                "Before",
                "Between",
                "RemoteAddr",
                "Weight",
                "XForwardedRemoteAddr",
                "CloudFoundryRouteService",
                "ReadBody",
            }
        ),
        peer_field="uri",
        peer_direction="outbound",
    )
    assert words.all_methods == (
        *("GET", "HEAD", "POST", "PUT"),
        *("PATCH", "DELETE", "OPTIONS", "TRACE"),
    )
    assert (words.address, words.media) == (None, None)


def test_the_serializers_of_spring_kafka(shipped: dict[str, Catalog]):
    words = words_of(shipped["spring-kafka-media"])

    assert words.media is not None
    assert words.media.rules == (
        MediaRule("spring.kafka.producer.value-serializer", "produces", "kafka", "outbound"),
        MediaRule("spring.kafka.consumer.value-deserializer", "consumes", "kafka", "inbound"),
    )
    assert words.media.values[_SERIALIZER] == "application/json"
    assert words.media.format_from[_SERIALIZER] == "json"
    assert (words.address, words.indexed) == (None, None)


def test_a_media_block_may_write_either_table_or_none(shipped: dict[str, Catalog]):
    catalog = shipped["spring-kafka-media"]
    rules = words_of(catalog).media
    assert rules is not None

    said = words_of(_says(catalog, "media_from_config", values=None, format_from=None)).media
    assert said == MediaFromConfig(rules.rules, {}, {})
    # A class written with no MIME type stamps nothing, as a class that is not in the table.
    said = words_of(_says(catalog, "media_from_config", values={_SERIALIZER: None})).media
    assert said is not None and said.values == {}


def test_the_turn_of_each_shipped_catalog(shipped: dict[str, Catalog]):
    turns = {one.id: _turn(one) for one in shipped.values() if one.style == "config_join"}

    assert turns == {
        "spring-integration": CHANNEL_NAMES,
        "spring-cloud-stream": LATE,
        "smallrye-reactive-messaging": LATE,
        "spring-cloud-gateway-properties": LATE,
        "spring-kafka-media": STAMPS,
    }


def test_a_key_with_no_value_is_a_catalog_of_rows(shipped: dict[str, Catalog]):
    """`key:` asks configuration nothing, as no `key` does; the catalog says all the same that
    its channels have destinations, so it takes the turn of one and states its wire identity."""
    catalog = _says(shipped["spring-integration"], "address_from_config", key=None)
    words = words_of(catalog)

    assert words.address is not None and isinstance(words.address.binding, ChannelBinding)
    assert (words.address.binding.key, words.address.binding.states_key) == (None, True)
    assert _turn(catalog) == LATE
    assert config_join.derives_rows(catalog, words)


def test_a_channel_index_that_also_stamps_or_mints_is_not_first(shipped: dict[str, Catalog]):
    index = shipped["spring-integration"]
    media = shipped["spring-kafka-media"].matches
    routes = shipped["spring-cloud-gateway-properties"]

    assert _turn(replace(index, matches={**index.matches, **media})) == STAMPS
    assert _turn(replace(routes, matches={**index.matches, **routes.matches})) == LATE


def test_the_verbs_of_routes_are_read_only_beside_routes(shipped: dict[str, Catalog]):
    """`all_methods` with no value stood unread in a catalog with no `indexed` block."""
    catalog = shipped["spring-cloud-stream"]

    words = words_of(replace(catalog, matches={**catalog.matches, "all_methods": None}))

    assert words == words_of(catalog)


def test_no_booleans_declared_converts_no_value(shipped: dict[str, Catalog]):
    catalog = shipped["smallrye-reactive-messaging"]
    wiring = {
        key: value
        for key, value in catalog.matches["address_from_config"]["wiring"].items()
        if key not in ("booleans", "disabled_when", "orphans", "quote")
    }
    wiring["connectors"] = [
        {key: value for key, value in one.items() if key != "unread_when"}
        for one in wiring["connectors"]
    ]
    address = words_of(_says(catalog, "address_from_config", wiring=wiring)).address

    assert address is not None and address.wiring is not None
    assert address.wiring.booleans == Booleans((), False, False)
    assert (address.wiring.disabled_when, address.wiring.orphans) == (None, None)
    assert address.wiring.quote is None


@pytest.mark.parametrize(
    ("written", "said"), [("yaml", "is not one of"), ("json_schema", "RESERVED")]
)
def test_a_format_outside_the_set_is_refused_with_the_other_words(
    shipped: dict[str, Catalog], written: str, said: str
):
    """The format ladder reads the table in a later pass; its catalog is refused when the
    catalogs are read, before a table is emptied."""
    catalog = _says(shipped["spring-kafka-media"], "media_from_config", format_from={"X": written})

    with pytest.raises(CatalogError, match=said) as raised:
        words_of(catalog)

    assert f"`media_from_config.format_from.X: {written}`" in str(raised.value)
