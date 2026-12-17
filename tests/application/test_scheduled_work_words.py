"""What a `scheduled_work` catalog says, read into one record
(`engines/scheduled_work/words.py`)."""

from dataclasses import replace
from typing import Any

import pytest

from sextant.application.ports.catalogs import Catalog, CatalogError
from sextant.application.resolve.engines.scheduled_work.words import ScheduledWorkWords, words_of
from sextant.ingress.catalogs.yaml_source import YamlCatalogSource
from sextant.resources import catalogs_dir


@pytest.fixture(scope="module")
def shipped() -> dict[str, Catalog]:
    return {catalog.id: catalog for catalog in YamlCatalogSource(catalogs_dir()).load()}


def _with(catalog: Catalog, **words: Any) -> Catalog:
    return replace(
        catalog,
        matches={k: v for k, v in {**catalog.matches, **words}.items() if v is not ...},
    )


def test_a_catalog_is_one_record(shipped: dict[str, Catalog]):
    assert words_of(shipped["spring-scheduling"]) == ScheduledWorkWords(
        annotations=("org/springframework/scheduling/annotation/Scheduled#",),
        containers=("org/springframework/scheduling/annotation/Schedules#",),
        triggers={
            "cron": "cron",
            "fixedDelay": "fixedDelay",
            "fixedDelayString": "fixedDelay",
            "fixedRate": "fixedRate",
            "fixedRateString": "fixedRate",
        },
        disabled={"cron": "-"},
    )


def test_a_catalog_with_no_sentinel_withdraws_nothing(shipped: dict[str, Catalog]):
    assert words_of(_with(shipped["spring-scheduling"], disabled=...)).disabled == {}


@pytest.mark.parametrize("key", ["annotation", "container", "triggers"])
def test_a_missing_word_is_refused(shipped: dict[str, Catalog], key: str):
    with pytest.raises(CatalogError, match=f"is missing {key}"):
        words_of(_with(shipped["spring-scheduling"], **{key: ...}))


@pytest.mark.parametrize("broken", [None, {}, ["cron"], {"cron": 7}, {7: "cron"}])
def test_triggers_that_are_not_attribute_to_kind_are_refused(
    shipped: dict[str, Catalog], broken: object
):
    with pytest.raises(CatalogError, match="`triggers` must be a non-empty mapping"):
        words_of(_with(shipped["spring-scheduling"], triggers=broken))


@pytest.mark.parametrize("broken", [[], "-", {"cron": 7}])
def test_a_sentinel_that_is_not_attribute_to_value_is_refused(
    shipped: dict[str, Catalog], broken: object
):
    with pytest.raises(CatalogError, match="`disabled` must be a mapping"):
        words_of(_with(shipped["spring-scheduling"], disabled=broken))


def test_a_sentinel_on_an_attribute_no_trigger_names_is_refused(shipped: dict[str, Catalog]):
    with pytest.raises(CatalogError, match="`disabled` names"):
        words_of(_with(shipped["spring-scheduling"], disabled={"initialDelay": "-"}))


def test_a_sentinel_with_no_value_withdraws_nothing(shipped: dict[str, Catalog]):
    assert words_of(_with(shipped["spring-scheduling"], disabled=None)).disabled == {}
