"""Derives annotation-driven rows."""

import json
from collections.abc import Mapping
from typing import Any

from sextant.application.ports.catalogs import Catalog, CatalogError
from sextant.application.ports.workspace import Workspace
from sextant.application.resolve.beans import erased_type_of, meta_annotated_types
from sextant.application.resolve.dependencies import unmet_dependency
from sextant.application.resolve.effective_annotations import (
    TypeHierarchy,
    composed_mapping_rows,
    folded_rows,
    inherited_rows_over,
    type_hierarchy,
)
from sextant.application.resolve.engines.annotation_driven.catalog_words import (
    _CONTAINER,
    _FALLBACK_PREFIX_ATTR,
    _FALLBACK_SCOPE_SEPARATOR,
    _NAMESPACE_DEFAULTS,
    _PATH_FALLBACKS,
    _mapping_annotation,
    _sibling_sources,
    _type_media_sources,
    _validate_naming,
)
from sextant.application.resolve.engines.annotation_driven.direction import (
    _direction_flip,
    _locally_implemented,
)
from sextant.application.resolve.shapes import made_by
from sextant.application.resolve.shapes.contracts import _body_parameter, _payload_descriptor
from sextant.application.resolve.shapes.expansion import _enum_symbols, _rules_of
from sextant.application.resolve.shapes.inbound_routes import validated_verbless_serves
from sextant.application.resolve.shapes.rooting import _catalog_symbol, catalog_symbols
from sextant.domain.paths import serves_urls
from sextant.domain.symbols import bare_descriptor, is_type_descriptor, owner_of


def run(workspace: Workspace, catalog: Catalog) -> None:
    """One catalog on its own: `stage` for a batch of one, then `insert`.

    The per-catalog entry, kept for every caller that hands this engine one
    catalog — the tests that pin a single catalog's rows, and any caller that
    is not `derive_endpoints`. `derive_endpoints` itself does not call this: it
    stages every annotation-driven catalog of the resolve at once and then
    calls `insert` at each catalog's turn, which is what P-4 is."""
    stage(workspace, [catalog])
    insert(workspace, catalog)


def stage(workspace: Workspace, catalogs: list[Catalog]) -> None:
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
    params = [params_for(workspace, catalog) for catalog in catalogs if _derives(catalog)]
    if not params:
        return
    workspace.derive("endpoints", catalogs=params)


def insert(workspace: Workspace, catalog: Catalog) -> None:
    """This catalog's turn: its staged rows go into `endpoints` — every one
    whose wire identity no earlier turn minted (`insert_endpoints.sql` states
    the rule) — and then its declared replies.

    Runs at the catalog's own place in `derive_endpoints`'s order, never
    earlier: the other engines' catalogs run between annotation-driven ones,
    and which row survives for a wire identity two of them share is decided
    by whose turn came first. Asking the guard here, per turn, is what keeps
    that answer exactly what it was when the whole derivation ran per turn."""
    if not _derives(catalog):
        return
    # Android outbound spec M8: an annotation-declared client's rows take the server address
    # of the object that made the client, before the guard below compares them. Nothing for
    # a catalog declaring no `made_by`.
    made_by.addressed_candidates(workspace, catalog)
    workspace.derive("endpoints_insert", catalog_id=catalog.id)
    # Optional (D02 §2, amended): a catalog with no `reply` block declares no
    # second-row rule at all — the HTTP catalogs, which never see @SendTo.
    if "reply" in catalog.matches:
        _derive_replies(workspace, catalog)


# The one name fallback a REGISTRATION reads (spec 2026-11-05 §2): where the annotation
# names no class, the key is the type of the payload parameter `request_body` picks. Every
# `_PATH_FALLBACKS` word composes an ADDRESS out of a name; a registration has a key, and a
# method or type name keys nothing a value is dispatched by.
_PAYLOAD_TYPE = "payload_type"


def registrations(workspace: Workspace, catalog: Catalog) -> list[dict[str, Any]]:
    """The dispatch registrations an annotation catalog declaring `dispatch` reads (spec
    2026-11-05 §2, §4 item 5), as `dispatch_registrations` rows: one per key of each method
    carrying one of `mapping.annotations`, in the annotation set the endpoint derivation
    itself matches on (`effective_annotation_uses`: folded containers, module-local
    composed annotations).

    The key is each class the matched annotation names under the first present
    `mapping.path_from` attribute (`@EventListener(classes = {A.class, B.class})`, one row
    each, in the order written); where none is present and `mapping.path_fallback` is
    `payload_type`, the type of the parameter the catalog's `request_body` rule picks. A
    method neither gives a class keeps one row with no key, so it matches nothing and is
    never a listener of every value.

    A method may instead be selected by a PARAMETER annotation (`mapping.selected_by_parameter`,
    a list of annotation names: `@Observes`): each method with a parameter carrying one of them
    is a registration keyed by that parameter's type (its erasure), whatever other parameters
    it declares — the framework injects those. Two shapes keep the row with no key, because
    the framework matches more than the erased type and a key would reach observers it never
    notifies: a parameter whose type carries type arguments (`List<String>`), and one also
    carrying a QUALIFIER, an annotation whose type is meta-annotated by one of the catalog's
    DI bean model's `qualifier_meta_annotations` (D02 §1c: `@Named("x")`), which the loader
    requires such a catalog to name. The handler is the method; its group is the
    method itself, so its keys are one group's positions. Read by
    `record_dispatch_registrations`, which owns the table.

    Cost (GUIDELINES §8.7): one `effective_annotation_uses` per declaring catalog (the read
    the endpoint derivation makes per catalog) and one read of `method_declarations`; the
    parameter selector walks the parameters of the methods that read already returned."""
    mapping = catalog.matches["mapping"]
    fallback = mapping.get("path_fallback")
    if fallback is not None and fallback != _PAYLOAD_TYPE:
        raise CatalogError(
            f"loading catalog {catalog.source}: `mapping.path_fallback: {fallback}` on a "
            f"catalog declaring `dispatch`; a registration's key is a class, so its one "
            f"fallback is `{_PAYLOAD_TYPE}` (spec 2026-11-05 §2)"
        )
    if catalog.dispatch is None or "match" not in catalog.dispatch:
        raise CatalogError(
            f"loading catalog {catalog.source}: registrations are read only from a catalog "
            f"declaring `dispatch` (spec 2026-11-05 §2)"
        )
    match = catalog.dispatch["match"]
    fqns = {_catalog_symbol(entry["fqn"]) for entry in mapping["annotations"]}
    by_parameter = _annotation_names(mapping, "selected_by_parameter", catalog)
    qualifier_marks = frozenset(
        _catalog_symbol(str(name))
        for name in catalog.bean_model.get("qualifier_meta_annotations") or []
    )
    path_from = list(mapping.get("path_from") or [])
    methods = {
        bare_descriptor(str(row["symbol"])): row for row in workspace.query("method_declarations")
    }
    selected: list[tuple[dict[str, Any], list[str | None] | None]] = []
    for target, uses in sorted(effective_annotation_uses(workspace, catalog).items()):
        declaration = methods.get(target)
        use = next((use for use in uses if use["annotation"] in fqns), None)
        if declaration is None or use is None:
            continue
        keys = _named_classes(use["args"], path_from)
        if keys is None and fallback == _PAYLOAD_TYPE:
            keys = [_payload_type(declaration, catalog)]
        selected.append((declaration, keys))
    if by_parameter:
        marked = (
            meta_annotated_types(workspace, qualifier_marks) if qualifier_marks else frozenset()
        )
        for _, declaration in sorted(methods.items()):
            parameter = _annotated_parameter(declaration, by_parameter)
            if parameter is not None:
                selected.append((declaration, [_parameter_key(parameter, marked)]))
    rows: list[dict[str, Any]] = []
    for declaration, keys in selected:
        handler = str(declaration["symbol"])
        for position, key in enumerate(keys or [None]):
            rows.append(
                {
                    "group": handler,
                    "position": position,
                    "key_type": key,
                    "key_value": None,
                    "key_object": None,
                    "predicated": False,
                    "handler": handler,
                    "delivers": False,
                    "match": match,
                }
            )
    return rows


