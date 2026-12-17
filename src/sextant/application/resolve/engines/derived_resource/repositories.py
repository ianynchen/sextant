"""Reads which repositories the module declares, which of them the configured strategy exposes,
and what each serves."""

import json
from collections.abc import Callable
from dataclasses import dataclass
from functools import partial
from typing import Any

from sextant.application.ports.catalogs import Catalog
from sextant.application.ports.workspace import Workspace
from sextant.application.resolve.base.dispatch import JAVA_OBJECT, Selector, selector_of
from sextant.application.resolve.engines.derived_resource.catalog_words import (
    DEFAULT_STRATEGY,
)
from sextant.application.resolve.rules.agreed_config import agreed_value_of, config_values
from sextant.application.resolve.shapes.rooting import catalog_symbols
from sextant.domain.pluralize import pluralize
from sextant.domain.symbols import (
    bare_descriptor,
    member_name,
    method_name,
    owner_of,
    simple_name,
    type_descriptor,
)

# The type variables a CRUD method of the catalog is written with (`catalog_words.CRUD_METHOD`).
_TYPE_VARIABLES = ("T", "ID")


@dataclass(frozen=True)
class Repository:
    """One interface this module's facts show to BE a Spring Data repository,
    with everything the route table needs already read off it."""

    symbol: str
    # The collection path segment: `path=` when the annotation gave one, else
    # the pluralized uncapitalized entity simple name.
    collection: str
    # The entries of the catalog's route table that it serves.
    routes: list[dict[str, Any]]
    # `{search path: query method symbol}`, one per exported query method.
    queries: dict[str, str]


def exposed_repositories(workspace: Workspace, catalog: Catalog) -> list[Repository]:
    """Every interface the module declares that the configured detection
    strategy exposes, in symbol order (NFR-1).

    Returns nothing at all — never a partial guess — when the strategy cannot
    be read as one answer: a value the catalog does not enumerate (a typo, or a
    setting a later framework version added), or one that DIFFERS between
    environments. Which repositories are exposed is the precondition of every
    row below it, and an unanswered precondition produces no rows (GUIDELINES
    §8). COVERAGE carries the row so the silence is documented.
    """
    flags = _strategy(workspace, catalog)
    if flags is None:
        return []
    matches = catalog.matches
    contracts = {
        type_descriptor(fqn): frozenset(str(method) for method in crud)
        for fqn, crud in dict(matches["repositories"]).items()
    }
    # LISTS or scalars (§3.1). Plural names, so a consumer left doing a single
    # dict lookup fails loudly rather than looking up a tuple and finding nothing.
    no_repository_beans = catalog_symbols(
        matches["no_repository_bean"], f"{catalog.source}: no_repository_bean"
    )
    resource_annotations = catalog_symbols(
        matches["resource_annotation"], f"{catalog.source}: resource_annotation"
    )
    member_annotations = catalog_symbols(
        matches["member_annotation"], f"{catalog.source}: member_annotation"
    )
    path_attribute = str(matches["path_attribute"])
    exported_attribute = str(matches["exported_attribute"])
    crud_methods = {str(name) for name in matches["crud_methods"]}

    declarations = _interface_declarations(workspace)
    annotations = _annotations(workspace)
    methods = _methods(workspace, annotations, member_annotations)
    fragments = frozenset(
        descriptor
        for descriptor in declarations
        if not any(name in annotations.get(descriptor, {}) for name in no_repository_beans)
    )
    inherited = partial(_inherited_methods, declarations, contracts, methods)

    repositories: list[Repository] = []
    for descriptor, declaration in sorted(declarations.items()):
        if any(name in annotations.get(descriptor, {}) for name in no_repository_beans):
            # A base repository is a template, never a bean of its own.
            continue
        if "public_only" in flags and declaration.visibility != "public":
            continue
        declared = _first_declared(annotations.get(descriptor, {}), resource_annotations)
        if "annotated_only" in flags and declared is None:
            continue
        if (
            "honors_exported" in flags
            and declared is not None
            and declared.get(exported_attribute) is False
        ):
            continue
        licensed, arguments = _reach(descriptor, declarations, contracts)
        if not arguments:
            continue
        types = {
            variable: argument
            for variable, argument in zip(_TYPE_VARIABLES, arguments, strict=False)
            if owner_of(argument)
        }
        collection = _collection(declared, path_attribute, types.get("T"))
        if collection is None:
            # No readable entity type and no `path=` — nothing names the
            # resource, and composing a path from the REPOSITORY's own name
            # would be a spelling the framework never serves.
            continue
        repositories.append(
            Repository(
                symbol=declaration.symbol,
                collection=collection,
                routes=[
                    route
                    for route in matches["routes"]
                    if _serves(
                        [str(method) for method in route["needs"]],
                        licensed,
                        descriptor,
                        inherited,
                        types,
                        exported_attribute,
                    )
                ],
                queries=_queries(
                    inherited(descriptor, fragments),
                    crud_methods,
                    path_attribute,
                    exported_attribute,
                ),
            )
        )
    return repositories


