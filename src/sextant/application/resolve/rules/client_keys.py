"""Reads the catalog words that name the client side of a generated RPC stub."""

from dataclasses import dataclass

from sextant.application.ports.catalogs import Catalog, CatalogError
from sextant.application.resolve.shapes.rooting import catalog_symbol

# The client side (spec 2026-10-25 §3d), read by `resolve/passes/rpc_hops.py`; the
# `supertype_derived` engine only checks it, so a malformed catalog is refused as it loads.
CLIENT_KEYS = ("client_stub_supertype", "client_call_owner")


@dataclass(frozen=True)
class ClientKeys:
    """The two keys, each the symbol of one type."""

    # A class whose ancestry reaches it is a client stub.
    stub_supertype: str
    # The type whose methods send a stub's call.
    call_owner: str


def client_keys_of(catalog: Catalog) -> ClientKeys | None:
    """The client side a catalog names, or None. Refuses a catalog naming one key without the
    other, or either as anything but one type. Asked by `supertype_derived` for a catalog it
    runs, and by `resolve/passes/rpc_hops.py` for every one, which may be a catalog that engine
    skipped."""
    if not any(key in catalog.matches for key in CLIENT_KEYS):
        return None
    for key in CLIENT_KEYS:
        if not isinstance(catalog.matches.get(key), str):
            raise CatalogError(
                f"loading catalog {catalog.source}: `matches.{key}` must name one type, "
                f"got {catalog.matches.get(key)!r}; `{CLIENT_KEYS[0]}` and "
                f"`{CLIENT_KEYS[1]}` are declared together (spec 2026-10-25 §3d)"
            )
    stub_supertype, call_owner = (catalog_symbol(catalog.matches[key]) for key in CLIENT_KEYS)
    return ClientKeys(stub_supertype, call_owner)
