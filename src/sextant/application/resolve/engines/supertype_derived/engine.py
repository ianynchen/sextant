"""Turns each match of one `supertype_derived` catalog into its rows or its gap."""

import json
from typing import Any

from sextant.application.ports.catalogs import Catalog
from sextant.application.resolve.base.run import Resolve
from sextant.application.resolve.engines.engine import Engine, Gaps, whole
from sextant.application.resolve.engines.supertype_derived.catalog_words import validate_matches
from sextant.application.resolve.engines.supertype_derived.matching import (
    ClassMatch,
    class_matches,
    decapitalized,
)
from sextant.domain.symbols import bare_descriptor

# CP-8(b)/(d) falsifying for one implementer — the marker calls ARE on the
# supertype's own generated class (that is what made this a match at all,
# `class_matches`'s own gate), and their arguments could not be read — is what
# earns the `service_identity` gap (2O design §1b). A class whose supertype
# makes no marker call at all earns neither this nor a row: nothing proves it
# is a service, and saying otherwise is the fabrication (fix round 2, C-1).
_UNREADABLE = (
    "SERVICE_NAME/wire method-name constants unreadable — the generated class "
    "this implementer extends makes the ServiceDescriptor.newBuilder/"
    "generateFullMethodName marker call, but no resolved string literal reached "
    "the argument carrying the identity (CP-8(b)/(d))"
)

# Two wire method names decapitalizing onto ONE candidate override name
# (`GetOrder` and `getOrder` are different RPCs and both compile to the one
# override `getOrder` — CP-8(d)'s own caution, and why the reverse derivation is
# refused outright). Deriving a row for each against the one override
# attributes the same handler twice, and at least one of those attributions is
# false — so neither derives, and the ambiguity is what the ledger carries
# instead (fix round 2, I-1).
_AMBIGUOUS = (
    "wire method names {names} all decapitalize to the single override "
    "`{candidate}` — which of them that override serves is not derivable, and "
    "attributing it to each would publish a false handler (CP-8(d))"
)

# An override the generated class names no wire method for: the stub
# generator's own `mixedLower` transform of a proto method name can exceed
# decapitalization (`rpc list_orders` compiles to `listOrders`), and it is not
# invertible. Dropping such a method silently — no row and no gap, while its
# PascalCase siblings derive normally — is the failure this reason refuses
# (fix round 2, I-1).
_UNCORRELATED = (
    "overridden public methods {names} correlate to no wire method name the "
    "generated class declares — the wire-name-to-compiled-name transform is not "
    "invertible by decapitalization alone, so which operation each serves is "
    "unread (CP-8(d))"
)

# Two or more classes carrying the serving annotation implement the type a
# delegating bean's field is declared as. The framework delegates to the first
# its class index yields, and nothing in the bytecode fixes that order, so
# naming one of them as the handler would be a guess (CP-53 row 9).
_CONTENDED = (
    "classes {names} all implement the type the generated bean delegates to and "
    "carry the serving annotation — the framework delegates to the first one its "
    "class index yields, an order nothing in the facts fixes, so which of them "
    "handles these RPCs is not derivable (CP-53 row 9)"
)


def run(resolve: Resolve, catalog: Catalog, words: Catalog) -> None:
    """One row per `(wire method, overriding method)` pair `class_matches` found
    resolved, plus — for an implementer whose identity could not be read at
    all, or one whose wire names collide onto a single override (I-1) — one
    row at `resolution: unresolved`, `path` the supertype's own bare
    descriptor verbatim (2O design §1b's own words: "expression = the
    supertype fqn verbatim"), never a fabricated package.

    `request_shape`/`response_shape` are written NULL here because this style
    contributes the handler symbol only — and, where a descriptor covers the
    same identity, they do NOT stay NULL: `schema_operations` STAMPS both
    columns onto this row afterwards (it is in `resolve/passes/endpoints.py`'s
    the `LATE` turn precisely so it can), so the merged row carries this side's
    handler AND the descriptor's own request/response contracts and streaming
    word. 2O design §1's redundancy is a merge of both halves, not a choice
    between them (fix round 2, C-2)."""
    validate_matches(catalog)
    rows: list[dict[str, Any]] = []
    seen: set[tuple[str, str, str, str]] = set()
    for match in class_matches(resolve, catalog):
        if match.service_name is not None:
            for wire_name, handler in match.resolved.items():
                path = f"{match.service_name}/{wire_name}"
                key = (catalog.protocol, catalog.direction, path, handler)
                if key in seen:
                    continue
                seen.add(key)
                rows.append(_row(catalog, path, handler, "resolved"))
        if match.resolved and not match.ambiguous:
            # Everything readable about this class was read, and every wire
            # name it named correlated to exactly one override. An
            # `uncorrelated` override alone earns the ledger row `gaps` files
            # and no endpoint row: its siblings already published this
            # service's presence, and a second row at the supertype's own
            # descriptor would count the same boundary twice (fix round 2,
            # I-1).
            continue
        path = bare_descriptor(match.supertype)
        key = (catalog.protocol, catalog.direction, path, "")
        if key in seen:
            continue
        seen.add(key)
        rows.append(_row(catalog, path, None, "unresolved"))
    resolve.workspace.derive("call_endpoints", rows=rows)


