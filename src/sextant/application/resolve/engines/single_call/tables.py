"""Reads, once per run, the tables every call site's row reads."""

from itertools import chain
from typing import Any

from sextant.application.ports.catalogs import Catalog
from sextant.application.resolve.base.dispatch import SPECIAL, Dispatch, dispatch_of
from sextant.application.resolve.base.effective_calls import (
    bound_positions,
    branched_positions,
    effective_call_sites,
    open_positions,
)
from sextant.application.resolve.base.run import Resolve
from sextant.application.resolve.engines.single_call.arguments import wrappers_of
from sextant.application.resolve.engines.single_call.context import SingleCallRun
from sextant.application.resolve.engines.single_call.destination import (
    configured_addresses_of,
    identity_facts_of,
)
from sextant.application.resolve.engines.single_call.words import SingleCallWords
from sextant.application.resolve.shapes.call_facts import (
    CarrierRules,
    call_site_index,
    declared_parameters_of,
    field_facts,
    supertype_reference_by_type,
)
from sextant.application.resolve.shapes.shape_fields import enum_symbols
from sextant.application.resolve.shapes.shape_rules import rules_of


def start_run(resolve: Resolve, catalog: Catalog, words: SingleCallWords) -> SingleCallRun:
    """The tables one run reads at every call site, each read once."""
    workspace = resolve.workspace
    owners = words.owners
    call_wrappers, record_wrapper_args = wrappers_of(catalog)
    carrier_rules = CarrierRules(
        rules=rules_of(catalog),
        enums=enum_symbols(workspace),
        type_carriers=words.type_carriers,
        call_wrappers=call_wrappers,
    )
    supertypes = supertype_reference_by_type(workspace)
    # Read once per run, the same `rules_of`/`enum_symbols` precedent (2F
    # design §4) — None for a catalog declaring no `field_sources` block, in
    # which case no address argument ever consults the field ladder.
    field_sources = field_facts(workspace, words.field_sources)
    # `OI-77`. Read once per run beside `field_sources`, and separately from it: a catalog
    # with no `field_sources` block gets `None` above, and a payload handed through from
    # the caller's signature has nothing to do with the field ladder.
    caller_parameters = workspace.once(declared_parameters_of)
    # `arguments` arrives decoded, once per load, from the workspace
    # (`_DECODED_COLUMNS`): both the matching loop (`engine.run`) and the `call_wrappers`
    # one-hop (over a *different* call site's own arguments,
    # `call_facts.linked_constructor`) read the list, never the text.
    call_sites: list[dict[str, Any]] = effective_call_sites(workspace)
    # Indexed once per load, not once per catalog (`Workspace.once`, `CallSiteIndex`).
    index = workspace.once(call_site_index)
    by_caller = index.by_caller
    # A SECOND index, keyed by BARE descriptor, for `lambda_arg` (`OI-74`, W57).
    # `call_sites.caller` carries the module coordinates a fact writes (D00 §5a)
    # and a `lambda` argument's `symbol` does not — a call argument never repeats
    # them — so a lookup on the raw strings misses every time, silently. That is
    # the detail `chain_captures._captures_of_body` records as the one that costs a cycle
    # if missed, and it costs the same cycle here.
    # Bare descriptor -> the FULL caller symbols that reduce to it. A set of
    # names, not a merged site list: two callers differing only in module
    # coordinates would otherwise have their BODIES merged, and a literal from
    # the wrong module could win by position. Where the bare name is ambiguous
    # the body is not read at all — an unresolved row is the honest answer and a
    # merged frame is not (W57 review).
    bare_callers = index.bare_callers
    # Both read once per run, the `field_facts`/`rules_of` precedent, and
    # both empty-and-inert for every catalog declaring neither word.
    identity_facts = (
        identity_facts_of(workspace)
        if any(row.path_from_argument_type is not None for row in words.methods)
        else None
    )

    # A list, not a set: the order call sites reach a shape decides the
    # order shape rows are written (NFR-1) — the same discipline
    # derive_endpoint_shapes keeps for its own `referenced` accumulator.
    referenced: list[str] = []
    configured_addresses = configured_addresses_of(
        owners, words.default_address, call_sites, by_caller, field_sources, supertypes
    )
    rows: list[dict[str, Any]] = []
    # `endpoint_metadata` entries this engine mints, written AFTER the endpoints (`engine.run`)
    # for `fluent`'s stated reason: an entry names the endpoint it belongs to by that
    # row's own columns, so the row has to exist for the pair to mean anything to a
    # reader joining them. This engine had no metadata of its own until `OI-151`.
    metadata: list[dict[str, Any]] = []
    # Only a row whose identity is known dedups here: two calls whose paths
    # nobody could read carry nothing to compare, and SQL's `NULL = NULL` is
    # unknown rather than true, so each stays its own row (D02 §2's
    # unresolved-is-an-answer). The key is the identity columns, never the
    # `resolution` column — a row can be `unresolved` because some OTHER
    # declared capture failed (I1) and still dedup on the path it did read.
    seen: dict[tuple[str, str, str, str, str | None, str | None], dict[str, Any]] = {}
    # The sites on this catalog's owners, in `call_sites`' own order — the order
    # the rows are written in (NFR-1) — rather than a test of every site against
    # the owners. Deduplicated: a catalog naming one owner twice visits a site once.
    #
    # A call made THROUGH a type that inherits the method names that type, not the owner
    # (javac writes the class the call is made through): such a call runs the owner's method
    # where no type the module declares answers it first (`Dispatch.heirs`, JVMS 5.4.3.3), so
    # its sites are read too, by method name.
    dispatch = workspace.once(dispatch_of)
    inherited = {
        (heir, name)
        for owner in owners
        for name in dict.fromkeys(row.name for row in words.methods)
        for heir in dispatch.heirs(owner, name)
    }
    # A call whose facts name no owner and whose receiver binding names one of this catalog's
    # (plan 3 ruling R9, `bound_positions`) is read as a call on that owner:
    # `self.session.post(…)` on a field the scanner wrote no type for. Each catalog reads the
    # site on its own owner (B1); two of one catalog's owners read it once, on the first.
    bound = bound_positions(resolve)
    bound_owner: dict[int, str] = {}
    for owner in dict.fromkeys((*owners, *sorted({heir for heir, _ in inherited}))):
        for position in bound.get(owner, ()):
            bound_owner.setdefault(position, owner)
    _bind_super_calls(bound_owner, dispatch, call_sites, words, inherited)
    # A site one of whose paths names no owner: the row is not known on every path (B1). One
    # path that names several owners runs one of them, not known which (ruling R16).
    unowned_paths = open_positions(resolve) if bound_owner else frozenset()
    branched_paths = branched_positions(resolve) if bound_owner else frozenset()
    positions = sorted(
        chain(
            chain.from_iterable(
                index.positions_by_owner.get(owner, [])
                for owner in dict.fromkeys((*owners, *sorted({heir for heir, _ in inherited})))
            ),
            bound_owner,
        )
    )
    return SingleCallRun(
        resolve=resolve,
        catalog=catalog,
        words=words,
        record_wrapper_args=record_wrapper_args,
        carrier_rules=carrier_rules,
        supertypes=supertypes,
        field_sources=field_sources,
        caller_parameters=caller_parameters,
        call_sites=call_sites,
        by_caller=by_caller,
        bare_callers=bare_callers,
        identity_facts=identity_facts,
        referenced=referenced,
        configured_addresses=configured_addresses,
        rows=rows,
        metadata=metadata,
        seen=seen,
        inherited=inherited,
        bound_owner=bound_owner,
        unowned_paths=unowned_paths,
        branched_paths=branched_paths,
        positions=positions,
    )


def _bind_super_calls(
    bound_owner: dict[int, str],
    dispatch: Dispatch,
    call_sites: list[dict[str, Any]],
    words: SingleCallWords,
    inherited: set[tuple[str, str]],
) -> None:
    """Read a `super().m()` as a call on each class it runs `m` on (`Dispatch.next_owners`), where
    the facts name another: they write the first parent, which may be a mixin with no `m`."""
    names = {row.name for row in words.methods}

    def runs(owner: str, name: str) -> bool:
        return owner in words.owners or (owner, name) in inherited

    for position, site in enumerate(call_sites):
        name, written = site["name"], site["owner"]
        if site["invoke_kind"] != SPECIAL or written is None or name not in names:
            continue
        if not runs(written, name):
            for owner in filter(lambda one: runs(one, name), dispatch.next_owners(site)):
                bound_owner.setdefault(position, owner)
