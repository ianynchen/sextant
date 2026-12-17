"""Derives annotation-driven rows."""

import json
from collections.abc import Sequence
from typing import Any

from sextant.application.ports.catalogs import Catalog
from sextant.application.ports.workspace import Workspace
from sextant.application.resolve.base.run import Resolve
from sextant.application.resolve.engines.annotation_driven.corroboration import gaps
from sextant.application.resolve.engines.annotation_driven.direction import (
    direction_flip,
    locally_implemented,
)
from sextant.application.resolve.engines.annotation_driven.words import (
    NAMESPACE_DEFAULTS,
    PATH_FALLBACKS,
    AnnotationWords,
    Reply,
    words_of,
)
from sextant.application.resolve.engines.engine import Engine, Gaps
from sextant.application.resolve.rules.effective_uses import synthetic_annotations
from sextant.application.resolve.rules.mapping_words import MappedAnnotation, Sibling, TypeMedia
from sextant.application.resolve.shapes.made_by import addressed_candidates
from sextant.application.resolve.shapes.payload_descriptors import payload_descriptor_under
from sextant.application.resolve.shapes.shape_fields import enum_symbols
from sextant.application.resolve.shapes.shape_rules import rules_of
from sextant.domain.paths import serves_urls


def stage(resolve: Resolve, catalogs: Sequence[tuple[Catalog, AnnotationWords]]) -> None:
    """Derives every candidate row of every catalog in `catalogs` in ONE
    execution of `derive_endpoints.sql`, into the `endpoint_candidates` table
    `insert` then reads per catalog (P-4).

    Once per resolve rather than once per catalog, because the statement's
    cost is its size at bind time — ~50ms for its 1,300 lines whatever the
    values, measured — and 28 catalogs paid it 28 times: 1.4s of a 2.5s
    analyze. Every value is a pure function of the catalog and the FACT
    tables (`params_for`), so nothing about a catalog's rows depends on which
    other catalogs share the statement; the SQL carries `catalog_id` through
    every CTE so their rows never mix.

    A CORROBORATION-ONLY catalog is not in the batch (2O design §1b, fix
    round 2's I-2): it declares `corroborates` and no `mapping` because its
    annotation states that a class SERVES something without stating what —
    no address, no member rule, nothing this derivation could bind — so its
    whole contribution is the open question `gaps` files instead. Deriving a
    row from it would mint an endpoint with no address, which is precisely
    what the annotation cannot support. A batch with nothing in it runs
    nothing: `insert` is never asked for a catalog that was not staged.
    """
    params = [
        params_for(resolve.workspace, catalog, words)
        for catalog, words in catalogs
        if _derives(words)
    ]
    if not params:
        return
    resolve.workspace.derive("endpoints", catalogs=params)


def insert(resolve: Resolve, catalog: Catalog, words: AnnotationWords) -> None:
    """This catalog's turn: its staged rows go into `endpoints` — every one
    whose wire identity no earlier turn minted (`insert_endpoints.sql` states
    the rule) — and then its declared replies.

    Runs at the catalog's own place in `derive_endpoints`'s order, never
    earlier: the other engines' catalogs run between annotation-driven ones,
    and which row survives for a wire identity two of them share is decided
    by whose turn came first. Asking the guard here, per turn, is what keeps
    that answer exactly what it was when the whole derivation ran per turn."""
    if not _derives(words):
        return
    # Android outbound spec M8: an annotation-declared client's rows take the server address
    # of the object that made the client, before the guard below compares them.
    if words.made_by is not None:
        addressed_candidates(resolve, catalog, words.made_by)
    resolve.workspace.derive("endpoints_insert", catalog_id=catalog.id)
    if words.reply is not None:
        _derive_replies(resolve.workspace, catalog, words.reply)


def _derives(words: AnnotationWords) -> bool:
    """Whether this catalog derives rows at all — false for a corroboration-only
    catalog, which `stage` and `insert` both leave alone for the reason `stage`
    states."""
    return words.mapping is not None


