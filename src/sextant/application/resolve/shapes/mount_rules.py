"""Reads a catalog's mount words into checked rules."""

from collections.abc import Mapping
from dataclasses import dataclass, replace
from typing import Any

from sextant.application.ports.catalogs import Catalog, CatalogError
from sextant.application.resolve.base.dispatch import Dispatch
from sextant.application.resolve.shapes.inbound_routes import (
    EMPTY_PATH,
    EXACT_MOUNT_PATH,
    PATTERN_MOUNT_PATH,
    TRAILING_SLASH,
    UNROOTED_PATH,
    WILDCARD_MOUNT_POINT,
    WORDS,
    validated_path_join,
)
from sextant.application.resolve.shapes.rooting import (
    RouterObject,
    catalog_symbols,
    router_object_of,
)
from sextant.application.resolve.shapes.route_expression import URL_IS_EXPRESSION
from sextant.application.resolve.values import argument_reference

# Where a mount's prefix comes from: the path of the route the mount call is made ON
# (`prefix_from: receiver_path`, the chain walk's own `url` capture), or one of its own
# arguments (`prefix_arg: N`).
RECEIVER_PATH = "receiver_path"
# A mount whose router is what the chain its ROOT starts returns (`router_arg: chain_result`,
# design 2026-11-06-reading-decorators §4): `@cli.group() def module` makes the `Group`
# `cli.group()`'s result returns when applied to `module`, and mounts it on `cli`.
CHAIN_RESULT = "chain_result"
# A mount whose router is what the mount call itself returns (`router_arg: result`, approved
# 2026-11-29): `ns = api.namespace('tags')` makes the namespace and puts it on `api`.
RESULT = "result"
# What a mount the framework refuses looks like (`refuses`), each the word its refusal is
# filed under.
_REFUSES = {
    "exact": EXACT_MOUNT_PATH,
    "pattern": PATTERN_MOUNT_PATH,
    "wildcard": WILDCARD_MOUNT_POINT,
    "unrooted": UNROOTED_PATH,
    "trailing_slash": TRAILING_SLASH,
    "empty_path": EMPTY_PATH,
}
# The refusals a held prefix may declare: it is a prefix, read once, with no route below it.
_HOLD_REFUSES = frozenset({"unrooted", "trailing_slash"})


@dataclass(frozen=True)
class MountRule:
    """One `mount` entry: the call, which argument is the router it mounts, and where the
    prefix comes from — `prefix_arg`, or None for the receiver route's path."""

    owners: tuple[str, ...]
    method: str
    descriptor: str | None
    # The argument holding the router it mounts, or `CHAIN_RESULT`: the router is what the
    # chain this mount call ROOTS returns, matched on the root rather than the terminal.
    router_arg: Any
    prefix_arg: Any
    # The mount path's trailing wildcard (`*`), removed with a `/` before it; None where the
    # framework's mount path carries none.
    wildcard: str | None
    refuses: frozenset[str]
    # The one character every trailing copy of which the framework strips from the mount
    # path (Starlette's `Mount`: `path.rstrip("/")`); None where it removes one `/` at most.
    strip_trailing: str | None = None
    # The argument holding the dependencies the mount adds to every route below it (plan
    # 2026-11-08 N6), read by the request-requirements reader; None where none is declared.
    dependencies_arg: Any = None
    # The argument holding the host the mounted router is served on (`host_arg`, OI-368,
    # approved 2026-11-09: Starlette's `Host`); None for a mount served on every host. A mount
    # with a host and no `prefix_arg` serves the router's routes at their own paths.
    host_arg: Any = None
    # A prefix the call writes REPLACES the prefix the mounted router holds (`router_holds`),
    # the empty one too; only a call that writes none keeps it (D02 `prefix_replaces_own`).
    prefix_replaces_own: bool = False
    # The variable of a module a router argument names, by its dotted name or as the module
    # object (`router_named`, D02); None where an argument names no module.
    router_named: str | None = None
    # The prefix is a route expression (`url_is: expression`, D02), read by its structural
    # reads as a prefix (`route_expression.paths_of`).
    expression: bool = False
    # The call is a route root of the catalog too (`path(p, view)` and `path(p, include(x))`):
    # it is a mount only where its router argument reads as a router (`mounts_a_router`).
    registers: bool = False
    # The argument holding the router the call mounts ON (`parent_arg`, approved 2026-11-29):
    # the router it mounts is the call's receiver, or what the call constructs. None for a
    # mount whose receiver is the parent.
    parent_arg: Any = None
    # A mount by a call that names its router argument and no prefix (`app.add_routes(table)`):
    # the router serves at its own paths on the receiver.
    unprefixed: bool = False

    def matches(self, site: Mapping[str, Any]) -> bool:
        return (
            str(site.get("owner")) in self.owners
            and site["name"] == self.method
            and (self.descriptor is None or site.get("descriptor") == self.descriptor)
        )

    @property
    def by_call(self) -> bool:
        """A mount made by a call of its own (`prefix_arg` or `host_arg`), found in one pass
        over the sites, not a chain end whose route path is the prefix (`prefix_from`)."""
        return (
            self.prefix_arg is not None
            or self.host_arg is not None
            or self.parent_arg is not None
            or self.router_arg == RESULT
            or self.unprefixed
        )