def _collection(
    declared: dict[str, Any] | None, path_attribute: str, entity: str | None
) -> str | None:
    """`path=` when the annotation gave one, else the entity's own name as the
    framework derives it: uncapitalize the first character of the simple name,
    then pluralize (CP-2, live — `OrderItem` serves `/orderItems`, never a
    kebab- or snake-cased spelling)."""
    if declared is not None:
        overridden = declared.get(path_attribute)
        if isinstance(overridden, str) and overridden:
            return overridden
    if entity is None:
        return None
    name = simple_name(entity)
    if not name.isidentifier():
        # A NESTED entity type, whose simple name still carries the enclosing
        # type and the marker between them. What the framework serves for one
        # was not probed, and composing a path segment from a name no probe
        # covered would publish a URL that may not exist — so this derives
        # nothing and COVERAGE carries the boundary.
        #
        # **The test is `str.isidentifier()`, and it is NARROWER than "nested"
        # (`A-Mi3`).** A language whose identifiers admit `$` — the marker this
        # check reads as nesting — can declare a TOP-LEVEL type named
        # `Order$Item`, which fails the check and derives nothing though it is
        # not nested at all. That is the under-report direction and is why it
        # stands: the alternative — splitting on the marker and guessing which
        # half is the entity — publishes a URL for a type the framework may name
        # differently. It becomes WRONG the day a caller needs a route for such
        # a type, and the fix is the one `A-Mi20`/`A-Mi21` need too: the
        # extractor recording nesting as a FACT rather than leaving it to be
        # inferred from a name.
        return None
    return pluralize(name[:1].lower() + name[1:])


def _reach(
    descriptor: str,
    declarations: "dict[str, _Declaration]",
    contracts: dict[str, frozenset[str]],
    seen: frozenset[str] = frozenset(),
) -> tuple[frozenset[str], tuple[str, ...]]:
    """The CRUD methods of the contracts `descriptor` reaches, and the type
    arguments it gives the contract: the entity and its identifier. An argument
    nothing binds is no type's symbol: a type variable's bare name, or empty.

    A repository may extend more than one contract (`CrudRepository` AND
    `PagingAndSortingRepository` is the ordinary shape), so methods are
    UNIONED across every path; the arguments kept are the first path's in
    declaration order that has any, which is deterministic (NFR-1).

    `seen` guards the walk rather than trusting the source language: no
    language this reads facts from permits a cyclic interface hierarchy, but
    these are FACTS, and a fact stream that disagreed with its own language
    would hang this walk rather than report it.
    """
    declaration = declarations.get(descriptor)
    if declaration is None or descriptor in seen:
        return frozenset(), ()
    licensed: frozenset[str] = frozenset()
    arguments: tuple[str, ...] = ()
    for parent in declaration.interfaces:
        written = declaration.generic.get(parent, ())
        if parent in contracts:
            licensed |= contracts[parent]
            passed = written
        else:
            reached, above = _reach(parent, declarations, contracts, seen | {descriptor})
            if not above and not reached:
                continue
            licensed |= reached
            bound = dict(zip(declarations[parent].parameters, written, strict=False))
            passed = tuple(one if owner_of(one) else bound.get(one, "") for one in above)
        arguments = arguments or passed
    return licensed, arguments