def _named_classes(args: dict[str, Any], path_from: list[str]) -> list[str | None] | None:
    """The classes the first present `path_from` attribute names, one or an array (how the
    same attribute arrives depending on how it was written); None where no such attribute is
    present. A present attribute naming no class reference (D00 §5a: only a string ending
    in the type marker is one) gives one unread key."""
    for attribute in path_from:
        raw = args.get(attribute)
        if raw is None or raw == []:
            continue
        values = raw if isinstance(raw, list) else [raw]
        named = [
            bare_descriptor(value)
            for value in values
            if isinstance(value, str) and is_type_descriptor(value)
        ]
        return list(named) if named else [None]
    return None


def _annotation_names(mapping: dict[str, Any], word: str, catalog: Catalog) -> frozenset[str]:
    """`mapping.<word>`'s annotation names as symbols (`selected_by_parameter`); empty where the
    word is absent. Refused unless a list of names: a bare string would be read as its
    characters and name nothing — every observer of the catalog silently absent."""
    declared = mapping.get(word)
    if declared is None:
        return frozenset()
    if not isinstance(declared, list) or not all(
        isinstance(name, str) and name for name in declared
    ):
        raise CatalogError(
            f"loading catalog {catalog.source}: `mapping.{word}` must be a list "
            f"of annotation names, got {declared!r} (spec 2026-11-05 §2)"
        )
    return frozenset(_catalog_symbol(name) for name in declared)


def generic_parameter(parameter: Mapping[str, Any]) -> bool:
    """Whether a parameter's declared type is generic: it carries type ARGUMENTS
    (`List<String>`), or it is a type VARIABLE (`T`, whose signature symbol is not its erasure,
    D00 §5a). A framework dispatching to it matches the parameterized or the bound type, never
    the erasure, so a registration keyed by the erasure would reach values it never receives:
    every registration reader keeps such a parameter with no key (missing, never false; ruled
    2026-11-05, final review m-1)."""
    declared = parameter.get("type") or {}
    erased = parameter.get("erased_symbol")
    return bool(declared.get("arguments")) or (
        erased is not None and declared.get("symbol") not in (None, erased)
    )


def _parameter_key(parameter: dict[str, Any], marked: frozenset[str]) -> str | None:
    """The key a selected parameter gives: its erased type, or None where the type is generic
    (`generic_parameter`) or the parameter carries an annotation of a `marked` type — the
    framework then matches more than the erasure, and a key would reach what it never notifies
    (missing, never false)."""
    if generic_parameter(parameter):
        return None
    if any(
        bare_descriptor(str(use["annotation"])) in marked
        for use in parameter.get("annotations", [])
    ):
        return None
    return _erased_type(parameter)


def _annotated_parameter(
    declaration: dict[str, Any], annotations: frozenset[str]
) -> dict[str, Any] | None:
    """The first parameter of the method carrying one of `annotations`, or None."""
    for parameter in (declaration["signature"] or {}).get("parameters", []):
        if any(use["annotation"] in annotations for use in parameter.get("annotations", [])):
            return dict(parameter)
    return None


def _erased_type(parameter: dict[str, Any]) -> str | None:
    """A parameter's erased type, the descriptor's answer (the class a value is dispatched
    by), or None where the fact carries none."""
    symbol = erased_type_of(parameter)
    return None if symbol is None else bare_descriptor(symbol)


def _payload_type(declaration: dict[str, Any], catalog: Catalog) -> str | None:
    """The type of the parameter the catalog's `request_body` rule picks (D02 §2), the
    descriptor's answer (the class a value is dispatched by), or None where it picks none or
    the type is generic (`generic_parameter`)."""
    signature = declaration["signature"] or {}
    found = _body_parameter(
        signature,
        catalog,
        owner=owner_of(bare_descriptor(str(declaration["symbol"]))) or "",
        paths=frozenset(),
        index={},
        members={},
    )
    if found is None or generic_parameter(found[1]):
        return None
    return _erased_type(found[1])


def _derives(catalog: Catalog) -> bool:
    """Whether this catalog derives rows at all — false for a corroboration-only
    catalog, which `stage` and `insert` both leave alone for the reason `stage`
    states."""
    return _corroboration(catalog) is None or "mapping" in catalog.matches


