"""Attaches the model files to the catalogs that name them."""

from pathlib import Path
from typing import Any

from sextant.application.ports.catalogs import CatalogError
from sextant.domain.symbols import parameter_types

# D02 §1b. The payload-TYPE blocks, which a catalog takes from the shared shape
# model instead of declaring itself. Named here rather than inline because the
# same tuple answers two questions — which keys the model supplies, and which
# keys a catalog naming a model may not also declare — and the two must not
# drift apart.
_SHAPE_MODEL_BLOCKS = ("serialization", "nullability", "known_types")


def _shape_model_of(
    raw: dict[str, Any], models: dict[str, dict[str, Any]], path: Path
) -> dict[str, Any]:
    """The three payload-type blocks this catalog uses (D02 §1b).

    A catalog names a model and takes all three, or names none and declares
    what it declares. **It may not do both**, and that refusal is the whole
    mechanism: `A-C3` was one `known_types` entry present in thirty-three
    copies and absent from nine, and a catalog that cannot hold a copy cannot
    hold a copy that has drifted.

    A `shape_model` naming no file in `shape-models/` is refused in
    `_named_model`, which both model keys share, for the reason every other
    value in this file is: it reaches the derivation as a bound parameter, and
    a typo would silently strip a catalog of the serialisation, nullability and
    wire-type knowledge it believes it has — which is `A-C3` again, arriving
    through a misspelling instead of an omission.
    """
    model = _named_model(raw, "shape_model", models, path)
    if model is None:
        return raw
    declared = [block for block in _SHAPE_MODEL_BLOCKS if block in raw]
    if declared:
        raise CatalogError(
            f"loading catalog {path}: names `shape_model: {raw['shape_model']}` and also declares "
            f"{', '.join(declared)} — a catalog takes the shared model or declares its own, "
            f"never both. Forty-two copies of these blocks is how `A-C3` shipped (D02 §1b)"
        )
    return model


# The four keys a catalog names a model with, each to the subdirectory that holds
# the files and the section that defines it — the refusal below names both.
_MODEL_DIRECTORIES = {
    "shape_model": ("shape-models", "D02 §1b"),
    "bean_model": ("bean-models", "D02 §1c"),
    "step_model": ("step-models", "spec 2026-09-21 §5"),
    "client_model": ("client-models", "spec 2026-10-26 §3g"),
}


def _with_step_model(
    matches: Any, raw: dict[str, Any], models: dict[str, dict[str, Any]], path: Path
) -> Any:
    """`matches` with the named step model's `steps` and `undeclared_steps` merged in
    (spec 2026-09-21 §5, §6) — the table of a flow definition's members is the core
    library's, shared by every broker catalog that walks a flow, and declared once.

    The UNION, not a replacement: a broker catalog declares the steps on its own
    specs (`topic`, `exchangeName`) beside the shared table. A `(owner, method,
    descriptor)` both sides declare is refused here, by file — the engine's own
    same-name check would refuse it too, but after the union has hidden which side
    wrote it. `undeclared_steps` is one block, taken from the model or written by
    the catalog and never both, the `shape_model` rule for the same reason: two
    blocks would be two claims about the same unknown member.
    """
    model = _named_model(raw, "step_model", models, path)
    if model is None:
        return matches
    if not isinstance(matches, dict):
        raise CatalogError(f"loading catalog {path}: `matches` must be a mapping")
    own = list(matches.get("steps") or [])
    shared = list(model.get("steps") or [])
    seen = {_step_identity(step) for step in own}
    twice = sorted(str(step.get("method")) for step in shared if _step_identity(step) in seen)
    if twice:
        raise CatalogError(
            f"loading catalog {path}: names `step_model: {raw['step_model']}` and also "
            f"declares its steps `{'`, `'.join(twice)}` — one owner, method and descriptor "
            f"from both sides is two entries for one overload (spec 2026-09-21 §5)"
        )
    merged: dict[str, Any] = {**matches, "steps": [*own, *shared]}
    if "undeclared_steps" in model:
        if "undeclared_steps" in matches:
            raise CatalogError(
                f"loading catalog {path}: names `step_model: {raw['step_model']}` and also "
                f"declares `undeclared_steps` — a catalog takes the model's block or writes "
                f"its own, never both (spec 2026-09-21 §5)"
            )
        merged["undeclared_steps"] = model["undeclared_steps"]
    return merged


