"""What a `supertype_derived` catalog says, read into one record
(`engines/supertype_derived/words.py`)."""

from dataclasses import replace
from typing import Any

import pytest

from sextant.application.ports.catalogs import Catalog, CatalogError
from sextant.application.resolve.engines.supertype_derived.words import (
    DelegatingBean,
    Marker,
    SupertypeDerivedWords,
    marker_of,
    words_of,
)
from sextant.application.resolve.rules.client_keys import ClientKeys
from sextant.application.resolve.shapes.identity_calls import MarkerCall
from sextant.ingress.catalogs.yaml_source import YamlCatalogSource
from sextant.resources import catalogs_dir

_MARKER = Marker(
    service_name_call=MarkerCall("io/grpc/ServiceDescriptor#", "newBuilder"),
    method_name_call=MarkerCall("io/grpc/MethodDescriptor#", "generateFullMethodName"),
)


@pytest.fixture(scope="module")
def shipped() -> dict[str, Catalog]:
    return {catalog.id: catalog for catalog in YamlCatalogSource(catalogs_dir()).load()}


def _with(catalog: Catalog, **words: Any) -> Catalog:
    return replace(
        catalog, matches={k: v for k, v in {**catalog.matches, **words}.items() if v is not ...}
    )


def test_a_catalog_naming_the_client_side_and_a_binding_method(shipped: dict[str, Catalog]):
    assert words_of(shipped["grpc-java"]) == SupertypeDerivedWords(
        marker=_MARKER,
        service_supertype=None,
        served_by_annotation=None,
        binding_method="bindService",
        delegating_bean=None,
        client=ClientKeys("io/grpc/stub/AbstractStub#", "io/grpc/stub/ClientCalls#"),
    )


def test_a_catalog_naming_a_wrapper_and_the_annotation_that_serves(shipped: dict[str, Catalog]):
    assert words_of(shipped["grpc-quarkus"]) == SupertypeDerivedWords(
        marker=_MARKER,
        service_supertype="io/grpc/BindableService#",
        served_by_annotation="io/quarkus/grpc/GrpcService#",
        binding_method=None,
        delegating_bean=DelegatingBean(
            implements="io/quarkus/grpc/MutinyBean#", delegate_field="delegate"
        ),
        client=None,
    )


def test_the_marker_alone_is_what_the_hops_pass_asks_for(shipped: dict[str, Catalog]):
    assert marker_of(shipped["grpc-java"]) == _MARKER


@pytest.mark.parametrize("key", ["supertype_marker", "members"])
def test_a_missing_word_is_refused(shipped: dict[str, Catalog], key: str):
    with pytest.raises(CatalogError, match=f"is missing {key}"):
        words_of(_with(shipped["grpc-java"], **{key: ...}))


def test_the_one_legal_members_word_is_checked(shipped: dict[str, Catalog]):
    with pytest.raises(CatalogError, match="is not `overridden_public_methods`"):
        words_of(_with(shipped["grpc-java"], members="all"))


@pytest.mark.parametrize(
    "broken",
    [None, {}, {"service_name_call": {"owner": "a.B", "method": "m"}}],
)
def test_a_marker_missing_a_call_is_refused(shipped: dict[str, Catalog], broken: Any):
    with pytest.raises(CatalogError, match="`supertype_marker` is missing"):
        words_of(_with(shipped["grpc-java"], supertype_marker=broken))


@pytest.mark.parametrize("call", [None, {"owner": "a.B"}, {"owner": 7, "method": "m"}])
def test_a_marker_call_that_is_not_owner_and_method_is_refused(
    shipped: dict[str, Catalog], call: Any
):
    marker = {**shipped["grpc-java"].matches["supertype_marker"], "method_name_call": call}

    with pytest.raises(CatalogError, match="`supertype_marker.method_name_call` must be"):
        words_of(_with(shipped["grpc-java"], supertype_marker=marker))


@pytest.mark.parametrize("key", ["service_supertype", "served_by_annotation"])
@pytest.mark.parametrize("broken", [None, 7, ["a.B"]])
def test_an_optional_type_that_is_not_one_name_is_refused(
    shipped: dict[str, Catalog], key: str, broken: Any
):
    with pytest.raises(CatalogError, match=f"`matches.{key}` must name one type"):
        words_of(_with(shipped["grpc-java"], **{key: broken}))


@pytest.mark.parametrize("broken", [None, 7, ["a"]])
def test_a_binding_method_that_is_not_one_name_is_refused(shipped: dict[str, Catalog], broken: Any):
    with pytest.raises(CatalogError, match="`matches.binding_method` must name one method"):
        words_of(_with(shipped["grpc-java"], binding_method=broken))


@pytest.mark.parametrize("broken", [None, "a.B", {"implements": "a.B"}, {"delegate_field": "x"}])
def test_a_delegating_bean_that_is_not_implements_and_field_is_refused(
    shipped: dict[str, Catalog], broken: Any
):
    with pytest.raises(CatalogError, match="`matches.delegating_bean` must be"):
        words_of(_with(shipped["grpc-java"], delegating_bean=broken))


def test_half_the_client_side_is_refused(shipped: dict[str, Catalog]):
    with pytest.raises(CatalogError, match="declared together"):
        words_of(_with(shipped["grpc-java"], client_call_owner=...))
