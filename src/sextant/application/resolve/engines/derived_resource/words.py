"""Reads what a `derived_resource` catalog says (D02 §2, 2O design §2): the record the engine
runs on, or the refusal of a broken catalog before a single route is derived."""

import re
from collections.abc import Mapping
from dataclasses import dataclass

from sextant.application.ports.catalogs import Catalog, CatalogError
from sextant.application.resolve.shapes.rooting import catalog_symbols, check_type_names
from sextant.domain.symbols import type_descriptor

_REQUIRED_MATCHES = (
    "repositories",
    "routes",
    "item_segment",
    "search_segment",
    "resource_annotation",
    "member_annotation",
    "path_attribute",
    "exported_attribute",
    "no_repository_bean",
    "crud_methods",
    "base_path",
    "detection_strategy",
)

# The strategy flags the catalog's `detection_strategy.strategies` may name.
# A closed set, checked at load: a flag this module does not implement would
# read as a rule that is silently not applied.
_STRATEGY_FLAGS = frozenset({"public_only", "annotated_only", "honors_exported"})

# What the `default` strategy is when the key is absent — the framework's own
# default, named here as the fallback key rather than assumed as a flag set, so
# the flags themselves stay catalog data.
DEFAULT_STRATEGY = "default"

# A CRUD method as the catalog writes it: its name and the type of its one parameter, if any.
# `T` and `ID` are the contracts' own type variables, the entity and its identifier.
CRUD_METHOD = re.compile(r"(\w+)\((T|ID|\w+(?:\.[\w$]+)+)?\)")


@dataclass(frozen=True)
class DerivedRoute:
    """One entry of `routes`: a route the framework serves for every exposed repository whose
    contract licenses it (W53, `G-46`)."""

    method: str
    # Whether the route is the one of an item (`{id}` after the collection), not the collection.
    item: bool
    # The CRUD methods it requires one of, each written as `deleteById(ID)`.
    needs: tuple[str, ...]


@dataclass(frozen=True)
class BasePath:
    """`base_path`: the configuration key that prefixes every route."""

    key: str


@dataclass(frozen=True)
class DetectionStrategy:
    """`detection_strategy`: which repositories the framework exposes is CONFIGURABLE."""

    key: str
    # Each configured strategy to the flags it sets: the closed set `_STRATEGY_FLAGS`.
    strategies: Mapping[str, frozenset[str]]


@dataclass(frozen=True)
class DerivedResourceWords:
    """What one catalog of the style says. Every name of a type is the symbol the facts
    write."""

    # Each contract a repository may extend to the CRUD methods it licenses.
    repositories: Mapping[str, frozenset[str]]
    routes: tuple[DerivedRoute, ...]
    item_segment: str
    search_segment: str
    # LISTS or scalars (§3.1). Plural names, so a consumer left doing a single dict lookup fails
    # loudly rather than looking up a tuple and finding nothing.
    resource_annotations: tuple[str, ...]
    member_annotations: tuple[str, ...]
    no_repository_beans: tuple[str, ...]
    path_attribute: str
    exported_attribute: str
    # The methods whose own route is the framework's, so no search route.
    crud_methods: frozenset[str]
    base_path: BasePath
    detection_strategy: DetectionStrategy


def words_of(catalog: Catalog) -> DerivedResourceWords:
    _check(catalog)
    matches = catalog.matches
    declared = matches["detection_strategy"]
    return DerivedResourceWords(
        repositories={
            type_descriptor(fqn): frozenset(str(method) for method in crud)
            for fqn, crud in dict(matches["repositories"]).items()
        },
        routes=tuple(
            DerivedRoute(
                method=str(route["method"]),
                item=bool(route.get("item")),
                needs=tuple(str(method) for method in route["needs"]),
            )
            for route in matches["routes"]
        ),
        item_segment=str(matches["item_segment"]),
        search_segment=str(matches["search_segment"]),
        resource_annotations=catalog_symbols(
            matches["resource_annotation"], f"{catalog.source}: resource_annotation"
        ),
        member_annotations=catalog_symbols(
            matches["member_annotation"], f"{catalog.source}: member_annotation"
        ),
        no_repository_beans=catalog_symbols(
            matches["no_repository_bean"], f"{catalog.source}: no_repository_bean"
        ),
        path_attribute=str(matches["path_attribute"]),
        exported_attribute=str(matches["exported_attribute"]),
        crud_methods=frozenset(str(name) for name in matches["crud_methods"]),
        base_path=BasePath(key=str(matches["base_path"]["key"])),
        detection_strategy=DetectionStrategy(
            key=str(declared["key"]),
            strategies={
                name: frozenset(str(flag) for flag in flags)
                for name, flags in dict(declared["strategies"]).items()
            },
        ),
    )


