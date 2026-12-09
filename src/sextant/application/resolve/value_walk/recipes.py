"""Reads the recipe a marker call names."""

from collections.abc import Mapping
from typing import TYPE_CHECKING, Any

from sextant.application.resolve.beans import PARAMETER_TYPE
from sextant.application.resolve.value_index import (
    _INIT,
    ABSENT,
    LITERAL,
    SYMBOL,
    UNPACKED_SLOT,
    Answer,
    ValueIndex,
    _Reached,
    argument_slot,
)
from sextant.application.resolve.value_walk.paths import _unresolved
from sextant.application.resolve.value_walk.rows import called_function
from sextant.application.resolve.value_walk.terms import (
    _ANY_ARGUMENTS,
    _CALL,
    _RECIPE_READER,
    CYCLE,
    NOT_READABLE,
)
from sextant.application.resolve.written_types import _declared_classes, bound_owner

if TYPE_CHECKING:
    from sextant.application.resolve.value_walk.core import _Walk


def recipe_values(
    index: ValueIndex, site: Mapping[str, Any], parameter: tuple[str, int] | None
) -> tuple["_Reached", ...]:
    """The recipe a recipe call `site` names (`beans.RecipeCalls`, N5), one answer per path:
    its `recipe_arg` read by the call reader (`producer_paths(..., functions=True)`), so a
    function value names its body, a class is the class object and a construction its
    instance. A call handed no recipe, or `None`, names the type `parameter` is written to
    hold under `empty_recipe: parameter_type`, a class object each; `not_readable` where the
    parameter writes none, or the call's argument may be in an unpacked one. Read once per
    call and parameter for as long as `index` lives; a recipe whose value is read through
    itself is a `cycle`."""
    return _recipe_values(index, site, parameter, [], None)


def _recipe_values(
    index: ValueIndex,
    site: Mapping[str, Any],
    parameter: tuple[str, int] | None,
    deps: list[set[Any]],
    asker: "_Walk | None",
) -> tuple["_Reached", ...]:
    """`recipe_values`, read by the walk `asker` whose read stack is `deps` (`Kept`)."""
    key = (str(site["caller"]), int(str(site["ordinal"])), parameter)
    return index.recipes_read.get(
        key,
        deps,
        _read_recipe,
        index,
        site,
        parameter,
        deps,
        asker,
        cycle=((((), _unresolved(CYCLE)),),),
    )


def _read_recipe(
    index: ValueIndex,
    site: Mapping[str, Any],
    parameter: tuple[str, int] | None,
    deps: list[set[Any]],
    asker: "_Walk | None",
) -> tuple[tuple["_Reached", ...], bool]:
    """`_recipe_values`' reading, worked out once per call and parameter. A reading the work
    budget or the depth cap cut is kept by no one, and the asker is told of the cut (`_cuts`)."""
    reference = index.recipes.calls.get((str(site.get("owner")), str(site["name"])))
    slot = argument_slot(site["arguments"] or [], reference)
    found: list[_Reached] = []
    cuts = 0
    if slot == UNPACKED_SLOT:
        found.append(((), _unresolved(NOT_READABLE)))
    elif slot is None:
        found.extend(_parameter_type(index, parameter))
    if slot is not None and slot != UNPACKED_SLOT:
        # Imported here: the walk's module imports this one.
        from sextant.application.resolve.value_walk.core import _Walk

        walk = _Walk(index, functions=True, shared=_RECIPE_READER, deps=deps)
        for path, answer in walk.at(site, slot):
            if answer.kind == ABSENT and answer.null:
                found.extend((path, one) for _, one in _parameter_type(index, parameter))
            else:
                found.append((path, answer))
        cuts = walk._cuts
        if asker is not None:
            asker._cuts += cuts
    return tuple(found), cuts == 0


def _parameter_type(index: ValueIndex, parameter: tuple[str, int] | None) -> tuple["_Reached", ...]:
    """`empty_recipe: parameter_type`'s recipe: each class `parameter` is written to hold, as
    the class object; `not_readable` where the rule is not declared or no class is written."""
    written = None if parameter is None else index.declared_parameters.get(parameter)
    classes = (
        _declared_classes(written, index.dispatch)
        if written is not None and index.recipes.empty == PARAMETER_TYPE
        else ()
    )
    if not classes:
        return (((), _unresolved(NOT_READABLE)),)
    return tuple(
        ((), Answer(kind=LITERAL, value=one, literal_kind=SYMBOL, class_object=True))
        for one, _, _ in classes
    )


def recipe_runs(index: ValueIndex, answer: Answer) -> tuple[str, ...]:
    """The bodies calling the recipe value `answer` runs, by the call-of-a-value rules: a
    function its own body (ruling R29), a class its constructor by lookup order (ruling R37),
    an instance its class's `__call__` by lookup order. Empty where no such body was read."""
    dispatch = index.dispatch
    if dispatch is None:
        return ()
    function = called_function(answer)
    if function is not None:
        return tuple(dispatch.bodies.get(function, ()))
    owner = bound_owner(answer)
    if owner is None:
        return ()
    name = _INIT if answer.class_object else _CALL
    call: dict[str, object] = {
        "owner": owner,
        "name": name,
        "descriptor": _ANY_ARGUMENTS,
        "invoke_kind": "virtual",
    }
    return tuple(dispatch.candidates(call))


def recipe_bodies(
    index: ValueIndex, site: Mapping[str, Any], parameter: tuple[str, int] | None
) -> tuple[str, ...]:
    """Every body a recipe call `site` makes the framework run (`recipe_values`, then
    `recipe_runs`), each once, in the order its paths give them."""
    found: dict[str, None] = {}
    for _, answer in recipe_values(index, site, parameter):
        found.update(dict.fromkeys(recipe_runs(index, answer)))
    return tuple(found)
