"""Reads what a `fluent` catalog says (D02 §2): the record the engine runs on, or the refusal of
a catalog whose words cannot be honoured."""

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from sextant.application.ports.catalogs import Catalog, CatalogError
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
from sextant.application.resolve.rules.parameter_rules import ParameterRules, parameter_rules
from sextant.application.resolve.rules.request_params import CallParam, request_params_of
from sextant.application.resolve.rules.request_reads import method_reads
from sextant.application.resolve.shapes.call_words import (
    FieldSources,
    field_sources_of,
    type_carriers_of,
)
from sextant.application.resolve.shapes.chain_entries import (
    NO_CHAIN,
    ChainWords,
    chain_words,
    check_chain_names,
)
from sextant.application.resolve.shapes.chain_words import (
    ARG_REFERENCE,
    HANDLER_THROUGH,
    valid_verb_list,
)
from sextant.application.resolve.shapes.client_base_key import ClientBase, client_base_of
from sextant.application.resolve.shapes.inbound_routes import (
    CONCATENATE,
    WordFallback,
    path_join_of,
    validated_word_fallback,
    verbless_serves_of,
)
from sextant.application.resolve.shapes.member_values import member_table, names_members
from sextant.application.resolve.shapes.mount_rules import MountRules, mount_rules_of
from sextant.application.resolve.shapes.pass_through import PassThroughRule, pass_through_of
from sextant.application.resolve.shapes.rooting import catalog_symbol, catalog_symbols
from sextant.application.resolve.values import argument_reference
from sextant.domain.closed_sets import Direction

_DIRECTIONS = sorted(member.value for member in Direction)

# `response_fallback.from`'s one word: the handler's own return.
_HANDLER_RETURN = "handler_return"


@dataclass(frozen=True)
class MemberRoute:
    """One `member_routes` entry: a decorator on a method of the class that makes the method a
    route of its own below the registered path."""

    owners: tuple[str, ...]
    method: str
    # Argument references of the decorator's call: the verb list as an `http_method` capture
    # writes one (`chain_words.valid_verb_list`), the path part, and whether it serves an item.
    method_from: Mapping[str, Any]
    path_from: Any
    item_from: Any


@dataclass(frozen=True)
class ClassDispatch:
    """`matches.dispatch` (`{name, method}`, a method of the class and the verb it serves) and
    `matches.bypassed_by` (`{name}`), read for a handler that is a class below `supertype`."""

    # `(name, method, item, path)`: no name is a route no method of the class answers (its row
    # names no handler); no method is a route that serves as the catalog's verbless row does;
    # `path` is a fixed part after the item part (approved 2026-11-30).
    verbs: tuple[tuple[str | None, str | None, bool, str | None], ...]
    bypassed: tuple[str, ...]
    # `item_segment`: the path part of one item, put after the registered path for a
    # `dispatch` entry or a `member_routes` row that serves an item (`item: true`); and
    # `path_suffix`, the text the framework puts after every path it builds. None where the
    # catalog declares neither: the registered path is the route's.
    item_segment: str | None
    path_suffix: str | None
    members: tuple[MemberRoute, ...]
    # `changed_by` (`{name}`): a method that builds the routes of the class. Where a class of
    # the module defines one, the table is changed in a way not read: no row is surer than
    # `partial` (approved 2026-12-01).
    changed: tuple[str, ...]


@dataclass(frozen=True)
class PathFallback:
    """What a command's own word is where its registration writes none (design
    2026-11-06-reading-decorators §3c, §4): the catalog's `path_fallback`, and each root's own."""

    # None: a command that writes no word has none that is read.
    catalog: WordFallback | None
    # `(owners, method, fallback)` of each root entry declaring a `path_fallback` of its own.
    roots: tuple[tuple[tuple[str, ...], str, WordFallback], ...]

    def of(self, root: Mapping[str, Any]) -> WordFallback | None:
        """The `path_fallback` of the first root entry the call `root` matches, where that
        entry declares one, else the catalog's."""
        for owners, method, fallback in self.roots:
            if root.get("owner") in owners and root.get("name") == method:
                return fallback
        return self.catalog


