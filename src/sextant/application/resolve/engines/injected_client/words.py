"""Reads what an `injected_client` catalog says (D02 §2, 2O design §1c): the record the engine
runs on, or the refusal of a catalog whose words cannot be honoured."""

from dataclasses import dataclass
from typing import Any

from sextant.application.ports.catalogs import Catalog, CatalogError
from sextant.application.resolve.shapes.identity_calls import MarkerCall, marker_call
from sextant.application.resolve.shapes.rooting import (
    catalog_symbol,
    catalog_symbols,
    check_type_names,
)

_REQUIRED_MATCHES = ("field_annotation", "identity_marker")
_REQUIRED_MARKER = ("service_name_call",)


@dataclass(frozen=True)
class InterfaceClient:
    """`interface_client` (spec 2026-10-25 §3b, CP-53): the framework injects a module class
    for an interface it is asked for."""

    # The type whose DIRECT implementers are the candidates, each keyed by the first other
    # interface it declares.
    implements: str


@dataclass(frozen=True)
class InjectedClientWords:
    """What one catalog of the style says. Every name of a type is the symbol the facts write."""

    # The annotations on an injection point: a field, or a parameter.
    field_annotations: tuple[str, ...]
    # The call that builds the injected stub's service identity (`identity_marker`).
    service_name_call: MarkerCall
    interface_client: InterfaceClient | None
    # An `extends` edge fences only when the subclass declares this annotation itself. A
    # generated bean extending a generated base carries none, so it serves nothing and fences
    # nothing.
    served_by_annotation: str | None


def words_of(catalog: Catalog) -> InjectedClientWords:
    """Refuses a broken catalog before any field is matched — the
    `interface_implementation` precedent."""
    _check(catalog)
    matches = catalog.matches
    # A LIST or a scalar (§3.1).
    field_annotations = catalog_symbols(
        matches["field_annotation"], f"{catalog.source}: field_annotation"
    )
    service_name_call = marker_call(matches["identity_marker"]["service_name_call"])
    rule = matches.get("interface_client")
    served = matches.get("served_by_annotation")
    return InjectedClientWords(
        field_annotations=field_annotations,
        service_name_call=service_name_call,
        interface_client=None
        if rule is None
        else InterfaceClient(catalog_symbol(rule["implements"])),
        served_by_annotation=None if served is None else catalog_symbol(served),
    )


def _check(catalog: Catalog) -> None:
    matches = catalog.matches
    check_type_names(matches, ("field_annotation",), f"{catalog.source}: matches")
    missing = [key for key in _REQUIRED_MATCHES if key not in matches]
    if missing:
        raise CatalogError(
            f"loading catalog {catalog.source}: `matches` is missing "
            f"{', '.join(missing)} — `injected_client` needs `field_annotation` and "
            f"`identity_marker` (2O design §1c)"
        )
    marker = matches["identity_marker"]
    missing_marker = (
        [key for key in _REQUIRED_MARKER if key not in marker]
        if isinstance(marker, dict)
        else list(_REQUIRED_MARKER)
    )
    if missing_marker:
        raise CatalogError(
            f"loading catalog {catalog.source}: `identity_marker` is missing "
            f"{', '.join(missing_marker)} — needs `service_name_call`, an `{{owner, method}}` "
            f"marker (2O design §1c, R11)"
        )
    for key in _REQUIRED_MARKER:
        if key in marker:
            _check_call(catalog, marker[key], key)
    if "served_by_annotation" in matches and not isinstance(matches["served_by_annotation"], str):
        raise CatalogError(
            f"loading catalog {catalog.source}: `matches.served_by_annotation` must name one "
            f"type, got {matches['served_by_annotation']!r} (spec 2026-10-25 §3b)"
        )
    if "interface_client" in matches:
        rule = matches["interface_client"]
        if not (isinstance(rule, dict) and isinstance(rule.get("implements"), str)):
            raise CatalogError(
                f"loading catalog {catalog.source}: `matches.interface_client` must be "
                f"`{{implements}}`, got {rule!r} (spec 2026-10-25 §3b)"
            )


def _check_call(catalog: Catalog, declared: Any, key: str) -> None:
    """Refuses a marker whose shape the read cannot honour — the
    `supertype_derived.words` precedent, and the same reason:
    `test_catalogs_use_one_fqn_notation` refuses any catalog value carrying
    `#`, which is reserved for the SCIP symbol form the fact stream uses."""
    valid = (
        isinstance(declared, dict)
        and isinstance(declared.get("owner"), str)
        and isinstance(declared.get("method"), str)
    )
    if not valid:
        raise CatalogError(
            f"loading catalog {catalog.source}: `identity_marker.{key}` must be "
            f"`{{owner, method}}`, got {declared!r} (2O design §1c, R11)"
        )