def params_for(workspace: Workspace, catalog: Catalog) -> dict[str, Any]:
    """The catalog's own protocol, direction, annotation identifiers and
    mapping declaration, as the one STRUCT row `derive_endpoints.sql` reads
    for it — every field a pure function of the catalog and the fact tables.
    The engine here is generic: it never names a framework or a protocol, only
    forwards what the catalog declares.

    Every field is filled, even where the catalog declares nothing (NULL, an
    empty list): the rows travel as one JSON value, and a struct key the
    statement declares that a row does not carry is the slow route
    `DuckDbWorkspace.derive` keeps for hand-built test rows, not one a
    production row may take."""
    mapping = catalog.matches["mapping"]
    _validate_naming(catalog, mapping)
    declared_on = _declared_on(catalog)
    type_annotation = catalog.matches.get("type_annotation")
    # A LIST or a scalar (§3.1), and optional — None where the catalog declares no
    # type-level gate at all, which the SQL still tests with `IS NULL`.
    type_annotation_fqns = (
        None
        if type_annotation is None
        else list(catalog_symbols(type_annotation, f"{catalog.source}: type_annotation"))
    )
    flip = _direction_flip(workspace, catalog)
    prefix_annotation = mapping["prefix_annotation"]
    # Optional too (Retrofit, spring-jms): no class-level prefix shape.
    prefix_fqns = (
        None
        if prefix_annotation is None
        else list(
            catalog_symbols(prefix_annotation, f"{catalog.source}: mapping.prefix_annotation")
        )
    )
    # CP-22 row 2 (spec §3f): `peer_from` used to be read off the SAME
    # annotation row `prefix_from` is — true for `@FeignClient`, where prefix
    # and peer share one annotation, but not for MicroProfile REST Client,
    # whose prefix sits on `@Path` and whose peer sits on `@RegisterRestClient`
    # — two different annotations. `peer_annotation` names the second one and
    # defaults to `prefix_annotation` where a catalog declares none, so every
    # catalog shipped before this word reads `peer_from` exactly where it
    # always did and derives byte-identically.
    peer_annotation = mapping.get("peer_annotation") or prefix_annotation
    peer_fqns = (
        None
        if peer_annotation is None
        else list(catalog_symbols(peer_annotation, f"{catalog.source}: mapping.peer_annotation"))
    )
    mapping_annotations = [_mapping_annotation(mapping, m) for m in mapping["annotations"]]
    return {
        "protocol": catalog.protocol,
        "direction": catalog.direction,
        # Optional (D02 §2, amended): absence means "no type-level gate".
        "type_annotation": type_annotation_fqns,
        # 2I design §4: WHICH KIND of construct this catalog's rules describe,
        # or NULL where the catalog describes declarations on any construct —
        # which is every catalog written before it. One annotation family can
        # mark both a service and the generated client stub of one, and the
        # two are opposite directions of the same wire; without this the two
        # catalogs would each derive both, and a module would be reported as
        # calling the very operations it serves.
        "declared_on": declared_on,
        # 2I design §4's SEI fence — `derive_endpoints.sql`'s own comment
        # states what it refuses and why it is scoped rather than universal.
        # Read only for the one catalog shape that can be wrong without it, so
        # every other catalog binds an empty list and the fence's own
        # `$direction`/`$declared_on` test already evaluates false for it.
        "locally_implemented": (
            _locally_implemented(workspace)
            if catalog.direction == "outbound" and declared_on == "interface"
            else []
        ),
        "prefix_annotation": prefix_fqns,
        # `peer_from` reads off THIS annotation, not `prefix_annotation` —
        # the two differ only for MicroProfile REST Client today (spec §3f).
        "peer_annotation": peer_fqns,
        # F2 §3.5's relationship conjunct. How a class-level annotation relates
        # to the methods inside it — `prefix` (compose, the HTTP shape) or
        # `sibling` (a method naming its own destination is its OWN
        # registration, the messaging shape). Defaults to `prefix`, which is
        # what every catalog written before it assumed.
        "class_level": _class_level(mapping, catalog),
        # `method` is absent for an annotation that pre-sets none, and the
        # derivation reads that absence as "every method in all_methods".
        "mapping_annotations": mapping_annotations,
        "path_from": list(mapping["path_from"]),
        # `OI-35`: the name sources that live on OTHER annotations of the same
        # declaration, consulted in the order the catalog lists them and only
        # where every `path_from` alias was absent. Empty for every catalog that
        # declares none, which is every catalog written before this word — an
        # empty list matches no annotation, so the lookup finds nothing and the
        # composed address is exactly what it was. The ordinal is attached HERE
        # rather than relied on in the query, because a list's order is not a
        # column and `min_by` needs one to be able to say "first present".
        "path_from_siblings": _sibling_sources(catalog, mapping),
        # Spec 2026-09-18 §3b word 1: the media siblings — `@Produces`/`@Consumes` on a
        # JAX-RS method sit beside a verb annotation that declares no attribute at
        # all (CP-18 row 1). Same closed shape and order rule as the path siblings;
        # read only where every `produces_from`/`consumes_from` alias is absent.
        "produces_from_siblings": _sibling_sources(catalog, mapping, "produces_from_siblings"),
        "consumes_from_siblings": _sibling_sources(catalog, mapping, "consumes_from_siblings"),
        # Spec 2026-09-18 §3b word 2: the class-level media DEFAULT — `@Produces`/
        # `@Consumes` on the resource TYPE, applied only where the method itself
        # (including its own siblings, above) declared none. A different word from
        # the two above it because the sibling being read sits on the TYPE rather
        # than the method, and `_type_media_sources` keys it by `produces`/
        # `consumes` rather than by ordinal position in a single list.
        "type_media_from_siblings": _type_media_sources(catalog, mapping),
        "prefix_from": list(mapping["prefix_from"]),
        "peer_from": list(mapping.get("peer_from", [])),
        "method_from": mapping["method_from"],
        "all_methods": list(mapping["all_methods"]),
        # Vert.x spec §3a: `any` where a mapping naming no method serves every method of an
        # open set, so the derivation writes ONE row marked `method_kind = any` instead of
        # fanning `all_methods` out; NULL for every catalog that says nothing, Spring's
        # closed-enum fan-out included. The word `fluent` catalogs already use.
        "verbless_serves": validated_verbless_serves(mapping, catalog.source, "annotation_driven"),
        # The attributes whose value is a regular expression, not a path: the derivation
        # publishes it verbatim as a pattern row. Empty for every catalog declaring none.
        "pattern_from": list(mapping.get("pattern_from", [])),
        "catalog_id": catalog.id,
        # Optional (media evidence kind (a), spec §4): absent on every
        # catalog that declares neither, so it derives NULL with zero YAML
        # change — the HTTP catalogs are the only ones that declare these.
        "consumes_from": list(mapping.get("consumes_from", [])),
        "produces_from": list(mapping.get("produces_from", [])),
        # 2H design §1's two naming forms, both optional and both inert
        # unless declared. `path_fallback` says what the declared name is when
        # every `path_from` alias is absent; `qualifier_from`/
        # `qualifier_separator` compose a scope named on the SAME annotation
        # in front of that name. Absent on every catalog written before them,
        # which is what keeps their derivations byte-identical.
        "path_fallback": mapping.get("path_fallback"),
        # The catalog-level word's own prefix data, for the one row shape that
        # carries no mapping annotation to read a per-annotation word off — an
        # unannotated exposed member (`$members`). Empty where the catalog
        # declares no fallback at all, and empty for `construct_name`.
        "path_fallback_prefixes": list(_PATH_FALLBACKS.get(str(mapping.get("path_fallback")), ())),
        # Spec 2026-09-22 §2b: WHICH attribute of the declaring type's own
        # `type_annotation` use carries the prefix
        # `prefixed_capitalized_construct_name` composes. NULL for every
        # catalog that declares no such word — which is every catalog written
        # before it — so the derivation's own prefix read finds no row and the
        # composition is inert. `_validate_fallback_prefix_attr` above refuses
        # the word without the attribute and the attribute without the word, so
        # this is never NULL on a catalog whose fallback reads it.
        "fallback_prefix_attr": mapping.get(_FALLBACK_PREFIX_ATTR),
        # Spec 2026-09-22 §1d: the punctuation `declaring_type_scoped_name`
        # puts between the declaring type's simple name and the name that won.
        # NULL for every catalog that declares no such word, so the
        # derivation's branch is unreachable for them and their addresses are
        # byte-identical. `_validate_fallback_scope_separator` refuses the word
        # without it and it without the word, so this is never NULL on a
        # catalog whose fallback composes with it.
        "fallback_scope_separator": mapping.get(_FALLBACK_SCOPE_SEPARATOR),
        "qualifier_from": list(mapping.get("qualifier_from", [])),
        "qualifier_separator": mapping.get("qualifier_separator"),
        # 2I design §2's two QName forms, both optional and both inert unless
        # declared. `qualifier_format` names a composition that is not a
        # separator at all — `{scope}name` is one bracketed token, and its
        # closing brace has no separator equivalent — so it REPLACES
        # `qualifier_separator` rather than joining it. `namespace_default`
        # says what the scope is when the attribute carrying it is absent,
        # which for a spec that defines that default is a fact about the
        # framework rather than a guess.
        "qualifier_format": mapping.get("qualifier_format"),
        # The declared word's TEMPLATE, not the word: see `_NAMESPACE_DEFAULTS`.
        # NULL where the catalog declares no default, which is what keeps the
        # derivation below inert for every catalog but the ones that ask.
        "namespace_template": _NAMESPACE_DEFAULTS.get(str(mapping.get("namespace_default"))),
        # 2I design §2, word 3: the class-gate MEMBER rule. NULL where a
        # catalog declares none, which is every catalog whose framework
        # exposes only what an annotation marks.
        "members": mapping.get("members"),
        # What joins a TYPE-level prefix to the address it prefixes, and the
        # character deduped where both halves already spell it. Optional and
        # inert while absent, so a catalog composing a Kafka topic — which has
        # no segments to join — keeps the bare concatenation it always had.
        "path_separator": mapping.get("path_separator"),
        # 2O Task 7 Step 3: a CONSTANT prefix the framework itself puts in
        # front of every address this catalog derives — not read from any
        # annotation, because no annotation states it. It joins the front of
        # the type-level prefix under the same seam rule, so a catalog
        # declaring none composes exactly what it always did.
        "path_prefix": mapping.get("path_prefix"),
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
        # method doesn't repeat (Task 7, spec §3 — see `_synthetic_annotations`
        # for why the inheritance half is gated), computed once per catalog
        # (its own mapping fqns seed a different closure and a different
        # inheritance walk each time) and handed to the SQL as synthetic
        # `annotations` rows rather than as a second code path there.
        "synthetic_annotations": _synthetic_annotations(
            workspace, catalog, mapping_annotations, prefix_fqns, type_annotation_fqns
        ),
    }