def params_for(workspace: Workspace, catalog: Catalog, words: AnnotationWords) -> dict[str, Any]:
    """The catalog's own protocol, direction, annotation identifiers and
    mapping declaration, as the one STRUCT row `derive_endpoints.sql` reads
    for it — every field a pure function of the catalog and the fact tables.
    The engine here is generic: it never names a framework or a protocol, only
    forwards what the catalog declares. What a word means stands on its field
    in `AnnotationWords` and `MappingWords`.

    Every field is filled, even where the catalog declares nothing (NULL, an
    empty list): the rows travel as one JSON value, and a struct key the
    statement declares that a row does not carry is the slow route
    `DuckDbWorkspace.derive` keeps for hand-built test rows, not one a
    production row may take."""
    mapping = words.mapping
    assert mapping is not None  # `_derives`, which `stage` asks first
    flip = direction_flip(workspace, catalog, words.direction_rule)
    return {
        "catalog_id": catalog.id,
        "protocol": catalog.protocol,
        "direction": catalog.direction,
        "type_annotation": _listed(words.type_gate),
        "declared_on": words.declared_on,
        # 2I design §4's SEI fence — `derive_endpoints.sql`'s own comment
        # states what it refuses and why it is scoped rather than universal.
        # Read only for the one catalog shape that can be wrong without it, so
        # every other catalog binds an empty list and the fence's own
        # `$direction`/`$declared_on` test already evaluates false for it.
        "locally_implemented": (
            locally_implemented(workspace)
            if catalog.direction == "outbound" and words.declared_on == "interface"
            else []
        ),
        "prefix_annotation": _listed(mapping.prefix_annotation),
        "peer_annotation": _listed(mapping.peer_annotation),
        "class_level": mapping.class_level,
        "mapping_annotations": [_mapping_annotation(one) for one in mapping.annotations],
        "path_from": list(mapping.path_from),
        "path_from_siblings": _sibling_rows(mapping.path_from_siblings),
        "produces_from_siblings": _sibling_rows(mapping.produces_from_siblings),
        "consumes_from_siblings": _sibling_rows(mapping.consumes_from_siblings),
        "type_media_from_siblings": _type_media_rows(mapping.type_media_from_siblings),
        "prefix_from": list(mapping.prefix_from),
        "peer_from": list(mapping.peer_from),
        "method_from": mapping.method_from,
        "all_methods": list(mapping.all_methods),
        "verbless_serves": mapping.verbless_serves,
        "pattern_from": list(mapping.pattern_from),
        "consumes_from": list(mapping.consumes_from),
        "produces_from": list(mapping.produces_from),
        "path_fallback": mapping.path_fallback,
        # The mapping's own word's prefix data, for the one row shape that
        # carries no annotation to read a word off — an unannotated exposed
        # member (`$members`). Empty where the catalog declares no fallback at
        # all, and empty for `construct_name`.
        "path_fallback_prefixes": list(PATH_FALLBACKS.get(str(mapping.path_fallback), ())),
        "fallback_prefix_attr": mapping.fallback_prefix_attr,
        "fallback_scope_separator": mapping.fallback_scope_separator,
        "qualifier_from": list(mapping.qualifier_from),
        "qualifier_separator": mapping.qualifier_separator,
        "qualifier_format": mapping.qualifier_format,
        # The declared word's TEMPLATE, not the word: see `NAMESPACE_DEFAULTS`.
        "namespace_template": NAMESPACE_DEFAULTS.get(str(mapping.namespace_default)),
        "members": mapping.members,
        "path_separator": mapping.path_separator,
        "path_prefix": mapping.path_prefix,
        # 2O design §8: this catalog's addresses are URLs THIS MODULE SERVES,
        # so the derivation composes the URL the framework serves rather than
        # the characters the two annotations happened to spell (CP-1). Decided
        # here, from the catalog's own protocol and direction, because
        # `storage/` may name no protocol (ARCHITECTURE §10) — the same reason
        # the rule itself is mirrored there rather than imported from
        # `domain/paths.py`, which `combinator`/`single_call`/`fluent` call
        # directly. The gate is `serves_urls`, spelled once so this bind and
        # those calls cannot answer differently. This engine's OTHER minting
        # site, `_reply_row`, asks it nowhere: that row's direction is a
        # literal `outbound`, so the seam can never reach it (R8).
        "canonical_path": serves_urls(catalog.protocol, catalog.direction),
        # D02 §2c's `resolves.direction`, the ONE resolution rule that shipped:
        # what a row's direction becomes where the catalog's condition holds,
        # NULL where the catalog declares no rule — which is every catalog but
        # the one whose annotation family genuinely faces both ways, and what
        # keeps their derivations byte-identical.
        "flip_direction": flip.direction,
        # Which OWNERS the condition holds for, and what handles each flipped
        # declaration. Both empty where there is no rule.
        "flip_owners": flip.owners,
        "flip_handlers": flip.handlers,
        # `$canonical_path`'s twin for a FLIPPED row, decided the same way from
        # the same seam (`serves_urls`) — the resolved direction is the row's
        # direction, so it is the direction the address question is asked of.
        # Without this a flipped row's address would be canonicalized under the
        # rule for the direction the catalog DECLARED rather than the one the
        # row took, and an inbound route the module serves would keep a
        # spelling the framework does not answer at — which also splits it from
        # the identical route a controller's own mapping derives, and stops the
        # two merging (ruling R12).
        "flip_canonical_path": flip.canonical_path,
        # 2E design §2, §3: the effective-annotations pre-pass UNFOLDS every
        # repeatable container the catalog names (`OI-36`, first, so the two
        # passes below see a folded use as an ordinary one) and widens
        # this catalog's own mapping fqns to every module-local annotation
        # type transitively meta-annotated with one of them PLUS, for a
        # catalog that declares its own type-level gate, every mapping a
        # scanned interface/superclass method declares that an implementing
        # method doesn't repeat (Task 7, spec §3 — see `synthetic_annotations`
        # for why the inheritance half is gated), computed once per catalog
        # (its own mapping fqns seed a different closure and a different
        # inheritance walk each time) and handed to the SQL as synthetic
        # `annotations` rows rather than as a second code path there.
        "synthetic_annotations": synthetic_annotations(
            workspace, catalog, mapping, words.type_gate
        ),
    }