def gaps(resolve: Resolve, catalog: Catalog, words: Catalog) -> list[dict[str, Any]]:
    """The `service_identity` open-question rows this catalog's own
    unresolved matches earn (2O design §1b, 2G design §6) — re-walks
    `class_matches` rather than reading `endpoints` back (`resolve/
    service_identity.py`'s own docstring: the unresolved row's `path` names
    the SUPERTYPE, and this ledger's own vocabulary — `open_questions.py`'s
    comment beside `service_identity` — wants the flagged CLASS, which only
    the match itself still carries)."""
    validate_matches(catalog)
    rows: list[dict[str, Any]] = []
    seen: set[str] = set()
    for match in class_matches(resolve, catalog):
        reason = _reason(match)
        if reason is None:
            continue
        path = bare_descriptor(match.supertype)
        if path in seen:
            continue
        seen.add(path)
        named = match.contenders or (match.implementer,)
        rows.append(
            {
                "protocol": catalog.protocol,
                "method": None,
                "path": path,
                "question": "service_identity",
                "candidates": json.dumps(
                    [{"class": name, "reason": reason} for name in named],
                    sort_keys=True,
                    separators=(",", ":"),
                ),
                "evidence": reason,
            }
        )
    return rows


def _reason(match: ClassMatch) -> str | None:
    """What this match leaves unanswered, or `None` when it leaves nothing.

    Three independent failures can co-occur on one class — an unreadable
    identity, an ambiguous wire-name collision, an override no wire name
    accounts for — so the reason is composed rather than picked: a ledger row
    naming only the first would hide the rest, which is the same silent drop
    I-1 exists to refuse.
    """
    reasons: list[str] = []
    if match.unreadable:
        reasons.append(_UNREADABLE)
    if match.ambiguous:
        # Regrouped rather than carried pre-grouped: `ambiguous` is the flat
        # list of REFUSED wire names, which is what `run` reads, and one class
        # can collide on more than one candidate. Sorted so two runs compose
        # the identical sentence (NFR-1).
        grouped: dict[str, list[str]] = {}
        for wire_name in match.ambiguous:
            grouped.setdefault(decapitalized(wire_name), []).append(wire_name)
        reasons.extend(
            _AMBIGUOUS.format(names=", ".join(names), candidate=candidate)
            for candidate, names in sorted(grouped.items())
        )
    if match.uncorrelated:
        reasons.append(_UNCORRELATED.format(names=", ".join(match.uncorrelated)))
    if match.contenders:
        reasons.append(_CONTENDED.format(names=", ".join(match.contenders)))
    return "; ".join(reasons) if reasons else None


def _row(catalog: Catalog, path: str, handler: str | None, resolution: str) -> dict[str, Any]:
    return {
        "protocol": catalog.protocol,
        "direction": catalog.direction,
        "method": None,
        "path": path,
        "handler": handler,
        "caller": None,
        "peer": None,
        "handler_signature": None,
        "resolution": resolution,
        "evidence": "compiler",
        "catalog_id": catalog.id,
        "request_shape": None,
        "response_shape": None,
        "consumes": None,
        "produces": None,
        "path_kind": None,
        "method_kind": None,
    }


ENGINE = Engine(style="supertype_derived", read=whole, derive=run, gaps=Gaps(gaps, gated=False))
