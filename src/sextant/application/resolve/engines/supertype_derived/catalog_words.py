"""Checks the words of a `supertype_derived` catalog."""

from typing import Any

from sextant.application.ports.catalogs import Catalog, CatalogError
from sextant.application.resolve.rules.client_keys import validate_client_keys

_REQUIRED_MATCHES = ("supertype_marker", "members")
_REQUIRED_MARKER = ("service_name_call", "method_name_call")
_MEMBERS = "overridden_public_methods"
# The optional keys (spec 2026-10-25 §3a, §3b), each naming one type.
_OPTIONAL_TYPES = ("service_supertype", "served_by_annotation")
# The generated static method that turns an implementation into a served definition
# (ruled 2026-10-30, option B), named by its method name alone: its owner is the generated
# class of each service, which the marker calls already identify.
BINDING_METHOD = "binding_method"
_DELEGATING_BEAN = ("implements", "delegate_field")


def validate_matches(catalog: Catalog) -> None:
    """Refuses a broken catalog before any class is matched — the
    `interface_implementation._validate_matches` precedent."""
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
    marker = matches["supertype_marker"]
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
        if key in marker:
            _validate_call(catalog, marker[key], key)
    for key in _OPTIONAL_TYPES:
        if key in matches and not isinstance(matches[key], str):
            raise CatalogError(
                f"loading catalog {catalog.source}: `matches.{key}` must name one type, "
                f"got {matches[key]!r} (spec 2026-10-25 §3a, §3b)"
            )
    if BINDING_METHOD in matches and not isinstance(matches[BINDING_METHOD], str):
        raise CatalogError(
            f"loading catalog {catalog.source}: `matches.{BINDING_METHOD}` must name one "
            f"method, got {matches[BINDING_METHOD]!r} (ruled 2026-10-30, option B)"
        )
    if "delegating_bean" in matches:
        bean = matches["delegating_bean"]
        valid = isinstance(bean, dict) and all(
            isinstance(bean.get(key), str) for key in _DELEGATING_BEAN
        )
        if not valid:
            raise CatalogError(
                f"loading catalog {catalog.source}: `matches.delegating_bean` must be "
                f"`{{implements, delegate_field}}`, got {bean!r} (spec 2026-10-25 §3b)"
            )
    validate_client_keys(catalog)


def _validate_call(catalog: Catalog, declared: Any, key: str) -> None:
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