def _listed(names: tuple[str, ...] | None) -> list[str] | None:
    return None if names is None else list(names)


def _mapping_annotation(one: MappedAnnotation) -> dict[str, Any]:
    """One entry of `mapping.annotations`, as the SQL reads it: every key is always there,
    because a JSON struct with a missing key and one with a null key are not the same row."""
    return {
        "fqn": one.fqn,
        "methods": _listed(one.methods),
        "requires_qualifier": one.requires_qualifier,
        "unless_attribute": None if one.unless is None else one.unless.attribute,
        "unless_equals": None if one.unless is None else one.unless.equals,
        "path_fallback": one.path_fallback,
        # What the query strips off the name is the ENGINE's, not a catalog's and not the SQL's:
        # `NAMESPACE_DEFAULTS`' arrangement.
        "path_fallback_prefixes": list(PATH_FALLBACKS.get(str(one.path_fallback), ())),
    }


def _sibling_rows(siblings: tuple[Sibling, ...]) -> list[dict[str, Any]]:
    """Each with its place in the list: a list's order is not a column, and `min_by` needs one
    to be able to say "first present"."""
    return [
        {"ordinal": ordinal, "annotation": one.annotation, "arg": one.arg}
        for ordinal, one in enumerate(siblings, 1)
    ]


def _type_media_rows(media: TypeMedia | None) -> list[dict[str, Any]]:
    if media is None:
        return []
    return [
        {"column": column, **row}
        for column, siblings in (("produces", media.produces), ("consumes", media.consumes))
        for row in _sibling_rows(siblings)
    ]


def _derive_replies(workspace: Workspace, catalog: Catalog, reply: Reply) -> None:
    """D02 §2's `reply` block: a listener's declared reply (`@SendTo` and
    its like) derives a second, OUTBOUND row per listed destination —
    `caller` the handler, payload the handler's own return type — plus one
    `path`-NULL `unresolved` row for a value-returning handler whose reply
    destination this catalog cannot name: the annotation absent altogether
    (the destination exists, just not where the annotations can see it — a
    `ReplyingKafkaTemplate` caller, say), or present but bare, listing no
    destination. A `void` handler (its return type's own `payload_descriptor_under` is
    `None`) derives no reply row at all: there is nothing to reply with.

    Restricted to the handlers THIS catalog's own rows produced: `catalog_id`
    (2E-prep design §1a) names the derivation that produced each row, so
    filtering `endpoints` on `catalog_id == catalog.id` is already exactly
    this catalog's own handler set — no annotations re-scan needed.

    The return type comes off `handler_signature` on the matching endpoint
    row — the same signature `derive_endpoints.sql` already read for it
    (`s.signature`) and the same column `shapes/contracts.py`'s own
    `_contracts_of` reads for the *response* half of an inbound row's
    contract — rather than a fresh lookup, since a reply row's payload IS
    that response type.
    """
    rules = rules_of(catalog)
    enums = enum_symbols(workspace)
    # `payload_descriptor_under` requires an accumulator, and this one is
    # DISCARDED: nothing reads it after `_derive_replies` returns, so it is
    # not what carries a reply payload into shape expansion. What does is the
    # inbound row this reply belongs to — a reply's payload IS its handler's
    # return type, which `shapes/contracts.py` roots as that same handler's
    # `response_shape` off `handler_signature`. That, not this list, is why
    # a reply payload is expanded today.
    referenced: list[str] = []

    # A dict first, then its keys sorted (NFR-1): one inbound row per
    # listened destination already means the same handler symbol can sit on
    # several endpoint rows (a multi-topic listener), and this pass owes
    # each handler exactly one reply decision, not one per inbound row it
    # happens to appear on. `setdefault` keeps the first-seen signature,
    # which is the same value every row for one handler carries regardless.
    signatures: dict[str, object] = {}
    for endpoint in workspace.query("endpoints"):
        if endpoint.get("catalog_id") == catalog.id and endpoint.get("handler"):
            signatures.setdefault(str(endpoint["handler"]), endpoint["handler_signature"])

    rows: list[dict[str, Any]] = []
    for handler in sorted(signatures):
        declared = signatures[handler]
        if declared is None:
            continue
        signature = json.loads(str(declared))
        descriptor = payload_descriptor_under(
            signature.get("returns"), rules, enums, referenced, rules.wrappers
        )
        if descriptor is None:
            continue
        uses = workspace.query("annotations_of", target=handler)
        reply_use = next((use for use in uses if use["annotation"] in reply.annotations), None)
        if reply_use is None:
            rows.append(_reply_row(catalog, handler, None, "unresolved", descriptor))
            continue
        args = json.loads(str(reply_use["args"])) if reply_use["args"] is not None else {}
        destinations = _destinations_of(args, reply.destination_from)
        # A BARE reply annotation — declared, but naming no destination at
        # all — lands on the very same path-NULL `unresolved` row the
        # no-annotation branch above emits (final review, CRITICAL). It used
        # to derive nothing: the loop below simply never ran, so a handler
        # that *declares* it replies produced strictly LESS than one that
        # declares nothing, inverting the evidence. Both bytecode forms of
        # bare reach here — `@SendTo`'s `value` defaults to `{}`, recorded
        # either as the attribute key absent or as an explicit empty array —
        # and neither is a fact about the handler, so neither may change the
        # answer.
        if not destinations:
            rows.append(_reply_row(catalog, handler, None, "unresolved", descriptor))
            continue
        # Destinations in listed order (NFR-1).
        for destination in destinations:
            rows.append(_reply_row(catalog, handler, destination, "resolved", descriptor))

    workspace.derive("call_endpoints", rows=rows)


