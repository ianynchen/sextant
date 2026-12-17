"""What a `combinator` catalog says, read into one record (`engines/combinator/words.py`)."""

from dataclasses import replace
from typing import Any

import pytest

from sextant.application.ports.catalogs import Catalog, CatalogError
from sextant.application.resolve.engines.combinator.words import (
    Continuation,
    Entry,
    MediaRead,
    RequirementRule,
    Rule,
    words_of,
)
from sextant.application.resolve.shapes.arguments import Written
from sextant.ingress.catalogs.yaml_source import YamlCatalogSource
from sextant.resources import catalogs_dir

_GATEWAY = "org/springframework/cloud/gateway/route/builder/"
_ROUTING = "io/ktor/server/routing/RoutingBuilderKt#"
_PREDICATE = f"{_GATEWAY}PredicateSpec#"
_BOOLEAN = f"{_GATEWAY}BooleanSpec#"
_OPERATION = f"{_GATEWAY}BooleanSpec$BooleanOpSpec#"
_URI = f"{_GATEWAY}UriSpec#"


@pytest.fixture(scope="module")
def shipped() -> dict[str, Catalog]:
    return {one.id: one for one in YamlCatalogSource(catalogs_dir()).load()}


def _rule(owner: str, method: str, arity: int | None = None, **words: Any) -> Rule:
    """A rule that says `words`, and each other word as a catalog that does not write it."""
    absent: dict[str, Any] = {
        "arg_types": {},
        "verb": None,
        "verbless": False,
        "registered_verb": None,
        "verb_arg": None,
        "protocol": None,
        "path": None,
        "path_arg": None,
        "predicate_arg": None,
        "media": None,
        "request_requirement": None,
        "receiver_arg": None,
        "extends_receiver": False,
        "terminal": False,
        "handler_arg": None,
        "handler_less": False,
        "subtree_arg": None,
        "body_arg": None,
        "origin_param": None,
        "follow_all": False,
    }
    return Rule(owner=owner, method=method, arity=arity, **{**absent, **words})


def _says(catalog: Catalog, **words: Any) -> Catalog:
    return replace(catalog, matches={**catalog.matches, **words})


def _vocabulary(catalog: Catalog, **roles: Any) -> Catalog:
    return _says(catalog, vocabulary={**catalog.matches["vocabulary"], **roles})


def test_the_entries_prefixes_and_continuations_of_ktor(shipped: dict[str, Catalog]):
    words = words_of(shipped["ktor-routing"])

    def scope(method: str, arity: int, **says: Any) -> Rule:
        return _rule(
            _ROUTING,
            method,
            arity,
            receiver_arg=0,
            body_arg=Written(arity - 1),
            origin_param=0,
            **says,
        )

    def demands(kind: str, value_arg: int | None, requirement: str = "required") -> RequirementRule:
        return RequirementRule(kind, name_arg=1, value_arg=value_arg, requirement=requirement)

    assert words.entries == ()
    assert words.body_entries == (
        _rule(
            "io/ktor/server/routing/RoutingRootKt#",
            "routing",
            body_arg=Written(1),
            origin_param=0,
        ),
    )
    assert words.prefixes == (
        scope("route", 3, path_arg=Written(1)),
        scope("route", 4, path_arg=Written(1), verb_arg=2),
        scope("method", 3, verb_arg=1),
        scope("accept", 3, media=MediaRead("produces", Written(1))),
        scope("contentType", 3, media=MediaRead("consumes", Written(1))),
        scope("header", 4, request_requirement=demands("header", 2)),
        scope("param", 3, request_requirement=demands("query", None)),
        scope("param", 4, request_requirement=demands("query", 2)),
        scope("optionalParam", 3, request_requirement=demands("query", None, "optional")),
    )
    assert words.continuations == ()
    assert (words.path_join, words.serves_urls) == ("leading_slash", True)


def test_a_verbless_rule_and_a_terminal_of_ktor(shipped: dict[str, Catalog]):
    verbs = words_of(shipped["ktor-routing"]).verbs

    assert (
        _rule(_ROUTING, "get", 2, verb="GET", receiver_arg=0, path="", handler_arg=Written(1))
        in verbs
    )
    sockets = "io/ktor/server/websocket/RoutingKt#"
    assert [rule for rule in verbs if rule.owner == sockets and rule.method == "webSocket"] == [
        _rule(
            sockets,
            "webSocket",
            3,
            verbless=True,
            protocol="websocket",
            receiver_arg=0,
            path="",
            handler_arg=Written(2),
        ),
        _rule(
            sockets,
            "webSocket",
            4,
            verbless=True,
            registered_verb="GET",
            protocol="websocket",
            receiver_arg=0,
            path_arg=Written(1),
            handler_arg=Written(3),
        ),
    ]
    assert (
        _rule(
            "io/ktor/server/routing/Route#",
            "handle",
            1,
            path="",
            terminal=True,
            handler_arg=Written(0),
        )
        in verbs
    )