@dataclass(frozen=True)
class HoldRule:
    """One `router_holds` entry (plan 2026-11-08 N7): the construction that makes a router,
    the argument holding the prefix it carries, and the dependencies it adds (N6)."""

    owners: tuple[str, ...]
    method: str
    prefix_arg: Any
    dependencies_arg: Any
    refuses: frozenset[str]
    # The prefix the router holds where the call writes no `prefix_arg` (`prefix_default`,
    # approved 2026-11-29): texts and argument references, joined as one text
    # (`Namespace('tags')` holds `/tags`). None where the default is the empty prefix.
    prefix_default: tuple[Any, ...] | None = None
    # The one character every trailing copy of which the framework strips from the held
    # prefix (`strip_trailing`, as a mount's); None where it strips none.
    strip_trailing: str | None = None
    # A router of this kind serves nothing until a mount puts it on another
    # (`served_only_mounted`, approved 2026-11-29): one no mount that is read reaches is
    # behind the named hole, never at its own prefix.
    only_mounted: bool = False

    def matches(self, site: Mapping[str, Any]) -> bool:
        return str(site.get("owner")) in self.owners and site["name"] == self.method


@dataclass(frozen=True)
class MountRules:
    """`router_type`, `mount`, `router_holds` and the `path_join` a prefix is joined by."""

    router_types: frozenset[str]
    mounts: tuple[MountRule, ...]
    path_join: str | None
    holds: tuple[HoldRule, ...] = ()
    # The setting whose written value names the module the framework starts its routes from
    # (`root_setting`, approved 2026-11-23: Django's `ROOT_URLCONF`); the router there is the
    # variable `router_named` names. None for a catalog whose routes are made on routers.
    root_setting: str | None = None
    # `router_object` (`rooting.router_object_of`): the library name that holds one router.
    router_object: RouterObject | None = None


