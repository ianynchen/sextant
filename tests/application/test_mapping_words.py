"""What a catalog's `mapping` and its `type_annotation` say, each read by one module
(`rules/mapping_words.py`)."""

from pathlib import Path
from typing import Any

import pytest

from sextant.application.ports.catalogs import Catalog, CatalogError
from sextant.application.resolve.rules.mapping_words import (
    MappedAnnotation,
    MappingWords,
    Sibling,
    TypeMedia,
    Unless,
    mapping_words,
    type_gate_of,
)
from sextant.ingress.catalogs.yaml_source import YamlCatalogSource
from sextant.resources import catalogs_dir

GET = {"fqn": "com.acme.Get"}


def _written(style: str = "annotation_driven", **matches: Any) -> Catalog:
    return Catalog(
        id="invented",
        style=style,
        protocol="http",
        direction="inbound",
        requires=(),
        matches=matches,
        source=Path("tests/invented.yml"),
    )


def _mapping(**words: Any) -> MappingWords:
    read = mapping_words(_written(mapping={"annotations": [GET], **words}))
    assert read is not None
    return read


def test_a_mapping_is_held_as_the_facts_write_it():
    def sibling(name: str) -> dict[str, str]:
        return {"annotation": f"com.acme.{name}", "arg": "value"}

    read = _mapping(
        annotations=[
            GET,
            {
                "fqn": "com.acme.Delete",
                "method": ["DELETE"],
                "requires_qualifier": True,
                "unless": {"attribute": "off", "equals": True},
                "path_fallback": "declaring_type_simple_name",
                "container": "com.acme.Deletes",
            },
        ],
        prefix_annotation="com.acme.Path",
        peer_annotation=["com.acme.Client", "org.acme.Client"],
        class_level="sibling",
        path_from=["value", "path"],
        path_from_siblings=[sibling("Name"), sibling("Alias")],
        prefix_from=["base"],
        peer_from=["url"],
        method_from="method",
        all_methods=["GET", "DELETE"],
        verbless_serves="any",
        pattern_from=["regex"],
        consumes_from=["in"],
        produces_from=["out"],
        produces_from_siblings=[sibling("Produces")],
        consumes_from_siblings=[sibling("Consumes")],
        type_media_from_siblings={"produces": [sibling("Produces")]},
        path_fallback="construct_name",
        fallback_prefix_attr="namePrefix",
        fallback_scope_separator=".",
        qualifier_from=["parent"],
        qualifier_separator=":",
        qualifier_format="qname",
        namespace_default="reversed_package",
        members="public_methods",
        path_separator="/",
        path_prefix="/actuator",
        duplicate="conflict",
        discriminators=["params", "headers"],
        custom_condition="com.acme.Handlers",
        request_requirement_attrs={"params": "param"},
        inherit_siblings="all_or_nothing",
        inherit_unoverridden=True,
        selected_by_parameter=["com.acme.Observes"],
    )

    produces = Sibling("com/acme/Produces#", "value")
    assert read == MappingWords(
        annotations=(
            MappedAnnotation(
                fqn="com/acme/Get#",
                methods=None,
                requires_qualifier=False,
                unless=None,
                path_fallback="construct_name",
                container=None,
            ),
            MappedAnnotation(
                fqn="com/acme/Delete#",
                methods=("DELETE",),
                requires_qualifier=True,
                unless=Unless("off", "true"),
                path_fallback="declaring_type_simple_name",
                container="com/acme/Deletes#",
            ),
        ),
        prefix_annotation=("com/acme/Path#",),
        peer_annotation=("com/acme/Client#", "org/acme/Client#"),
        class_level="sibling",
        path_from=("value", "path"),
        path_from_siblings=(
            Sibling("com/acme/Name#", "value"),
            Sibling("com/acme/Alias#", "value"),
        ),
        prefix_from=("base",),
        peer_from=("url",),
        method_from="method",
        all_methods=("GET", "DELETE"),
        verbless_serves="any",
        pattern_from=("regex",),
        consumes_from=("in",),
        produces_from=("out",),
        produces_from_siblings=(produces,),
        consumes_from_siblings=(Sibling("com/acme/Consumes#", "value"),),
        type_media_from_siblings=TypeMedia(produces=(produces,), consumes=()),
        path_fallback="construct_name",
        fallback_prefix_attr="namePrefix",
        fallback_scope_separator=".",
        qualifier_from=("parent",),
        qualifier_separator=":",
        qualifier_format="qname",
        namespace_default="reversed_package",
        members="public_methods",
        path_separator="/",
        path_prefix="/actuator",
        duplicate="conflict",
        discriminators=("params", "headers"),
        custom_condition="com/acme/Handlers#",
        request_requirement_attrs={"params": "param"},
        inherit_siblings=True,
        inherit_unoverridden=True,
        selected_by_parameter=frozenset({"com/acme/Observes#"}),
    )


