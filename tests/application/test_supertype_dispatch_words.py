"""What a `supertype_dispatch` catalog says, read into one record
(`engines/supertype_dispatch/words.py`)."""

from dataclasses import replace
from typing import Any

import pytest

from sextant.application.ports.catalogs import Catalog, CatalogError
from sextant.application.resolve.engines.supertype_dispatch.words import (
    AddressFrom,
    DispatchedMethod,
    SupertypeDispatchWords,
    words_of,
)
from sextant.ingress.catalogs.yaml_source import YamlCatalogSource
from sextant.resources import catalogs_dir

_REQUEST = "javax/servlet/http/HttpServletRequest#"
_RESPONSE = "javax/servlet/http/HttpServletResponse#"
_DO = (_REQUEST, _RESPONSE)


@pytest.fixture(scope="module")
def shipped() -> dict[str, Catalog]:
    return {catalog.id: catalog for catalog in YamlCatalogSource(catalogs_dir()).load()}


def _with(catalog: Catalog, **words: Any) -> Catalog:
    return replace(
        catalog, matches={k: v for k, v in {**catalog.matches, **words}.items() if v is not ...}
    )


def test_a_catalog_is_one_record(shipped: dict[str, Catalog]):
    assert words_of(shipped["javax-servlet"]) == SupertypeDispatchWords(
        supertypes=("javax/servlet/http/HttpServlet#",),
        address=AddressFrom(
            annotation="javax/servlet/annotation/WebServlet#", args=("urlPatterns", "value")
        ),
        dispatch=tuple(
            DispatchedMethod((name, _DO), method)
            for name, method in [
                ("doGet", "GET"),
                ("doPost", "POST"),
                ("doPut", "PUT"),
                ("doDelete", "DELETE"),
                ("doHead", "HEAD"),
                ("doOptions", "OPTIONS"),
                ("doTrace", "TRACE"),
            ]
        ),
        bypassed_by=(
            ("service", _DO),
            ("service", ("javax/servlet/ServletRequest#", "javax/servlet/ServletResponse#")),
        ),
    )


def test_a_supertype_may_be_a_list(shipped: dict[str, Catalog]):
    catalog = _with(shipped["javax-servlet"], supertype=["a.B", "c.D"])

    assert words_of(catalog).supertypes == ("a/B#", "c/D#")


def test_no_bypass_is_an_empty_list_and_must_be_said(shipped: dict[str, Catalog]):
    assert words_of(_with(shipped["javax-servlet"], bypassed_by=[])).bypassed_by == ()

    with pytest.raises(CatalogError, match="is missing bypassed_by"):
        words_of(_with(shipped["javax-servlet"], bypassed_by=...))


@pytest.mark.parametrize("key", ["supertype", "address", "members", "dispatch"])
def test_a_missing_word_is_refused(shipped: dict[str, Catalog], key: str):
    with pytest.raises(CatalogError, match=f"is missing {key}"):
        words_of(_with(shipped["javax-servlet"], **{key: ...}))


@pytest.mark.parametrize(
    "broken, refusal",
    [
        (None, "`supertype` must be a dotted type name"),
        (7, "matches.supertype must name a type or a list of them, not int"),
        ({}, "matches.supertype must name a type or a list of them, not dict"),
    ],
)
def test_a_supertype_that_is_no_name_is_refused(
    shipped: dict[str, Catalog], broken: Any, refusal: str
):
    with pytest.raises(CatalogError, match=refusal):
        words_of(_with(shipped["javax-servlet"], supertype=broken))


def test_the_one_legal_members_word_is_checked(shipped: dict[str, Catalog]):
    with pytest.raises(CatalogError, match="is not `overridden_dispatch_methods`"):
        words_of(_with(shipped["javax-servlet"], members="all"))


@pytest.mark.parametrize(
    "broken",
    [
        None,
        {},
        {"annotation": "a.B"},
        {"annotation": "a.B", "args": []},
        {"annotation": 7, "args": ["x"]},
    ],
)
def test_an_address_that_is_not_annotation_and_arguments_is_refused(
    shipped: dict[str, Catalog], broken: Any
):
    with pytest.raises(CatalogError, match="`address` must be"):
        words_of(_with(shipped["javax-servlet"], address=broken))


@pytest.mark.parametrize(
    "broken",
    [
        [],
        None,
        [{"name": "doGet", "method": "GET"}],
        [{"name": "doGet", "parameters": [], "method": 1}],
    ],
)
def test_a_dispatch_that_does_not_name_parameters_is_refused(
    shipped: dict[str, Catalog], broken: Any
):
    with pytest.raises(CatalogError, match="`dispatch` must be a non-empty list"):
        words_of(_with(shipped["javax-servlet"], dispatch=broken))