# D02 §2's `corroborates` block: an optional, catalog-declared list of
# CLASS-LEVEL annotations that mark a class as serving something without
# naming what it serves (2O design §1b, fix round 2's I-2). Absent on every
# catalog written before it, and inert while absent — `gaps` returns an empty
# list and `run` is untouched.
_HANDLER_PROTOCOL = "handler_protocol"
_UNRESOLVABLE_FRAMEWORK = (
    "this module's build does not settle whether it declares one of {coordinates}, so the "
    "annotation this class carries — claimed by more than one framework — leaves which wire "
    "it serves unread"
)
_CORROBORATES = "corroborates"
_CLASS_ANNOTATIONS = "class_annotations"

# Why a corroborated class earns an open question rather than a row. Stated
# in terms of what is MISSING — an identity — rather than of any framework:
# the annotation is real evidence that this class serves something, and it is
# the only evidence, because whatever else would have named the address was
# not readable in this workspace (2O design §1b's published-dependency case).
_UNCORROBORATED = (
    "the annotation marks this class as serving a declared contract but names "
    "no address of its own, and no endpoint of this protocol names any of its "
    "methods as a handler — the identity the other style reads off the "
    "generated supertype's own facts never reached this workspace, so the "
    "class is visible and its wire identity is not"
)


def gaps(workspace: Workspace, catalog: Catalog) -> list[dict[str, Any]]:
    """The `service_identity` open questions a CORROBORATION catalog earns
    (2O design §1b, fix round 2's I-2) — one per annotated class that no
    endpoint of this catalog's protocol names as a handler.

    **Corroboration cannot mint identity, and that is the whole design.** The
    annotation carries no address, so a class it flags is either already
    derived by the style that CAN read one — in which case this adds nothing
    and files nothing — or it is not, in which case the honest answer is a
    question naming the class, not an endpoint row with an invented address
    and not silence. Silence is what the unshipped version of this cost: a
    class whose generated supertype lives in a dependency the workspace never
    scanned produced no row and no question at all (2O design §1b: "silence is
    not an outcome").

    Read back off `endpoints` rather than by re-walking another engine's
    match, unlike `supertype_derived.gaps`/`injected_client.gaps`: the
    question this asks is literally "did ANY style derive this class's
    methods", which is a property of the finished table and of no single
    engine's own walk. `resolve/service_identity.py` runs this after
    `derive_endpoints`, so the table is complete when it is read.
    """
    unresolvable = _unresolvable_framework_questions(workspace, catalog)
    declared = _corroboration(catalog)
    if declared is None:
        return unresolvable
    flagged = {_catalog_symbol(fqn) for fqn in declared}
    served = [
        str(row["handler"])
        for row in workspace.query("endpoints")
        if row["handler"] is not None and str(row["protocol"]) == catalog.protocol
    ]
    rows: list[dict[str, Any]] = []
    seen: set[str] = set()
    for annotation in workspace.query("annotations"):
        if str(annotation["annotation"]) not in flagged:
            continue
        target = str(annotation["target"])
        if target in seen:
            continue
        seen.add(target)
        # A handler symbol is `<class symbol><method>(<signature>).` (D00
        # §5a), so a class this protocol already serves through is a prefix of
        # at least one of them. Prefix rather than an owner split: the symbol
        # grammar's own parsing lives in `domain/symbols.py` and a prefix test
        # needs none of it.
        if any(handler.startswith(target) for handler in served):
            continue
        rows.append(
            {
                "protocol": catalog.protocol,
                "method": None,
                "path": bare_descriptor(target),
                "question": "service_identity",
                "candidates": json.dumps(
                    [{"class": target, "reason": _UNCORROBORATED}],
                    sort_keys=True,
                    separators=(",", ":"),
                ),
                "evidence": _UNCORROBORATED,
            }
        )
    return rows


