"""Checks the fluent engine's own catalog words as it reads them."""

from collections.abc import Mapping
from typing import Any

from sextant.application.ports.catalogs import Catalog, CatalogError
from sextant.application.ports.workspace import Workspace
from sextant.application.resolve.base.dispatch import dispatch_of
from sextant.application.resolve.engines.fluent.context import ClassDispatch, ResponseFallback
from sextant.application.resolve.engines.fluent.parts import (
    ADDRESS_FIELDS,
    DESTINATION,
    LAST,
    OPTIONS,
    ORDER,
    SERVES,
    UNREAD_DESTINATION,
    URL_IS,
)
from sextant.application.resolve.engines.fluent.responses import declared_returns
from sextant.application.resolve.shapes.chain_entries import ChainWords, Root
from sextant.application.resolve.shapes.chain_words import (
    ARG_REFERENCE,
    HANDLER_THROUGH,
    valid_verb_list,
)
from sextant.application.resolve.shapes.client_base_key import ClientBase
from sextant.application.resolve.shapes.inbound_routes import CONCATENATE
from sextant.application.resolve.shapes.member_values import member_table, names_members
from sextant.application.resolve.shapes.rooting import catalog_symbol, catalog_symbols
from sextant.application.resolve.values import argument_reference
from sextant.domain.closed_sets import Direction

_DIRECTIONS = sorted(member.value for member in Direction)

# `response_fallback.from`'s one word: the handler's own return.
_HANDLER_RETURN = "handler_return"


def response_fallback_of(
    matches: Mapping[str, Any], catalog: Catalog, workspace: Workspace
) -> ResponseFallback | None:
    """`matches.response_fallback`, checked (D02 §2's `fluent` style): `from: handler_return`
    and a non-empty `none_types` list of types, and nothing else. None where it is not
    declared. Anything else is a broken file, never read as absent."""
    declared = matches.get("response_fallback")
    if declared is None:
        return None
    none_types = declared.get("none_types") if isinstance(declared, dict) else None
    if (
        not isinstance(declared, dict)
        or set(declared) != {"from", "none_types"}
        or declared["from"] != _HANDLER_RETURN
        or not isinstance(none_types, list)
        or not none_types
        or not all(isinstance(each, str) and each for each in none_types)
    ):
        raise CatalogError(
            f"loading catalog {catalog.source}: `response_fallback` is `{{from: "
            f"{_HANDLER_RETURN}, none_types: [<type>, ...]}}`, got {declared!r} (D02 §2's "
            f"`fluent` style)"
        )
    return ResponseFallback(
        none_types=frozenset(catalog_symbol(each) for each in none_types),
        ancestors=workspace.once(dispatch_of).ancestors,
        returns=workspace.once(declared_returns),
    )


def class_dispatch_of(
    matches: dict[str, Any], catalog: Catalog, chain: ChainWords
) -> ClassDispatch | None:
    """The dispatch table a root's class handler is read by: required where a root's handler
    is given through a call, and refused where none is (it would be read by nothing). Python
    has no overloads, so an entry names its method by name alone (no `parameters`)."""
    through = any(HANDLER_THROUGH in entry.captures for entry in chain.walked)
    if not through:
        if "dispatch" in matches or "bypassed_by" in matches:
            raise CatalogError(
                f"loading catalog {catalog.source}: `dispatch` and `bypassed_by` are read for a "
                f"catalog that declares `supertype` (D02 §2's `fluent` style)"
            )
        return None
    verbs = matches.get("dispatch")
    bypassed = matches.get("bypassed_by")
    if not (
        isinstance(verbs, list)
        and verbs
        and all(
            isinstance(entry, dict)
            and entry
            and set(entry) <= {"name", "method", "item", "path"}
            and all(
                isinstance(entry[key], str) and entry[key]
                for key in ("name", "method", "path")
                if key in entry
            )
            and isinstance(entry.get("item", False), bool)
            for entry in verbs
        )
        and isinstance(bypassed, list)
        and all(
            isinstance(entry, dict)
            and set(entry) == {"name"}
            and isinstance(entry["name"], str)
            and entry["name"]
            for entry in bypassed
        )
    ):
        raise CatalogError(
            f"loading catalog {catalog.source}: a catalog that declares `supertype` "
            f"needs `dispatch`, a non-empty list of `{{name?, method?, item?, path?}}`, and `bypassed_by`, a "
            f"list of `{{name}}` (D02 §2's `fluent` style)"
        )
    item_segment, path_suffix = matches.get("item_segment"), matches.get("path_suffix")
    members = matches.get("member_routes", [])
    changed = matches.get("changed_by", [])
    if not (
        isinstance(changed, list)
        and all(
            isinstance(entry, dict)
            and set(entry) == {"name"}
            and isinstance(entry["name"], str)
            and entry["name"]
            for entry in changed
        )
    ):
        raise CatalogError(
            f"loading catalog {catalog.source}: `changed_by` is a list of `{{name}}` "
            f"(D02 §2's `fluent` style)"
        )
    if not (
        all(part is None or isinstance(part, str) for part in (item_segment, path_suffix))
        and (item_segment or not any(entry.get("item") for entry in verbs))
        and (item_segment or path_suffix or not any("path" in entry for entry in verbs))
        and isinstance(members, list)
        and all(
            isinstance(entry, dict)
            and set(entry) == {"fqn", "method_from", "path_from", "item_from"}
            and isinstance(entry["fqn"], str)
            and "." in entry["fqn"]
            and isinstance(entry["method_from"], dict)
            and valid_verb_list(entry["method_from"])
            and all(
                isinstance(entry[key], dict) and argument_reference(entry[key], spelled=True)
                for key in ("path_from", "item_from")
            )
            for entry in members
        )
        and (item_segment or not members)
    ):
        raise CatalogError(
            f"loading catalog {catalog.source}: `item_segment` and `path_suffix` are texts, an "
            f"`item: true` entry needs `item_segment`, a `path` entry one of the two, and `member_routes` is a list of "
            f"`{{fqn, method_from: {{keyword, absent, case}}, path_from: {{keyword}}, "
            f"item_from: {{keyword}}}}` (D02 §2's `fluent` style)"
        )
    return ClassDispatch(
        tuple(
            (entry.get("name"), entry.get("method"), bool(entry.get("item")), entry.get("path"))
            for entry in verbs
        ),
        tuple(entry["name"] for entry in bypassed),
        item_segment,
        path_suffix,
        tuple(
            {
                **entry,
                "owners": catalog_symbols(entry["fqn"].rpartition(".")[0], str(catalog.source)),
                "method": entry["fqn"].rpartition(".")[2],
            }
            for entry in members
        ),
        tuple(entry["name"] for entry in changed),
    )


