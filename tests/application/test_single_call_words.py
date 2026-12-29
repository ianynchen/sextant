"""What a `single_call` catalog says, read into one record (`engines/single_call/words.py`)."""

from dataclasses import replace
from typing import Any

import pytest

from sextant.application.ports.catalogs import Catalog, CatalogError
from sextant.application.resolve.engines.single_call.words import (
    ChannelVia,
    DefaultAddress,
    LambdaStep,
    MethodRow,
    SingleCallWords,
    TypeIdentity,
    matching_method,
    words_of,
)
from sextant.application.resolve.shapes.arguments import Written
from sextant.application.resolve.shapes.call_words import FieldSources
from sextant.application.resolve.shapes.url_join import RequestUrl
from sextant.ingress.catalogs.yaml_source import YamlCatalogSource
from sextant.resources import catalogs_dir

# A row that says nothing but its name: each test states what its own rows add.
_SAYS_NOTHING = MethodRow(
    name="",
    arity=None,
    descriptor=None,
    direction="outbound",
    verbless=True,
    http_method=None,
    method_arg=None,
    method_case=None,
    url_arg=None,
    channel_arg=None,
    channel_via=None,
    address_arg_2=None,
    address_parts=None,
    record_arg=None,
    body_arg=None,
    response_arg=None,
    lambda_arg=None,
    lambda_steps=(),
    path_from_argument_type=None,
    request_url=None,
)
_FUTURE = ")Ljava/util/concurrent/CompletableFuture;"
_OBJECT = "Ljava/lang/Object;"
_STRING = "Ljava/lang/String;"


@pytest.fixture(scope="module")
def shipped() -> dict[str, Catalog]:
    return {catalog.id: catalog for catalog in YamlCatalogSource(catalogs_dir()).load()}


def _says(catalog: Catalog, **words: Any) -> Catalog:
    """`catalog` with each word of `words` in its `matches`, or without it where it is `...`."""
    matches = {**catalog.matches, **words}
    return replace(catalog, matches={k: v for k, v in matches.items() if v is not ...})


def _row(catalog: Catalog, **words: Any) -> MethodRow:
    """The record of one row, `{name: send, **words}`, in a catalog of its own."""
    [row] = words_of(_says(catalog, methods=[{"name": "send", **words}])).methods
    return row


def test_a_catalog_of_key_rows_is_one_record(shipped: dict[str, Catalog]):
    package = "Lakka/cluster/sharding/typed/javadsl/"
    key = f"{package}EntityTypeKey;"
    found = f"){package}EntityRef;"
    reference = replace(
        _SAYS_NOTHING,
        name="entityRefFor",
        direction="outbound",
        channel_arg=Written(0),
        channel_via=(ChannelVia(class_arg=0),),
    )
    assert words_of(shipped["akka-cluster-sharding"]) == SingleCallWords(
        owners=("akka/cluster/sharding/typed/javadsl/ClusterSharding#",),
        methods=(
            replace(
                _SAYS_NOTHING,
                name="init",
                arity=1,
                descriptor=f"({package}Entity;)Lakka/actor/typed/ActorRef;",
                direction="inbound",
                channel_arg=Written(0),
                channel_via=(ChannelVia(class_arg=None),),
            ),
            replace(reference, arity=2, descriptor=f"({key}{_STRING}{found}"),
            replace(reference, arity=3, descriptor=f"({key}{_STRING}{_STRING}{found}"),
        ),
        client_base=None,
        address_separator=None,
        default_address=None,
        type_carriers=(),
        field_sources=None,
    )


def test_a_catalog_whose_identity_is_on_the_payload_is_one_record(shipped: dict[str, Catalog]):
    def call(arity: int, parameters: str, payload: int) -> MethodRow:
        return replace(
            _SAYS_NOTHING,
            name="marshalSendAndReceive",
            arity=arity,
            descriptor=f"({parameters}){_OBJECT}",
            url_arg=Written(0) if arity > 1 else None,
            path_from_argument_type=TypeIdentity(
                arg=payload,
                annotations=(
                    "jakarta/xml/bind/annotation/XmlRootElement#",
                    "javax/xml/bind/annotation/XmlRootElement#",
                ),
                name_from="name",
                qualifier_from="namespace",
                format="qname",
            ),
        )

    callback = "Lorg/springframework/ws/client/core/WebServiceMessageCallback;"
    assert words_of(shipped["spring-ws-template"]) == SingleCallWords(
        owners=("org/springframework/ws/client/core/WebServiceTemplate#",),
        methods=(
            call(1, _OBJECT, 0),
            call(2, _STRING + _OBJECT, 1),
            call(3, _STRING + _OBJECT + callback, 1),
        ),
        client_base=None,
        address_separator=None,
        default_address=DefaultAddress(method="setDefaultUri", arg=0),
        type_carriers=(),
        field_sources=FieldSources(
            value_annotation="org/springframework/beans/factory/annotation/Value#",
            properties_annotation=(
                "org/springframework/boot/context/properties/ConfigurationProperties#"
            ),
            prefix_from="prefix",
            getter_prefixes=("get", "is"),
        ),
    )