def mount_rules_of(catalog: Catalog) -> MountRules | None:
    """The catalog's mount words, validated; None for a catalog declaring neither. The prefixes
    of a `root_kind: entry_point` catalog are joined as words are, by one space (design
    2026-11-06-reading-decorators §4): it declares no `path_join`."""
    matches, source = catalog.matches, catalog.source
    words = catalog.root_kind is not None
    declared, types = matches.get("mount"), matches.get("router_type")
    if declared is None and types is None:
        if "router_holds" in matches:
            raise CatalogError(f"loading catalog {source}: `router_holds` without `router_type`")
        return None
    if types is None:
        raise CatalogError(f"loading catalog {source}: `mount` without `router_type`")
    if declared is None:
        raise CatalogError(f"loading catalog {source}: `router_type` without `mount`")
    router_types = frozenset(catalog_symbols(types, f"loading catalog {source}: router_type"))
    if not isinstance(declared, list) or not declared:
        raise CatalogError(f"loading catalog {source}: `mount` must be a non-empty list")
    terminals = {
        entry if isinstance(entry, str) else entry.get("method")
        for entry in matches.get("terminal", [])
    }
    roots = {entry.get("method") for entry in matches.get("roots", []) if isinstance(entry, dict)}
    if words and "path_join" in matches:
        raise CatalogError(
            f"loading catalog {source}: a `root_kind: entry_point` catalog joins its words "
            f"with one space and declares no `path_join`"
        )
    path_join = WORDS if words else validated_path_join(matches, source, "fluent")
    holds = matches.get("router_holds", [])
    if not isinstance(holds, list):
        raise CatalogError(f"loading catalog {source}: `router_holds` must be a list")
    root_setting = matches.get("root_setting")
    if root_setting is not None and not (
        isinstance(root_setting, str) and root_setting.isidentifier()
    ):
        raise CatalogError(
            f"loading catalog {source}: `root_setting` is the name of a setting, "
            f"got {root_setting!r}"
        )
    return MountRules(
        router_types,
        tuple(_rule(entry, terminals, roots, source) for entry in declared),
        path_join,
        tuple(_hold(entry, source) for entry in holds),
        root_setting,
        router_object_of(matches, source),
    )


def with_heirs(rules: MountRules, dispatch: Dispatch) -> MountRules:
    """`rules` with each mount's and hold's owners widened by `Dispatch.heirs` (declared
    owners first), as a root's are (`chain_entries.with_heirs`): a subclass that inherits the
    method — `class App(FastAPI)`'s `include_router`, `class S(APIRouter)`'s constructor — is
    called through its own name and runs the owner's."""

    def widened(owners: tuple[str, ...], method: str) -> tuple[str, ...]:
        heirs = [heir for owner in owners for heir in dispatch.heirs(owner, method)]
        return tuple(dict.fromkeys((*owners, *heirs))) if heirs else owners

    return replace(
        rules,
        mounts=tuple(
            replace(rule, owners=widened(rule.owners, rule.method)) for rule in rules.mounts
        ),
        holds=tuple(
            replace(rule, owners=widened(rule.owners, rule.method)) for rule in rules.holds
        ),
    )


def _hold(entry: Any, source: object) -> HoldRule:
    where = f"loading catalog {source}: router_holds[]"
    if not isinstance(entry, dict) or not isinstance(entry.get("method"), str):
        raise CatalogError(f"{where} must be a mapping naming `owner` and `method`")
    dependencies = _dependencies_arg(entry, where)
    # A construction may hold dependencies and no prefix (N6: `FastAPI(dependencies=...)`).
    if argument_reference(entry.get("prefix_arg"), spelled=False) is None and not (
        "prefix_arg" not in entry and dependencies is not None
    ):
        raise CatalogError(
            f"{where} `{entry['method']}` must name its `prefix_arg`, or only a `dependencies_arg`"
        )
    refuses = entry.get("refuses", [])
    if not isinstance(refuses, list) or any(word not in _HOLD_REFUSES for word in refuses):
        raise CatalogError(
            f"{where} `{entry['method']}` `refuses` must list words of {sorted(_HOLD_REFUSES)}"
        )
    default = entry.get("prefix_default")
    if default is not None and not (
        isinstance(default, list)
        and default
        and entry.get("prefix_arg") is not None
        and all(
            isinstance(part, str) or argument_reference(part, spelled=False) is not None
            for part in default
        )
    ):
        raise CatalogError(
            f"{where} `{entry['method']}` `prefix_default` is a non-empty list of texts and "
            f"argument references, beside a `prefix_arg`"
        )
    strip = entry.get("strip_trailing")
    if strip is not None and (not isinstance(strip, str) or len(strip) != 1):
        raise CatalogError(
            f"{where} `{entry['method']}` `strip_trailing` is the one character the framework "
            f"strips from the end of a held prefix, got {strip!r}"
        )
    only_mounted = entry.get("served_only_mounted", False)
    if not isinstance(only_mounted, bool):
        raise CatalogError(
            f"{where} `{entry['method']}` `served_only_mounted` is `true` or `false`, "
            f"got {only_mounted!r}"
        )
    return HoldRule(
        owners=catalog_symbols(entry.get("owner"), f"{where} `{entry['method']}` owner"),
        method=entry["method"],
        prefix_arg=entry.get("prefix_arg"),
        dependencies_arg=dependencies,
        refuses=frozenset(refuses),
        prefix_default=None if default is None else tuple(default),
        strip_trailing=strip,
        only_mounted=only_mounted,
    )


