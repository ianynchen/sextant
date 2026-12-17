"""What the blocks of a catalog that several readers share say, each read by its one owner: the
answer for each spelling of nothing."""

from collections.abc import Callable
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any

import pytest

from sextant.application.ports.catalogs import Catalog, CatalogError
from sextant.application.resolve.shapes.call_facts import field_sources_of, type_carriers_of
from sextant.application.resolve.shapes.client_base_key import client_base_of
from sextant.application.resolve.shapes.inbound_routes import (
    WORDS,
    path_join_of,
    verbless_serves_of,
)
from sextant.application.resolve.shapes.made_by import made_by_of
from sextant.application.resolve.shapes.mount_rules import mount_rules_of
from sextant.application.resolve.shapes.pass_through import pass_through_of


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


@dataclass(frozen=True)
class Refused:
    """The refusal of the file, or an error of Python's own, which no shipped catalog meets."""

    text: str
    error: type[Exception] = CatalogError


ABSENT = object()
MOUNTS: dict[str, Any] = {
    "router_type": "com.acme.Router",
    "mount": [{"owner": "com.acme.Router", "method": "mount", "router_arg": 0}],
}


def _held(catalog: Catalog) -> object:
    """`served_only_mounted`, a word of one `router_holds` entry."""
    entry = {"owner": "com.acme.Router", "method": "<init>", "prefix_arg": 0, **catalog.matches}
    rules = mount_rules_of(_written(**MOUNTS, router_holds=[entry]))
    assert rules is not None
    return rules.holds[0].only_mounted


NO_MOUNT = Refused("`router_type` without `mount`")
NO_ROUTER_TYPE = Refused("`mount` without `router_type`")
PASSES_ON = {"passes_on": [{"owner": "com.acme.Context", "method": "next"}]}
NO_NAMES = Refused("is a list of names")
ONLY_A_FLAG = Refused("`served_only_mounted` is `true` or `false`")


# Taken from the readers as they were before each block had one owner. Each row: the word, the
# words it is written beside, the read, and the answer where the word is absent, `null`, `[]`
# and `{}`.
@pytest.mark.parametrize(
    "word, beside, read, answers",
    [
        (
            "mount",
            {"router_type": "com.acme.Router"},
            mount_rules_of,
            (NO_MOUNT, NO_MOUNT, *[Refused("`mount` must be a non-empty list")] * 2),
        ),
        (
            "router_type",
            {"mount": MOUNTS["mount"]},
            mount_rules_of,
            (
                NO_ROUTER_TYPE,
                NO_ROUTER_TYPE,
                Refused("names an EMPTY list"),
                Refused("must name a type or a list of them"),
            ),
        ),
        (
            "router_holds",
            MOUNTS,
            lambda catalog: mount_rules_of(catalog).holds,
            ((), NO_LIST := Refused("`router_holds` must be a list"), (), NO_LIST),
        ),
        (
            "root_setting",
            MOUNTS,
            lambda catalog: mount_rules_of(catalog).root_setting,
            (None, None, *[Refused("`root_setting` is the name of a setting")] * 2),
        ),
        ("served_only_mounted", {}, _held, (False, *[ONLY_A_FLAG] * 3)),
        ("path_join", {}, path_join_of, (None, *[Refused("leave it out for verbatim")] * 3)),
        (
            "verbless_serves",
            {},
            lambda catalog: verbless_serves_of(catalog.matches, catalog.source, "fluent"),
            (None, None, *[Refused("`verbless_serves` is `any`")] * 2),
        ),
        (
            "field_sources",
            {},
            field_sources_of,
            (None, None, *[Refused("`field_sources` must be")] * 2),
        ),
        (
            "type_carriers",
            {},
            type_carriers_of,
            ((), Refused("not iterable", TypeError), (), ()),
        ),
        (
            "client_base",
            {},
            client_base_of,
            (
                None,
                None,
                Refused("`client_base` is a mapping of"),
                Refused("`client_base` declares"),
            ),
        ),
        (
            "made_by",
            {},
            made_by_of,
            (
                None,
                None,
                Refused("list indices must be integers", TypeError),
                Refused("steps", KeyError),
            ),
        ),
        (
            "passes_on",
            {},
            pass_through_of,
            (None, None, *[Refused("`passes_on` is a non-empty list")] * 2),
        ),
        (
            "framework_handlers",
            PASSES_ON,
            lambda catalog: pass_through_of(catalog).framework,
            ((), NO_NAMES, (), NO_NAMES),
        ),
        (
            "handler_methods",
            PASSES_ON,
            lambda catalog: pass_through_of(catalog).handler_methods,
            (frozenset(), NO_NAMES, frozenset(), NO_NAMES),
        ),
    ],
)
def test_absent_null_and_empty_read_as_today(
    word: str, beside: dict[str, Any], read: Callable[[Catalog], object], answers: tuple[Any, ...]
):
    for spelled, answer in zip((ABSENT, None, [], {}), answers, strict=True):
        catalog = _written(**beside, **({} if spelled is ABSENT else {word: spelled}))
        if not isinstance(answer, Refused):
            assert read(catalog) == answer
            continue
        with pytest.raises(answer.error, match=answer.text):
            read(catalog)


def test_the_router_holds_need_the_type_of_the_router():
    with pytest.raises(CatalogError, match="`router_holds` without `router_type`"):
        mount_rules_of(_written(router_holds=[]))


@pytest.mark.parametrize("word", ["framework_handlers", "handler_methods"])
def test_what_the_handlers_are_is_read_only_beside_what_passes_on(word: str):
    with pytest.raises(CatalogError, match=f"`{word}` is read only beside `passes_on`"):
        pass_through_of(_written(**{word: []}))


def test_a_catalog_of_commands_joins_its_words_with_a_space():
    commands = replace(_written(**MOUNTS), root_kind="entry_point")
    rules = mount_rules_of(commands)
    assert rules is not None
    assert rules.path_join == WORDS

    with pytest.raises(CatalogError, match="declares no `path_join`"):
        mount_rules_of(replace(commands, matches={**MOUNTS, "path_join": "concatenate"}))


def test_only_a_fluent_catalog_joins_by_another_rule_than_the_leading_slash():
    routes = _written(path_join="single_slash")
    assert path_join_of(routes) == "single_slash"

    with pytest.raises(CatalogError, match="the only value is `leading_slash`"):
        path_join_of(replace(routes, style="combinator"))


def test_two_steps_of_the_object_that_nothing_tells_apart_are_refused_as_the_file_is_read():
    """Before, only a module that made such an object was told."""
    step = {"owner": "com.acme.Builder", "method": "baseUrl", "captures": {"base": "arg0"}}
    made = {"owner": "com.acme.Retrofit", "method": "create", "class_arg": 0}

    read = made_by_of(_written(made_by={**made, "steps": [step]}))
    assert read is not None
    assert [each.method for each in read.chain.steps] == ["baseUrl"]
    with pytest.raises(CatalogError, match="steps named `baseUrl` need distinct"):
        made_by_of(_written(made_by={**made, "steps": [step, step]}))
