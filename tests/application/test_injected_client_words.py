"""What an `injected_client` catalog says, read into one record
(`engines/injected_client/words.py`)."""

from dataclasses import replace

import pytest

from sextant.application.ports.catalogs import Catalog, CatalogError
from sextant.application.resolve.engines.injected_client.words import (
    InjectedClientWords,
    InterfaceClient,
    words_of,
)
from sextant.application.resolve.shapes.identity_calls import MarkerCall
from sextant.ingress.catalogs.yaml_source import YamlCatalogSource
from sextant.resources import catalogs_dir

_BUILDER = MarkerCall(owner="io/grpc/ServiceDescriptor#", method="newBuilder")


@pytest.fixture(scope="module")
def shipped() -> dict[str, Catalog]:
    return {catalog.id: catalog for catalog in YamlCatalogSource(catalogs_dir()).load()}


def _with(catalog: Catalog, **words: object) -> Catalog:
    return replace(catalog, matches={**catalog.matches, **words})


def _without(catalog: Catalog, *keys: str) -> Catalog:
    return replace(catalog, matches={k: v for k, v in catalog.matches.items() if k not in keys})


def test_a_catalog_with_every_word_is_one_record(shipped: dict[str, Catalog]):
    assert words_of(shipped["grpc-quarkus-client"]) == InjectedClientWords(
        field_annotations=("io/quarkus/grpc/GrpcClient#",),
        service_name_call=_BUILDER,
        interface_client=InterfaceClient(implements="io/quarkus/grpc/MutinyClient#"),
        served_by_annotation="io/quarkus/grpc/GrpcService#",
    )


def test_a_catalog_with_the_two_required_words_has_no_optional_one(
    shipped: dict[str, Catalog],
):
    assert words_of(shipped["grpc-net-devh"]) == InjectedClientWords(
        field_annotations=("net/devh/boot/grpc/client/inject/GrpcClient#",),
        service_name_call=_BUILDER,
        interface_client=None,
        served_by_annotation=None,
    )


@pytest.mark.parametrize("key", ["field_annotation", "identity_marker"])
def test_a_missing_required_word_is_refused(shipped: dict[str, Catalog], key: str):
    with pytest.raises(CatalogError, match=f"is missing {key}"):
        words_of(_without(shipped["grpc-net-devh"], key))


@pytest.mark.parametrize("marker", [None, {}, {"service_name_call": {"owner": "a.B"}}])
def test_a_marker_that_is_not_owner_and_method_is_refused(
    shipped: dict[str, Catalog], marker: object
):
    with pytest.raises(CatalogError, match="identity_marker"):
        words_of(_with(shipped["grpc-net-devh"], identity_marker=marker))


@pytest.mark.parametrize("key", ["served_by_annotation", "interface_client"])
@pytest.mark.parametrize("broken", [None, 7, ["a.B"], {}])
def test_an_optional_word_with_the_wrong_form_is_refused(
    shipped: dict[str, Catalog], key: str, broken: object
):
    with pytest.raises(CatalogError, match=f"matches.{key}"):
        words_of(_with(shipped["grpc-net-devh"], **{key: broken}))