def _dependencies_arg(entry: Mapping[str, Any], where: str) -> Any:
    """An entry's `dependencies_arg` (plan 2026-11-08 N6): absent, or an argument reference."""
    declared = entry.get("dependencies_arg")
    if declared is not None and argument_reference(declared, spelled=False) is None:
        raise CatalogError(
            f"{where} `{entry['method']}` `dependencies_arg` must be a position, "
            f"`{{keyword: name}}` or `{{arg: N, keyword: name}}`"
        )
    return declared


def _rule(entry: Any, terminals: set[Any], roots: set[Any], source: object) -> MountRule:
    where = f"loading catalog {source}: mount[]"
    if not isinstance(entry, dict) or not isinstance(entry.get("method"), str):
        raise CatalogError(f"{where} must be a mapping naming `owner` and `method`")
    router_arg = entry.get("router_arg")
    parent_arg = entry.get("parent_arg")
    if parent_arg is not None:
        if argument_reference(parent_arg, spelled=False) is None or {
            "router_arg",
            "prefix_from",
        } & set(entry):
            raise CatalogError(
                f"{where} `{entry['method']}` `parent_arg` must be a position, "
                f"`{{keyword: name}}` or `{{arg: N, keyword: name}}`, with no `router_arg` and "
                f"no `prefix_from`: the router it mounts is the call's receiver"
            )
    elif router_arg == RESULT:
        if "prefix_from" in entry:
            raise CatalogError(
                f"{where} `{entry['method']}` takes `router_arg: {RESULT}` with no "
                f"`prefix_from`: the router is what the call itself returns"
            )
    elif router_arg != CHAIN_RESULT and argument_reference(router_arg, spelled=False) is None:
        raise CatalogError(
            f"{where} `{entry['method']}` must name its `router_arg`: a position, "
            f"`{{keyword: name}}`, `{{arg: N, keyword: name}}` or `{CHAIN_RESULT}`"
        )
    prefix_arg, prefix_from = entry.get("prefix_arg"), entry.get("prefix_from")
    host_arg = entry.get("host_arg")
    if host_arg is not None and (
        argument_reference(host_arg, spelled=False) is None or prefix_from is not None
    ):
        raise CatalogError(
            f"{where} `{entry['method']}` `host_arg` must be a position, `{{keyword: name}}` "
            f"or `{{arg: N, keyword: name}}`, on a mount made by a call (no `prefix_from`)"
        )
    # A mount with a host may name no prefix: the router serves at its own paths on the host.
    # So may a mount that names its parent: the receiver serves at its own paths below it.
    # So may a mount that names its router argument: it serves at its own paths on the receiver.
    if (
        (prefix_arg is None) == (prefix_from is None)
        and not (
            (host_arg or parent_arg is not None or router_arg != CHAIN_RESULT)
            and prefix_arg is None
            and prefix_from is None
        )
    ) or (prefix_arg is not None and argument_reference(prefix_arg, spelled=False) is None):
        raise CatalogError(
            f"{where} `{entry['method']}` names at most one of `prefix_arg: N` and "
            f"`prefix_from: {RECEIVER_PATH}`; a `{CHAIN_RESULT}` mount names one"
        )
    if router_arg == CHAIN_RESULT and (
        prefix_from != RECEIVER_PATH or entry["method"] not in roots
    ):
        raise CatalogError(
            f"{where} `{entry['method']}` takes `router_arg: {CHAIN_RESULT}` only as a declared "
            f"root with `prefix_from: {RECEIVER_PATH}`: the router is what the chain it starts "
            f"returns, and its prefix is that chain's own path"
        )
    if (
        router_arg != CHAIN_RESULT
        and prefix_from is not None
        and (prefix_from != RECEIVER_PATH or entry["method"] not in terminals)
    ):
        raise CatalogError(
            f"{where} `{entry['method']}` takes `prefix_from: {RECEIVER_PATH}` only as a "
            f"declared `terminal`, so the chain walk reads the route it is called on"
        )
    refuses = entry.get("refuses", [])
    wildcard = entry.get("wildcard")
    if (
        not isinstance(refuses, list)
        or any(word not in _REFUSES for word in refuses)
        or (wildcard is None and {"exact", "wildcard"} & set(refuses))
        or (wildcard is not None and (not isinstance(wildcard, str) or not wildcard))
    ):
        raise CatalogError(
            f"{where} `{entry['method']}` `refuses` must list words of {sorted(_REFUSES)}, "
            f"`exact` and `wildcard` beside a `wildcard`"
        )
    descriptor = entry.get("descriptor")
    if descriptor is not None and not isinstance(descriptor, str):
        raise CatalogError(f"{where} `{entry['method']}` `descriptor` must be a string")
    strip = entry.get("strip_trailing")
    if strip is not None and (not isinstance(strip, str) or len(strip) != 1):
        raise CatalogError(
            f"{where} `{entry['method']}` `strip_trailing` is the one character the framework "
            f"strips from the end of a mount path, got {strip!r}"
        )
    return MountRule(
        owners=catalog_symbols(entry.get("owner"), f"{where} `{entry['method']}` owner"),
        method=entry["method"],
        descriptor=str(descriptor) if descriptor is not None else None,
        router_arg=router_arg,
        prefix_arg=prefix_arg,
        wildcard=wildcard,
        refuses=frozenset(refuses),
        strip_trailing=strip,
        dependencies_arg=_dependencies_arg(entry, where),
        host_arg=host_arg,
        prefix_replaces_own=_replaces_own(entry, prefix_arg, where),
        router_named=_router_named(entry, where),
        expression=_expression(entry, prefix_arg, where),
        registers=entry["method"] in roots,
        parent_arg=parent_arg,
        unprefixed=prefix_arg is None
        and prefix_from is None
        and host_arg is None
        and parent_arg is None
        and router_arg not in (RESULT, CHAIN_RESULT),
    )


