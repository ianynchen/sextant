"""Reads the recipe a marker call names."""

from collections.abc import Mapping
from typing import TYPE_CHECKING, Any

from sextant.application.resolve.base.argument_slots import UNPACKED_SLOT, argument_slot
from sextant.application.resolve.base.beans import PARAMETER_TYPE
from sextant.application.resolve.base.value_index import (
    ABSENT,
    INIT,
    LITERAL,
    SYMBOL,
    Answer,
    Kept,
    Reached,
    ValueIndex,
)
from sextant.application.resolve.base.written_types import bound_owner, declared_classes
from sextant.application.resolve.values.paths import unresolved
from sextant.application.resolve.values.rows import called_function
from sextant.application.resolve.values.terms import (
    ANY_ARGUMENTS,
    CALL,
    CYCLE,
    NOT_READABLE,
    RECIPE_READER,
)

if TYPE_CHECKING:
    from sextant.application.resolve.values.core import Walk


def recipes_kept(index: ValueIndex) -> Kept[Any, tuple["Reached", ...]]:
    """`recipe_values`' answer per recipe call, for as long as the index lives: a binding round
    drops it."""
    return Kept()


def recipe_values(
    index: ValueIndex, site: Mapping[str, Any], parameter: tuple[str, int] | None
) -> tuple["Reached", ...]:
    """The recipe a recipe call `site` names (`beans.RecipeCalls`, N5), one answer per path:
    its `recipe_arg` read by the call reader (`producer_paths(..., functions=True)`), so a
    function value names its body, a class is the class object and a construction its
    instance. A call handed no recipe, or `None`, names the type `parameter` is written to
    hold under `empty_recipe: parameter_type`, a class object each; `not_readable` where the
    parameter writes none, or the call's argument may be in an unpacked one. Read once per
    call and parameter for as long as `index` lives; a recipe whose value is read through
    itself is a `cycle`."""
    return recipe_values_for(index, index.fold(recipes_kept), site, parameter, [], None)


def recipe_values_for(
    index: ValueIndex,
    kept: Kept[Any, tuple["Reached", ...]],
    site: Mapping[str, Any],
    parameter: tuple[str, int] | None,
    deps: list[set[Any]],
    asker: "Walk | None",
) -> tuple["Reached", ...]:
    """`recipe_values`, read by the walk `asker` whose read stack is `deps` (`Kept`). `kept` is
    the index's `recipes_kept`."""
    key = (str(site["caller"]), int(str(site["ordinal"])), parameter)
    return kept.get(
        key,
        deps,
        _read_recipe,
        index,
        site,
        parameter,
        deps,
        asker,
        cycle=((((), unresolved(CYCLE)),),),
    )


def _read_recipe(
    index: ValueIndex,
    site: Mapping[str, Any],
    parameter: tuple[str, int] | None,
    deps: list[set[Any]],
    asker: "Walk | None",
) -> tuple[tuple["Reached", ...], bool]:
    """`recipe_values_for`' reading, worked out once per call and parameter. A reading the work
    budget or the depth cap cut is kept by no one, and the asker is told of the cut (`cuts`)."""
    reference = index.recipes.calls.get((str(site.get("owner")), str(site["name"])))
    slot = argument_slot(site["arguments"] or [], reference)
    found: list[Reached] = []
    cuts = 0
    if slot == UNPACKED_SLOT:
        found.append(((), unresolved(NOT_READABLE)))
    elif slot is None:
        found.extend(_parameter_type(index, parameter))
    if slot is not None and slot != UNPACKED_SLOT:
        # Imported here: the walk's module imports this one.
        from sextant.application.resolve.values.core import Walk

        walk = Walk(index, functions=True, shared=RECIPE_READER, deps=deps)
        for path, answer in walk.at(site, slot):
            if answer.kind == ABSENT and answer.null:
                found.extend((path, one) for _, one in _parameter_type(index, parameter))
            else:
                found.append((path, answer))
        cuts = walk.cuts
        if asker is not None:
            asker.cuts += cuts
    return tuple(found), cuts == 0


def _parameter_type(index: ValueIndex, parameter: tuple[str, int] | None) -> tuple["Reached", ...]:
    """`empty_recipe: parameter_type`'s recipe: each class `parameter` is written to hold, as
    the class object; `not_readable` where the rule is not declared or no class is written."""
    written = None if parameter is None else index.declared.declared_parameters.get(parameter)
    classes = (
        declared_classes(written, index.dispatch)
        if written is not None and index.recipes.empty == PARAMETER_TYPE
        else ()
    )
    if not classes:
        return (((), unresolved(NOT_READABLE)),)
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
    name = INIT if answer.class_object else CALL
    call: dict[str, object] = {
        "owner": owner,
        "name": name,
        "descriptor": ANY_ARGUMENTS,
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