def validate_url_channel_exclusivity(chain: ChainWords, catalog: Catalog) -> None:
    """Refuses a catalog whose `roots`/`steps`, TAKEN TOGETHER, declare both
    an address capture (`url`, or 2F's `base` half of one) and a `channel`
    capture anywhere — the two are
    different readings of the same identity position (D02 §2's `fluent` style, mirroring
    `single_call`'s own `url_arg`/`channel_arg` exclusivity), and `derive`
    only ever reads one of the two (`"channel" in captures` wins outright,
    `url_of(captures.get("url"))` otherwise).

    Checked over the UNION of every entry's own captures, never per entry
    (fix round 1, mutation-proven): a chain's own `captures` dict is folded
    step by step as the walk proceeds (`walk`'s own last-wins fold), so
    `channel` declared on one step and `url` declared on a DIFFERENT step
    in the SAME catalog still collide in that one running dict by the time
    `derive` reads it — a per-entry-only check let exactly this load with
    no error at all, silently discarding whichever capture folded in
    first."""
    fields: set[str] = set()
    for entry in chain.entries:
        fields.update(entry.captures)
    for root in (*chain.roots, *chain.bean_roots):
        # A composed field is written into the same running dict at derive
        # time (spec 2026-09-21 §4's `compose:`), so it is a declared capture
        # for this check exactly as a step's own would be.
        if root.compose is not None:
            fields.add(root.compose[0])
    address = sorted(field for field in ADDRESS_FIELDS if field in fields)
    if address and "channel" in fields:
        raise CatalogError(
            f"loading catalog {catalog.source}: this catalog's roots/steps declare both "
            f"`{'`/`'.join(address)}` and `channel` captures — they are two different "
            f"readings of the same identity position (D02 §2's `fluent` style, mirroring "
            f"single_call's own `url_arg`/`channel_arg` exclusivity)"
        )


def validated_direction(root: Root, catalog: Catalog) -> str | None:
    """A root's own `direction:` (spec 2026-09-21 §4), checked against D00's
    closed set exactly as `single_call` checks a `methods` row's — or None for
    the root that declares none and keeps the catalog's."""
    direction = root.direction
    if direction is not None and direction not in _DIRECTIONS:
        raise CatalogError(
            f"loading catalog {catalog.source}: root `{root.method}` declares "
            f"`direction: {direction}`, which is not one of {', '.join(_DIRECTIONS)} "
            f"— D00's closed sets are closed (NFR-5)"
        )
    return None if direction is None else str(direction)


def refuses_unrooted_path(matches: dict[str, Any], catalog: Catalog) -> bool:
    """`matches.refuses_unrooted_path` (DR-6): true for a framework that throws on a served
    path with no leading `/`, absent for one that repairs it. Anything but a boolean is a
    broken file (D02 §2's `fluent` style), never read as absent."""
    declared = matches.get("refuses_unrooted_path", False)
    if not isinstance(declared, bool):
        raise CatalogError(
            f"loading catalog {catalog.source}: `refuses_unrooted_path` is true or false, "
            f"got {declared!r} (D02 §2's `fluent` style)"
        )
    return declared


