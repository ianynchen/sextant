"""What the catalogs of a run say, read in one place.

The pipeline asks before it empties a table, so a broken file is refused first, also where no
engine would run it, and never leaves a half-emptied table behind it. A pass that asks after
`bind_receivers` makes the run read them again, because that pass drops what the run kept
(`Resolve.bindings_changed`). The answer is the same: it comes from the catalogs alone.

Each word is checked by its one owner, as it is read: `words_of` of the engine, or a shared
reader. No list of keys stands here to be kept in step with them, and a value that names no type
(`rooting.check_type_names`) or a word outside its closed set is refused in a catalog the run
then skips too. Inside an engine such a check would come after the tables are emptied, and only
where the module meets the catalog's capabilities: a typo in a skipped catalog would wait for the
day the capability arrives.

Which engines there are is `resolve/engines`', and `_engine_for` refuses a catalog of a style no
engine has. One engine is named here: `annotation_driven` owns `metadata_from`, which a catalog of
any style may write, so its reader is asked for every catalog. So are the readers of `mapping` and
`type_annotation`, which the passes after the engines ask of any style."""

from dataclasses import dataclass
from typing import Any

from sextant.application.ports.catalogs import Catalog, CatalogError
from sextant.application.resolve import engines
from sextant.application.resolve.base.run import Resolve
from sextant.application.resolve.engines.annotation_driven import metadata_words
from sextant.application.resolve.engines.engine import Engine
from sextant.application.resolve.rules.mapping_words import mapping_words, type_gate_of
from sextant.application.resolve.rules.request_reads import request_reads


@dataclass(frozen=True)
class Declared:
    """One catalog of the run, the engine of its style, and what `Engine.read` made of it."""

    catalog: Catalog
    engine: Engine[Any]
    words: Any
    # Whether the engine loop runs it: False for what `_reads_by_a_later_pass` names.
    runs: bool


def declared_catalogs(resolve: Resolve) -> tuple[Declared, ...]:
    """Every catalog of the run that has a style, in the loader's order, or the refusal of one
    that is broken. Ask with `resolve.kept(declared_catalogs)`. A declaration-only catalog (no
    `style`, D02 §1) declares a model: no engine reads it."""
    # No engine's words: the pass that writes their rows takes them from every catalog, a skipped
    # one and one with no style too.
    resolve.kept(request_reads)
    declared = tuple(_declared(catalog) for catalog in resolve.catalogs if catalog.style)
    # For their refusals alone, for the same catalogs: `record_endpoint_attributes` and
    # `record_routing_conflicts` read them again.
    for catalog in resolve.catalogs:
        metadata_words(catalog)
        mapping_words(catalog)
        type_gate_of(catalog)
    return declared


def _declared(catalog: Catalog) -> Declared:
    engine = _engine_for(catalog)
    words = engine.read(catalog)
    runs = not _reads_by_a_later_pass(catalog)
    if runs:
        _wire_identity_checked(catalog, engine, words)
    return Declared(catalog, engine, words, runs)


def _reads_by_a_later_pass(catalog: Catalog) -> bool:
    """Whether no engine here runs `catalog`: a catalog declaring in-process `dispatch` (spec
    2026-11-05 §1-§2) describes registrations, sends and receives, never endpoint rows — a
    dispatch is a hop. A `fluent` chain catalog carrying `dispatch_registrations` is one
    whose chain ends are registrations; an `annotation_driven` catalog is one whose mapping
    reads each annotated method as a registration (`annotation_driven.registrations`). It
    mints no row, stamps none and feeds no boundary kind, so it is left out of the engine
    loop whole — no endpoint validation, and no skip or run reported for it — and read by
    its own passes, `resolve/passes/dispatch_registrations.py` and `dispatch_hops.py`, after every
    engine. Decided by the setting rather than by a style of its own, so each style keeps
    its one vocabulary. A catalog of KEY rows declares `dispatch: {mechanism}` alone (no
    `key`): its rows are endpoint rows, and it runs as any catalog of its style."""
    return catalog.dispatch is not None and "key" in catalog.dispatch


def _wire_identity_checked(catalog: Catalog, engine: Engine[Any], words: object) -> None:
    """Refuses a catalog whose declared wire identity does not match what it derives.

    Here rather than in the loader, because which catalogs mint endpoint rows is the engine's to
    say (`Engine.mints_endpoints`), and `ingress` may not import it. Both directions are refused:

    * a catalog that mints rows and declares no protocol would bind SQL NULL into
      `endpoints.protocol`, a boundary nobody can address: D01's wire identity is
      protocol-scoped, so the row would never merge or link;
    * a catalog that mints none and declares one states a wire that no derivation honours. Its
      protocol reaches one place, the open questions the catalog files, where it is a guess a
      reader believes: `spring-integration.yml` declared `amqp` once, and put it on the
      question of a Kafka channel (OI-1)."""
    declared = catalog.protocol or catalog.direction
    mints = engine.mints_endpoints(catalog, words)
    if not mints and declared:
        raise CatalogError(
            f"loading catalog {catalog.source}: this catalog derives no endpoint rows, "
            f"so it must declare neither `protocol` nor `direction` — got "
            f"protocol={catalog.protocol!r}, direction={catalog.direction!r} (2O design §4)"
        )
    if mints and not (catalog.protocol and catalog.direction):
        raise CatalogError(
            f"loading catalog {catalog.source}: this catalog derives endpoint rows, "
            f"so it must declare both `protocol` and `direction` — got "
            f"protocol={catalog.protocol!r}, direction={catalog.direction!r} (D02 §1)"
        )


def _engine_for(catalog: Catalog) -> Engine[Any]:
    """Resolves the engine for a catalog's declared style, or refuses it.

    A style with no engine is a broken catalog, not a degraded run. Capability
    gating reports what it skips; an unmatched style would produce no endpoints
    and no skip, which reads as "this framework exposes nothing" — the failure
    the reporting exists to prevent.
    """
    engine = engines.engine_of(catalog.style)
    if engine is None:
        styles = ", ".join(sorted(engine.style for engine in engines.ENGINES))
        raise CatalogError(
            f"loading catalog {catalog.source}: `style: {catalog.style}` has no engine "
            f"— one of {styles} (D02 §2)"
        )
    return engine