@dataclass(frozen=True)
class FluentWords:
    """What one catalog of the style says. Every name of a type is the symbol the facts write."""

    # Each root's owners as the catalog names them: the types that inherit a root's method are
    # the run's to add (`chain_entries.with_heirs`).
    chain: ChainWords
    # Where a sub-router is served (Vert.x spec §3c), owners as the catalog names them too.
    # None: the catalog declares no `mount`.
    mounts: MountRules | None
    # Spec 2026-10-26 §3c: where the executing CLIENT's base address is set — a relative
    # address is relative to it. None for every catalog not declaring it, whose relative
    # address reads as it always has.
    client_base: ClientBase | None
    # `matches.request_params` on an inbound catalog whose entries name the marker calls a
    # handler's parameters carry (plan 2026-11-08-python-fastapi-inbound N3, N4), read on each
    # row with the request body (`row_parameters`). None for every other catalog.
    parameters: ParameterRules | None
    # The same word in a catalog of commands, by `(owner, method)`: a decorator the handler
    # passed, whose own arguments say what the input is. Empty for every other catalog.
    command_params: Mapping[tuple[str, str], CallParam]
    # None for a catalog declaring no block, which is exactly what keeps such a catalog's rows
    # what they were before 2F.
    field_sources: FieldSources | None
    type_carriers: tuple[str, ...]
    # A type to the constructor argument its real payload sits at (`CarrierRules`).
    call_wrappers: Mapping[str, int]
    # Spec 2026-10-26 §3a: the static fields that name a verb (`verb_values.fields`),
    # keyed on `(owner, field name)` — what an `http_method: argN` capture reads when
    # its argument is a static field (`enum`- or `field`-kind, D00 §5). Empty for a
    # catalog declaring none.
    verb_fields: Mapping[tuple[str, str], str]
    # DR-6 (Vert.x spec §3a). `matches.refuses_unrooted_path`: the framework THROWS on a
    # served path that is empty or has no leading `/`, where another repairs it, so a
    # resolved path of that shape is filed in `refusals` and derives no row. False for
    # every catalog not declaring it, whose paths are repaired as they always were.
    refuses_unrooted: bool
    # Vert.x spec §3a. `matches.verbless_serves`: what a chain that never captured a verb
    # serves — `any` (`ANY_METHOD`) for a framework whose route with no verb answers every
    # verb, written on the row as `method_kind` beside its NULL method. None for every
    # catalog not declaring it, whose verbless row says nothing about verbs.
    verbless_serves: str | None
    # `matches.pathless_serves`: the path a chain that never captured an address serves, in
    # the framework's own spelling (`/*`). None for every catalog not declaring it, whose
    # address-less chain reads as an unread address.
    pathless_serves: str | None
    # `matches.path_join` (`inbound_routes.path_join_of`): how the framework joins a prefix and
    # a path, which says too whether it cleans the path it serves. None for verbatim.
    path_join: str | None
    # `matches.path_prefix` (the `annotation_driven` word, plan 2026-11-22 Task 2): a literal
    # in front of every inbound address, outermost mount prefix included, joined by the
    # catalog's `path_join`. None for every catalog not declaring it.
    path_prefix: str | None
    # `matches.dispatch` and `matches.bypassed_by` (the `supertype_dispatch` words, plan
    # 2026-11-22 Task 5), for a root whose handler is a class below the catalog's `supertype`
    # (`HANDLER_THROUGH`). None for every catalog declaring none.
    class_dispatch: ClassDispatch | None
    # Vert.x spec §3b: the calls that hand the request to the next handler. None: every
    # handler answers, so the first of a chain does.
    pass_through: PassThroughRule | None
    # §4d of design 2026-11-23: the calls that read the request's method, `(owner, name)`, for
    # the any-method rows they may doubt. Empty for a catalog with no such row.
    method_reads: frozenset[tuple[str, str]]
    # `response_fallback.none_types` (N9): the types that are no response model, where the
    # response of a chain whose `response` capture writes no argument is read from the handler.
    # None for every catalog not declaring it, whose unwritten response capture reads as
    # unread, as it always has.
    response_none_types: frozenset[str] | None
    # None for a catalog whose chains are routes, where the word is refused.
    path_fallback: PathFallback | None


