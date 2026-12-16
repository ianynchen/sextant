"""Builds the per-load fact views the engines read."""

import dataclasses
import json
from collections.abc import Iterator, Mapping, Sequence
from dataclasses import dataclass
from typing import Any, cast
from weakref import WeakKeyDictionary

from sextant.application.ports.catalogs import Catalog, CatalogError
from sextant.application.ports.workspace import Workspace
from sextant.application.resolve.base.dispatch import dispatch_of
from sextant.application.resolve.base.effective_calls import effective_call_sites, settled_owners
from sextant.application.resolve.base.value_index import object_of
from sextant.application.resolve.base.written_types import implementations
from sextant.application.resolve.shapes.rooting import catalog_symbol
from sextant.application.resolve.shapes.shape_rules import Rules
from sextant.domain.symbols import bare_descriptor, member_name, owner_of, parameter_types


def parameter_index(argument: dict[str, Any] | None) -> int | None:
    """The caller parameter one argument names, BARE (D00 §5's `parameter`
    kind) — or None for anything else.

    The one primitive behind every pass that resolves a value living in
    whatever called this method: `parse_binding`'s parse join asks whether an
    argument is a KNOWN index, `single_call`'s argument-type identity asks
    WHICH index it is, and both are this one read. Bare only, and that
    narrowness is the soundness rule rather than a limitation to widen: a
    value merged from a parameter and anything else reads `unresolved` (Phase
    2G checkpoint), so a conditional producer names no parameter here and
    resolves to nothing — which is the honest answer, since either branch
    could have produced it."""
    if argument is None or argument.get("kind") != PARAMETER_KIND:
        return None
    value = argument.get("value")
    return value if isinstance(value, int) else None


# D00 §5's argument kind naming a value the caller was handed. Spelled once
# here because two passes now compare against it.
PARAMETER_KIND = "parameter"


@dataclass(frozen=True)
class CarrierRules:
    """The catalog data `argument_descriptor` needs beyond the shared
    `Rules` (D02 §2h): which `instance` types are PTR-shaped carriers whose
    own declared supertype names the payload, and which constructor argument
    a `call_wrappers` type's real payload sits at. Every dotted name already
    converted — the same binding-seam discipline `Rules` itself keeps, so no
    rule below has to remember which notation it is holding."""

    rules: Rules
    enums: set[str]
    type_carriers: tuple[str, ...]
    call_wrappers: dict[str, int]


@dataclass(frozen=True)
class CallFacts:
    """The workspace facts `argument_descriptor` needs beyond the argument
    itself, scoped to the one call site whose arguments are being described:
    every declared type's own supertype reference (D00 §5a's PTR carrier,
    keyed by its bare descriptor — never the module-prefixed identity a
    symbol fact's own `symbol` column holds), and the call sites sharing this
    call's own caller — the pool the `call_wrappers` one-hop searches for a
    matching `<init>`. Never call sites from a different caller: `receiver`/
    `result` ids are meaningless across methods (D00 §5), so the search must
    not reach outside this caller's own sites.

    `referenced` is the same accumulator `wire_descriptor_of` already appends every
    object it meets to — threaded through here so a payload this pass roots
    is collected exactly like every other payload root, for the shape queue
    that expands it.
    """

    supertypes: dict[str, dict[str, Any]]
    caller_call_sites: list[dict[str, Any]]
    referenced: list[str]
    # The CALLER's own declared parameters, as D00 §5a type references in declaration
    # order (`OI-77`, W43's review). A payload handed straight through — `announce(OrderView
    # order)` calling `convertAndSend(dest, order)` — arrives as `{"kind": "parameter",
    # "value": 0}`, which names no type of its own; the type is stated in the caller's own
    # signature, and this is that signature. Empty where the caller is not a declaration
    # this module scanned, which is the same silence every other unread argument gives.
    caller_parameters: tuple[dict[str, Any], ...] = ()
    # Every method's own sites and parameters, keyed by FULL caller symbol — what an
    # argument LIFTED out of another method (a lambda body's capture) is read against,
    # through its own stamped `caller` (`sites_of`/`parameters_of`). Empty where the
    # builder lifts nothing, which is every engine but the chain walk and the fluent
    # consumer.
    sites_by_caller: Mapping[str, list[dict[str, Any]]] = dataclasses.field(default_factory=dict)
    parameters_by_caller: Mapping[str, tuple[dict[str, Any], ...]] = dataclasses.field(
        default_factory=dict
    )


