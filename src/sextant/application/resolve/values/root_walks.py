"""The entries that start a value walk with no asker: each builds one root walk, with a read
stack of its own, and starts its walks inside it (`Walk.inside`), so a part of the walk starts
a walk only through the walk that asked. Above `core`: no part imports this module."""

from collections.abc import Mapping
from dataclasses import replace
from typing import Any

from sextant.application.resolve.base.value_index import Reached, ValueIndex
from sextant.application.resolve.values.core import Walk
from sextant.application.resolve.values.parameter_markers import (
    LIST_READER,
    Marker,
    built_markers,
    call_ended_at,
    constructions,
    markers_read,
)
from sextant.application.resolve.values.paths import Path
from sextant.application.resolve.values.readers import producer_paths
from sextant.application.resolve.values.recipes import (
    recipe_calls_of,
    recipe_runs,
    recipe_values_for,
    recipes_kept,
)
from sextant.application.resolve.values.walking import PRODUCER


def parameter_markers(index: ValueIndex) -> Mapping[tuple[str, int], tuple[Marker, ...]]:
    """Each parameter's markers, `(method, index)` -> defaults' then annotations', each by
    path and in written order, for every parameter that has one. Built once per `index`
    (`parameter_markers`' module docstring), by walks started inside one root walk: no
    position asked for them."""
    return built_markers(Walk(index, deps=[]), index.fold(markers_read))


def producing_calls(
    index: ValueIndex, site: Mapping[str, Any], slot: int, within: Path | None = None
) -> tuple[Mapping[str, Any], ...]:
    """The call each path of `site`'s argument at `slot` ends at (`call_ended_at`), the walk
    stopping at every construction and every recipe call (`recipe_calls_of`): each element of a
    list written there is a path of its own, so `dependencies=[Depends(a), Depends(b)]` gives
    both calls. `within`, a path the reader already took, keeps only the paths agreeing with
    it. Each call once."""
    found: dict[tuple[str, int], Mapping[str, Any]] = {}
    stops = constructions(index) | frozenset(recipe_calls_of(index.code).calls)
    for producer, path in producer_paths(
        index, site, slot, replace(PRODUCER, declared=stops), shared=LIST_READER
    ):
        if within is not None and path.joined(within) is None:
            continue
        made = call_ended_at(index, producer)
        if made is not None:
            found[(str(made["caller"]), int(str(made["ordinal"])))] = made
    return tuple(found.values())


def recipe_values(
    index: ValueIndex, site: Mapping[str, Any], parameter: tuple[str, int] | None
) -> tuple["Reached", ...]:
    """The recipe a recipe call `site` names (`beans.RecipeCalls`, N5), one answer per path:
    its `recipe_arg` read by the call reader (`CALL_READER`), so a
    function value names its body, a class is the class object and a construction its
    instance. A call handed no recipe, or `None`, names the type `parameter` is written to
    hold under `empty_recipe: parameter_type`, a class object each; `not_readable` where the
    parameter writes none, or the call's argument may be in an unpacked one. Read once per
    call and parameter for as long as `index` lives; a recipe whose value is read through
    itself is a `cycle`. Read by a walk started inside one root walk: no position asked."""
    recipes = recipe_calls_of(index.code)
    return recipe_values_for(
        Walk(index, deps=[]), recipes, index.fold(recipes_kept), site, parameter
    )


def recipe_bodies(
    index: ValueIndex, site: Mapping[str, Any], parameter: tuple[str, int] | None
) -> tuple[str, ...]:
    """Every body a recipe call `site` makes the framework run (`recipe_values`, then
    `recipe_runs`), each once, in the order its paths give them."""
    found: dict[str, None] = {}
    for _, answer in recipe_values(index, site, parameter):
        found.update(dict.fromkeys(recipe_runs(index, answer)))
    return tuple(found)