def _selector(method: str, types: dict[str, str]) -> Selector:
    """A CRUD method of the catalog with `types` in place of its type variable. A variable
    `types` does not name is what it is in the contract's own descriptor."""
    name, _, parameter = method.rstrip(")").partition("(")
    if not parameter:
        return name, ()
    erased = JAVA_OBJECT if parameter in _TYPE_VARIABLES else type_descriptor(parameter)
    return name, (types.get(parameter, erased),)


def _serves(
    needs: list[str],
    licensed: frozenset[str],
    descriptor: str,
    inherited: "Callable[[str], list[_Method]]",
    types: dict[str, str],
    exported_attribute: str,
) -> bool:
    """Whether a repository serves a route that needs one of the CRUD methods `needs`.

    It needs a contract that has one of them, and the ONE Spring picks must be exported.
    `DefaultCrudMethods` looks them up in a fixed order on the repository interface, first
    with the entity's and the identifier's own types, then with the variables erased, and
    takes the first that exists (`javap -p -c`, spring-data-commons 3.2.5; each rule here was
    compared with what Spring answers for compiled repositories, OI-613). So
    `@RestResource(exported = false) void deleteById(Long id)` removes the DELETE, unless the
    repository also writes `delete(Order)`, which is picked before it.

    The annotation is the picked method's own, else the nearest one of a method it overrides
    (`AnnotationUtils.findAnnotation`), never one of an interface beside it. A contract's own
    methods have none. The detection strategy has no say in it: it chooses repositories."""
    if licensed.isdisjoint(needs):
        return False
    written: dict[Selector, str] = {}
    for method in inherited(descriptor):
        written.setdefault(method.selector, method.owner)
    # In the contract a method exists with its variables erased, in this module as written.
    picked, erased = next(
        (selector, erased)
        for known in (types, {})
        for need in needs
        for selector, erased in [(_selector(need, known), _selector(need, {}))]
        if selector in written or (need in licensed and selector == erased)
    )
    line = inherited(written[picked]) if picked in written else []
    for method in line:
        if method.selector in (picked, erased) and method.declared is not None:
            return method.declared.get(exported_attribute) is not False
    return True


