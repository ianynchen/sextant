"""Reads what a `scheduled_work` catalog says (D02 §2, 2O design §4a): the record the engine
runs on, or the refusal of a catalog whose words cannot be honoured."""

from collections.abc import Mapping
from dataclasses import dataclass

from sextant.application.ports.catalogs import Catalog, CatalogError
from sextant.application.resolve.shapes.rooting import catalog_symbols, check_type_names

_ANNOTATION = "annotation"
_CONTAINER = "container"
_TRIGGERS = "triggers"
_DISABLED = "disabled"
_REQUIRED_MATCHES = (_ANNOTATION, _CONTAINER, _TRIGGERS)


@dataclass(frozen=True)
class ScheduledWorkWords:
    """What one catalog of the style says. Every name of an annotation is the symbol the facts
    write."""

    # The annotation that schedules one method. A LIST or a scalar (§3.1). Plural names, so any
    # consumer left comparing with `==` fails loudly instead of matching nothing.
    annotations: tuple[str, ...]
    # The container javac folds repeats of it into. A LIST or a scalar, as `annotations`.
    containers: tuple[str, ...]
    # Each attribute that names a trigger, with the framework's own word for its kind. The
    # attributes are the catalog author's own data.
    triggers: Mapping[str, str]
    # The framework's own "never schedule this" value, per trigger attribute. OPTIONAL, and
    # absent means the framework has no such value rather than that nobody looked — `OI-2` is
    # exactly the second state, and what retires it is a probe, so a catalog claiming a
    # sentinel cites one (`measured:`) and a catalog claiming none says so in prose. Values
    # are compared against the expression the declaration WROTE, so they are strings.
    disabled: Mapping[str, str]


def words_of(catalog: Catalog) -> ScheduledWorkWords:
    """Refuses a broken catalog before any declaration is read — the `injected_client`
    precedent, and the same reason: the values reach a published column, where a typo is
    indistinguishable from an observation."""
    matches = catalog.matches
    for key in (_ANNOTATION, _CONTAINER):
        check_type_names(matches, (key,), f"{catalog.source}: matches")
    missing = [key for key in _REQUIRED_MATCHES if key not in matches]
    if missing:
        raise CatalogError(
            f"loading catalog {catalog.source}: `matches` is missing "
            f"{', '.join(missing)} — `scheduled_work` needs `annotation`, `container` and "
            f"`triggers` (2O design §4a)"
        )
    triggers = matches[_TRIGGERS]
    valid = (
        isinstance(triggers, dict)
        and bool(triggers)
        and all(isinstance(key, str) and isinstance(kind, str) for key, kind in triggers.items())
    )
    if not valid:
        raise CatalogError(
            f"loading catalog {catalog.source}: `triggers` must be a non-empty mapping of "
            f"`attribute: trigger kind`, got {triggers!r} (2O design §4a)"
        )
    return ScheduledWorkWords(
        annotations=catalog_symbols(matches[_ANNOTATION], f"{catalog.source}: annotation"),
        containers=catalog_symbols(matches[_CONTAINER], f"{catalog.source}: container"),
        triggers=dict(triggers),
        disabled=_disabled(catalog, triggers),
    )


def _disabled(catalog: Catalog, triggers: dict[str, str]) -> dict[str, str]:
    """Refused rather than ignored where the key names an attribute `triggers` does not: such
    an entry withdraws nothing, silently, and the mistake it reads as — a sentinel written
    against the wrong spelling of an attribute — is the one this key exists to prevent."""
    disabled = catalog.matches.get(_DISABLED)
    if disabled is None:
        return {}
    valid = isinstance(disabled, dict) and all(
        isinstance(key, str) and isinstance(value, str) for key, value in disabled.items()
    )
    if not valid:
        raise CatalogError(
            f"loading catalog {catalog.source}: `disabled` must be a mapping of "
            f"`attribute: the value that withdraws it`, got {disabled!r} (`OI-2`)"
        )
    unknown = sorted(set(disabled) - set(triggers))
    if unknown:
        raise CatalogError(
            f"loading catalog {catalog.source}: `disabled` names {unknown}, which "
            f"`triggers` does not — a sentinel on an attribute no schedule is read from "
            f"withdraws nothing at all"
        )
    return dict(disabled)
