"""Reads what an `error_advice` catalog says (D02 §2, 2O design §4b): the record the engine runs
on, or the refusal of a catalog whose words cannot be honoured."""

from dataclasses import dataclass

from sextant.application.ports.catalogs import Catalog, CatalogError
from sextant.application.resolve.shapes.rooting import (
    catalog_symbol,
    catalog_symbols,
    check_type_names,
)

_HANDLER_ANNOTATION = "handler_annotation"
_ADVICE_ANNOTATIONS = "advice_annotations"
_CONTROLLER_ANNOTATIONS = "controller_annotations"
_SCOPE_FROM = "scope_from"
_STATUS_ANNOTATION = "status_annotation"
_STATUS_FROM = "status_from"
_EXCEPTION_ROOTS = "exception_roots"
_REQUIRED_MATCHES = (
    _HANDLER_ANNOTATION,
    _ADVICE_ANNOTATIONS,
    _CONTROLLER_ANNOTATIONS,
    _SCOPE_FROM,
    _EXCEPTION_ROOTS,
)
# `status_annotation`/`status_from` are OPTIONAL, and the two are declared together or not
# at all — the `qualifier_from`/`format` discipline, for the same reason: half a rule
# states a mechanism nobody can complete.
#
# **A protocol without a status concept declares none** (W47). `@ResponseStatus` sets an
# HTTP response code, and a STOMP error handler answers over a broker where there is no
# such thing — so `spring-stomp-advice.yml` names no status annotation, and every row it
# derives records `status` NULL. Requiring the pair forced a catalog either to invent a
# rule the framework does not apply (§8.1 rule 4: an `@ResponseStatus` on a
# `@MessageExceptionHandler` changes nothing Spring does) or to leave the surface
# uncatalogued. Neither is an answer, so the key became optional.
_OPTIONAL_PAIR = (_STATUS_ANNOTATION, _STATUS_FROM)
_LIST_MATCHES = (
    _ADVICE_ANNOTATIONS,
    _CONTROLLER_ANNOTATIONS,
    _SCOPE_FROM,
    _STATUS_FROM,
    _EXCEPTION_ROOTS,
)


@dataclass(frozen=True)
class StatusFrom:
    """`status_annotation` with `status_from`: where a handler's or an exception's status is
    written."""

    # LISTS or scalars (§3.1).
    annotations: tuple[str, ...]
    # An ALIAS ORDER rather than a set: the annotation spells one status under more than one
    # attribute name, and the first the declaration writes is the one it means.
    keys: tuple[str, ...]


@dataclass(frozen=True)
class ErrorAdviceWords:
    """What one catalog of the style says. Every name of an annotation or a type is the symbol
    the facts write."""

    handler_annotations: tuple[str, ...]
    # The annotations that make a type an ADVICE class, and a CONTROLLER (whose own handlers
    # answer for itself alone).
    advice_annotations: tuple[str, ...]
    controller_annotations: tuple[str, ...]
    # Which advice attributes narrow its reach, and nothing else, in the catalog's order.
    scope_from: tuple[str, ...]
    # None for a protocol with no status concept (W47): every row's `status` is NULL.
    status: StatusFrom | None
    # What proves a parameter is an exception: the roots, from which the engine walks each
    # scanned class's own `superclass` edges. The language's own hierarchy is a name, so it is
    # catalog data, not engine data.
    exception_roots: tuple[str, ...]


def words_of(catalog: Catalog) -> ErrorAdviceWords:
    """Refuses a broken catalog before any declaration is read — the
    `injected_client` precedent."""
    matches = catalog.matches
    _check(catalog)
    # The advice and controller types first: the engine's composition seeds are read before the
    # handler annotations.
    advice = tuple(catalog_symbol(fqn) for fqn in matches[_ADVICE_ANNOTATIONS])
    controllers = tuple(catalog_symbol(fqn) for fqn in matches[_CONTROLLER_ANNOTATIONS])
    handlers = catalog_symbols(
        matches[_HANDLER_ANNOTATION], f"{catalog.source}: {_HANDLER_ANNOTATION}"
    )
    status = (
        StatusFrom(
            annotations=catalog_symbols(
                matches[_STATUS_ANNOTATION], f"{catalog.source}: {_STATUS_ANNOTATION}"
            ),
            keys=tuple(str(key) for key in matches[_STATUS_FROM]),
        )
        if _STATUS_ANNOTATION in matches
        else None
    )
    return ErrorAdviceWords(
        handler_annotations=handlers,
        advice_annotations=advice,
        controller_annotations=controllers,
        scope_from=tuple(str(key) for key in matches[_SCOPE_FROM]),
        status=status,
        exception_roots=tuple(catalog_symbol(root) for root in matches[_EXCEPTION_ROOTS]),
    )


def _check(catalog: Catalog) -> None:
    matches = catalog.matches
    for key in (_HANDLER_ANNOTATION, _STATUS_ANNOTATION):
        check_type_names(matches, (key,), f"{catalog.source}: matches")
    missing = [key for key in _REQUIRED_MATCHES if key not in matches]
    if missing:
        raise CatalogError(
            f"loading catalog {catalog.source}: `matches` is missing "
            f"{', '.join(missing)} — `error_advice` needs "
            f"{', '.join(_REQUIRED_MATCHES)} (2O design §4b)"
        )
    declared_pair = [key for key in _OPTIONAL_PAIR if key in matches]
    if len(declared_pair) == 1:
        raise CatalogError(
            f"loading catalog {catalog.source}: `{declared_pair[0]}` is declared without "
            f"`{next(k for k in _OPTIONAL_PAIR if k != declared_pair[0])}` — a status "
            f"annotation with no attribute to read it from, or the reverse, is half a rule "
            f"(2O design §4b)"
        )
    for key in _LIST_MATCHES:
        if key in _OPTIONAL_PAIR and key not in matches:
            continue
        declared = matches[key]
        valid = (
            isinstance(declared, list)
            and bool(declared)
            and all(isinstance(entry, str) for entry in declared)
        )
        if not valid:
            raise CatalogError(
                f"loading catalog {catalog.source}: `{key}` must be a non-empty list of "
                f"strings, got {declared!r} (2O design §4b)"
            )