@dataclass(frozen=True)
class FieldSources:
    """The catalog data the field ladder reads (2F design §4's `field_sources`
    block): which annotation carries a placeholder expression on a field or a
    constructor parameter, which annotation binds a whole type to a
    configuration prefix, which of THAT annotation's own arguments spells the
    prefix, and the accessor prefixes a property getter is written with. Every
    dotted type name already converted to the symbol grammar — the same
    binding-seam discipline `CarrierRules` keeps, so no rung has to remember
    which notation it is holding."""

    value_annotation: str
    properties_annotation: str
    prefix_from: str
    getter_prefixes: tuple[str, ...]


@dataclass(frozen=True)
class FieldFacts:
    """The workspace facts the field ladder joins through, read ONCE per
    engine run (the `rules_of`/`enum_symbols` precedent) rather than once
    per address argument — and the four that depend on no catalog once per
    load (`FieldDeclarations`):

    - `value_expressions` — the expression the `value_annotation` carries on
      one field (rung 1);
    - `written_from_parameter` — D00 §5's `field_write`: every write of a field
      straight from a parameter, as (the writing method, the parameter index) —
      the method `None` on a fact older than `written_by` (rung 2);
    - `constructor_parameters` — each type's constructors' own parameter
      lists, where a parameter's annotations live and nowhere else (Task 6
      checkpoint (3): the `annotations` view never carries them);
    - `prefixes` — the configuration prefix the `properties_annotation` binds
      a type to (rung 3);
    - `declared_fields` — each type's own field names, what a getter relaxed-
      binds against so the expression carries the property's DECLARED
      spelling rather than the accessor's;
    - `declared_parameters` — every declared constructor's and method's own
      parameter list, keyed by the FULL symbol (unlike every other key here),
      because that is what a call site's `caller` holds: rung 2's terminal
      read, reached directly by an address argument that is the enclosing
      declaration's own parameter rather than a field written from one.

    Every key is a BARE descriptor (Task 6 checkpoint (2)'s join note): a
    `field` argument's own `symbol` and a `field_write`'s own `field` carry no
    module coordinates, while a symbol fact and an annotation `target` do, and
    only the descriptor is ever compared (D00 §5a)."""

    sources: FieldSources
    value_expressions: dict[str, str]
    written_from_parameter: dict[str, list[tuple[str | None, int]]]
    constructor_parameters: dict[str, list[list[dict[str, Any]]]]
    prefixes: dict[str, str]
    declared_fields: dict[str, list[str]]
    declared_parameters: dict[str, list[dict[str, Any]]]


# The annotation argument a single-valued annotation's own value arrives
# under (D00 §5's annotation `args` map). Not a framework name and not a
# catalog concern: it is the fact grammar's own spelling for "the argument
# written without naming it", which is how every `@Value("${…}")`-shaped
# expression reaches the facts.
ANNOTATION_VALUE_ARG = "value"


@dataclass(frozen=True)
class FieldDeclarations:
    """The four `FieldFacts` maps that depend on no catalog — `written_from_parameter`,
    `constructor_parameters`, `declared_parameters`, `declared_fields`, each as
    `FieldFacts` documents it — folded once per load (`Workspace.once`) and shared by
    every `FieldFacts` built after: read, never written into. The two maps that read
    the catalog's own annotation names stay with `field_facts`."""

    written_from_parameter: dict[str, list[tuple[str | None, int]]]
    constructor_parameters: dict[str, list[list[dict[str, Any]]]]
    declared_parameters: dict[str, list[dict[str, Any]]]
    declared_fields: dict[str, list[str]]