def _inherited_methods(
    declarations: "dict[str, _Declaration]",
    contracts: dict[str, frozenset[str]],
    methods: "dict[str, list[_Method]]",
    descriptor: str,
    fragments: frozenset[str] = frozenset(),
) -> "list[_Method]":
    """Every method of a repository interface: its own, then those it inherits
    from a module-local superinterface that is not one of `fragments`. Each
    interface comes before every interface above it, so an override comes before
    the declaration it overrides, also where two bases share a base of their own.

    Spring looks a CRUD method up on the whole interface, so `_serves` names no
    fragments. The rest of this text is about the QUERY-method candidates, where
    only a REPOSITORY BASE is crossed, never a custom fragment.

    **This used to be `methods.get(symbol, [])`: the ones it DECLARES**
    (`A-M13`). JLS 9.2/9.4.1 says an interface inherits its superinterfaces'
    methods, so `interface OrderRepository extends BaseRepo<Order, Long> {}`
    exposed no search routes at all while the framework served every one of
    `BaseRepo`'s — silently, with no COVERAGE row and no wrong row to notice.

    **The enumeration is MEASURED, and so is the filter beside it — the second
    half only since the round-1 review's CRITICAL 2.**
    `RepositoryInformationSupport.calculateQueryMethods` is
    `getRepositoryInterface().getMethods()` mapped through
    `ClassUtils.getMostSpecificMethod` and then filtered (CP-13 Q1) —
    `getMethods()`, which returns inherited interface methods, never
    `getDeclaredMethods()`. The `A-M13` fix read that and stopped, and the
    filter Q1 recorded BY NAME is what it walked past: `isCustomMethod` is
    `RepositoryComposition.getMethod(m) != null` (Q6), so a method the custom
    FRAGMENT composition resolves is not a query method at all; and the
    fragments are the repository interface's own `getInterfaceNames()` filtered
    to those NOT carrying `@NoRepositoryBean` (Q7,
    `FragmentMetadata.getFragmentInterfaces`/`isCandidate`). Identical bytecode
    at spring-data-commons 3.2.5 and 4.1.1.

    So the annotation is the whole of what tells a shared base from a fragment,
    and this walk crosses only the annotated ones. Without that,
    `interface OrderRepository extends CrudRepository<Order, Long>,
    OrderRepositoryCustom` published `GET /orders/search/searchByFullText` — a
    route Spring Data REST does not serve, on a method whose body lives in a
    hand-written `…Impl`.

    **The unannotated base is an under-report and a deliberate one.** A
    module-local base extending a contract WITHOUT `@NoRepositoryBean` is a
    fragment interface by Q7's rule, so its methods reach no `/search/` route;
    it is also a repository bean of its own, which this engine derives
    separately when its entity type is readable. Stated in `docs/COVERAGE.md`.

    **What keeps CRUD from becoming search routes is `_queries`' own
    `crud_methods` filter**, and that is measured too: `isBaseClassMethod`
    resolves through `RepositoryComposition.findMethod` into
    `MethodLookups$RepositoryAwareMethodLookup`, which compares a method's
    name, parameter count AND parameter types (`javap -p -c`,
    spring-data-commons 3.2.5, CP-13 Q2). Our filter compares the name only,
    which is `A-M14` and is left open with a COVERAGE row.

    The `contracts` skip below is a second guard on the same fabrication and
    is INERT today rather than load-bearing: every contract this catalog names
    lives in a jar, so it has no `_Declaration` here and the walk ends at it
    regardless. It is stated because it stops being inert the day a module
    declares an interface whose bare descriptor collides with a contract's, and
    because an inert guard whose reason is unwritten is one somebody deletes.

    `seen` guards the walk for `_reach`'s own reason: these are FACTS, and a
    fact stream that disagreed with its language about cycles must not hang.
    """
    seen: set[str] = set()
    bases_first: list[str] = []

    def visit(interface: str) -> None:
        declaration = declarations.get(interface)
        if declaration is None or interface in seen:
            return
        seen.add(interface)
        for parent in reversed(declaration.interfaces):
            if parent in contracts:
                continue
            if parent in fragments:
                # A FRAGMENT, not a base (CP-13 Q7). Its methods are custom methods
                # and the framework serves no `/search/` route for any of them.
                continue
            visit(parent)
        bases_first.append(interface)

    visit(descriptor)
    return [method for one in reversed(bases_first) for method in methods.get(one, [])]


