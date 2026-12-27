"""What a `fluent` catalog says, read into one record (`engines/fluent/words.py`)."""

from dataclasses import replace
from typing import Any

import pytest

from sextant.application.ports.catalogs import Catalog, CatalogError
from sextant.application.resolve.engines.fluent.words import (
    ClassDispatch,
    FluentWords,
    MemberRoute,
    PathFallback,
    words_of,
)
from sextant.application.resolve.shapes.chain_entries import NO_CHAIN, chain_words
from sextant.application.resolve.shapes.inbound_routes import (
    WordFallback,
    fallback_word,
    validated_word_fallback,
)
from sextant.ingress.catalogs.yaml_source import YamlCatalogSource
from sextant.resources import catalogs_dir

# The words of a chain with no word beside it: what each shipped catalog below is told by.
_CHAIN_ALONE = FluentWords(
    chain=NO_CHAIN,
    mounts=None,
    client_base=None,
    parameters=None,
    command_params={},
    field_sources=None,
    type_carriers=(),
    call_wrappers={},
    verb_fields={},
    refuses_unrooted=False,
    verbless_serves=None,
    pathless_serves=None,
    path_join=None,
    path_prefix=None,
    class_dispatch=None,
    pass_through=None,
    method_reads=frozenset(),
    response_none_types=None,
    path_fallback=None,
)


@pytest.fixture(scope="module")
def shipped() -> dict[str, Catalog]:
    return {catalog.id: catalog for catalog in YamlCatalogSource(catalogs_dir()).load()}


def _says(catalog: Catalog, **words: Any) -> Catalog:
    """`catalog` with each word of `words` in its `matches`, or without it where it is `...`."""
    matches = {**catalog.matches, **words}
    return replace(catalog, matches={k: v for k, v in matches.items() if v is not ...})


def _beside_the_chain(catalog: Catalog) -> dict[str, Any]:
    """Each field that says something, the chain aside, whose own tests are its reader's."""
    words = words_of(catalog)
    assert words.chain == chain_words(catalog)
    return {
        field: value
        for field, value in vars(words).items()
        if field != "chain" and value != getattr(_CHAIN_ALONE, field)
    }


def test_the_words_of_a_catalog_whose_handlers_parameters_are_read(shipped: dict[str, Catalog]):
    says = _beside_the_chain(shipped["fastapi"])

    parameters, mounts = says.pop("parameters"), says.pop("mounts")
    assert says == {
        "path_join": "concatenate",
        "response_none_types": frozenset({"starlette/responses/Response#"}),
    }
    assert {entry.kind for entry in parameters.entries.values()} == {"query", "header", "cookie"}
    assert parameters.unmarked.kind == "query"
    assert parameters.body.fallback == "sole_unbound"
    assert [rule.method for rule in mounts.mounts] == ["include_router"] * 2 + ["mount", "host"]


def test_the_words_of_a_catalog_whose_routes_say_neither_verb_nor_path(
    shipped: dict[str, Catalog],
):
    says = _beside_the_chain(shipped["vertx-web"])

    assert says.pop("mounts").path_join == "leading_slash"
    assert says.pop("verb_fields")["io/vertx/core/http/HttpMethod#", "PATCH"] == "PATCH"
    assert says.pop("pass_through").handler_methods == {"handle"}
    assert says == {
        "refuses_unrooted": True,
        "verbless_serves": "any",
        "pathless_serves": "/*",
        "path_join": "leading_slash",
    }


def test_the_words_of_a_catalog_whose_handler_may_be_a_class(shipped: dict[str, Catalog]):
    says = _beside_the_chain(shipped["django"])

    assert says.pop("mounts").root_setting == "ROOT_URLCONF"
    assert says == {
        "verbless_serves": "any",
        "path_join": "concatenate",
        "path_prefix": "/",
        "method_reads": {("django/http/request/HttpRequest#", "method")},
        "class_dispatch": ClassDispatch(
            verbs=(
                ("get", "GET", False, None),
                ("post", "POST", False, None),
                ("put", "PUT", False, None),
                ("patch", "PATCH", False, None),
                ("delete", "DELETE", False, None),
                ("head", "HEAD", False, None),
                ("options", "OPTIONS", False, None),
                ("trace", "TRACE", False, None),
            ),
            bypassed=("dispatch", "http_method_names"),
            item_segment=None,
            path_suffix=None,
            members=(),
            changed=(),
        ),
    }