def _unresolvable_framework_questions(
    workspace: Workspace, catalog: Catalog
) -> list[dict[str, Any]]:
    """One `handler_protocol` question per class this catalog would have claimed,
    where the module's build cannot say whether this catalog's framework is the
    one serving it (F2 §3.6).

    **Both failing branches of the gate, not just one.** An earlier version fired
    only where NO module fact was recorded, reasoning that "a build that records
    coordinates and names neither library has said something". It has not, and
    `dependencies.py`'s own `_NOT_DECLARED` message says so in the same breath:
    where the set is a build FILE's, a dependency reaching this module only as another
    artifact's own transitive is absent from the recorded set and *cannot be told apart from
    real absence here*. The case that reasoning lost is ordinary — a Maven module
    whose STOMP dependency arrives through a company aggregate artifact derived
    its five rows before W16 and afterwards derived nothing and asked nothing.

    **Only classes this catalog's match would actually have claimed.** The
    mapping annotation is not the whole rule: `A-C1` added the
    `type_annotation` conjunct precisely so a bare `@MessageMapping` method could
    not mint a declaration, and a question filed without it asks which wire is
    served by a class neither framework's handler would scan.

    **Only classes nothing derived a row for.** Where the sibling catalog's gate
    WAS satisfied the class is already published on a protocol, and a question
    asking which wire it serves is noise beside an answer. This is a property of
    the finished `endpoints` table, which is why `record_service_identity_gaps`
    runs every `gaps` after `derive_endpoints` rather than during it.

    The question's `protocol` is NULL. Naming one would answer the question the
    row exists to ask.
    """
    if not catalog.detect_required:
        return []
    if unmet_dependency(workspace, catalog) is None:
        return []
    mapping = catalog.matches.get("mapping") or {}
    wanted = {_catalog_symbol(str(entry["fqn"])) for entry in mapping.get("annotations") or []}
    if not wanted:
        return []
    # The `type_annotation` conjunct, in the same form `run` reads it.
    declared_type_annotation = catalog.matches.get("type_annotation")
    gate = (
        None
        if declared_type_annotation is None
        # `catalog_symbols` already returns the `a/b/C#` form the table holds.
        else set(catalog_symbols(declared_type_annotation, f"{catalog.source}: type_annotation"))
    )
    # `method_declarations`, not `method_symbols`: the latter selects the symbol
    # alone, and the enclosing TYPE is what a question about a handler class has
    # to name.
    enclosing = {
        str(row["symbol"]): str(row["enclosing"] or "")
        for row in workspace.query("method_declarations")
    }
    annotations = list(workspace.query("annotations"))
    gated_classes = (
        None
        if gate is None
        else {str(row["target"]) for row in annotations if str(row["annotation"]) in gate}
    )
    # A class already published on some wire is answered, not open.
    # `owner_of` rather than slicing the symbol here: the grammar lives in one
    # module (`test_symbol_grammar_confinement.py`, which matches the offending
    # spelling in comments too, so this one describes it instead of writing it).
    # It answers `None` for an ownerless
    # descriptor, which is a real answer here — a free function is not a handler
    # class — so those drop out rather than being coerced.
    published = {
        owner
        for row in workspace.query("endpoints")
        if row["handler"] is not None
        for owner in [owner_of(str(row["handler"]))]
        if owner is not None
    }
    found: dict[str, str] = {}
    for row in annotations:
        annotation = str(row["annotation"])
        if annotation not in wanted:
            continue
        target = str(row["target"])
        owner = enclosing.get(target) or target
        if gated_classes is not None and owner not in gated_classes:
            continue
        if owner in published:
            continue
        found.setdefault(owner, annotation)
    return [
        {
            "protocol": None,
            "method": None,
            "path": owner,
            "question": _HANDLER_PROTOCOL,
            "candidates": json.dumps(
                # The catalog's own `protocol` is what makes two catalogs' rows
                # for one class distinguishable to a reader: the question is
                # "which of these wires", and without them both rows render as
                # the same sentence twice.
                [{"class": owner, "annotation": annotation, "protocol": catalog.protocol}],
                sort_keys=True,
                separators=(",", ":"),
            ),
            "evidence": _UNRESOLVABLE_FRAMEWORK.format(
                coordinates=", ".join(catalog.detect_coordinates)
            ),
        }
        for owner, annotation in sorted(found.items())
    ]


def _corroboration(catalog: Catalog) -> list[str] | None:
    """This catalog's declared corroboration annotations, or `None` where it
    declares none — which is every catalog but the one this block was added
    for. Refused rather than ignored when malformed, the
    `_validate_naming` precedent: an unread key is indistinguishable from a
    typo, and a typo here would silently restore the silence I-2 removes."""
    declared = catalog.matches.get(_CORROBORATES)
    if declared is None:
        return None
    annotations = declared.get(_CLASS_ANNOTATIONS) if isinstance(declared, dict) else None
    if (
        not isinstance(annotations, list)
        or not annotations
        or not all(isinstance(fqn, str) and fqn for fqn in annotations)
    ):
        raise CatalogError(
            f"loading catalog {catalog.source}: `{_CORROBORATES}.{_CLASS_ANNOTATIONS}` must be "
            f"a non-empty list of class-level annotation fqns (2O design §1b), got {annotations!r}"
        )
    return [str(fqn) for fqn in annotations]


