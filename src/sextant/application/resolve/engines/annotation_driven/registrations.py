"""Reads dispatch registrations."""

from collections.abc import Mapping
from typing import Any

from sextant.application.ports.catalogs import Catalog, CatalogError
from sextant.application.ports.workspace import Workspace
from sextant.application.resolve.base.beans import erased_type_of, meta_annotated_types
from sextant.application.resolve.rules.effective_uses import (
    effective_annotation_uses,
)
from sextant.application.resolve.rules.mapping_words import mapping_words, type_gate_of
from sextant.application.resolve.shapes.request_body import (
    RequestBody,
    body_parameter,
    request_body_of,
)
from sextant.application.resolve.shapes.rooting import catalog_symbol
from sextant.domain.symbols import bare_descriptor, is_type_descriptor

# The one name fallback a REGISTRATION reads (spec 2026-11-05 §2): where the annotation
# names no class, the key is the type of the payload parameter `request_body` picks. Every
# `PATH_FALLBACKS` word composes an ADDRESS out of a name; a registration has a key, and a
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
    fqns = {catalog_symbol(entry["fqn"]) for entry in mapping["annotations"]}
    by_parameter = _annotation_names(mapping, "selected_by_parameter", catalog)
    qualifier_marks = frozenset(
        catalog_symbol(str(name))
        for name in catalog.bean_model.get("qualifier_meta_annotations") or []
    )
    path_from = list(mapping.get("path_from") or [])
    request_body = request_body_of(catalog)
    methods = {
        bare_descriptor(str(row["symbol"])): row for row in workspace.query("method_declarations")
    }
    uses_of = effective_annotation_uses(
        workspace, catalog, mapping_words(catalog), type_gate_of(catalog)
    )
    selected: list[tuple[dict[str, Any], list[str | None] | None]] = []
    for target, uses in sorted(uses_of.items()):
        declaration = methods.get(target)
        use = next((use for use in uses if use["annotation"] in fqns), None)
        if declaration is None or use is None:
            continue
        keys = _named_classes(use["args"], path_from)
        if keys is None and fallback == _PAYLOAD_TYPE:
            keys = [_payload_type(declaration, request_body)]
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
    return frozenset(catalog_symbol(name) for name in declared)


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


def _payload_type(declaration: dict[str, Any], request_body: RequestBody | None) -> str | None:
    """The type of the parameter the catalog's `request_body` rule picks (D02 §2), the
    descriptor's answer (the class a value is dispatched by), or None where it picks none or
    the type is generic (`generic_parameter`)."""
    signature = declaration["signature"] or {}
    found = body_parameter(
        signature,
        request_body,
        paths=frozenset(),
        members={},
    )
    if found is None or generic_parameter(found[1]):
        return None
    return _erased_type(found[1])
