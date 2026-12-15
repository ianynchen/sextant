"""Reads the server entries of a catalog."""

from pathlib import Path
from typing import Any

from sextant.application.ports.catalogs import CatalogError


def _server_key(key: Any, dispatchers: set[str], path: Path) -> dict[str, Any]:
    """One `keys` item of a server-model entry: `{key, applies_to: [dispatcher…]}` (ruling 3).

    `applies_to` is what a key means at all. CP-57 measured `spring.mvc.servlet.path`
    reaching the DispatcherServlet's rows and not a `@WebServlet`'s, so a key carrying no
    list, or a word its file does not declare under `dispatchers`, would be read as reaching
    nothing — the silent shape a server model must never have, refused here as every other
    entry field is."""
    applies_to = key.get("applies_to") if isinstance(key, dict) else None
    if not isinstance(key, dict) or "key" not in key or not isinstance(applies_to, list):
        raise CatalogError(
            f"loading server model {path}: each `keys` item is `{{key, applies_to: "
            f"[dispatcher…]}}`, got {key!r}"
        )
    if not applies_to:
        raise CatalogError(
            f"loading server model {path}: `{key['key']}` applies to no dispatcher, got {key!r}"
        )
    return {
        "key": str(key["key"]),
        "applies_to": [_server_word(one, dispatchers, "applies_to", path) for one in applies_to],
    }


def _server_words(raw: dict[str, Any], name: str, path: Path) -> set[str]:
    """A server model's own closed vocabulary: a non-empty list of words."""
    words = raw.get(name)
    if not isinstance(words, list) or not words:
        raise CatalogError(
            f"loading server model {path}: `{name}` is a non-empty list, got {words!r}"
        )
    return {str(word) for word in words}


def _server_word(value: Any, allowed: set[str], name: str, path: Path) -> str:
    """One word of a server model's closed vocabulary, or a `CatalogError` naming it."""
    if value not in allowed:
        raise CatalogError(
            f"loading server model {path}: `{name}: {value}` is not one of "
            f"{', '.join(sorted(allowed))}"
        )
    return str(value)


def _dispatcher(raw: dict[str, Any], dispatchers: set[str], path: Path) -> str | None:
    """A catalog's `dispatcher` (ruling 3): absent is None, and a written word must be one
    the source's server model applies a key to.

    Closed in the server model rather than in `domain/closed_sets.py` because every word in
    it names a framework, and framework words are catalog data. A word outside it is a typo,
    not an absence: read as absent, `dispatcher: sping` would quietly take every configured
    prefix off the catalog's rows, which is exactly what naming no dispatcher means."""
    if "dispatcher" not in raw:
        return None
    value = raw["dispatcher"]
    if value not in dispatchers:
        raise CatalogError(
            f"loading catalog {path}: `dispatcher: {value}` is not one of "
            f"{', '.join(sorted(dispatchers))} — the dispatchers the server model's keys "
            f"apply to"
        )
    return str(value)