def _expression(entry: Mapping[str, Any], prefix_arg: Any, where: str) -> bool:
    """`url_is: expression` on a mount with a `prefix_arg`: its prefix is a route expression."""
    declared = entry.get("url_is")
    if declared is not None and (declared != URL_IS_EXPRESSION or prefix_arg is None):
        raise CatalogError(
            f"{where} `{entry['method']}` `url_is` is `{URL_IS_EXPRESSION}` beside a `prefix_arg`, "
            f"got {declared!r}"
        )
    return declared is not None


def _router_named(entry: Mapping[str, Any], where: str) -> str | None:
    """`router_named: {variable: name}`, the module variable a router argument naming a
    module is."""
    declared = entry.get("router_named")
    if declared is None:
        return None
    variable = declared.get("variable") if isinstance(declared, dict) else None
    if (
        set(declared) != {"variable"}
        or not isinstance(variable, str)
        or not variable.isidentifier()
    ):
        raise CatalogError(
            f"{where} `{entry['method']}` `router_named` must be `{{variable: name}}`"
        )
    return variable


def _replaces_own(entry: Mapping[str, Any], prefix_arg: Any, where: str) -> bool:
    """`prefix_replaces_own`, a flag on a mount that names a `prefix_arg`."""
    declared = entry.get("prefix_replaces_own", False)
    if not isinstance(declared, bool) or (declared and prefix_arg is None):
        raise CatalogError(
            f"{where} `{entry['method']}` `prefix_replaces_own` is `true` on a mount that "
            f"names a `prefix_arg`, got {declared!r}"
        )
    return declared