def field_declarations(workspace: Workspace) -> FieldDeclarations:
    """`FieldDeclarations` over `field_writes`, `constructor_declarations`,
    `method_declarations` and `fields` — the builder `Workspace.once` keys on."""
    written_from_parameter: dict[str, list[tuple[str | None, int]]] = {}
    for row in workspace.query("field_writes"):
        # **A write from a CONSTANT carries no parameter** (`OI-138` cause 2), and this rung
        # is about parameters alone: it joins a `field`-kind argument back to the constructor
        # position it was assigned from. A constant write is answered by the value walk
        # instead, off the same fact's `value`, so skipping it here loses nothing — and
        # reading it as an int raised `invalid literal for int(): 'None'` on the whole
        # resolve, which is how this line came to be guarded.
        if row["from_parameter"] is None:
            continue
        # Every write, in the query's own (field, from_parameter) order, WITH its writer:
        # rung 2 reads only the ones a constructor made (`_constructor_expression`), and
        # a deterministic first among those is its pick.
        writer = row.get("written_by")
        written_from_parameter.setdefault(str(row["field"]), []).append(
            (None if writer is None else str(writer), int(str(row["from_parameter"])))
        )
    constructor_parameters: dict[str, list[list[dict[str, Any]]]] = {}
    declared_parameters: dict[str, list[dict[str, Any]]] = {}
    for row in workspace.query("constructor_declarations"):
        enclosing = row["enclosing"]
        if enclosing is None:
            continue
        signature = json.loads(str(row["signature"] or "{}")) or {}
        parameters = list(signature.get("parameters") or [])
        constructor_parameters.setdefault(bare_descriptor(str(enclosing)), []).append(parameters)
        declared_parameters[str(row["symbol"])] = parameters
    # Methods as well as constructors: a template configured from a
    # `@Value`-annotated SETTER parameter is the same declaration shape as one
    # configured from a constructor parameter, and which construct holds it is
    # the framework's convention rather than a fact about the expression.
    for row in workspace.query("method_declarations"):
        signature = cast(dict[str, Any], row["signature"] or {})
        declared_parameters[str(row["symbol"])] = list(signature.get("parameters") or [])
    declared_fields: dict[str, list[str]] = {}
    for row in workspace.query("fields"):
        descriptor = bare_descriptor(str(row["symbol"]))
        owner = owner_of(descriptor)
        if owner is None:
            continue
        declared_fields.setdefault(owner, []).append(member_name(descriptor))
    return FieldDeclarations(
        written_from_parameter=written_from_parameter,
        constructor_parameters=constructor_parameters,
        declared_parameters=declared_parameters,
        declared_fields=declared_fields,
    )


def field_facts(workspace: Workspace, catalog: Catalog) -> FieldFacts | None:
    """The field ladder's own facts for one catalog, or None where the
    catalog declares no `field_sources` block at all — the gate: a catalog
    that never names which annotations carry configuration never consults the
    ladder, and every row it derives is exactly what it was before 2F.

    Absence is the ONLY gate (fix round 1): a `field_sources: {}` that is
    present but empty is a block that declares nothing it must declare, and it
    is refused below exactly as any other malformed one is. `if not declared`
    would have read the two as the same thing and turned a broken file into a
    silent no-op — which is the one outcome `ports/catalogs.py`'s own
    discipline exists to prevent."""
    declared = catalog.matches.get("field_sources")
    if declared is None:
        return None
    sources = _field_sources(declared, catalog)
    value_expressions: dict[str, str] = {}
    prefixes: dict[str, str] = {}
    for row in workspace.query("annotations"):
        annotation = str(row["annotation"])
        if annotation not in (sources.value_annotation, sources.properties_annotation):
            continue
        args = json.loads(str(row["args"] or "{}"))
        key = (
            ANNOTATION_VALUE_ARG if annotation == sources.value_annotation else sources.prefix_from
        )
        value = args.get(key)
        if not isinstance(value, str):
            continue
        target = bare_descriptor(str(row["target"]))
        if annotation == sources.value_annotation:
            value_expressions.setdefault(target, value)
        else:
            prefixes.setdefault(target, value)
    declarations = workspace.once(field_declarations)
    return FieldFacts(
        sources=sources,
        value_expressions=value_expressions,
        written_from_parameter=declarations.written_from_parameter,
        constructor_parameters=declarations.constructor_parameters,
        prefixes=prefixes,
        declared_fields=declarations.declared_fields,
        declared_parameters=declarations.declared_parameters,
    )


