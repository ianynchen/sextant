"""What a catalog says about its chains, as one record (`chain_entries.chain_words`): which
catalogs it reads, that the entries keep the file's order, and what each spelling of nothing
means for each word."""

from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from sextant.application.ports.catalogs import Catalog, CatalogError
from sextant.application.resolve.base.dispatch import Dispatch
from sextant.application.resolve.shapes.chain_entries import (
    ChainWords,
    Terminals,
    Undeclared,
    chain_words,
    with_heirs,
)
from sextant.application.resolve.shapes.chain_words import HANDLER_THROUGH, NARROWED_BY
from sextant.ingress.catalogs.yaml_source import YamlCatalogSource

CATALOGS = Path(__file__).parents[2] / "src" / "sextant" / "catalogs"


def _shipped(name: str) -> Catalog:
    (catalog,) = (c for c in YamlCatalogSource(CATALOGS).load() if c.source.name == name)
    return catalog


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


ROUTE = {
    "owner": "com.acme.Router",
    "method": "route",
    "captures": {"url": "arg0", "handler": "arg1"},
}
LABELLED = {
    "owner": "com.acme.Router",
    "method": "register",
    "captures": {"url": {"arg": 0, "keyword": "view", "class_path": "/{label}/{name}"}},
}


def test_a_catalog_with_no_roots_is_read():
    """Its sends and receives are calls of their own, and no chain holds them."""
    catalog = _shipped("guava-queues.yml")
    assert "roots" not in catalog.matches

    words = chain_words(catalog)

    assert words.roots == ()
    assert words.steps == ()


def test_steps_of_one_name_stay_apart_in_file_order():
    """The overloads of `handle` carry the handler at different arguments, so each is a step."""
    catalog = _shipped("spring-integration-amqp.yml")
    written = [step for step in catalog.matches["steps"] if step["method"] == "handle"]
    assert len(written) > 1

    read = [step for step in chain_words(catalog).steps if step.method == "handle"]

    assert [step.descriptor for step in read] == [step["descriptor"] for step in written]
    assert len({step.descriptor for step in read}) == len(written)
    assert [dict(step.captures) for step in read] == [step["captures"] for step in written]


# What each spelling of nothing gave before the words were one record: no entry, the refusal of
# the file, or (`null` where a list is walked) an error of Python's own, which no shipped
# catalog meets.
ABSENT = object()
NOTHING = "nothing"
NOT_WALKED = "not iterable"


@pytest.mark.parametrize(
    "word, read, empty, spellings",
    [
        ("beans", lambda words: words.bean_roots, (), (NOTHING, NOT_WALKED, NOTHING)),
        ("steps", lambda words: words.steps, (), (NOTHING, NOT_WALKED, NOTHING)),
        (
            "terminal",
            lambda words: words.terminals,
            Terminals(frozenset(), (), {}, ()),
            (NOTHING, NOT_WALKED, NOTHING),
        ),
        (
            "undeclared_steps",
            lambda words: words.undeclared,
            Undeclared((), ()),
            (NOTHING, NOTHING, "`undeclared_steps` must be"),
        ),
        (
            "annotations",
            lambda words: words.annotations,
            (),
            (NOTHING, NOTHING, "a non-empty list of entries is required"),
        ),
        (
            "class_label",
            lambda words: words.class_labels,
            (),
            (
                "exactly where the catalog declares `class_label`",
                "`class_label` is a list",
                NOTHING,
            ),
        ),
    ],
)
def test_absent_null_and_empty_read_as_today(
    word: str, read: Callable[[ChainWords], object], empty: object, spellings: tuple[str, ...]
):
    root = LABELLED if word == "class_label" else ROUTE
    for spelled, answer in zip((ABSENT, None, []), spellings, strict=True):
        catalog = _written(roots=[root], **({} if spelled is ABSENT else {word: spelled}))
        if answer == NOTHING:
            assert read(chain_words(catalog)) == empty
            continue
        with pytest.raises(TypeError if answer == NOT_WALKED else CatalogError, match=answer):
            chain_words(catalog)


def test_what_holds_for_a_handler_is_read_once_for_the_chains_that_carry_it():
    """The words are the catalog's, so the record holds each once; a chain carries that they
    hold for its handler, and the class the framework uses where no handler is written."""
    stated = {
        "annotations": [{"fqn": "com.acme.only_post", "method": ["POST"]}],
        "supertype": "com.acme.View",
    }
    handler = {"arg": 1, "keyword": "view", "absent_value": "com.acme.Default"}
    handling = {**ROUTE, "captures": {"url": "arg0", "handler": handler}}

    words = chain_words(_written(roots=[handling], **stated))

    assert [entry.http_method for entry in words.annotations] == [("POST",)]
    assert words.supertype == ("com/acme/View#",)
    captures = words.roots[0].captures
    assert captures[NARROWED_BY] is True
    assert captures[HANDLER_THROUGH] == "com/acme/Default#"

    no_handler = chain_words(_written(roots=[{**ROUTE, "captures": {"url": "arg0"}}], **stated))

    assert no_handler.annotations == ()
    assert no_handler.supertype == ()


def test_heirs_widen_the_roots_alone_and_come_after_the_declared_owner():
    words = chain_words(
        _written(roots=[ROUTE], steps=[{"owner": "com.acme.Router", "method": "name"}])
    )
    router, own = "com/acme/Router#", "com/acme/OwnRouter#"
    dispatch = Dispatch(
        bodies={},
        declared=set(),
        subtypes={router: [own]},
        ancestors={own: [(router, "extends", False)]},
        scanned={own},
    )

    widened = with_heirs(words, dispatch)

    assert widened.roots[0].owners == (router, own)
    assert widened.steps == words.steps