def test_rows_of_one_name_stay_apart(shipped: dict[str, Catalog]):
    """`(name, arity)` and the descriptor tell overloads apart, and the first row that matches
    wins, so each row stays, in the file's order."""

    def send(arity: int, parameters: str, **positions: Any) -> MethodRow:
        descriptor = f"({parameters}{_FUTURE}"
        return replace(_SAYS_NOTHING, name="send", arity=arity, descriptor=descriptor, **positions)

    topic = Written(0)
    partition, timestamp = "Ljava/lang/Integer;", "Ljava/lang/Long;"
    record = "Lorg/apache/kafka/clients/producer/ProducerRecord;"
    methods = words_of(shipped["spring-kafka-template"]).methods

    assert [row for row in methods if row.name == "send"] == [
        send(2, _STRING + _OBJECT, channel_arg=topic, body_arg=1),
        send(3, _STRING + _OBJECT + _OBJECT, channel_arg=topic, body_arg=2),
        send(1, record, record_arg=Written(0)),
        send(1, "Lorg/springframework/messaging/Message;"),
        send(4, _STRING + partition + _OBJECT + _OBJECT, channel_arg=topic, body_arg=3),
        send(5, _STRING + partition + timestamp + _OBJECT + _OBJECT, channel_arg=topic, body_arg=4),
    ]


def test_every_row_of_every_catalog_stays_in_the_file_s_order(shipped: dict[str, Catalog]):
    for catalog in shipped.values():
        if catalog.style == "single_call":
            assert [(row.name, row.arity) for row in words_of(catalog).methods] == [
                (row["name"], row.get("arity")) for row in catalog.matches["methods"]
            ]


def test_the_first_row_that_matches_is_the_one(shipped: dict[str, Catalog]):
    rows = [{"name": "send", "body_arg": 1}, {"name": "send", "body_arg": 2}]
    methods = words_of(_says(shipped["spring-kafka-template"], methods=rows)).methods

    assert matching_method(methods, "send", None, []) == methods[0]
    assert matching_method(methods, "receive", None, []) is None


def test_a_builder_lambda_s_steps_are_records(shipped: dict[str, Catalog]):
    row = _row(
        shipped["spring-kafka-template"],
        lambda_arg=0,
        lambda_steps=[
            {"owner": ["a.B", "c.D"], "method": "queue", "channel_arg": 0},
            {"owner": "a.B", "method": "payload", "body_arg": 1},
        ],
    )

    assert (row.lambda_arg, row.lambda_steps) == (
        0,
        (
            LambdaStep(("a/B#", "c/D#"), "queue", channel_arg=Written(0), body_arg=None),
            LambdaStep(("a/B#",), "payload", channel_arg=None, body_arg=Written(1)),
        ),
    )


def test_a_client_base_s_rows_hold_what_the_call_sets(shipped: dict[str, Catalog]):
    words = words_of(shipped["ktor-websocket-client"])
    parts = next(row for row in words.methods if row.address_parts)
    secure = next(row for row in words.methods if row.name == "wss")

    assert words.client_base is not None
    assert parts.address_parts == (2, 3)
    assert parts.request_url == RequestUrl(scheme="ws", port=None)
    assert secure.request_url == RequestUrl(scheme="wss", port=443)


def test_a_paired_destination_holds_its_separator(shipped: dict[str, Catalog]):
    catalog = _says(
        shipped["spring-kafka-template"],
        address_separator="/",
        methods=[{"name": "send", "channel_arg": 0, "address_arg_2": 1}],
    )
    words = words_of(catalog)

    assert words.address_separator == "/"
    assert words.methods[0].address_arg_2 == Written(1)


@pytest.mark.parametrize(
    "key", ["url_arg", "channel_arg", "record_arg"], ids=lambda key: f"{key} with no value"
)
def test_a_position_with_no_value_is_not_an_absent_one(shipped: dict[str, Catalog], key: str):
    """`url_arg:` with nothing after it says that the row has an address, and names no argument
    for it: the call's address is unread, never taken from the client's configuration."""
    catalog = shipped["spring-kafka-template"]

    assert getattr(_row(catalog, **{key: None}), key) == Written(None)
    assert getattr(_row(catalog), key) is None


@pytest.mark.parametrize("key", ["body_arg", "response_arg", "address_parts", "request_url"])
def test_a_word_with_no_value_is_an_absent_one(shipped: dict[str, Catalog], key: str):
    catalog = shipped["spring-kafka-template"]

    assert _row(catalog, **{key: None}) == _row(catalog)


def test_a_verb_with_no_value_is_one_that_was_not_read(shipped: dict[str, Catalog]):
    catalog = shipped["spring-kafka-template"]

    assert _row(catalog).verbless
    assert not _row(catalog, http_method=None).verbless
    assert not _row(catalog, method_arg=None).verbless
    assert _row(catalog, http_method="GET").http_method == "GET"


