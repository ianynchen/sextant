"""What an `interface_implementation` catalog says, read into one record
(`engines/interface_implementation/words.py`)."""

from dataclasses import replace
from typing import Any

import pytest

from sextant.application.ports.catalogs import Catalog, CatalogError
from sextant.application.resolve.engines.interface_implementation.words import (
    InterfaceImplementationWords,
    Registration,
    Step,
    words_of,
)
from sextant.ingress.catalogs.yaml_source import YamlCatalogSource
from sextant.resources import catalogs_dir

_SUBSCRIBER = "com/google/cloud/pubsub/v1/Subscriber#"


@pytest.fixture(scope="module")
def shipped() -> dict[str, Catalog]:
    return {catalog.id: catalog for catalog in YamlCatalogSource(catalogs_dir()).load()}


def _registration(catalog: Catalog, **words: Any) -> Catalog:
    registration = {
        key: value
        for key, value in {**catalog.matches["registration"], **words}.items()
        if value is not ...
    }
    return replace(catalog, matches={**catalog.matches, "registration": registration})


def test_a_catalog_is_one_record(shipped: dict[str, Catalog]):
    assert words_of(shipped["google-pubsub-subscriber"]) == InterfaceImplementationWords(
        interfaces=("com/google/cloud/pubsub/v1/MessageReceiver#",),
        handler_method="receiveMessage",
        registration=Registration(
            owners=(_SUBSCRIBER,),
            method="newBuilder",
            channel_arg=0,
            receiver_arg=1,
            started_by=(
                Step(
                    owners=("com/google/cloud/pubsub/v1/Subscriber$Builder#",),
                    method="build",
                    written="com.google.cloud.pubsub.v1.Subscriber$Builder.build",
                ),
                Step(
                    owners=(_SUBSCRIBER,),
                    method="startAsync",
                    written="com.google.cloud.pubsub.v1.Subscriber.startAsync",
                ),
            ),
        ),
    )


def test_a_registration_with_no_activation_has_no_steps(shipped: dict[str, Catalog]):
    catalog = _registration(shipped["google-pubsub-subscriber"], started_by=...)

    assert words_of(catalog).registration.started_by == ()


def test_an_owner_may_be_a_list(shipped: dict[str, Catalog]):
    catalog = _registration(shipped["google-pubsub-subscriber"], owner=["a.B", "c.D"])

    assert words_of(catalog).registration.owners == ("a/B#", "c/D#")


@pytest.mark.parametrize("key", ["owner", "method", "channel_arg", "receiver_arg"])
def test_a_registration_missing_a_word_is_refused(shipped: dict[str, Catalog], key: str):
    catalog = _registration(shipped["google-pubsub-subscriber"], **{key: ...})

    with pytest.raises(CatalogError, match=f"`registration` is missing {key}"):
        words_of(catalog)


@pytest.mark.parametrize("broken", [[], "build", [{"owner": "a.B"}], [{"method": "build"}]])
def test_a_broken_activation_is_refused(shipped: dict[str, Catalog], broken: object):
    catalog = _registration(shipped["google-pubsub-subscriber"], started_by=broken)

    with pytest.raises(CatalogError, match="started_by") as refused:
        words_of(catalog)
    assert str(refused.value).startswith(f"loading catalog {catalog.source}: ")


@pytest.mark.parametrize("broken", [{"owner": "a.B"}, {"owner": "a.B", "method": "of", "arg": "x"}])
def test_a_broken_channel_via_is_refused(shipped: dict[str, Catalog], broken: object):
    catalog = _registration(shipped["google-pubsub-subscriber"], channel_via=broken)

    with pytest.raises(CatalogError, match="channel_via"):
        words_of(catalog)


def test_a_missing_top_word_is_refused(shipped: dict[str, Catalog]):
    source = shipped["google-pubsub-subscriber"]
    catalog = replace(
        source, matches={k: v for k, v in source.matches.items() if k != "handler_method"}
    )

    with pytest.raises(CatalogError, match="is missing handler_method"):
        words_of(catalog)


@pytest.mark.parametrize(("word", "steps"), [("started_by", 0), ("channel_via", 2)])
def test_a_registration_word_with_no_value_is_read_as_absent(
    shipped: dict[str, Catalog], word: str, steps: int
):
    catalog = _registration(shipped["google-pubsub-subscriber"], **{word: None})

    assert len(words_of(catalog).registration.started_by) == steps


@pytest.mark.parametrize("owner", [7, True, [7], [None], {"a": "b"}])
def test_a_started_by_owner_that_is_not_a_type_name_is_refused(
    shipped: dict[str, Catalog], owner: object
):
    catalog = _registration(
        shipped["google-pubsub-subscriber"], started_by=[{"owner": owner, "method": "build"}]
    )

    with pytest.raises((CatalogError, TypeError), match="name a type|catalog type name") as refused:
        words_of(catalog)
    assert str(catalog.source) in str(refused.value) or refused.type is TypeError
