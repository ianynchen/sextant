"""What the catalogs of a run say, read in one place.

The pipeline asks before it empties a table, so a broken file is refused first, also where no
engine would run it, and never leaves a half-emptied table behind it. A pass that asks after
`bind_receivers` makes the run read them again, because that pass drops what the run kept
(`Resolve.bindings_changed`). The answer is the same: it comes from the catalogs alone.

Which engines there are is `resolve/engines`', and `_engine_for` refuses a catalog of a style no
engine has. One engine is named here: `annotation_driven` owns `metadata_from`, which a catalog of
any style may write, so its reader is asked for every catalog."""

from dataclasses import dataclass
from typing import Any

from sextant.application.ports.catalogs import Catalog, CatalogError
from sextant.application.resolve import engines
from sextant.application.resolve.base.run import Resolve
from sextant.application.resolve.engines.annotation_driven import metadata_words
from sextant.application.resolve.engines.engine import Engine
from sextant.application.resolve.rules.request_reads import request_reads
from sextant.application.resolve.shapes.rooting import catalog_symbols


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
    # For its refusal alone, for the same catalogs: `record_endpoint_attributes` reads it again.
    for catalog in resolve.catalogs:
        metadata_words(catalog)
    return declared


def _declared(catalog: Catalog) -> Declared:
    _shape_checked(catalog)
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


# Every key §3.1 widened, as the path to it inside `matches`. A tuple element is
# a nested mapping; a `[]` element is a LIST of mappings, each of which carries
# the key. Written down here rather than derived, because the engines read them
# through their own local names and there is nowhere else all twenty meet.
_WIDENED_KEYS: tuple[tuple[str, ...], ...] = (
    ("owner",),
    ("interface",),
    ("supertype",),
    ("type_annotation",),
    ("field_annotation",),
    ("annotation",),
    ("container",),
    ("handler_annotation",),
    ("status_annotation",),
    ("no_repository_bean",),
    ("resource_annotation",),
    ("member_annotation",),
    ("registration", "owner"),
    ("mapping", "prefix_annotation"),
    ("reply", "annotation"),
    ("media_values", "owner"),
    ("roots", "[]", "owner"),
    ("steps", "[]", "owner"),
    ("address_from_config", "binding", "suffix", "[]", "when", "implements"),
    ("address_from_config", "binding", "channels", "[]", "annotation"),
    # W12's twenty-first. Added a wave after the other twenty and MISSED here,
    # which cost exactly what this list exists to prevent: a malformed value at
    # this key raised from inside the engine, after `endpoints_reset`, and took
    # the previous run's rows with it. It also kept the key out of
    # `test_every_widened_key_a_shipped_catalog_declares_honours_a_second_spelling`,
    # which iterates this tuple — so the SOAP half of W12 had no coverage in the
    # suite at all, only in a probe, and `scripts/check.sh` runs no probes.
    ("methods", "[]", "path_from_argument_type", "annotation"),
)


def _at(holder: object, path: tuple[str, ...]) -> list[tuple[str, object]]:
    """Every `(label, value)` a widened key's path reaches, or nothing where the
    catalog does not declare it. A `[]` step fans out over a list of mappings, so
    `roots[].owner` yields one pair per root."""
    if not path:
        return []
    key, rest = path[0], path[1:]
    if key == "[]":
        if not isinstance(holder, list):
            return []
        found = []
        for index, element in enumerate(holder):
            found += [(f"[{index}].{label}", value) for label, value in _at(element, rest)]
        return found
    if not isinstance(holder, dict) or key not in holder:
        return []
    if not rest:
        return [(key, holder[key])]
    return [(f"{key}.{label}", value) for label, value in _at(holder[key], rest)]


def _shape_checked(catalog: Catalog) -> None:
    """Refuses a catalog whose declared shape the derivation cannot honour. Two rules today: the
    widened type-name keys, and §3.5's `class_level` vocabulary.

    Both are here for the same reason, and it is the reason this function was
    renamed from `_owner_form_checked`. A check that lives inside an ENGINE runs
    after `endpoints_reset` — and worse, runs only when the catalog's
    capabilities are met, so a typo in a skipped catalog is not caught at all
    until the day the capability arrives. Shape is knowable without running
    anything, so it is checked before anything is written.

    Here, in the pre-flight, for the reason this module's docstring states: each
    conversion otherwise happens inside an engine, which runs once the table has
    already been emptied — so a malformed key raised there left every previous
    run's endpoint gone and no new rows written. A broken file half-emptying the
    table is exactly what resolving every style up front exists to prevent.

    ALL of §3.1's widened keys, not `matches.owner` alone. The first version
    checked that one key and its docstring said the failure class was closed;
    it was reachable at all nineteen others, and reproducing it took setting
    `registration.owner` to `7` in `google-pubsub-subscriber.yml` — the refusal
    fired from inside `interface_implementation` with the previous run's rows
    already gone.

    Keys NOT listed are the ones §3.1 did not widen: their refusal still comes
    from `type_descriptor` at the read site, and a pre-flight for a form nothing
    may write is a check with no consumer (OI-53).
    """
    matches = getattr(catalog, "matches", None)
    mapping = matches.get("mapping") if isinstance(matches, dict) else None
    if isinstance(mapping, dict) and "class_level" in mapping:
        declared = mapping["class_level"]
        if declared not in ("prefix", "sibling"):
            raise CatalogError(
                f"loading catalog {catalog.source}: `mapping.class_level: {declared!r}` is not "
                f"one of ['prefix', 'sibling'] (F2 §3.5). `prefix` composes a class-level "
                f"address with each method's; `sibling` lets a method that names its own "
                f"destination stand alone. A typo falls through to the default and composes "
                f"silently, which is the failure the conjunct exists to stop."
            )
    for path in _WIDENED_KEYS:
        for label, declared in _at(matches, path):
            # An explicit `None` is "this catalog declares no such gate", which
            # several optional keys spell by writing the key with no value —
            # `jakarta-jws-client.yml` writes `prefix_annotation:` bare. The
            # engines already read that as absence; refusing it here would
            # refuse shipped catalogs for saying nothing.
            if declared is None:
                continue
            catalog_symbols(declared, f"{catalog.source}: matches.{label}")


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