def words_of(catalog: Catalog) -> FluentWords:
    matches = catalog.matches
    if catalog.is_in_process_dispatch:
        # No engine runs a catalog of in-process dispatch
        # (`Catalog.is_in_process_dispatch`): its chain ends are registrations
        # (`passes/dispatch_registrations.py`) and never rows, and it may spell no root at all.
        # So no word of a row, and no rule between two words, is asked of it; and nothing reads
        # the chain of one that declares no registration.
        return _chain_alone(chain_words(catalog) if catalog.dispatch_registrations else NO_CHAIN)
    check_chain_names(catalog)
    chain = chain_words(catalog)
    _validate_directions(chain, catalog)
    _validate_url_channel_exclusivity(chain, catalog)
    verb_fields = _verb_fields(matches, catalog)
    refuses_unrooted = _refuses_unrooted_path(matches, catalog)
    verbless_serves = verbless_serves_of(matches, catalog.source, "fluent")
    pathless_serves = _pathless_serves(matches, catalog)
    mounts = mount_rules_of(catalog, chain)
    path_join = mounts.path_join if mounts else path_join_of(catalog, mounts=False)
    path_prefix = _path_prefix(matches, path_join, catalog)
    class_dispatch = _class_dispatch(matches, chain, catalog)
    _validate_route_captures(chain, catalog)
    pass_through = pass_through_of(catalog)
    type_carriers = type_carriers_of(catalog)
    call_wrappers = {
        catalog_symbol(wrapper["type"]): wrapper["payload_ctor_arg"]
        for wrapper in matches.get("call_wrappers", [])
    }
    field_sources = field_sources_of(catalog)
    client_base = client_base_of(catalog)
    _validate_options_capture(chain, client_base, catalog)
    response_none_types = _response_none_types(matches, catalog)
    path_fallback = _path_fallback(matches, chain, catalog)
    inbound = catalog.direction == "inbound"
    commands = request_params_of(catalog) if catalog.root_kind is not None else None
    return FluentWords(
        chain=chain,
        mounts=mounts,
        client_base=client_base,
        # An outbound catalog has no handler whose parameters could be read, so the word is
        # not looked at there.
        parameters=parameter_rules(catalog) if inbound and catalog.root_kind is None else None,
        command_params={} if commands is None else commands.calls,
        field_sources=field_sources,
        type_carriers=type_carriers,
        call_wrappers=call_wrappers,
        verb_fields=verb_fields,
        refuses_unrooted=refuses_unrooted,
        verbless_serves=verbless_serves,
        pathless_serves=pathless_serves,
        path_join=path_join,
        path_prefix=path_prefix,
        class_dispatch=class_dispatch,
        pass_through=pass_through,
        method_reads=(
            method_reads(catalog) if inbound and verbless_serves is not None else frozenset()
        ),
        response_none_types=response_none_types,
        path_fallback=path_fallback,
    )


def _chain_alone(chain: ChainWords) -> FluentWords:
    return FluentWords(
        chain=chain,
        mounts=None,
        client_base=None,
        parameters=None,
        command_params={},
        field_sources=None,
        type_carriers=(),
        call_wrappers={},
        verb_fields={},
        refuses_unrooted=False,
        verbless_serves=None,
        pathless_serves=None,
        path_join=None,
        path_prefix=None,
        class_dispatch=None,
        pass_through=None,
        method_reads=frozenset(),
        response_none_types=None,
        path_fallback=None,
    )


