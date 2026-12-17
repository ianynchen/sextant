"""Matches a call site to a declared root or step."""

from collections.abc import Mapping, Sequence
from typing import Any

from sextant.application.resolve.base.value_index import object_of
from sextant.application.resolve.shapes.chain_entries import ReceiverTerminal, Root, Step
from sextant.domain.symbols import parameter_types


def matching_root(site: dict[str, Any], roots: Sequence[Root]) -> Root | None:
    """The first declared root `site` is a call to: its owner, its name, and — where
    the root declares a `descriptor` — its parameter types (`_same_overload`)."""
    return next(
        (
            root
            for root in roots
            if site["owner"] in root.owners
            and site["name"] == root.method
            and _same_overload(root.descriptor, site)
        ),
        None,
    )


def _same_overload(declared: str | None, site: dict[str, Any]) -> bool:
    """Whether `site` is the overload an entry's `declared` descriptor names — every overload
    where the entry declares none, else the one whose PARAMETER TYPES are the
    declared ones. The parameter portion alone, `single_call.catalog_words.matching_method`'s
    own rule (F2 §4.1): a method is identified by its name and parameter types,
    and a return type moves between framework releases without a caller's source
    changing — ten `spring-kafka-template` rows once matched nothing in a 2.x
    module for exactly that."""
    if declared is None:
        return True
    recorded = site.get("descriptor")
    return recorded is not None and parameter_types(declared) == parameter_types(str(recorded))


def matching_step[Entry: (Step, ReceiverTerminal)](
    site: dict[str, Any], steps: Sequence[Entry]
) -> Entry | None:
    """The one declared step matching `site` — the whole entry, `captures`
    and its optional `when` guard together, since evaluating the guard
    (D02 §2's `fluent` style) needs `site`'s own arguments, read by
    `step_captures` in `walk` where they are at hand — or None where
    nothing does:
    "unmatched steps pass through uncaptured" (D02 §4). An owner-less step
    matches any owner; `chain_words` already refused any catalog where
    more than one entry could match the same row, so at most one candidate
    here ever applies."""
    name = str(site["name"])
    return next(
        (
            step
            for step in steps
            if step.method == name
            and (step.owners is None or site["owner"] in step.owners)
            and _same_overload(step.descriptor, site)
        ),
        None,
    )


def site_key(site: Mapping[str, Any]) -> tuple[str, int]:
    """A call site's identity everywhere in D01: its caller and ordinal."""
    return (str(site["caller"]), int(str(site["ordinal"])))


def chain_key_of(site: dict[str, Any]) -> Any:
    """The value id a following row's `receiver` must match to extend this
    row's own chain (checkpoint ruling CP-3): a constructor's `result` is
    void by construction, so its own `receiver` — the constructed value's id
    — is what the next call in the chain actually holds; every other call's
    own `result` is its answer, exactly as it is fed forward in real
    bytecode."""
    return object_of(site)