# F2 §3.5. How a class-level annotation relates to the methods inside it.
#
# `prefix` composes the two, which is right where composition is real: an HTTP
# `@RequestMapping("/api")` on the class and `@GetMapping("/orders")` on the
# method address `/api/orders`, and a WebSocket `@ServerEndpoint("/live")` whose
# `@OnMessage` methods carry no address of their own take the class's unchanged.
#
# `sibling` is right where it is not. Measured per framework in
# `scripts/probes/w14_listener_registration.md`: `@KafkaListener` and
# `@RabbitListener` are both `@Target(TYPE, METHOD)`, both declare a destination
# attribute, and both registrars declare TWO paths — `findListenerAnnotations`
# taking a `Class` beside one taking a `Method`, feeding
# `processMultiMethodListeners` beside `processKafkaListener` — with neither
# excluding the other. A class carrying both therefore registers TWO containers
# on two topics, and composing them produced `orderspayments`, a destination no
# broker carries, at `resolved`.
_CLASS_LEVEL = "class_level"
_PREFIX = "prefix"
_SIBLING = "sibling"
_CLASS_LEVEL_VALUES = (_PREFIX, _SIBLING)


def _class_level(mapping: dict[str, Any], catalog: Catalog) -> str:
    """The declared relationship, defaulting to `prefix`.

    Defaulted rather than required, and this is the one decision here worth
    stating: every catalog written before §3.5 assumed composition, so requiring
    the key would refuse ten shipped files to describe a rule nine of them
    already follow. The default is the OLD behaviour, so adding the key changes
    only the catalogs that declare it.

    What the default is NOT is a claim that composition is right for an
    undeclared catalog — it is a claim that this key is how a catalog says
    otherwise. A messaging catalog that declares neither still composes, which
    is why `spring-kafka.yml` and `spring-rabbit.yml` declare it explicitly
    rather than relying on anything.
    """
    declared = mapping.get(_CLASS_LEVEL, _PREFIX)
    if declared not in _CLASS_LEVEL_VALUES:
        # Unreachable through `derive_endpoints`, which refuses this in its
        # pre-flight before `endpoints_reset` — kept because this function is
        # also the one a future caller would reach first, and a reader should
        # not have to know the pre-flight exists to know the value is closed.
        raise CatalogError(
            f"loading catalog {catalog.source}: `mapping.{_CLASS_LEVEL}: {declared!r}` is not "
            f"one of {list(_CLASS_LEVEL_VALUES)} (F2 §3.5)"
        )
    return str(declared)


# WHICH construct kinds a catalog may confine itself to (2I design §4). A
# subset of D00's own ConstructKind set rather than the whole of it, because
# only a TYPE can enclose the methods this engine derives from — naming a
# method kind here would gate every row out and read as "this catalog derives
# nothing", which is not something a file should be able to say by accident.
_DECLARED_ON = frozenset({"class", "interface"})


def _declared_on(catalog: Catalog) -> str | None:
    """The construct kind this catalog's declarations sit on, checked against
    the closed set — the `_validate_naming` discipline, at the one place the
    value is still cheap to fix (NFR-5, `yaml_source.py`'s own reason for
    checking `protocol`/`direction` at the edge).

    An unrecognised word read as "no gate" is the dangerous direction: a
    catalog written to describe generated client stubs would derive an
    OUTBOUND row for every server class carrying the same annotations, and a
    module would be published as calling the operations it serves."""
    declared = catalog.matches.get("declared_on")
    if declared is not None and declared not in _DECLARED_ON:
        raise CatalogError(
            f"loading catalog {catalog.source}: `declared_on: {declared}` is not one of "
            f"{', '.join(sorted(_DECLARED_ON))} (2I design §4)"
        )
    return None if declared is None else str(declared)