def _with_client_model(
    matches: Any, raw: dict[str, Any], models: dict[str, dict[str, Any]], path: Path
) -> Any:
    """`matches` with the named client model's `client_base` merged into the catalog's own
    (spec 2026-10-26 §3g item 2). Where a client's relative calls are sent — the ladder its
    base is set through, the setter, the join, the calls that may move it — is a property of
    the CLIENT, and one client issues the calls of several catalogs (Ktor's HTTP, WebSocket
    and SSE calls), so it is declared once in `client-models/` and each catalog states only
    what differs: where the client sits at its own call (`client_arg`).

    The UNION of the two halves, and a key both sides declare is refused by file, the
    `_with_step_model` rule for the same reason: a catalog that cannot hold a copy of the
    ladder cannot hold one that has drifted. Whether the merged key is COMPLETE is not asked
    here: `shapes/client_base_key.client_base_of`, which both engines declaring the key call,
    refuses a missing part with the catalog's name attached."""
    model = _named_model(raw, "client_model", models, path)
    if model is None:
        return matches
    if not isinstance(matches, dict):
        raise CatalogError(f"loading catalog {path}: `matches` must be a mapping")
    own = matches.get("client_base")
    if not isinstance(own, dict):
        raise CatalogError(
            f"loading catalog {path}: names `client_model: {raw['client_model']}` and declares "
            f"no `matches.client_base` mapping stating where its client sits (`client_arg`) — "
            f"the model says where a client's base is set, never which argument of this "
            f"catalog's call is the client (spec 2026-10-26 §3g)"
        )
    shared = model.get("client_base")
    if not isinstance(shared, dict):
        raise CatalogError(
            f"loading model `{raw['client_model']}` for catalog {path}: declares no "
            f"`client_base` mapping (spec 2026-10-26 §3g)"
        )
    twice = sorted(set(own) & set(shared))
    if twice:
        raise CatalogError(
            f"loading catalog {path}: names `client_model: {raw['client_model']}` and also "
            f"declares `client_base` keys `{'`, `'.join(twice)}` — the model's ladder is "
            f"declared once and a catalog states only where its client sits (spec 2026-10-26 "
            f"§3g)"
        )
    return {**matches, "client_base": {**shared, **own}}


def _step_identity(step: Any) -> tuple[frozenset[str], str, str | None]:
    """What makes one step entry the same overload as another, as the engine
    matches it: its owners as a SET (`[A, B]` and `[B, A]` are one owner set),
    its method, and its descriptor's PARAMETER portion (a return type is not
    method identity — `chain_match._same_overload`'s rule). A descriptor not spelled
    as one is compared as written; the engine refuses it by file."""
    if not isinstance(step, dict):
        return (frozenset({repr(step)}), "", None)
    owner = step.get("owner")
    owners = (
        frozenset(str(name) for name in owner)
        if isinstance(owner, list)
        else frozenset({str(owner)})
    )
    descriptor = step.get("descriptor")
    parameters = (
        parameter_types(descriptor)
        if isinstance(descriptor, str) and ")" in descriptor
        else (None if descriptor is None else str(descriptor))
    )
    return (owners, str(step.get("method")), parameters)


def _named_model(
    raw: dict[str, Any], key: str, models: dict[str, dict[str, Any]], path: Path
) -> dict[str, Any] | None:
    """The model `raw[key]` names, or None when the catalog names none.

    A name matching no file is refused here for the reason every other value
    in this file is: it reaches the derivation as a bound parameter, and a typo
    would silently strip a catalog of the knowledge it believes it has — the
    serialisation, nullability and wire-type blocks for a `shape_model` (`A-C3`
    arriving through a misspelling), the whole dependency-injection vocabulary
    for a `bean_model` (every `bean_via` capture unresolved, with nothing to say
    why).
    """
    named = raw.get(key)
    if named is None:
        return None
    subdirectory, section = _MODEL_DIRECTORIES[key]
    if not isinstance(named, str) or named not in models:
        raise CatalogError(
            f"loading catalog {path}: `{key}: {named!r}` names no file in "
            f"`{subdirectory}/` — known models: {sorted(models) or 'none'} ({section})"
        )
    return models[named]


def _bean_model_of(
    raw: dict[str, Any], models: dict[str, dict[str, Any]], path: Path
) -> dict[str, Any]:
    """The bean model the catalog names (`{}` for none), refused where the catalog selects
    observers by a parameter annotation (`mapping.selected_by_parameter`, spec 2026-11-05 §2)
    and the model declares no `qualifier_meta_annotations`: which annotations qualify an
    observed parameter is the container's knowledge (D02 §1c), and without it every qualified
    observer would be keyed, a false hop for each unqualified send of its class."""
    model = _named_model(raw, "bean_model", models, path) or {}
    matches = raw.get("matches")
    mapping = matches.get("mapping") if isinstance(matches, dict) else None
    if (
        isinstance(mapping, dict)
        and mapping.get("selected_by_parameter") is not None
        and not model.get("qualifier_meta_annotations")
    ):
        raise CatalogError(
            f"loading catalog {path}: it selects observers by a parameter annotation "
            f"(`mapping.selected_by_parameter`) and names no `bean_model` declaring "
            f"`qualifier_meta_annotations`; a qualified observer is kept with no key, and "
            f"which annotations qualify is the container's (D02 §1c)"
        )
    return model