def _check(catalog: Catalog) -> None:
    """Refuses a broken catalog before a single route is derived (the
    `interface_implementation` precedent). Every value below
    reaches a derived row's identity columns, and this style's rows are
    PREDICTIONS — a typo here is indistinguishable from a route the framework
    serves.

    The gate itself (`detect.coordinates` present at all) is checked in
    `resolve/base/dependencies.py`, which runs for a gated style whether or not this
    engine is reached.
    """
    matches = catalog.matches
    for key in ("resource_annotation", "member_annotation", "no_repository_bean"):
        check_type_names(matches, (key,), f"{catalog.source}: matches")
    missing = [key for key in _REQUIRED_MATCHES if key not in matches]
    if missing:
        raise CatalogError(
            f"loading catalog {catalog.source}: `matches` is missing "
            f"{', '.join(missing)} — `derived_resource` needs every one of "
            f"{', '.join(_REQUIRED_MATCHES)} (2O design §2)"
        )
    for route in matches["routes"]:
        if "method" not in route:
            raise CatalogError(
                f"loading catalog {catalog.source}: every `routes` entry needs a `method` "
                f"— got {route!r} (2O design §2b)"
            )
        # W53 (`G-46`), and the rule exists because its absence was a wrong row rather
        # than a missing one. A route with no `needs:` asserts the framework serves it
        # for EVERY contract the catalog enumerates, whatever that contract licenses —
        # which is the strongest claim the style can make and the one nothing was
        # checking. `spring-data-rest.yml`'s collection GET carried no `needs:` and was
        # wrong for a bare `Repository`, whose interface body is empty, so Spring Data
        # REST exposes OPTIONS on its collection and nothing else. Refused at LOAD
        # rather than caught by a test, because a test has to be remembered and this
        # cannot be: the unconditional route is exactly the one a catalog author writes
        # without noticing they have made a universal claim.
        if not (isinstance(route.get("needs"), list) and route["needs"]):
            raise CatalogError(
                f"loading catalog {catalog.source}: the `routes` entry {route!r} names no "
                f"`needs:` list, which asserts every enumerated contract serves it — state the "
                f"CRUD methods it requires one of, and give the contracts that lack them an "
                f"empty list (W53, `G-46`)"
            )
    # A method one side misspells is a route nobody gets, or a switched-off method nothing
    # finds. So each side names the same methods, each written as a method.
    licensed = {str(method) for crud in dict(matches["repositories"]).values() for method in crud}
    needed = {str(method) for route in matches["routes"] for method in route["needs"]}
    stray = sorted(
        (licensed ^ needed) | {one for one in licensed if not CRUD_METHOD.fullmatch(one)}
    )
    if stray:
        raise CatalogError(
            f"loading catalog {catalog.source}: {', '.join(stray)} — `repositories` and the "
            f"`needs:` of `routes` name the same CRUD methods, each written as "
            f"`deleteById(ID)` (OI-613)"
        )
    strategies = matches["detection_strategy"].get("strategies")
    if not isinstance(strategies, dict) or not strategies:
        raise CatalogError(
            f"loading catalog {catalog.source}: `detection_strategy.strategies` must map each "
            f"configured strategy to its flags — without it, which repositories are exposed "
            f"is unanswerable (CP-2(0))"
        )
    if DEFAULT_STRATEGY not in strategies:
        raise CatalogError(
            f"loading catalog {catalog.source}: `detection_strategy.strategies` declares no "
            f"`{DEFAULT_STRATEGY}` — a module that configures no strategy at all gets the "
            f"framework's default, and nothing else can name it (CP-2(0))"
        )
    unknown = sorted(
        {str(flag) for flags in strategies.values() for flag in flags} - _STRATEGY_FLAGS
    )
    if unknown:
        raise CatalogError(
            f"loading catalog {catalog.source}: `detection_strategy.strategies` names "
            f"{', '.join(unknown)}, which this style does not implement — one of "
            f"{', '.join(sorted(_STRATEGY_FLAGS))} (2O design §2a)"
        )
    if not catalog.default_produces:
        raise CatalogError(
            f"loading catalog {catalog.source}: `derived_resource` derives rows no mapping "
            f"declares a media type for, so the framework's own `default_produces` is the "
            f"only thing that can fill `produces` (D02, D01 §4's evidence kind (b))"
        )
