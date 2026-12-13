"""Decides whether a hand-off folds into the chain or forks it (rule 9)."""

from collections.abc import Mapping, Sequence
from types import MappingProxyType
from typing import Any

from sextant.application.resolve.shapes.chain_captures import _captured_at, _own_method
from sextant.application.resolve.shapes.chain_context import _ChainContext
from sextant.application.resolve.shapes.chain_joins import _declared_use, _reaches_terminal
from sextant.application.resolve.shapes.chain_match import _chain_key, _matching_step, _site_key
from sextant.application.resolve.shapes.chain_words import (
    _COLLECTED_PART,
    _RULE_9,
    _TRAIL,
    _UNPROVEN,
)
from sextant.application.resolve.values import Path, counts_split, inexact, read_through_hand_off

# The paths a hand-off of the chain's value takes, as the value walk reads them
# (`values.HandOffs.of`): each one path's choices and the calls it gathered, or its reason.
_Outcomes = tuple[tuple[tuple[Any, ...], tuple[tuple[str, int], ...] | str], ...]


def _handed(
    producer: dict[str, Any] | None,
    nexts: Sequence[dict[str, Any]],
    captures: dict[str, Any],
    context: _ChainContext,
) -> list[tuple[dict[str, Any], _Outcomes]]:
    """The hand-offs of `producer`'s value after it, in ordinal order, each with the paths the
    value walk reads it to take (rules 1 and 2, review 3 re-review 2, C-2): `values.HandOffs`,
    the value walk's own code. A call the catalog itself reads (`_declared_use`) is not one: the
    walk reads it by its own words. An outcome whose gathered calls fold nothing (`_acts`) is
    the hand-off doing nothing, as a fold that changes nothing is no split."""
    if producer is None or context.hand_offs is None:
        return []
    value = _chain_key(producer)
    if value is None:
        return []
    method = str(producer["caller"])
    on_it = {_site_key(site) for site in nexts}
    by_ordinal: dict[int, dict[str, Any]] | None = None
    found: list[tuple[dict[str, Any], _Outcomes]] = []
    for ordinal, outcomes in context.hand_offs.of(
        method, int(str(value)), int(producer["ordinal"])
    ):
        if by_ordinal is None:
            by_ordinal = {int(site["ordinal"]): site for site in context.sites}
        site = by_ordinal.get(ordinal)
        if site is None or (method, ordinal) in on_it or _declared_use(site, captures, context):
            continue
        if all(
            not isinstance(gathered, str)
            and not any(_acts(*_gathered_site(*call, context)) for call in gathered)
            for _, gathered in outcomes
        ):
            outcomes = (((), ()),)
        found.append((site, outcomes))
    return found


def _in_order(
    calls: Sequence[dict[str, Any]], handed: Sequence[tuple[dict[str, Any], _Outcomes]]
) -> list[tuple[dict[str, Any], _Outcomes | None]]:
    """The calls made on a value (None) and its hand-offs (their paths), in ordinal order."""
    merged: list[tuple[dict[str, Any], _Outcomes | None]] = [(call, None) for call in calls]
    if not handed:
        return merged
    merged.extend(handed)
    return sorted(merged, key=lambda entry: int(entry[0]["ordinal"]))


def _gathered_site(
    method: str, ordinal: int, context: _ChainContext
) -> tuple[dict[str, Any], _ChainContext]:
    """The call `(method, ordinal)` a path gathered, with the context of the method it is in:
    a hand-off's body is read in its own frame, as the walk back reads a chain across methods."""
    at = context
    if method != context.caller and context.context_of is not None:
        at = context.context_of(method)
    return next(site for site in at.sites if int(site["ordinal"]) == ordinal), at


def _acts(site: dict[str, Any], context: _ChainContext) -> bool:
    """Whether folding `site` can change the chain (`_fold_site`): it matches a step, it is a
    member of an undeclared owner the catalog poisons, or it is a terminal."""
    return (
        _matching_step(site, context.steps) is not None
        or site["owner"] in context.undeclared_owners
        or _reaches_terminal(site, context)
    )


