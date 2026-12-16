"""The catalog words that name the client side of a generated RPC stub."""

from sextant.application.ports.catalogs import Catalog, CatalogError

# The client side (spec 2026-10-25 §3d), read by `resolve/passes/rpc_hops.py`; the
# `supertype_derived` engine only checks it, so a malformed catalog is refused as it loads.
CLIENT_KEYS = ("client_stub_supertype", "client_call_owner")


def validate_client_keys(catalog: Catalog) -> None:
    """Refuses a catalog naming one client-side key without the other, or either as
    anything but one type. Called by `supertype_derived` for a catalog it runs, and by
    `resolve/passes/rpc_hops.py` for the one it reads, which may be a catalog that engine
    skipped."""
    present = [key for key in CLIENT_KEYS if key in catalog.matches]
    if not present:
        return
    for key in CLIENT_KEYS:
        if not isinstance(catalog.matches.get(key), str):
            raise CatalogError(
                f"loading catalog {catalog.source}: `matches.{key}` must name one type, "
                f"got {catalog.matches.get(key)!r}; `{CLIENT_KEYS[0]}` and "
                f"`{CLIENT_KEYS[1]}` are declared together (spec 2026-10-25 §3d)"
            )