def sites_of(argument: Mapping[str, Any], reads: CallFacts) -> list[dict[str, Any]]:
    """The call sites of the method an argument's `source` value id belongs to.

    A value id means something only inside the method that numbered it (D00 §5), and a
    capture lifted out of a lambda body arrives in a chain whose own sites are the
    ENCLOSING method's: searched there, the id names a different call and fabricates its
    owner. `own_method` stamps `caller` on every lifted argument, and it keys
    `sites_by_caller` the same way (the full symbol). An argument carrying no `caller`
    was never lifted — `single_call` reads the site's own arguments in the site's own
    facts — so those facts' own sites are its method's."""
    caller = argument.get("caller")
    if caller is None:
        return reads.caller_call_sites
    return reads.sites_by_caller.get(str(caller), [])


def parameters_of(argument: Mapping[str, Any], reads: CallFacts) -> tuple[dict[str, Any], ...]:
    """The declared parameters of the method an argument's `parameter` index belongs
    to — `sites_of`'s companion, for the same reason and with the same fallback."""
    caller = argument.get("caller")
    if caller is None:
        return reads.caller_parameters
    return reads.parameters_by_caller.get(str(caller), ())


def declared_parameters_of(workspace: Workspace) -> dict[str, tuple[dict[str, Any], ...]]:
    """Every declared method's and constructor's own parameter type references, keyed by
    FULL symbol (`OI-77`).

    The same two queries `field_facts` reads for its own `declared_parameters`, split out
    because they are needed by a catalog that declares no `field_sources` block at all —
    which `field_facts` returns `None` for, and which is most of them. Read through
    `Workspace.once` — the fold over 22,059 method rows ran 31 times on `mall-admin` — so
    the map is read and never written into. An implemented symbol's are its
    implementation's (ruling R29).
    """
    found: dict[str, tuple[dict[str, Any], ...]] = {}
    for row in implementations(workspace.query("constructor_declarations")):
        signature = json.loads(str(row["signature"] or "{}")) or {}
        found[str(row["symbol"])] = tuple(signature.get("parameters") or [])
    # `signature` arrives decoded on this query (`_DECODED_COLUMNS`), text on the one above.
    for row in implementations(workspace.query("method_declarations")):
        signature = cast(dict[str, Any], row["signature"] or {})
        found[str(row["symbol"])] = tuple(signature.get("parameters") or [])
    return found


