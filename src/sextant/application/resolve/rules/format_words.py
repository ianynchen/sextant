"""Refuses a declared format value that no row may carry (2G design §4, §7)."""

from collections.abc import Mapping
from typing import Any

from sextant.application.ports.catalogs import Catalog, CatalogError
from sextant.domain.closed_sets import RESERVED_FORMATS, Format


def validate_formats(catalog: Catalog, block: str, declared: Mapping[str, Any]) -> None:
    """Refuses a catalog whose `block` names something outside D00's format set, or the value
    the design RESERVES.

    Every value is stamped into a published column, where a typo is
    indistinguishable from an observation — the same reason the loader checks
    `protocol`/`direction` at the edge (NFR-5). The reserved value is refused
    separately and by name, the 2F `from_key_prefix` precedent: a catalog
    declaring something the design names but nothing implements must fail
    loudly rather than be silently read as something adjacent.
    """
    allowed = sorted(member.value for member in Format)
    for key, value in declared.items():
        if value in RESERVED_FORMATS:
            raise CatalogError(
                f"loading catalog {catalog.source}: `{block}.{key}: {value}` is RESERVED — "
                f"the design names it and nothing implements it (2G design §4, §11), so a "
                f"catalog writing it is refused rather than read as something adjacent"
            )
        if value not in allowed:
            raise CatalogError(
                f"loading catalog {catalog.source}: `{block}.{key}: {value}` is not one of "
                f"{', '.join(allowed)} — D00's closed sets are closed (NFR-5)"
            )
