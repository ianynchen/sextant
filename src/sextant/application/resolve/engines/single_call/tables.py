"""Reads, once per run, the tables every call site's row reads."""

from itertools import chain
from typing import Any

from sextant.application.ports.catalogs import Catalog
from sextant.application.resolve.base.dispatch import dispatch_of
from sextant.application.resolve.base.effective_calls import (
    bound_positions,
    branched_positions,
    effective_call_sites,
    open_positions,
)
from sextant.application.resolve.base.run import Resolve
from sextant.application.resolve.engines.single_call.arguments import wrappers_of
from sextant.application.resolve.engines.single_call.catalog_words import (
    IDENTITY,
    LAMBDA_STEPS,
    address_separator_of,
    channel_via_forms,
    default_address_of,
    refuse_options_rung,
    validate_client_rows,
    validate_methods,
    validate_record_wrappers,
)
from sextant.application.resolve.engines.single_call.context import SingleCallRun
from sextant.application.resolve.engines.single_call.destination import (
    configured_addresses_of,
    identity_facts_of,
)
from sextant.application.resolve.shapes.call_facts import (
    CarrierRules,
    call_site_index,
    declared_parameters_of,
    field_facts,
    field_sources_of,
    supertype_reference_by_type,
    type_carriers_of,
)
from sextant.application.resolve.shapes.client_base_key import client_base_of
from sextant.application.resolve.shapes.rooting import catalog_symbols
from sextant.application.resolve.shapes.shape_fields import enum_symbols
from sextant.application.resolve.shapes.shape_rules import rules_of


def start_run(resolve: Resolve, catalog: Catalog) -> SingleCallRun:
    """The tables one run reads at every call site, each read once, after the refusals of a
    malformed catalog."""
    workspace = resolve.workspace
    matches = catalog.matches
    # A catalog may name ONE library under several names (§3.1): `JmsTemplate`
    # and the `JmsOperations` interface a codebase more often declares its field
    # as, or a type under its old package. A scalar stays valid and every shipped
    # catalog still writes one, so this is a widening rather than a migration.
    owners = catalog_symbols(matches["owner"], f"{catalog.source}: matches.owner")
    # A list, not a dict-by-name (Task 6): `arity` lets two rows share a
    # `name` — `send(topic, payload)` and `send(topic, key, payload)` — and a
    # dict keyed by name would let the second overwrite the first.
    # `matching_method` scans it per call site instead.
    methods = list(matches["methods"])
    validate_methods(methods, catalog)
    # Spec 2026-10-26 §3g item 2: the client's base, read by the one reader `fluent` reads it
    # through, and None for every catalog declaring no `client_base` — whose rows are then
    # exactly what they were.
    client_base = client_base_of(matches, catalog.source)
    refuse_options_rung(client_base, catalog)
    validate_client_rows(methods, client_base, catalog)
    # Read once per run, beside `validate_methods`, because it is checked
    # against the rows: a separator with no paired row, or a paired row with
    # no separator, is a file that cannot be honoured either way.
    address_separator = address_separator_of(matches, methods, catalog)
    methods = _hoisted_methods(methods, catalog)
    # 2I design §4, form 2: how this client type is CONFIGURED with the
    # address its address-less calls use. Catalog-level rather than per-row
    # because it describes the owner, not one of its methods.
    default_address = default_address_of(matches, catalog)
    # **Validated on the RAW key, read from the HOISTED table** (Task 8 step 2b, user
    # ruling 2026-10-16). The engine's own validator is a second line of defence that only
    # a hand-built catalog ever reaches — the loader refuses a malformed wrapper block on
    # hoist — so it keeps reading the declaration, and Task 10 retires the two together.
    validate_record_wrappers(list(matches.get("record_wrappers", [])), catalog)
    call_wrappers, record_wrapper_args = wrappers_of(catalog)
    carrier_rules = CarrierRules(
        rules=rules_of(catalog),
        enums=enum_symbols(workspace),
        type_carriers=type_carriers_of(catalog),
        call_wrappers=call_wrappers,
    )
    supertypes = supertype_reference_by_type(workspace)
    # Read once per run, the same `rules_of`/`enum_symbols` precedent (2F
    # design §4) — None for a catalog declaring no `field_sources` block, in
    # which case no address argument ever consults the field ladder.
    field_sources = field_facts(workspace, field_sources_of(catalog))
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
        identity_facts_of(workspace) if any(IDENTITY in row for row in methods) else None
    )

    # A list, not a set: the order call sites reach a shape decides the
    # order shape rows are written (NFR-1) — the same discipline
    # derive_endpoint_shapes keeps for its own `referenced` accumulator.
    referenced: list[str] = []
    configured_addresses = configured_addresses_of(
        owners, default_address, call_sites, by_caller, field_sources, supertypes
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
        for name in dict.fromkeys(str(method["name"]) for method in methods)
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
        owners=owners,
        methods=methods,
        client_base=client_base,
        address_separator=address_separator,
        default_address=default_address,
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


def _hoisted_methods(methods: list[dict[str, Any]], catalog: Catalog) -> list[dict[str, Any]]:
    """The catalog's `methods` rows with each declared symbol in the SCIP symbol form."""
    # `channel_via`'s declared `owner`s converted to the SCIP symbol form
    # once, at run start, rather than once per matched call site — the
    # `record_wrapper_args` precedent (`start_run`), and the same binding-seam
    # discipline `call_wrappers`/`record_wrappers` keep. A copied row, never
    # the catalog's own dict: `matches` is the loaded file, and a normalizing
    # pass must not rewrite it in place.
    methods = [
        {**row, "channel_via": channel_via_forms(row)} if "channel_via" in row else row
        for row in methods
    ]
    # 2I design §4, form 1: the identity rule's declared annotation converted
    # to the SCIP symbol form once, at run start — the `channel_via` treatment
    # above, and the same binding-seam discipline.
    methods = [
        {
            **row,
            IDENTITY: {
                **row[IDENTITY],
                # A LIST or a scalar (§3.1). `annotations` plural, so a consumer
                # still doing a single dict lookup fails rather than looking up a
                # tuple and finding nothing. This key is NOT one of F2 §3.1's
                # twenty-one — the design's list missed it, the same way it missed
                # `matches.steps[].owner` — and it is the one the javax/jakarta
                # SOAP gap needed: `spring-ws-template.yml` reads the operation
                # off `@XmlRootElement`, which moved packages, and a codebase on
                # the old spelling got a SOAP endpoint with no operation on it
                # (W11, `scripts/probes/w11_javax_jakarta.md` finding 3).
                "annotations": catalog_symbols(
                    row[IDENTITY]["annotation"],
                    f"{catalog.source}: {IDENTITY}.annotation",
                ),
            },
        }
        if IDENTITY in row
        else row
        for row in methods
    ]
    # `lambda_steps[].owner` converted to the SCIP symbol form once, at run start — the
    # `channel_via` treatment above and the same binding-seam discipline. A step comparing
    # a dotted FQN against a call site's slash-and-hash symbol would match NOTHING,
    # silently, which is what D02 §1's conversion rule exists against. Copied rows, never
    # the catalog's own dicts: `matches` is the loaded file.
    methods = [
        {
            **row,
            LAMBDA_STEPS: [
                {
                    **step,
                    "owners": catalog_symbols(
                        step["owner"],
                        f"{catalog.source}: {row['name']}.{LAMBDA_STEPS}[].owner",
                    ),
                }
                for step in row[LAMBDA_STEPS]
            ],
        }
        if LAMBDA_STEPS in row
        else row
        for row in methods
    ]
    return methods