def test_a_row_s_direction_is_its_own_or_the_catalog_s(shipped: dict[str, Catalog]):
    catalog = shipped["spring-kafka-template"]

    assert _row(catalog).direction == "outbound"
    assert _row(catalog, direction="inbound").direction == "inbound"


@pytest.mark.parametrize(
    ("via", "read"),
    [
        (None, ()),
        ([], ()),
        ({"owner": "a.B", "method": "of", "arg": 0}, (ChannelVia(class_arg=None),)),
        (
            [
                {"owner": "a.B", "method": "of", "arg": 0},
                {"owner": "a.B", "method": "key", "arg": "all_strings", "arity": 2},
            ],
            (ChannelVia(class_arg=None), ChannelVia(class_arg=None)),
        ),
    ],
)
def test_a_channel_via_is_a_list_also_where_one_is_written(
    shipped: dict[str, Catalog], via: object, read: tuple[ChannelVia, ...]
):
    catalog = shipped["spring-kafka-template"]

    assert _row(catalog, channel_arg=0, channel_via=via).channel_via == read
    assert _row(catalog, channel_arg=0).channel_via is None


@pytest.mark.parametrize(
    ("row", "refused"),
    [
        ({"url_arg": 0, "channel_arg": 0}, "declares both"),
        ({"url_arg": 0, "channel_arg": None}, "declares both"),
        ({"channel_arg": [0, 1], "address_arg_2": 1}, "a LIST `channel_arg`"),
        ({"lambda_arg": 0}, "without `lambda_steps`"),
        ({"lambda_arg": 0, "lambda_steps": [], "body_arg": 1}, "beside"),
        ({"lambda_arg": 0, "lambda_steps": []}, "an EMPTY `lambda_steps`"),
        ({"channel_via": []}, "without `channel_arg`/`url_arg`"),
        ({"channel_arg": 0, "channel_via": ["a.B"]}, "`channel_via` entry that must be"),
        (
            {
                "channel_arg": 0,
                "channel_via": [{"owner": "a.B", "method": "of", "arg": {"arg": 0}}],
            },
            "`channel_via` entry that must be",
        ),
        ({"channel_arg": "receiver"}, "without `channel_via`"),
        ({"channel_arg": "receiver", "channel_via": []}, "without `channel_via`"),
        (
            {
                "channel_arg": "all_strings",
                "channel_via": [{"owner": "a.B", "method": "of", "arg": 0}],
            },
            "beside channel_via",
        ),
        ({"channel_arg": "all_strings", "address_arg_2": 1}, "beside address_arg_2"),
        ({"address_arg_2": 1}, "`address_arg_2` without `channel_arg`"),
        ({"descriptor": None}, "not a method descriptor"),
        ({"record_arg": 0, "body_arg": None}, "`record_arg` together with body_arg"),
        ({"path_from_argument_type": {"arg": 0}}, "must name `arg`"),
        ({"direction": "sideways"}, "not one of"),
        ({"method_arg": {"keyword": "m", "case": "lower"}}, "declares `method_arg.case: 'lower'`"),
        ({"address_parts": []}, "non-empty list of argument positions"),
        ({"request_url": {"scheme": "ws"}}, "its catalog no `client_base`"),
    ],
)
def test_a_broken_row_is_refused(shipped: dict[str, Catalog], row: dict[str, Any], refused: str):
    with pytest.raises(CatalogError, match=refused):
        _row(shipped["spring-kafka-template"], **row)


@pytest.mark.parametrize(
    ("word", "value", "refused"),
    [
        ("default_address", {"method": "set"}, "`default_address` must be"),
        ("address_separator", "/", "declared with no `methods` row naming"),
        ("record_wrappers", [{"type": "a.B"}], "a `record_wrappers` entry must be"),
        ("field_sources", {}, "field_sources"),
    ],
)
def test_a_broken_word_of_the_catalog_is_refused(
    shipped: dict[str, Catalog], word: str, value: object, refused: str
):
    with pytest.raises(CatalogError, match=refused):
        words_of(_says(shipped["spring-kafka-template"], **{word: value}))


def test_the_key_rows_of_a_catalog_no_engine_runs_are_checked(shipped: dict[str, Catalog]):
    """A catalog of in-process dispatch is read and never run: its one refusal is the key
    rows', and the rest of it is not this engine's to judge."""
    dispatched = replace(
        shipped["akka-cluster-sharding"],
        dispatch={"key": "type", "match": "first", "mechanism": "m"},
    )
    via = [{"owner": "a.Key", "method": "of", "arg": 1, "class_arg": 0}]

    assert words_of(_says(dispatched, owner=..., methods=...)).methods == ()
    assert words_of(dispatched).methods == ()
    with pytest.raises(CatalogError, match="`serve` is an inbound row reading no `channel_arg`"):
        words_of(_says(dispatched, methods=[{"name": "serve", "channel_via": via}]))
