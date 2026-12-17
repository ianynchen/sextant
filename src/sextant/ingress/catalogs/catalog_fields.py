"""Checks the fields that many catalog blocks share."""

from enum import StrEnum
from pathlib import Path
from typing import Any

from sextant.application.ports.catalogs import CatalogError


def is_declaration_only(raw: dict[str, Any], path: Path) -> bool:
    """Whether a file declares a model for its family and no boundary (D02 §1, amended
    2026-11-17): it has neither `style` nor `matches`, and then it needs `id`, `detect` and a
    `config_model`. No engine runs it. A file with either of the two keeps requiring both."""
    if "style" in raw or "matches" in raw:
        return False
    for key in ("id", "detect", "config_model"):
        required_of(raw, key, path)
    return True


def required_of(raw: dict[str, Any], key: str, path: Path) -> Any:
    if key not in raw:
        raise CatalogError(
            f"loading catalog {path}: no `{key}` — every catalog declares one (D02 §1)"
        )
    return raw[key]


def closed_or_absent(raw: dict[str, Any], key: str, values: type[StrEnum], path: Path) -> str:
    """`protocol`/`direction`: one of D00's closed sets, or the empty string
    where the catalog declares the key at all (2O design §4).

    Absence is a CLAIM — "this catalog derives nothing with a wire identity" —
    and it is checked where the claim can be judged, not here. This layer knows
    which values are legal; it does not know which catalogs need one, because
    that is knowledge of `application/resolve`, which this layer must not
    import. `resolve/passes/declared_catalogs.py` refuses a catalog that MINTS ENDPOINT ROWS
    and declares no protocol, and one that mints none and declares one,
    carrying `Catalog.source` so either error still names the file — exactly
    the split `yaml_source.py`'s docstring states for `style` itself.

    A key written with a value outside the set is still refused right here: a
    typo is not an absence, and `protocol: htp` must never be read as "no wire
    identity".
    """
    if key not in raw:
        return ""
    return closed(raw, key, values, path)


def closed(raw: dict[str, Any], key: str, values: type[StrEnum], path: Path) -> str:
    """Checks one field against a closed set of D00 (`domain/closed_sets.py`).

    The sets are closed on purpose: adding a value is a schema change, never
    an implementation choice (NFR-5). So a value outside one is not a new
    kind of endpoint, it is a mistake, and the only place it is still cheap
    to name is the file it came from.
    """
    value = required_of(raw, key, path)
    allowed = sorted(member.value for member in values)
    if value not in allowed:
        raise CatalogError(
            f"loading catalog {path}: `{key}: {value}` is not one of "
            f"{', '.join(allowed)} — D00's closed sets are closed (NFR-5)"
        )
    return str(value)


# D00 §4's `root_kind` members a catalog may route its rows to (design
# 2026-11-06-reading-decorators §5, approved): only `entry_point`. An endpoint row reaches
# `roots` as `inbound_endpoint` and a scheduled one as `scheduled` without any catalog saying so.
_CATALOG_ROOT_KINDS = ("entry_point",)
# The one style whose engine routes rows by `root_kind`: a Python decorator registration is
# always a chain (the call that makes the decorator, then its `__call__`).
_ROOT_KIND_STYLES = ("fluent",)


def root_kind(raw: dict[str, Any], path: Path) -> str | None:
    """`root_kind`, checked: absent, or `entry_point` on a `fluent` catalog that declares no
    `protocol` and no `direction` (a program has no wire identity)."""
    if "root_kind" not in raw:
        return None
    declared = raw["root_kind"]
    if declared not in _CATALOG_ROOT_KINDS:
        raise CatalogError(
            f"loading catalog {path}: `root_kind: {declared!r}` — a catalog routes its rows to "
            f"{', '.join(_CATALOG_ROOT_KINDS)} only"
        )
    if raw.get("style") not in _ROOT_KIND_STYLES:
        raise CatalogError(
            f"loading catalog {path}: `root_kind` is read on a "
            f"{', '.join(_ROOT_KIND_STYLES)} catalog only, not `{raw.get('style')}`"
        )
    if "protocol" in raw or "direction" in raw:
        raise CatalogError(
            f"loading catalog {path}: a `root_kind: {declared}` catalog derives no endpoint, so "
            f"it declares no `protocol` or `direction`"
        )
    return str(declared)