def _queries(
    exposed_methods: "list[_Method]",
    crud_methods: set[str],
    path_attribute: str,
    exported_attribute: str,
) -> dict[str, str]:
    """`{search path segment: the method's own symbol}` for every query method
    the repository exposes.

    A declared method is a query method only when it is not one of the CRUD
    interfaces' own method names — an override of `findAll(Pageable)` gets no
    search route (CP-2, observed 404) — and `@RestResource` renames it or
    removes it, under every detection strategy (`RepositoryMethodResourceMapping`,
    `javap -p -c`, spring-data-rest-core 4.2.5).
    Overloads of one name collapse to the one route the framework serves.
    `_methods` has already dropped the `static` ones, which are not query
    methods at all.

    **An override and the base method it overrides are one method**, which is
    what `getMethods()` gives: the override, with its own member annotation or,
    where it has none, the base method's (`AnnotationUtils.findAnnotation`,
    `javap -p -c`, spring-data-rest-core 4.2.5 and 5.0.1). The two are compared
    by name and whole descriptor (D00 §5a's `sig_`): an overload is another
    method, and an override with another descriptor has a bridge beside it with
    the base method's own. Such an override does not take the base method's
    annotation here, and one of a sibling base can be taken for it (OI-614).

    **A method with a body is not a query method** (OI-612): Spring Data's
    `isQueryMethodCandidate` refuses a method where `isDefault()` or
    `isBridge()` is true (`javap -p -c`, spring-data-commons 2.7.18, 3.2.5 and
    4.1.0), and `getMethods()` gives no private one.
    """
    declared_of: dict[str, dict[str, Any]] = {}
    for method in exposed_methods:
        if method.declared is not None:
            declared_of.setdefault(member_name(bare_descriptor(method.symbol)), method.declared)
    exposed: dict[str, str] = {}
    seen: set[str] = set()
    for method in exposed_methods:
        name, _ = method.selector
        member = member_name(bare_descriptor(method.symbol))
        if member in seen:
            continue
        seen.add(member)
        if not method.abstract or name in crud_methods:
            continue
        declared = declared_of.get(member)
        if declared is not None:
            if declared.get(exported_attribute) is False:
                continue
            overridden = declared.get(path_attribute)
            if isinstance(overridden, str) and overridden:
                exposed.setdefault(overridden, method.symbol)
                continue
        exposed.setdefault(name, method.symbol)
    return exposed


# --- configuration --------------------------------------------------------


def _strategy(workspace: Workspace, catalog: Catalog) -> frozenset[str] | None:
    """The configured detection strategy's own flags, or None when
    configuration did not name one answer.

    Boot binds a property to an enum with relaxed casing, so the value is
    lower-cased before it is looked up; anything the catalog does not enumerate
    is None rather than a default, because a value this engine cannot
    interpret is exactly the case where guessing "probably the default" would
    publish a route set the module does not serve.
    """
    declared = catalog.matches["detection_strategy"]
    strategies = dict(declared["strategies"])
    key = str(declared["key"])
    config = config_values(workspace)
    # Absent and disagreeing are different answers here, unlike everywhere
    # `agreed_value_of` alone is enough: a key no environment declares IS the
    # framework's default, while a key whose value differs between
    # environments means the module exposes different repositories in
    # different environments — which no single route set can state.
    configured = DEFAULT_STRATEGY if key not in config else agreed_value_of(config, key)
    if configured is None:
        return None
    flags = strategies.get(configured.strip().lower())
    return None if flags is None else frozenset(str(flag) for flag in flags)


# --- the facts ------------------------------------------------------------


@dataclass(frozen=True)
class _Declaration:
    """One declared interface, as the three things this style asks of it."""

    symbol: str
    visibility: str
    # Superinterfaces as BARE descriptors, in declaration order.
    interfaces: tuple[str, ...]
    # `{bare superinterface descriptor: the symbols of its type arguments}` —
    # capability 9.14 records only the parameterized ones, so a non-generic
    # superinterface is simply absent here. A type variable's symbol is its name.
    generic: dict[str, tuple[str, ...]]
    # The names of its own type parameters, in order.
    parameters: tuple[str, ...]


@dataclass(frozen=True)
class _Method:
    """One method an interface of this module writes."""

    symbol: str
    # The interface, bare.
    owner: str
    # Its name and its erased parameter types.
    selector: Selector
    abstract: bool
    # The arguments of its own `@RestResource`, or None where it has none.
    declared: dict[str, Any] | None