def _synthetic_annotations(
    workspace: Workspace,
    catalog: Catalog,
    mapping_annotations: list[dict[str, object]],
    prefix_fqns: list[str] | None,
    type_annotation_fqns: list[str] | None,
) -> list[dict[str, Any]]:
    """The bound-parameter form `derive_endpoints.sql`'s `annotations_effective`
    CTE expects (D02 §2, §3): every row `folded_rows`, `composed_mapping_rows`
    and, where `run_inheritance`, `inherited_rows` derive, `args` re-serialized
    to JSON text — DuckDB's `STRUCT(... VARCHAR)` binding shape carries a
    string, not a nested JSON value, the same way every other JSON-typed bound
    parameter in this engine already does.

    **The FOLDING pass runs first, and everything downstream reads its output**
    (`OI-36`). A repeated annotation reaches the class file as its container and
    not as N annotations (JLS 9.7.5), so unfolding is not a widening of what the
    catalog matches — it is reading the shape javac actually wrote. Running it
    ahead of the other two is what lets a folded use compose and inherit exactly
    as a written one does, and it is why there is no container in the SQL at
    all: by the time the query runs, a folded use IS an ordinary annotation row.

    It is NOT restricted to method targets, and that is the framework's answer
    rather than a widening: the two listener annotations CP-16 measured are
    `@Target`-legal on a TYPE as well (rows 2a/2e), so a class carrying two
    class-level listeners folds identically and the prefix join composes both.
    `derive_endpoints.handler-is-a-method` is still what stops a type-level use
    minting a row of its own.

    Task 7's inheritance walk runs over the COMPOSED universe (real rows
    plus Task 6's own synthetic ones), not just the real `annotations`
    table — the fixture's composed-and-inherited case
    (`OrdersApi#composed`'s `@ApiGet`) only has anything to inherit once §2
    has already turned it into a real `@RequestMapping` on the interface
    method.

    `run_inheritance` is `True` exactly when the catalog declares its own
    `type_annotation` (Task 7 review, Critical finding C1). Spec §3's own
    scope is the handler-side OpenAPI-generator pattern — mappings on an
    interface, `@RestController` on the class that implements it — and
    every gated HTTP catalog matches that shape. A GATELESS catalog
    (Retrofit, `spring-http-interface`, `spring-jms`, `spring-kafka`,
    `spring-sqs`) has no such implementer role at all: the annotated
    interface method IS the client call or the listener identity `mappings`
    already joins on directly, so synthesizing a row onto some OTHER class
    that merely happens to implement that interface mints a caller/handler
    for a type nobody declared as a client — a Retrofit interface is itself
    the client, not a contract some unrelated implementer fulfills.
    *This paragraph also said "and a messaging listener annotation is never
    interface-inherited by its own framework either", and CP-16 row 4e
    FALSIFIES that: spring-rabbit 3.1.4 searches
    `MergedAnnotations.from(element, SearchStrategy.TYPE_HIERARCHY)`, with the
    strategy arriving as a constant the probe could read. The claim is deleted
    rather than corrected in place, because the gate does not rest on it — the
    reason above stands on its own — and because a rationale that has quietly
    become false is worse than none (§9). What the falsification costs is
    `OI-37`, which stays open: the OTHER two searches carry no strategy
    constant and are unmeasured, and the rule needs a second answer nobody has
    measured (whether the ancestor's own declaration still derives, and which
    symbol handles it), so a walk here would be deriving on half a measured
    rule.* Left ungated, one declared route produced three rows
    (the real interface row plus a synthesized row per implementer in the
    hierarchy) in the reviewer's own repro; `test_a_gateless_catalog_never_
    synthesizes_onto_an_implementing_class` (`test_endpoints.py`) pins the
    fix. `composed_mapping_rows` carries no such scope limit — meta-annotation
    composition is a same-target rewrite, never a cross-type join, so it
    still runs for every catalog regardless of `run_inheritance`."""
    # Decoded once per load and shared (`Workspace.once`): every row below is
    # read from the shared list, and the lists built from it are new lists.
    annotation_rows = workspace.once(_annotation_rows)
    folded = folded_rows(annotation_rows, _containers(catalog))
    annotation_rows = [*annotation_rows, *folded]
    scanned_targets = {str(row["symbol"]) for row in workspace.query("interface_symbols")}
    mapping_fqns = {str(m["fqn"]) for m in mapping_annotations}
    # The type-level GATE composes exactly as a method-level mapping does
    # (`A-C7`), so it seeds the same closure rather than a second one. Spring's
    # own handler test is `AnnotatedElementUtils.hasAnnotation(beanType,
    # Controller.class)` — measured identical across four Spring minors, CP-11
    # Q2 — and that predicate is meta-annotation aware, so a controller wearing
    # a module-local `@MyApi` composed from `@RestController` IS a handler. The
    # catalogs encoded string equality against one FQN, which matched it not at
    # all and deleted the controller's whole surface.
    #
    # The synthesized row targets the CLASS and carries the gate's own fqn, so
    # `derive_endpoints.sql`'s `controllers` CTE finds it with no second code
    # path — the same trick the mapping half already uses. It cannot leak into
    # `mappings`, which joins `construct_kind IN ('method', 'function')`.
    composed = composed_mapping_rows(
        annotation_rows,
        scanned_targets,
        mapping_fqns | (set(type_annotation_fqns) if type_annotation_fqns is not None else set()),
    )
    run_inheritance = type_annotation_fqns is not None
    inherited = (
        inherited_rows_over(
            workspace.once(_type_hierarchy),
            [*annotation_rows, *composed],
            mapping_fqns,
            prefix_fqns,
            sibling_fqns=_inherited_sibling_fqns(catalog),
            inherit_unoverridden=catalog.matches["mapping"].get("inherit_unoverridden") is True,
        )
        if run_inheritance
        else []
    )
    # `inherited` says WHICH pass wrote a row, and it is carried because one
    # rule has to tell them apart (spec 2026-09-22 §2c): a gate carried across
    # a type boundary by the INHERITANCE walk is a gate the type does not
    # declare, while a folded or composed row is the very annotation the author
    # wrote on that type, read out of the shape javac stored it in (`OI-36`) or
    # through the stereotype it was composed into (`A-C7`). `catalog_id` cannot
    # answer this: all three passes write it. Every consumer but the one that
    # asks reads this column not at all, so the other rules are unchanged.
    #
    # `gate_type` is the class an inherited, non-overridden mapping is served
    # under (ruling 8): the row's target stays the declaring method, which is
    # what runs, and the SQL takes the prefix and the gate from this class
    # instead of from the method's enclosing one. NULL on every other row, so
    # the SQL's `coalesce(gate_type, enclosing)` reads them as it always did.
    # Every row carries every key, or the struct stops binding as one value.
    return [
        {
            "target": row["target"],
            "annotation": row["annotation"],
            "args": json.dumps(row["args"]),
            "inherited": inherited_pass,
            "gate_type": row.get("gate_type"),
        }
        for rows, inherited_pass in ((folded, False), (composed, False), (inherited, True))
        for row in rows
    ]


def _inherited_sibling_fqns(catalog: Catalog) -> frozenset[str]:
    """The catalog's declared SIBLINGS — every annotation its sibling lists and
    its `protocol_hint.hint_annotations` name — for the walk to carry with an
    inherited mapping, all or nothing (spec 2026-09-18 §3b word 3); and EMPTY
    unless the catalog opts in with `mapping.inherit_siblings: all_or_nothing`
    (`_INHERIT_SIBLINGS`), which leaves the walk mapping-only for every other
    catalog — a sibling list alone says where a name lives, not how the
    framework inherits. `hint_annotations` counts as a sibling here because
    §3.6's own-check is "any JAX-RS annotation", and `quarkus-rest.yml` writes
    the key; the hint pass itself reads raw facts only (`OI-92`)."""
    mapping = catalog.matches["mapping"]
    if mapping.get("inherit_siblings") is None:
        return frozenset()
    return frozenset(
        _catalog_symbol(str(source["annotation"]))
        for key in ("path_from_siblings", "produces_from_siblings", "consumes_from_siblings")
        for source in (mapping.get(key) or [])
    ) | frozenset(
        _catalog_symbol(name) for name in (catalog.protocol_hint.get("hint_annotations") or [])
    )


def _containers(catalog: Catalog) -> dict[str, str]:
    """Container fqn -> the member fqn it folds, for every `mapping.annotations`
    entry that declares one (`OI-36`).

    Empty for every catalog that declares none, which is every catalog written
    before the word — and `folded_rows` then reads no annotation row at all, so
    the pass costs nothing where nothing asked for it. Both sides are converted
    to the `annotations` view's own symbol form here, once, so nothing
    downstream compares a catalog spelling against a fact spelling.
    """
    return {
        _catalog_symbol(entry[_CONTAINER]): _catalog_symbol(entry["fqn"])
        for entry in catalog.matches["mapping"]["annotations"]
        if entry.get(_CONTAINER) is not None
    }


def _annotation_rows(workspace: Workspace) -> list[dict[str, Any]]:
    """`annotations`'s rows with `args` decoded — the form `folded_rows`,
    `composed_mapping_rows` and `inherited_rows` read. Built once per load
    (`Workspace.once`): the decode ran once per catalog, thirty times over the same
    text on `mall-admin`. Shared, so read and never written into."""
    return [
        {
            "target": row["target"],
            "annotation": row["annotation"],
            "args": json.loads(str(row["args"])) if row["args"] is not None else {},
        }
        for row in workspace.query("annotations")
    ]


def _type_hierarchy(workspace: Workspace) -> TypeHierarchy:
    """The inheritance walk's `TypeHierarchy`, from the three reads below — built
    once per load (`Workspace.once`) and read by every catalog's walk."""
    return type_hierarchy(
        _implementation_rows(workspace),
        _superclass_rows(workspace),
        _method_declaration_rows(workspace),
        (str(row["symbol"]) for row in workspace.query("abstract_types")),
    )