def _destinations_of(args: dict[str, Any], name: str) -> list[str]:
    """The reply annotation's destination attribute, read scalar-or-array —
    the Python mirror of `derive_endpoints.sql`'s own alias-reading pattern
    for `path_from`. CHECKPOINT FACT: the reply annotation's own destination
    attribute (`@SendTo`'s `value`) always arrives as a `String[]` in
    bytecode, even for a bare-string source declaration — but the scalar
    form is still read here, for a reply annotation on a framework not yet
    catalogued that might not share that emission quirk."""
    value = args.get(name)
    if isinstance(value, list):
        return [str(entry) for entry in value]
    if value is not None:
        return [str(value)]
    return []


def _reply_row(
    catalog: Catalog,
    handler: str,
    destination: str | None,
    resolution: str,
    request_shape: str,
) -> dict[str, Any]:
    """One reply row's fixed shape (D01 §3, amended): a reply is always
    outbound and verbless; the handler that produced the payload lands in
    `caller`, never `handler` — a reply row has no consuming method of its
    own for this pass to see — and `response_shape` is always absent (a
    reply carries no response of its own).

    **No path seam here, and that is the rule rather than an omission**
    (2O design §8 as narrowed by ruling R8). The seam canonicalizes the
    address of a route the module SERVES; this row's `direction` is the
    literal `outbound` two lines below, whatever the catalog declares, so the
    seam could never apply to it. The catalog's own direction is the wrong
    question to ask at this site precisely because this row does not take it:
    an inbound HTTP catalog that declared a `reply` block would otherwise
    canonicalize a client-side address, which is the rewrite R8 forbids.
    `destination` is therefore recorded exactly as the reply annotation
    wrote it."""
    return {
        "protocol": catalog.protocol,
        "direction": "outbound",
        "method": None,
        "path": destination,
        "handler": None,
        "caller": handler,
        "peer": None,
        "handler_signature": None,
        "resolution": resolution,
        "evidence": "compiler",
        "catalog_id": catalog.id,
        "request_shape": request_shape,
        "response_shape": None,
        "consumes": None,
        "produces": None,
        "path_kind": None,
        "method_kind": None,
    }


ENGINE = Engine(
    style="annotation_driven",
    read=words_of,
    # `stage` derives the rows of every catalog in one statement, and `insert` moves one
    # catalog's into `endpoints` at its turn: the call engines run between these catalogs, and
    # the first to mint a wire identity keeps it.
    prepare=stage,
    derive=insert,
    # Not gated: `gaps` reads the finished tables, so a class no handler claimed is a true
    # question also where the catalog that would have claimed it was skipped.
    gaps=Gaps(gaps, gated=False),
)