@pytest.mark.parametrize("matches", [{}, {"mapping": None}, {"mapping": {}}])
def test_a_catalog_with_no_mapping_has_no_words_of_one(matches: dict[str, Any]):
    assert mapping_words(_written(**matches)) is None


ABSENT = object()


# Taken from the readers as they were before the block had one owner. Each row: the word, and
# what it reads as where it is absent, `null`, `[]` and `{}`. A text is the refusal's.
@pytest.mark.parametrize(
    "word, answers",
    [
        ("prefix_annotation", (None, None, "names an EMPTY list", "must name a type or a list")),
        ("class_level", ("prefix", *["is not one of \\['prefix', 'sibling'\\]"] * 3)),
        *[
            (word, ((), (), (), ()))
            for word in ("path_from", "prefix_from", "peer_from", "all_methods", "pattern_from")
            + ("consumes_from", "produces_from", "qualifier_from", "discriminators")
        ],
        *[
            (word, ((), (), *[f"`mapping.{word}` must be a non-empty list"] * 2))
            for word in ("path_from_siblings", "produces_from_siblings", "consumes_from_siblings")
        ],
        ("type_media_from_siblings", (None, None, *["must be a mapping of `produces`"] * 2)),
        ("verbless_serves", (None, None, *["`verbless_serves` is `any`"] * 2)),
        ("path_separator", (None, None, *["is not a single character"] * 2)),
        ("path_prefix", (None, None, *["is not a non-empty string"] * 2)),
        ("inherit_unoverridden", (False, False, *["is not true or false"] * 2)),
        ("selected_by_parameter", (*[frozenset()] * 3, "must be a list of annotation names")),
        ("request_requirement_attrs", ({}, *["must be a mapping of attribute name"] * 2, {})),
    ],
)
def test_absent_null_and_empty_read_as_before(word: str, answers: tuple[Any, ...]):
    for spelled, answer in zip((ABSENT, None, [], {}), answers, strict=True):
        written = {} if spelled is ABSENT else {word: spelled}
        if isinstance(answer, str) and answer != "prefix":
            with pytest.raises(CatalogError, match=answer):
                _mapping(**written)
        else:
            assert getattr(_mapping(**written), word) == answer


@pytest.mark.parametrize("declared", [None, [], {}, ""])
def test_the_peer_sits_on_the_prefix_annotation_where_none_is_named(declared: object):
    read = _mapping(prefix_annotation="com.acme.Path", peer_annotation=declared)

    assert read.peer_annotation == ("com/acme/Path#",)


def test_an_annotation_that_writes_no_fallback_of_its_own_takes_the_mappings():
    """`null` on the entry is the entry's own word: it has none."""
    read = _mapping(
        annotations=[GET, {**GET, "path_fallback": None}], path_fallback="construct_name"
    )

    assert [one.path_fallback for one in read.annotations] == ["construct_name", None]


@pytest.mark.parametrize(
    ("declared", "equals"), [(True, "true"), (False, "false"), (3, "3"), ("True", "True")]
)
def test_the_withdrawing_value_is_the_text_the_facts_read_back(declared: object, equals: str):
    unless = {"attribute": "exclude", "equals": declared}

    assert _mapping(annotations=[{**GET, "unless": unless}]).annotations[0].unless == Unless(
        "exclude", equals
    )


@pytest.mark.parametrize(
    ("entry", "refused"),
    [
        ({"method": "GET"}, "`method: 'GET'` on `com.acme.Get` is not a list of methods"),
        ({"unless": {"attribute": "off"}}, "`unless` on `com.acme.Get` must name exactly"),
        ({"container": ["com.acme.Gets"]}, "is not a non-empty annotation fqn"),
    ],
)
def test_a_broken_word_of_one_annotation_is_refused(entry: dict[str, Any], refused: str):
    with pytest.raises(CatalogError, match=refused):
        _mapping(annotations=[{**GET, **entry}])


def test_a_bare_prefix_annotation_is_no_prefix():
    """`jakarta-jws-client.yml` writes the key with no value."""
    catalog = next(
        one for one in YamlCatalogSource(catalogs_dir()).load() if one.id == "jakarta-jws-client"
    )
    assert "prefix_annotation" in catalog.matches["mapping"]

    read = mapping_words(catalog)
    assert read is not None
    assert read.prefix_annotation is None
    assert read.peer_annotation is None


@pytest.mark.parametrize(
    ("declared", "gate"),
    [
        (None, None),
        ("com.acme.Rest", ("com/acme/Rest#",)),
        (["com.acme.Rest", "org.acme.Rest"], ("com/acme/Rest#", "org/acme/Rest#")),
    ],
)
def test_a_type_gate_is_one_name_or_several(declared: object, gate: tuple[str, ...] | None):
    assert type_gate_of(_written(type_annotation=declared)) == gate
    assert type_gate_of(_written()) is None


def test_an_empty_type_gate_is_refused():
    with pytest.raises(CatalogError, match="type_annotation names an EMPTY list"):
        type_gate_of(_written(type_annotation=[]))
