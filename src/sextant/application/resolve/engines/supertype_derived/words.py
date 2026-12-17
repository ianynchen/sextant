"""Reads what a `supertype_derived` catalog says (D02 §2, 2O design §1b): the record the engine
runs on, or the refusal of a catalog whose words cannot be honoured, before any class is
matched — the `interface_implementation` precedent."""

from dataclasses import dataclass
from typing import Any

from sextant.application.ports.catalogs import Catalog, CatalogError
from sextant.application.resolve.rules.client_keys import client_keys_of
from sextant.application.resolve.shapes.identity_calls import MarkerCall, marker_call
from sextant.application.resolve.shapes.rooting import catalog_symbol

_REQUIRED_MATCHES = ("supertype_marker", "members")
_REQUIRED_MARKER = ("service_name_call", "method_name_call")
_MEMBERS = "overridden_public_methods"
# The optional keys (spec 2026-10-25 §3a, §3b), each naming one type.
_OPTIONAL_TYPES = ("service_supertype", "served_by_annotation")
# The generated static method that turns an implementation into a served definition
# (ruled 2026-10-30, option B), named by its method name alone: its owner is the generated
# class of each service, which the marker calls already identify.
_BINDING_METHOD = "binding_method"
_DELEGATING_BEAN = ("implements", "delegate_field")


@dataclass(frozen=True)
class Marker:
    """`supertype_marker`: the two identity-building calls a generated class makes (R11)."""

    # `ServiceDescriptor.newBuilder("<protoPackage>.<Service>")`: its first argument is the
    # service identity.
    service_name_call: MarkerCall
    # `MethodDescriptor.generateFullMethodName(SERVICE_NAME, "<Method>")`: its second argument
    # is the wire method name.
    method_name_call: MarkerCall


@dataclass(frozen=True)
class DelegatingBean:
    """`delegating_bean` (spec 2026-10-25 §3b, CP-53): a module class implementing
    `implements` and holding a `delegate_field` is a generated bean that forwards to a module
    class; that class is the handler, under the bean's base's identity. The bean itself is
    never a handler, because it carries no `served_by_annotation`."""

    implements: str
    delegate_field: str


@dataclass(frozen=True)
class SupertypeDerivedWords:
    """What one catalog of the style says. Every name of a type is the symbol the facts write.

    `members` is not here: it has one legal value, which is checked."""

    marker: Marker
    # A supertype implementing this type matches too, when its nest's code reaches exactly one
    # marked class (`delegated_outers`); the identity and wire names are that class's.
    service_supertype: str | None
    # An implementer matches only if it declares this annotation itself.
    served_by_annotation: str | None
    # Serves the other half of what protoc generates: a class implementing the nested
    # `<Service>Grpc$AsyncService` directly, never extending `<Service>ImplBase`. Nothing
    # serves it until the code hands an instance of it to the generated static method of this
    # name, and that call is the evidence.
    binding_method: str | None
    delegating_bean: DelegatingBean | None


def words_of(catalog: Catalog) -> SupertypeDerivedWords:
    matches = catalog.matches
    missing = [key for key in _REQUIRED_MATCHES if key not in matches]
    if missing:
        raise CatalogError(
            f"loading catalog {catalog.source}: `matches` is missing "
            f"{', '.join(missing)} — `supertype_derived` needs `supertype_marker` and "
            f"`members` (2O design §1b)"
        )
    if matches["members"] != _MEMBERS:
        raise CatalogError(
            f"loading catalog {catalog.source}: `matches.members: {matches['members']}` "
            f"is not `{_MEMBERS}` (2O design §1b's only vocabulary for this style)"
        )
    marker = marker_of(catalog)
    for key in _OPTIONAL_TYPES:
        if key in matches and not isinstance(matches[key], str):
            raise CatalogError(
                f"loading catalog {catalog.source}: `matches.{key}` must name one type, "
                f"got {matches[key]!r} (spec 2026-10-25 §3a, §3b)"
            )
    if _BINDING_METHOD in matches and not isinstance(matches[_BINDING_METHOD], str):
        raise CatalogError(
            f"loading catalog {catalog.source}: `matches.{_BINDING_METHOD}` must name one "
            f"method, got {matches[_BINDING_METHOD]!r} (ruled 2026-10-30, option B)"
        )
    service_supertype, served_by = (
        catalog_symbol(matches[key]) if key in matches else None for key in _OPTIONAL_TYPES
    )
    # The client side (spec 2026-10-25 §3d) is read by `resolve/passes/rpc_hops.py`, for every
    # catalog and from the catalog, so it is no field here: this call is its refusal alone, so
    # that a malformed catalog stops as it loads.
    client_keys_of(catalog)
    return SupertypeDerivedWords(
        marker=marker,
        service_supertype=service_supertype,
        served_by_annotation=served_by,
        binding_method=matches.get(_BINDING_METHOD),
        delegating_bean=_delegating_bean(catalog),
    )


def has_marker(catalog: Catalog) -> bool:
    """Whether the catalog has a `supertype_marker` table. Asked by `resolve/passes/rpc_hops.py`,
    which refuses a client side with none in its own words."""
    return isinstance(catalog.matches.get("supertype_marker"), dict)


def marker_of(catalog: Catalog) -> Marker:
    """The `supertype_marker` of a catalog, or the refusal of a broken one. Asked by
    `resolve/passes/rpc_hops.py` for the catalog that names the client side, which may be one
    the engine skipped."""
    marker = catalog.matches["supertype_marker"]
    missing_marker = (
        [key for key in _REQUIRED_MARKER if key not in marker]
        if isinstance(marker, dict)
        else list(_REQUIRED_MARKER)
    )
    if missing_marker:
        raise CatalogError(
            f"loading catalog {catalog.source}: `supertype_marker` is missing "
            f"{', '.join(missing_marker)} — needs `service_name_call` and `method_name_call`, "
            f"each an `{{owner, method}}` marker (2O design §1b, R11)"
        )
    for key in _REQUIRED_MARKER:
        _check_call(catalog, marker[key], key)
    service_name_call, method_name_call = (marker_call(marker[key]) for key in _REQUIRED_MARKER)
    return Marker(service_name_call, method_name_call)


def _delegating_bean(catalog: Catalog) -> DelegatingBean | None:
    if "delegating_bean" not in catalog.matches:
        return None
    bean = catalog.matches["delegating_bean"]
    valid = isinstance(bean, dict) and all(
        isinstance(bean.get(key), str) for key in _DELEGATING_BEAN
    )
    if not valid:
        raise CatalogError(
            f"loading catalog {catalog.source}: `matches.delegating_bean` must be "
            f"`{{implements, delegate_field}}`, got {bean!r} (spec 2026-10-25 §3b)"
        )
    return DelegatingBean(catalog_symbol(bean["implements"]), bean["delegate_field"])


def _check_call(catalog: Catalog, declared: Any, key: str) -> None:
    """Refuses a marker whose shape the read cannot honour — `owner`/`method`
    both present and both strings. `test_catalogs_use_one_fqn_notation`
    (`tests/architecture`) is why this is `{owner, method}` rather than a
    single `Owner.Fqn#method` string: every catalog value is refused if it
    carries a `#`, which is reserved for the SCIP symbol form the fact stream
    itself uses."""
    valid = (
        isinstance(declared, dict)
        and isinstance(declared.get("owner"), str)
        and isinstance(declared.get("method"), str)
    )
    if not valid:
        raise CatalogError(
            f"loading catalog {catalog.source}: `supertype_marker.{key}` must be "
            f"`{{owner, method}}`, got {declared!r} (2O design §1b, R11)"
        )