def test_the_words_of_a_catalog_of_commands(shipped: dict[str, Catalog]):
    says = _beside_the_chain(shipped["click"])

    assert says.pop("mounts").path_join == "words"
    assert {(method, entry.kind) for (_, method), entry in says.pop("command_params").items()} == {
        ("argument", "argument"),
        ("option", "option"),
    }
    assert says == {
        "path_join": "words",
        "path_fallback": PathFallback(
            catalog=WordFallback(
                lower=True, replace={"_": "-"}, drop_suffixes=("command", "cmd", "group", "grp")
            ),
            roots=(),
        ),
    }


def test_a_root_states_the_word_of_its_own_commands(shipped: dict[str, Catalog]):
    """The first root entry that a registration matches says the word, else the catalog."""
    click = shipped["click"]
    group, own, *groups = click.matches["roots"]
    stated = [group, {**own, "path_fallback": "construct_name"}, *groups]
    fallback = words_of(_says(click, path_fallback=..., roots=stated)).path_fallback
    assert fallback is not None

    as_written = WordFallback(lower=False, replace={}, drop_suffixes=())
    assert fallback.of({"owner": "click/decorators#", "name": "command"}) == as_written
    assert fallback.of({"owner": "click/core/Group#", "name": "command"}) is None


def test_a_member_route_names_its_decorator_as_a_call_site_does(shipped: dict[str, Catalog]):
    table = words_of(shipped["django-rest-framework"]).class_dispatch
    assert table is not None
    assert table.members == (
        MemberRoute(
            owners=("rest_framework/decorators#",),
            method="action",
            method_from={"arg": 0, "keyword": "methods", "absent_value": "GET", "case": "upper"},
            path_from={"arg": 2, "keyword": "url_path"},
            item_from={"arg": 1, "keyword": "detail"},
        ),
    )


def test_the_parameters_of_an_outbound_catalog_are_not_read(shipped: dict[str, Catalog]):
    """A handler has the parameters, and an outbound catalog has no handler: the block is none
    of its words, so what stands there is not refused either."""
    for params in (shipped["fastapi"].matches["request_params"], [{"kind": "body"}]):
        outbound = _says(shipped["okhttp"], request_params=params)
        assert words_of(outbound) == words_of(shipped["okhttp"])

    with pytest.raises(CatalogError, match="`request_params`"):
        words_of(_says(shipped["fastapi"], request_params=[{"kind": "body"}]))


def test_a_catalog_that_no_engine_runs_says_its_chain_alone(shipped: dict[str, Catalog]):
    """Its chain ends are registrations, and no row: a word of a row is not looked at there,
    so it is not refused, as a root that is needed elsewhere is not missed."""
    unrun = [
        catalog
        for catalog in shipped.values()
        if catalog.style == "fluent" and "key" in (catalog.dispatch or {})
    ]
    assert len(unrun) == 6
    for catalog in unrun:
        words = words_of(_says(catalog, path_fallback="construct_name", path_prefix="/"))
        assert words == replace(_CHAIN_ALONE, chain=chain_words(catalog))
    assert len(words_of(shipped["akka-actor-handlers"]).chain.roots) > 0


@pytest.mark.parametrize("word", ["roots", "beans", "terminal"])
@pytest.mark.parametrize(
    "catalog_id", ["guava-queues", "jdk-blocking-queue", "kotlinx-channels", "kotlinx-flows"]
)
def test_a_chain_word_that_nothing_uses_is_not_read(
    shipped: dict[str, Catalog], catalog_id: str, word: str
):
    """Its handlers are receive sites, and no registration is the end of a chain of it. So a
    chain word with no value says nothing, as a catalog without the word does."""
    assert words_of(_says(shipped[catalog_id], **{word: None})) == _CHAIN_ALONE


def test_a_command_word_is_refused_where_the_chains_are_routes(shipped: dict[str, Catalog]):
    with pytest.raises(CatalogError, match="only a `root_kind: entry_point` catalog reads"):
        words_of(_says(shipped["fastapi"], path_fallback="construct_name"))


def test_a_route_catalog_may_name_the_qualified_fallback(shipped: dict[str, Catalog]):
    words = words_of(_says(shipped["fastapi"], path_fallback={"name": "qualified_construct_name"}))
    assert words.path_fallback is not None
    assert words.path_fallback.catalog.qualified


def test_the_qualified_fallback_joins_module_and_function():
    rule = validated_word_fallback({"name": "qualified_construct_name"}, "here")
    assert rule is not None
    assert fallback_word(rule, "app/tasks#send_email(sig_1).") == "app.tasks.send_email"


def test_a_respelling_is_refused_on_the_qualified_fallback():
    with pytest.raises(CatalogError, match="path_fallback"):
        validated_word_fallback({"name": "qualified_construct_name", "lower": True}, "here")