def _read_through(
    site: dict[str, Any], path: Path, context: _ChainContext
) -> dict[str, Any] | None:
    """`site` with each argument that is a parameter of the body it is in read where
    `paths.read_through_hand_off` says — at the argument the call that entered the body handed
    in, stamped with that call's method and position, so it is read in the frame that handed it
    in — or None where that rule leaves an argument unread (the body entered twice with
    different arguments)."""
    assert context.values is not None
    arguments = list(site["arguments"] or [])
    for slot, argument in enumerate(arguments):
        if not isinstance(argument, Mapping) or argument.get("kind") != "parameter":
            continue
        position = read_through_hand_off(context.values, path, site, slot)
        if position is None:
            return None
        outer, outer_slot = position
        if outer is site:
            continue
        # `outer_slot` is the index of a WRITTEN argument (`ValueIndex.argument_slots`), not a
        # catalog's position, so it is read as an index.
        outer_arguments = outer["arguments"] or []
        held = outer_arguments[outer_slot] if 0 <= outer_slot < len(outer_arguments) else None
        if held is None:
            continue
        arguments[slot] = _captured_at(
            _own_method(dict(held), dict(outer)), dict(outer), outer_slot
        )
    return {**site, "arguments": arguments}


def _unread(reason: str) -> Mapping[str, Any]:
    """What a part holds where the walk could not read it, and why: immutable, as every
    unresolved capture the walk writes is (`_POISONED`)."""
    return MappingProxyType({"kind": "unresolved", "reason": reason})


def _unsure(captures: Mapping[str, Any], context: _ChainContext) -> bool:
    """Whether a chain end is inexact by rule 9: the choices its own walk made (`_TRAIL`), with
    the value walk's back to its root where it walked back, counted by the value walk's one
    rule (`splits.inexact`), or a part on its path not read (`_UNPROVEN`)."""
    trail = (*captures.get(_TRAIL, ()), *(() if context.path is None else context.path.trail))
    return inexact(Path(trail)) or bool(captures.get(_UNPROVEN))


def _counts(
    site: Mapping[str, Any] | None,
    published: frozenset[str],
    steps: list[dict[str, Any]],
    undeclared_owners: tuple[str, ...],
    undeclared_poisons: tuple[str, ...],
) -> bool:
    """Whether a call `site` a split gathered counts for rows showing `published`
    (`splits.counts_split`): the parts it sets are the capture names its step declares
    (`collects` as `collected`), or the poisons an undeclared member sets — the same data the
    walk folds; a call no step names passes through uncaptured (D02 §4) and sets none. A site
    this run cannot read sets parts not known, so it counts. A split is judged by every call
    its paths gather, and one whose path ends at a reason (a hand-off into code we do not have)
    counts whatever this says: its parts are not known (`splits._counted`, review 3 re-review
    2, C-1)."""
    if site is None:
        return True
    step = _matching_step(dict(site), steps)
    if step is None:
        parts = set(undeclared_poisons) if site.get("owner") in undeclared_owners else set()
    else:
        parts = set(step["captures"])
        if step.get("collects"):
            parts.add(_COLLECTED_PART)
        if step.get("poisons"):
            parts.update(step["poisons"])
    return counts_split(parts, published)


def _without_rule_9(captures: dict[str, Any]) -> dict[str, Any]:
    """`captures` with the walk's own rule-9 bookkeeping taken out, as a row reads them."""
    return {key: value for key, value in captures.items() if key not in _RULE_9}


def _configures(site: dict[str, Any], context: _ChainContext) -> bool:
    """Whether `site` returns the object it was called on (ruling 4, spec 2026-10-30): the
    step it matches, or the terminal it names, is declared `returns_receiver: true`. Such a
    call configures that object, so the walk folds it, and what is called on its result,
    into the chain in place, as it folds a void setter, instead of forking."""
    if _matching_step(site, context.receiver_terminals) is not None:
        return True
    step = _matching_step(site, context.steps)
    return step is not None and step["returns_receiver"]