def _first_declared(on_target: dict[str, Any], names: tuple[str, ...]) -> dict[str, Any] | None:
    """The arguments of the first of `names` present on this target, or None.

    First rather than merged: a list of names is one annotation under several
    spellings (§3.1), so at most one is ever written on a given declaration, and
    merging two would invent a declaration nobody made.
    """
    for name in names:
        declared = on_target.get(name)
        if declared is not None:
            return dict(declared)
    return None


def _interface_declarations(workspace: Workspace) -> dict[str, _Declaration]:
    """Every interface this module declares, keyed by its BARE descriptor —
    which is the coordinate space `interfaces` entries and `generic_interfaces`
    symbols must be compared in: a symbol fact's own `symbol` is
    module-prefixed, its `interfaces` entries are module-prefixed too, and a
    generic reference's symbols are bare (D00 §5a). Stripping both sides once,
    here, is what keeps the closure walk from comparing two notations."""
    declarations: dict[str, _Declaration] = {}
    for row in workspace.query("interface_declarations"):
        symbol = str(row["symbol"])
        interfaces = [
            bare_descriptor(str(entry)) for entry in json.loads(str(row["interfaces"] or "[]"))
        ]
        generic = {
            str(reference["symbol"]): tuple(
                str(argument.get("symbol", "")) for argument in reference.get("arguments") or []
            )
            for reference in json.loads(str(row["generic_interfaces"] or "[]"))
        }
        declarations[bare_descriptor(symbol)] = _Declaration(
            symbol=symbol,
            visibility=str(row["visibility"]),
            interfaces=tuple(interfaces),
            generic=generic,
            parameters=tuple(
                str(parameter["name"])
                for parameter in json.loads(str(row["type_parameters"] or "[]"))
            ),
        )
    return declarations


def _annotations(workspace: Workspace) -> dict[str, dict[str, dict[str, Any]]]:
    """Every annotation in the workspace as `{bare target descriptor:
    {annotation: args}}` — targets keyed bare for the same reason
    `_interface_declarations` keys its own, so a class and a method are looked
    up the same way."""
    annotations: dict[str, dict[str, dict[str, Any]]] = {}
    for row in workspace.query("annotations"):
        target = bare_descriptor(str(row["target"]))
        args = row["args"]
        annotations.setdefault(target, {})[str(row["annotation"])] = (
            json.loads(str(args)) if args is not None else {}
        )
    return annotations


def _methods(
    workspace: Workspace,
    annotations: dict[str, dict[str, dict[str, Any]]],
    member_annotations: tuple[str, ...],
) -> dict[str, list[_Method]]:
    """`{bare enclosing type: its methods}`, in symbol order (NFR-1): which
    methods does this interface itself declare.

    A `static` method is dropped here rather than in `_queries`, because it is
    not a candidate at all: Spring Data builds a query method from the
    repository's own instance contract, and a `static` helper on the interface
    is never in `RepositoryInformation.getQueryMethods()` — deriving
    `/orders/search/newest` for one publishes a URL the framework does not
    serve (fix round 3, I-3). That holds as long as `static` means what the JVM
    means by it in the facts this reads; a language whose `static` members were
    dispatched on an instance would need the flag interpreted, not just read.
    """
    methods: dict[str, list[_Method]] = {}
    for row in workspace.query("method_declarations"):
        enclosing = row["enclosing"]
        modifiers: dict[str, Any] = dict(row["modifiers"] or {})  # type: ignore[call-overload]
        if enclosing is None or modifiers.get("static"):
            continue
        symbol = str(row["symbol"])
        descriptor = bare_descriptor(symbol)
        owner = bare_descriptor(str(enclosing))
        methods.setdefault(owner, []).append(
            _Method(
                symbol=symbol,
                owner=owner,
                selector=selector_of(method_name(descriptor), row["signature"]),
                # No modifiers reported is not a claim that the method has a body.
                abstract=bool(modifiers.get("abstract", True)),
                declared=_first_declared(annotations.get(descriptor, {}), member_annotations),
            )
        )
    return methods


# --- catalog validation ---------------------------------------------------
