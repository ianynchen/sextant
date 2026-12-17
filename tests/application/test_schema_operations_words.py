"""What a `schema_operations` catalog says, read into one record
(`engines/schema_operations/words.py`)."""

from dataclasses import replace
from typing import Any

import pytest

from sextant.application.ports.catalogs import Catalog, CatalogError
from sextant.application.resolve.engines.schema_operations.words import (
    SchemaOperations,
    SchemaOperationsWords,
    words_of,
)
from sextant.ingress.catalogs.yaml_source import YamlCatalogSource
from sextant.resources import catalogs_dir


@pytest.fixture(scope="module")
def shipped() -> dict[str, Catalog]:
    return {catalog.id: catalog for catalog in YamlCatalogSource(catalogs_dir()).load()}


def _block(catalog: Catalog, **words: Any) -> Catalog:
    block = {
        key: value
        for key, value in {**catalog.matches["schema_operations"], **words}.items()
        if value is not ...
    }
    return replace(catalog, matches={"schema_operations": block})


def test_a_catalog_is_one_record(shipped: dict[str, Catalog]):
    assert words_of(shipped["wsdl-schema"]) == SchemaOperationsWords(
        SchemaOperations(schema_format="wsdl", operations={"operation": "operation"})
    )


def test_the_roots_of_a_graph_schema_are_each_a_role(shipped: dict[str, Catalog]):
    operations = words_of(shipped["graphql-schema"]).operations.operations

    assert set(operations) >= {"query", "mutation", "subscription"}


def test_no_block_is_refused(shipped: dict[str, Catalog]):
    with pytest.raises(CatalogError, match="declares no `schema_operations` block"):
        words_of(replace(shipped["wsdl-schema"], matches={}))


@pytest.mark.parametrize("broken", [..., None, "", 7])
def test_a_schema_format_that_is_not_a_name_is_refused(shipped: dict[str, Catalog], broken: Any):
    with pytest.raises(CatalogError, match="schema_format"):
        words_of(_block(shipped["wsdl-schema"], schema_format=broken))


@pytest.mark.parametrize("broken", [..., None, {}, ["query"], {"query": ""}, {"query": 7}])
def test_operations_that_are_not_role_to_method_are_refused(
    shipped: dict[str, Catalog], broken: Any
):
    with pytest.raises(CatalogError, match="schema_operations.operations"):
        words_of(_block(shipped["wsdl-schema"], operations=broken))