def test_the_entries_prefixes_and_continuations_of_the_gateway(shipped: dict[str, Catalog]):
    words = words_of(shipped["spring-cloud-gateway"])
    builder = f"{_GATEWAY}RouteLocatorBuilder$Builder#"

    def carried(name: str, *owners: str, demands: str | None = None) -> list[Continuation]:
        rule = None if demands is None else RequirementRule(demands, 0, 1, "required")
        return [Continuation(name, owner, None, None, True, rule) for owner in owners]

    assert words.entries == ()
    assert words.body_entries == (
        _rule(
            builder,
            "route",
            2,
            arg_types={0: "java.lang.String"},
            body_arg=Written(1),
            origin_param=0,
        ),
        _rule(builder, "route", 1, body_arg=Written(0), origin_param=0),
    )
    assert words.origins == (_rule(f"{_GATEWAY}RouteLocatorBuilder#", "routes", 0),)
    assert words.prefixes == (
        _rule(_PREDICATE, "path", 1, path_arg=Written(0)),
        _rule(_OPERATION, "path", 1, path_arg=Written(0)),
    )
    predicates = (_PREDICATE, _OPERATION)
    assert list(words.continuations) == [
        Continuation("build", builder, None, None, False, None),
        *carried("host", *predicates),
        *carried("header", *predicates, demands="header"),
        *carried("query", *predicates, demands="query"),
        *carried("cookie", *predicates, demands="cookie"),
        *carried("remoteAddr", *predicates),
        *carried("xForwardedRemoteAddr", *predicates),
        *carried("after", *predicates),
        *carried("before", *predicates),
        *carried("between", *predicates),
        *carried("readBody", *predicates),
        *carried("weight", *predicates),
        *carried("version", *predicates),
        *carried("cloudFoundryRouteService", *predicates),
        *carried("alwaysTrue", *predicates),
        *carried("order", *predicates),
        *carried("filters", _BOOLEAN),
        *carried("metadata", _BOOLEAN, _URI, _OPERATION),
        *carried("replaceMetadata", _BOOLEAN, _URI, _OPERATION),
        *carried("customize", _BOOLEAN, _URI, _OPERATION),
    ]
    assert words.chain_composers == {(_BOOLEAN, "and"): "and", (_BOOLEAN, "or"): "or"}
    assert (_PREDICATE, "not") in words.negators
    assert _rule(_BOOLEAN, "uri", 1, terminal=True, handler_less=True) in words.verbs


def test_an_argument_rooted_entry_and_an_owner_free_continuation(shipped: dict[str, Catalog]):
    router = shipped["spring-webflux-router"]
    factory = "org/springframework/web/reactive/function/server/RouterFunctions#"

    assert words_of(router).entries == (
        Entry(factory, ["route", "nest", "resources", "resource"], handler_arg=1),
    )
    assert words_of(_says(router, continuations=["also"])).continuations == (
        Continuation("also", None, None, None, False, None),
    )


def test_two_composers_of_one_name_keep_the_role_of_the_last(shipped: dict[str, Catalog]):
    router = shipped["spring-webflux-router"]
    either = {"owner": "com.acme.Predicate", "method": "either"}

    def role(*roles: str) -> str:
        words = words_of(_vocabulary(router, composers={one: [either] for one in roles}))
        return words.composers[("com/acme/Predicate#", "either")]

    assert role("and", "or") == "or"
    assert role("or", "and") == "and"


def test_two_media_rules_of_one_name_keep_the_last(shipped: dict[str, Catalog]):
    rule = {"owner": "com.acme.Predicate", "method": "type"}
    words = words_of(
        _vocabulary(
            shipped["spring-webflux-router"],
            media=[{**rule, "fills": "consumes"}, {**rule, "fills": "produces"}],
        )
    )

    assert words.media == {("com/acme/Predicate#", "type"): MediaRead("produces", None)}


def test_a_requirement_predicate_says_its_demand_in_its_own_keys(shipped: dict[str, Catalog]):
    predicate = {"owner": "com.acme.Predicate", "method": "header", "arity": 2}
    demand = {"kind": "header", "name_arg": 0, "value_arg": 1, "requirement": "required"}
    words = words_of(
        _vocabulary(shipped["spring-webflux-router"], request_requirement=[{**predicate, **demand}])
    )

    assert words.request_requirements == (
        _rule(
            "com/acme/Predicate#",
            "header",
            2,
            request_requirement=RequirementRule("header", 0, 1, "required"),
        ),
    )


@pytest.mark.parametrize("word", ["path_arg", "predicate_arg", "handler_arg"])
def test_a_position_with_no_value_is_not_an_absent_one(shipped: dict[str, Catalog], word: str):
    """`path_arg:` says that the call has a path, and names no argument that holds it: the path
    is unread, and the route is no catch-all."""
    verb = {"owner": "com.acme.Builder", "method": "on", "verb": "GET"}
    (rule,) = words_of(
        _vocabulary(shipped["spring-webflux-router"], verbs=[{**verb, word: None}])
    ).verbs

    assert rule == _rule("com/acme/Builder#", "on", verb="GET", **{word: Written(None)})


def test_a_broken_word_is_refused_where_the_words_are_read(shipped: dict[str, Catalog]):
    gateway = shipped["spring-cloud-gateway"]

    with pytest.raises(CatalogError, match="`all_methods: \\['get'\\]` — a non-empty list"):
        words_of(_says(gateway, all_methods=["get"]))
    with pytest.raises(CatalogError, match="`path_join: 'slash'` — the only value"):
        words_of(_says(gateway, path_join="slash"))
