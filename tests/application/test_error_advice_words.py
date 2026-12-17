"""What an `error_advice` catalog says, read into one record
(`engines/error_advice/words.py`)."""

from dataclasses import replace

import pytest

from sextant.application.ports.catalogs import Catalog, CatalogError
from sextant.application.resolve.engines.error_advice.words import (
    ErrorAdviceWords,
    StatusFrom,
    words_of,
)
from sextant.ingress.catalogs.yaml_source import YamlCatalogSource
from sextant.resources import catalogs_dir

_ROOTS = (
    "java/lang/Throwable#",
    "java/lang/Exception#",
    "java/lang/RuntimeException#",
    "java/lang/Error#",
)
_ADVICE = (
    "org/springframework/web/bind/annotation/ControllerAdvice#",
    "org/springframework/web/bind/annotation/RestControllerAdvice#",
)
_CONTROLLERS = (
    "org/springframework/stereotype/Controller#",
    "org/springframework/web/bind/annotation/RestController#",
)
_SCOPE = ("annotations", "basePackages", "basePackageClasses", "assignableTypes")


@pytest.fixture(scope="module")
def shipped() -> dict[str, Catalog]:
    return {catalog.id: catalog for catalog in YamlCatalogSource(catalogs_dir()).load()}


def _with(catalog: Catalog, **words: object) -> Catalog:
    return replace(catalog, matches={**catalog.matches, **words})


def _without(catalog: Catalog, *keys: str) -> Catalog:
    return replace(catalog, matches={k: v for k, v in catalog.matches.items() if k not in keys})


def test_a_status_catalog_is_one_record(shipped: dict[str, Catalog]):
    assert words_of(shipped["spring-advice"]) == ErrorAdviceWords(
        handler_annotations=("org/springframework/web/bind/annotation/ExceptionHandler#",),
        advice_annotations=_ADVICE,
        controller_annotations=_CONTROLLERS,
        scope_from=_SCOPE,
        status=StatusFrom(
            annotations=("org/springframework/web/bind/annotation/ResponseStatus#",),
            keys=("code", "value"),
        ),
        exception_roots=_ROOTS,
    )


def test_a_catalog_with_no_status_concept_has_no_status(shipped: dict[str, Catalog]):
    words = words_of(shipped["spring-stomp-advice"])

    assert words.status is None
    assert words.handler_annotations == (
        "org/springframework/messaging/handler/annotation/MessageExceptionHandler#",
    )


@pytest.mark.parametrize("key", ["status_annotation", "status_from"])
def test_half_a_status_rule_is_refused(shipped: dict[str, Catalog], key: str):
    with pytest.raises(CatalogError, match="half a rule"):
        words_of(_without(shipped["spring-advice"], key))


@pytest.mark.parametrize(
    "key", ["advice_annotations", "scope_from", "exception_roots", "status_from"]
)
@pytest.mark.parametrize("broken", [None, [], "one", [7]])
def test_a_list_word_that_is_not_a_list_of_names_is_refused(
    shipped: dict[str, Catalog], key: str, broken: object
):
    with pytest.raises(CatalogError, match="non-empty list of strings"):
        words_of(_with(shipped["spring-advice"], **{key: broken}))


def test_a_missing_word_is_refused(shipped: dict[str, Catalog]):
    with pytest.raises(CatalogError, match="is missing handler_annotation"):
        words_of(_without(shipped["spring-advice"], "handler_annotation"))


def test_handler_annotation_may_be_a_list(shipped: dict[str, Catalog]):
    catalog = _with(shipped["spring-advice"], handler_annotation=["a.B", "a.C"])

    assert words_of(catalog).handler_annotations == ("a/B#", "a/C#")
