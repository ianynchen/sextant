"""Names the wire descriptor a type reference roots at."""

import json
from typing import Any

from sextant.application.resolve.shapes.rooting import matching_wrapper, root_type
from sextant.application.resolve.shapes.shape_rows import wire_descriptor_of
from sextant.application.resolve.shapes.shape_rules import Rules


def payload_descriptor(
    reference: dict[str, Any] | None,
    rules: "Rules",
    enums: set[str],
    referenced: list[str],
    wrappers: list[dict[str, Any]],
) -> str | None:
    """`payload_descriptor_under`, for an engine outside this module: the wire descriptor a
    signature-level type reference roots at, or None for no payload."""
    return payload_descriptor_under(reference, rules, enums, referenced, wrappers)


def payload_descriptor_under(
    reference: dict[str, Any] | None,
    rules: "Rules",
    enums: set[str],
    referenced: list[str],
    wrappers: list[dict[str, Any]],
) -> str | None:
    """The wire descriptor a signature-level reference roots at, or None for
    *no payload* — a `void` return, an absent body. Scalars are recorded: a
    String response is a real contract, and NULL must keep exactly one
    meaning.

    Rooting can stop *on* a declared envelope when the reference carries
    nothing at the payload position (a raw `ResponseEntity`, every erased
    parameter). That is no payload either: describing the envelope would
    report a type the catalog already declares as one nobody could expand — a
    gap pointing at an entry that is already there. An envelope *nobody*
    declared still becomes a shape and is still reported.

    `wrappers` is the caller's own list, not `rules.wrappers` — every caller
    but `_contracts_of` has no owner to test a conditional entry against and
    passes `rules.wrappers` straight through; `_contracts_of` passes
    `_wrappers_for`'s per-owner answer instead (spec 2026-09-18 §5a).
    """
    if reference is None:
        return None
    rooted = root_type(reference, wrappers)
    if matching_wrapper(rooted.symbol, wrappers) is not None:
        return None
    if rooted.reference.get("wire_type") in (None, ""):
        return None
    described = wire_descriptor_of(rules, rooted.reference, enums, referenced)
    # The same answer once more, now that the catalog has had its say: a
    # `known_types` entry declaring no wire type at all (D02 §2g, the empty
    # `wire_type` a `void` return already carries) is the type that reaches
    # no wire — a `Void` response argument. Describing it would claim a
    # payload for a call that returns nothing.
    if described["wire_type"] in (None, ""):
        return None
    return json.dumps(described, sort_keys=True, separators=(",", ":"))
