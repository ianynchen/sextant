"""What a `derived_resource` catalog says, read into one record
(`engines/derived_resource/words.py`). The refusals of its words are in
`test_derived_resource.py`."""

from dataclasses import replace
from typing import Any

import pytest

from sextant.application.ports.catalogs import Catalog, CatalogError
from sextant.application.resolve.engines.derived_resource.words import (
    BasePath,
    DerivedResourceWords,
    DerivedRoute,
    DetectionStrategy,
    words_of,
)
from sextant.ingress.catalogs.yaml_source import YamlCatalogSource
from sextant.resources import catalogs_dir

_PAGEABLE = "findAll(org.springframework.data.domain.Pageable)"
_SORT = "findAll(org.springframework.data.domain.Sort)"
_CRUD = ("findAll()", "findById(ID)", "save(T)", "delete(T)", "deleteById(ID)")
_PAGING_AND_SORTING = frozenset({_PAGEABLE, _SORT})
_ALL = frozenset({_PAGEABLE, _SORT, *_CRUD})
_REPO = "org/springframework/data/repository"


@pytest.fixture(scope="module")
def shipped() -> dict[str, Catalog]:
    return {catalog.id: catalog for catalog in YamlCatalogSource(catalogs_dir()).load()}


def test_the_shipped_catalog_is_one_record(shipped: dict[str, Catalog]):
    assert words_of(shipped["spring-data-rest"]) == DerivedResourceWords(
        repositories={
            f"{_REPO}/Repository#": frozenset(),
            f"{_REPO}/CrudRepository#": frozenset(_CRUD),
            f"{_REPO}/ListCrudRepository#": frozenset(_CRUD),
            f"{_REPO}/PagingAndSortingRepository#": _PAGING_AND_SORTING,
            f"{_REPO}/ListPagingAndSortingRepository#": _PAGING_AND_SORTING,
            "org/springframework/data/jpa/repository/JpaRepository#": _ALL,
            "org/springframework/data/mongodb/repository/MongoRepository#": _ALL,
        },
        routes=(
            DerivedRoute("GET", False, (_PAGEABLE, _SORT, "findAll()")),
            DerivedRoute("POST", False, ("save(T)",)),
            DerivedRoute("GET", True, ("findById(ID)",)),
            DerivedRoute("PUT", True, ("save(T)",)),
            DerivedRoute("PATCH", True, ("save(T)",)),
            DerivedRoute("DELETE", True, ("delete(T)", "deleteById(ID)")),
        ),
        item_segment="{id}",
        search_segment="search",
        resource_annotations=(
            "org/springframework/data/rest/core/annotation/RepositoryRestResource#",
        ),
        member_annotations=("org/springframework/data/rest/core/annotation/RestResource#",),
        no_repository_beans=(f"{_REPO}/NoRepositoryBean#",),
        path_attribute="path",
        exported_attribute="exported",
        crud_methods=frozenset(
            [
                "save",
                "saveAll",
                "saveAndFlush",
                "saveAllAndFlush",
                "findById",
                "findAll",
                "findAllById",
                "existsById",
                "count",
                "delete",
                "deleteById",
                "deleteAll",
                "deleteAllById",
                "deleteInBatch",
                "deleteAllInBatch",
                "deleteAllByIdInBatch",
                "flush",
                "getOne",
                "getById",
                "getReferenceById",
            ]
        ),
        base_path=BasePath(key="spring.data.rest.base-path"),
        detection_strategy=DetectionStrategy(
            key="spring.data.rest.detection-strategy",
            strategies={
                "default": frozenset({"public_only", "honors_exported"}),
                "all": frozenset(),
                "annotated": frozenset({"annotated_only", "honors_exported"}),
                "visibility": frozenset({"public_only"}),
            },
        ),
    )


def test_a_route_with_no_item_word_is_a_collection_route(shipped: dict[str, Catalog]):
    source = shipped["spring-data-rest"]
    catalog = replace(
        source,
        matches={
            **source.matches,
            "repositories": {"com.acme.Contract": ["save(T)"]},
            "routes": [{"method": "POST", "needs": ["save(T)"]}],
        },
    )

    assert words_of(catalog).routes == (DerivedRoute("POST", False, ("save(T)",)),)


@pytest.mark.parametrize("key", ["repositories", "routes", "base_path", "detection_strategy"])
def test_a_missing_word_is_refused(shipped: dict[str, Catalog], key: str):
    source = shipped["spring-data-rest"]
    catalog = replace(source, matches={k: v for k, v in source.matches.items() if k != key})

    with pytest.raises(CatalogError, match=f"is missing .*{key}"):
        words_of(catalog)


def test_a_flag_the_style_does_not_implement_is_refused(shipped: dict[str, Catalog]):
    source = shipped["spring-data-rest"]
    detection: Any = {**source.matches["detection_strategy"], "strategies": {"default": ["odd"]}}
    catalog = replace(source, matches={**source.matches, "detection_strategy": detection})

    with pytest.raises(CatalogError, match="which this style does not implement"):
        words_of(catalog)