def _field_sources(declared: Any, catalog: Catalog) -> FieldSources:
    """Refuses a malformed `field_sources` block at run start, the
    `validate_methods`/`validate_steps` discipline (`ports/catalogs.py`: an
    unchecked value does not stay in the file) — a block naming no annotation,
    or naming one as something other than a dotted type, would make the whole
    ladder a silent no-op, which is indistinguishable from the gate above."""
    valid = (
        isinstance(declared, dict)
        and isinstance(declared.get("value_annotation"), str)
        and isinstance(declared.get("properties_annotation"), str)
        and isinstance(declared.get("prefix_from"), str)
        and isinstance(declared.get("getter_prefixes", []), list)
        and all(isinstance(prefix, str) for prefix in declared.get("getter_prefixes", []))
    )
    if not valid:
        raise CatalogError(
            f"loading catalog {catalog.source}: `field_sources` must be "
            f"`{{value_annotation, properties_annotation, prefix_from, "
            f"getter_prefixes?}}` with dotted type names and string keys, got {declared!r}"
        )
    return FieldSources(
        value_annotation=catalog_symbol(declared["value_annotation"]),
        properties_annotation=catalog_symbol(declared["properties_annotation"]),
        prefix_from=str(declared["prefix_from"]),
        getter_prefixes=tuple(declared.get("getter_prefixes", [])),
    )


@dataclass(frozen=True)
class CallSiteIndex:
    """`call_sites` indexed the ways the call-reading engines look it up, built once
    per load (`Workspace.once`) rather than once per catalog: `single_call` ran the
    same two folds over 24,815 rows for each of its 25 catalogs on `mall-admin`.

    Every list keeps the query's own order (caller, then ordinal — NFR-1's row order
    is read from it), and every value is shared by every catalog: read, never
    written into.

    - `by_caller` — each calling method's own sites, the pool `CallFacts.
      caller_call_sites` searches;
    - `bare_callers` — each bare descriptor's FULL caller symbols, for following a
      `lambda` argument into the synthetic method it names (`OI-74`);
    - `positions_by_owner` — the positions in `call_sites` of every site on one
      owner type, so a catalog reads the sites of the owners it declares instead of
      testing every site against them."""

    by_caller: dict[str, list[dict[str, Any]]]
    bare_callers: dict[str, set[str]]
    positions_by_owner: dict[str, list[int]]


def call_site_index(workspace: Workspace) -> CallSiteIndex:
    """`CallSiteIndex` over `call_sites` — the builder `Workspace.once` keys on."""
    return _indexed(effective_call_sites(workspace))


# The post-binding index, per workspace for one load: tied to the call-site list and to the
# bound owners it was built from (`settled_owners` returns one object per load), as that map
# is. Not a `Workspace.once` fold: it reads `bound_receivers`, which a fold may not.
_BOUND_INDEX: "WeakKeyDictionary[Workspace, tuple[object, object, CallSiteIndex]]" = (
    WeakKeyDictionary()
)


def bound_call_site_index(workspace: Workspace) -> CallSiteIndex:
    """`call_site_index` read AFTER receiver binding: a call whose facts name no owner and
    whose binding settled on one (`effective_calls.settled_owners`) is indexed as a call on
    that owner. A chain's root is such a call where its receiver is another file's variable
    (`@bp.route(...)` over `from app.base import bp`): the owner is the resolver's (spec
    2026-11-06 §3b), so a reader of roots asks here, never before the binding has settled."""
    sites = effective_call_sites(workspace)
    bound = settled_owners(workspace)
    if not bound:
        # Nothing bound (every JVM load): the shared build-once fold, which the pipeline test
        # counts, is the answer.
        return workspace.once(call_site_index)
    held = _BOUND_INDEX.get(workspace)
    if held is not None and held[0] is sites and held[1] is bound:
        return held[2]
    owned = list(sites)
    for position, owner in bound.items():
        owned[position] = {**sites[position], "owner": owner}
    index = _indexed(owned)
    _BOUND_INDEX[workspace] = (sites, bound, index)
    return index


def _indexed(sites: Sequence[dict[str, Any]]) -> CallSiteIndex:
    by_caller: dict[str, list[dict[str, Any]]] = {}
    bare_callers: dict[str, set[str]] = {}
    positions_by_owner: dict[str, list[int]] = {}
    for position, site in enumerate(sites):
        caller = str(site["caller"])
        by_caller.setdefault(caller, []).append(site)
        bare_callers.setdefault(bare_descriptor(caller), set()).add(caller)
        positions_by_owner.setdefault(str(site["owner"]), []).append(position)
    return CallSiteIndex(by_caller, bare_callers, positions_by_owner)