def _path_fallback(
    matches: dict[str, Any], chain: ChainWords, catalog: Catalog
) -> PathFallback | None:
    """`matches.path_fallback` and each root's own, checked; None for a catalog whose chains are
    routes, which refuses the word."""
    where = f"loading catalog {catalog.source}"
    declared = validated_word_fallback(matches.get("path_fallback"), where)
    if catalog.root_kind is None:
        # A route's path is no bare name of its handler: only the qualified form (D2).
        if any(root.path_fallback is not None for root in chain.roots) or (
            declared is not None and not declared.qualified
        ):
            raise CatalogError(
                f"loading catalog {catalog.source}: `path_fallback` names a chain's word from its "
                f"handler, which only a `root_kind: entry_point` catalog reads; a route catalog "
                f"may name `{{name: qualified_construct_name}}` for the whole catalog"
            )
        if declared is None:
            return None
    return PathFallback(
        catalog=declared,
        roots=tuple(
            (root.owners, root.method, root.path_fallback)
            for root in chain.roots
            if root.path_fallback is not None
        ),
    )


def _validate_directions(chain: ChainWords, catalog: Catalog) -> None:
    """Refuses a root's own `direction:` (spec 2026-09-21 §4) outside D00's closed set, exactly
    as `single_call` checks a `methods` row's. The walk carries it with the chain; a root that
    declares none keeps the catalog's."""
    for root in chain.roots:
        if root.direction is not None and root.direction not in _DIRECTIONS:
            raise CatalogError(
                f"loading catalog {catalog.source}: root `{root.method}` declares "
                f"`direction: {root.direction}`, which is not one of {', '.join(_DIRECTIONS)} "
                f"— D00's closed sets are closed (NFR-5)"
            )


def _validate_url_channel_exclusivity(chain: ChainWords, catalog: Catalog) -> None:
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


def _response_none_types(matches: dict[str, Any], catalog: Catalog) -> frozenset[str] | None:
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
    return frozenset(catalog_symbol(each) for each in none_types)


def _class_dispatch(
    matches: dict[str, Any], chain: ChainWords, catalog: Catalog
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
    verbs, bypassed = _dispatch_table(matches, catalog)
    changed = _changed_by(matches, catalog)
    members = _member_routes(matches, verbs, catalog)
    return ClassDispatch(
        verbs=tuple(
            (entry.get("name"), entry.get("method"), bool(entry.get("item")), entry.get("path"))
            for entry in verbs
        ),
        bypassed=bypassed,
        item_segment=matches.get("item_segment"),
        path_suffix=matches.get("path_suffix"),
        members=members,
        changed=changed,
    )


def _dispatch_table(
    matches: dict[str, Any], catalog: Catalog
) -> tuple[list[dict[str, Any]], tuple[str, ...]]:
    """`dispatch`'s entries, checked one by one, and the names of `bypassed_by`."""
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
    return verbs, tuple(entry["name"] for entry in bypassed)


def _changed_by(matches: dict[str, Any], catalog: Catalog) -> tuple[str, ...]:
    """The names of `changed_by`."""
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
    return tuple(entry["name"] for entry in changed)


def _member_routes(
    matches: dict[str, Any], verbs: list[dict[str, Any]], catalog: Catalog
) -> tuple[MemberRoute, ...]:
    """`member_routes`, checked with the path parts an entry of it, or of `dispatch` (`verbs`),
    needs beside it."""
    item_segment, path_suffix = matches.get("item_segment"), matches.get("path_suffix")
    members = matches.get("member_routes", [])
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
    return tuple(
        MemberRoute(
            owners=catalog_symbols(entry["fqn"].rpartition(".")[0], str(catalog.source)),
            method=entry["fqn"].rpartition(".")[2],
            method_from=entry["method_from"],
            path_from=entry["path_from"],
            item_from=entry["item_from"],
        )
        for entry in members
    )


def _refuses_unrooted_path(matches: dict[str, Any], catalog: Catalog) -> bool:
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


def _verb_fields(matches: dict[str, Any], catalog: Catalog) -> dict[tuple[str, str], str]:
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


def _pathless_serves(matches: dict[str, Any], catalog: Catalog) -> str | None:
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


def _path_prefix(matches: dict[str, Any], path_join: str | None, catalog: Catalog) -> str | None:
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


def _validate_route_captures(chain: ChainWords, catalog: Catalog) -> None:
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


def _validate_options_capture(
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