def verb_fields_of(matches: dict[str, Any], catalog: Catalog) -> dict[tuple[str, str], str]:
    """`matches.verb_values.fields` as the table `static_field_value` reads (spec
    2026-10-26 §3a): the static fields that name a verb, `"<owner>#<field>": <verb>`, for a
    library whose builder is handed `HttpMethod.Put` as a `getstatic` and not a string.
    Empty for a catalog declaring none. A block holding anything but `fields`, or a key
    that is not one owner and one field, is a broken file (D02 §2's `fluent` style)."""
    declared = matches.get("verb_values", {})
    if not isinstance(declared, dict) or set(declared) - {"fields"}:
        raise CatalogError(
            f"loading catalog {catalog.source}: `verb_values` holds `fields` alone, got "
            f"{declared!r} (D02 §2's `fluent` style)"
        )
    fields = declared.get("fields", {})
    if not names_members(fields):
        raise CatalogError(
            f"loading catalog {catalog.source}: `verb_values.fields` is a mapping of "
            f"`<owner>#<field>` to a verb, got {fields!r} (D02 §2's `fluent` style)"
        )
    return member_table(fields)


def pathless_serves_of(matches: dict[str, Any], catalog: Catalog) -> str | None:
    """`matches.pathless_serves` (Vert.x spec §3a): the path a route that names none serves,
    in the framework's own spelling (`/*`). Anything but a non-empty string is a broken file,
    never read as absent."""
    declared = matches.get("pathless_serves")
    if declared is not None and not (isinstance(declared, str) and declared):
        raise CatalogError(
            f"loading catalog {catalog.source}: `pathless_serves` is a path, got {declared!r} "
            f"(D02 §2's `fluent` style)"
        )
    return declared


def path_prefix_of(matches: dict[str, Any], path_join: str | None, catalog: Catalog) -> str | None:
    """`matches.path_prefix`: the literal every inbound address is served behind (Django's
    leading `/`). Only a `concatenate` join composes it as written: anything but a non-empty
    string, or a prefix under another join, is a broken file, never read as absent."""
    declared = matches.get("path_prefix")
    if declared is not None and not (
        isinstance(declared, str) and declared and path_join == CONCATENATE
    ):
        raise CatalogError(
            f"loading catalog {catalog.source}: `path_prefix` is a non-empty string beside "
            f"`path_join: concatenate`, got {declared!r} (D02 §2's `fluent` style)"
        )
    return declared


def validate_route_captures(chain: ChainWords, catalog: Catalog) -> None:
    """Refuses a `url_is` capture outside its closed set and a `serves` capture that is not a
    boolean (Vert.x spec §3a): either would load, read as some other answer, and publish a
    route the framework does not serve, or none it does."""
    for entry in chain.entries:
        captures = entry.captures
        if "url_is" in captures and captures["url_is"] not in URL_IS:
            raise CatalogError(
                f"loading catalog {catalog.source}: `{entry.method}` captures "
                f"`url_is: {captures['url_is']!r}`, which is one of "
                f"{', '.join(sorted(URL_IS))} (D02 §2's `fluent` style)"
            )
        if ORDER in captures and not (
            captures[ORDER] == LAST or ARG_REFERENCE.match(str(captures[ORDER]))
        ):
            raise CatalogError(
                f"loading catalog {catalog.source}: `{entry.method}` captures "
                f"`order: {captures[ORDER]!r}`, which reads `argN` or is `{LAST}` (D02 §2's "
                f"`fluent` style)"
            )
        if DESTINATION in captures and captures[DESTINATION] != UNREAD_DESTINATION:
            raise CatalogError(
                f"loading catalog {catalog.source}: `{entry.method}` captures "
                f"`{DESTINATION}: {captures[DESTINATION]!r}`, which is only "
                f"`{UNREAD_DESTINATION}` (D02 §2's `fluent` style)"
            )
        if SERVES in captures and not isinstance(captures[SERVES], bool):
            raise CatalogError(
                f"loading catalog {catalog.source}: `{entry.method}` captures "
                f"`serves: {captures[SERVES]!r}`, which is true or false (D02 §2's `fluent` "
                f"style)"
            )


def validate_options_capture(
    chain: ChainWords, client_base: ClientBase | None, catalog: Catalog
) -> None:
    """Refuses an `options` capture in a catalog whose `client_base` declares no `setters`:
    the options object is read by them, and with none it would load and read nothing."""
    if client_base is not None and client_base.setters:
        return
    for entry in chain.entries:
        if OPTIONS in entry.captures:
            raise CatalogError(
                f"loading catalog {catalog.source}: `{entry.method}` captures `options`, "
                f"which is read by the `setters` of an options-object `client_base` this "
                f"catalog does not declare (D02 §2's `fluent` style)"
            )