def declared_call_sites(
    workspace: Workspace, entries: Sequence[Mapping[str, Any]]
) -> Iterator[tuple[dict[str, Any], Mapping[str, Any]]]:
    """Each call site of each catalog entry `{owner, method, descriptor}`, as `(site, entry)`:
    a call to that method by name and parameter types (GUIDELINES §8.1: a method is its name
    and parameter types, never its arity), made on the declared owner or through a type that
    inherits the method from it (`Dispatch.heirs`, JVMS 5.4.3.3). One rule for every pass that
    reads a declared call wherever it is made; read through the shared index, so each owner
    costs one lookup."""
    index = workspace.once(call_site_index)
    dispatch = workspace.once(dispatch_of)
    sites = effective_call_sites(workspace)
    for entry in entries:
        owner, method = str(entry["owner"]), str(entry["method"])
        declared = parameter_types(str(entry["descriptor"]))
        for called in (owner, *dispatch.heirs(owner, method)):
            for position in index.positions_by_owner.get(called, ()):
                site = sites[position]
                recorded = site.get("descriptor")
                if (
                    site["name"] == method
                    and recorded is not None
                    and parameter_types(str(recorded)) == declared
                ):
                    yield site, entry


def supertype_reference_by_type(workspace: Workspace) -> dict[str, dict[str, Any]]:
    """Every declared type's own generic supertype reference (D00 §5a's PTR
    carrier), keyed by the type's bare descriptor — the form an `instance`
    argument's own `symbol` carries, never the module-prefixed identity a
    symbol fact's own `symbol` column holds (the same stripping
    `enum_symbols` applies to its own rows, for the same reason: a symbol is
    module coordinates then a descriptor, D00 §5a, and only the descriptor is
    ever compared)."""
    return {
        bare_descriptor(str(row["symbol"])): json.loads(str(row["supertype"]))
        for row in workspace.query("supertypes")
    }


def linked_constructor(
    owner_symbol: str,
    source: int | None,
    workspace_types: CallFacts,
    name: str = "<init>",
    arity: int | None = None,
    descriptor: str | None = None,
    argument: Mapping[str, Any] | None = None,
) -> dict[str, Any] | None:
    """D02 §2h's join: the call site — an `<init>` by default, or (Task 7's
    `channel_via`) any other named method — within this same caller, whose
    own produced value is the argument's `source`. An `<init>` has no
    `result` (D00 §5: "result is null for a void one"), so its own
    `receiver` — the constructed value's id — carries the join instead;
    every other named method's own `result` id is that produced value's id.
    Never a search by proximity: the id is what keeps two calls in one
    method apart. `arity`, when the form names one, is the linked call's
    argument count — the one thing that tells a one-string constructor from
    its four-string overload once owner and name agree. `descriptor`, when
    the form names one, is the linked call's whole JVM descriptor (spec
    2026-09-21 §5): what tells `ContainerProperties(String...)` from
    `(Pattern)`, two one-argument constructors arity cannot separate.

    Without `argument`, `source` is looked up among `caller_call_sites` alone, which is
    right only for an argument never lifted out of a lambda body; a lifted one is passed as
    `argument`, so its own method's sites are searched (`sites_of`)."""
    if source is None:
        return None
    # `argument`, where the caller has one, names the method the `source` id belongs to.
    pool = (
        workspace_types.caller_call_sites
        if argument is None
        else sites_of(argument, workspace_types)
    )
    return next(
        (
            site
            for site in pool
            if site.get("name") == name
            and site.get("owner") == owner_symbol
            and object_of(site) == source
            and (arity is None or len(site.get("arguments") or []) == arity)
            and (descriptor is None or site.get("descriptor") == descriptor)
        ),
        None,
    )