def _implementation_rows(workspace: Workspace) -> list[dict[str, object]]:
    """`implementations`'s rows, `interfaces` decoded — Task 7's own read of
    D00 §5a's `implemented_interfaces` capability (`resolve/effective_annotations.py`)."""
    return [
        {"symbol": row["symbol"], "interfaces": json.loads(str(row["interfaces"]))}
        for row in workspace.query("implementations")
    ]


def _superclass_rows(workspace: Workspace) -> list[dict[str, object]]:
    """`superclasses`'s rows — capability 9.13's erased `superclass` field,
    two plain string columns, module-prefixed on both sides.

    This replaced a read of `supertypes` (`A-C4`). That query carries D00
    §5a's parameterized-type reference, which the extractor emits only where
    the superclass declares type ARGUMENTS, so an ordinary `class Child
    extends Base` produced no inheritance edge at all and the child published
    its methods without the base's prefix. `supertypes` is still the right
    read for what it IS — `shapes/arguments.py`'s `supertypes_of` keeps it —
    just never for "does this class have a superclass".
    """
    return [
        {"symbol": row["symbol"], "superclass": row["superclass"]}
        for row in workspace.query("superclasses")
    ]


def _method_declaration_rows(workspace: Workspace) -> list[dict[str, object]]:
    """`method_declarations`'s rows, `signature` and `modifiers` decoded — the
    one named query 2E-prep's `method_symbols` cannot serve, since the
    inheritance walk needs `enclosing` to place a method within its declaring
    type at all, and needs a candidate's own parameter/return types.

    `modifiers` carries D00 §5a's `synthetic`, which is how the walk tells a
    method a human wrote from the bridge javac generates beside it (OI-47).
    This function used to rebuild each row column by column, and a column added
    to the query and not rebuilt here reached nothing: the walk fell back to
    inferring a bridge from its shape, silently, and every assertion about the
    fixed behaviour still passed because they hand-build their own rows. That is
    exactly what happened, and passing the rows through is what closes it.

    Both columns arrive decoded from the workspace (`_DECODED_COLUMNS`), which is
    what lets `"synthetic" in modifiers` mean membership rather than substring
    search over JSON text. They arrived as text and were decoded HERE, once per
    catalog, until P-1b measured that as 2.6 million `json.loads` calls on
    `mall-admin`; the rows are now shared across every catalog and read only."""
    return workspace.query("method_declarations")


def _derive_replies(workspace: Workspace, catalog: Catalog) -> None:
    """D02 §2's `reply` block: a listener's declared reply (`@SendTo` and
    its like) derives a second, OUTBOUND row per listed destination —
    `caller` the handler, payload the handler's own return type — plus one
    `path`-NULL `unresolved` row for a value-returning handler whose reply
    destination this catalog cannot name: the annotation absent altogether
    (the destination exists, just not where the annotations can see it — a
    `ReplyingKafkaTemplate` caller, say), or present but bare, listing no
    destination. A `void` handler (its return type's own `_payload_descriptor` is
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
    reply = catalog.matches["reply"]
    # A LIST or a scalar (§3.1); plural so a stale `==` cannot survive.
    reply_annotations = catalog_symbols(reply["annotation"], f"{catalog.source}: reply.annotation")
    destination_attr = reply["destination_from"]
    rules = _rules_of(catalog)
    enums = _enum_symbols(workspace)
    # `_payload_descriptor` requires an accumulator, and this one is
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
        descriptor = _payload_descriptor(
            signature.get("returns"), rules, enums, referenced, rules.wrappers
        )
        if descriptor is None:
            continue
        uses = workspace.query("annotations_of", target=handler)
        reply_use = next((use for use in uses if use["annotation"] in reply_annotations), None)
        if reply_use is None:
            rows.append(_reply_row(catalog, handler, None, "unresolved", descriptor))
            continue
        args = json.loads(str(reply_use["args"])) if reply_use["args"] is not None else {}
        destinations = _destinations_of(args, destination_attr)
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


def effective_annotation_uses(
    workspace: Workspace, catalog: Catalog
) -> dict[str, list[dict[str, Any]]]:
    """Every annotation use one catalog's endpoint derivation actually MATCHED
    ON, keyed by bare target — the `annotations` view widened by exactly the
    pre-pass `derive_endpoints.sql`'s `annotations_effective` CTE reads.

    A pass that asks a question ABOUT a derived endpoint row must read the same
    annotation set the row was derived from, and W28 shipped reading the raw
    view instead. The two differ in three ways that all point the same
    direction — a module-local composed annotation (`@ApiGet` meta-annotated
    `@GetMapping(params = "v=1")`), a repeatable container javac folded, and a
    mapping declared on an interface method the class does not repeat — and in
    each the endpoint row derives while its attributes read as absent. For a
    conflict detector that is a finding named against code the framework starts
    happily, which NFR-2 rates the worst outcome available.

    Recomputed per catalog rather than cached, because the closure is seeded by
    THIS catalog's own mapping fqns and there is no set that serves two: the
    same walk `run` performs, over the same rows, through the same functions.
    """
    real = [
        {
            "target": bare_descriptor(str(row["target"])),
            "annotation": bare_descriptor(str(row["annotation"])),
            "args": {} if row["args"] is None else json.loads(str(row["args"])),
        }
        for row in workspace.query("annotations")
    ]
    mapping = catalog.matches.get("mapping")
    synthetic: list[dict[str, Any]] = []
    if mapping is not None:
        type_annotation = catalog.matches.get("type_annotation")
        synthetic = _synthetic_annotations(
            workspace,
            catalog,
            [_mapping_annotation(mapping, m) for m in mapping["annotations"]],
            None
            if mapping["prefix_annotation"] is None
            else list(
                catalog_symbols(
                    mapping["prefix_annotation"], f"{catalog.source}: mapping.prefix_annotation"
                )
            ),
            None
            if type_annotation is None
            else list(catalog_symbols(type_annotation, f"{catalog.source}: type_annotation")),
        )
    uses: dict[str, list[dict[str, Any]]] = {}
    for row in (
        *real,
        *(
            {
                "target": bare_descriptor(str(row["target"])),
                "annotation": bare_descriptor(str(row["annotation"])),
                "args": json.loads(str(row["args"])),
            }
            for row in synthetic
            # A ruling-8 row repeats, for another class, an annotation its
            # target already carries — written there or synthesized there — so
            # it adds no use of its own, and a second copy is a second use.
            if row["gate_type"] is None
        ),
    ):
        uses.setdefault(str(row["target"]), []).append(row)
    return uses
