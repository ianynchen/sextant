"""The words of a `derived_resource` catalog, checked before a route is derived."""

import re

from sextant.application.ports.catalogs import Catalog, CatalogError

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


def validate_matches(catalog: Catalog) -> None:
    """Refuses a broken catalog before a single route is derived (the
    `interface_implementation._validate_matches` precedent). Every value below
    reaches a derived row's identity columns, and this style's rows are
    PREDICTIONS — a typo here is indistinguishable from a route the framework
    serves.

    The gate itself (`detect.coordinates` present at all) is checked in
    `resolve/base/dependencies.py`, which runs for a gated style whether or not this
    engine is reached.
    """
    matches = catalog.matches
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
