"""Derives routes declared wholly in configuration."""

import json
from typing import Any

from sextant.application.ports.catalogs import Catalog
from sextant.application.ports.workspace import Workspace
from sextant.application.resolve.engines.config_join.rows import addressed, binding_row
from sextant.application.resolve.engines.config_join.words import (
    GATHER_LIST_TAIL_FLAG,
    GATHERS,
    INDEXED,
)
from sextant.application.resolve.rules.agreed_config import config_values
from sextant.domain.closed_sets import Direction

# The served any-path pattern a route naming no path serves (the DSL sibling's rule,
# spec §7 case 3 as ruled for the combinator: a host-only route serves every path).
_ANY_PATH = "/**"
_ENVIRONMENT_DIVERGENCE = "environment_divergence"


# --- job 1, the third address form: `indexed:` (spec 2026-09-21 §7b) ------


class _Predicate:
    """One predicate of an item, parsed and NOT yet interpreted: its name and its
    arguments as the framework's own definition holds them (CP-29 row 3: a name and
    a `Map<String, String>` of args, positional ones keyed `<positional>N`). `name` is
    None for a spelling the framework itself refuses — a shortcut with no `=`."""

    __slots__ = ("args", "name")

    def __init__(self, name: str | None, args: dict[str, str]) -> None:
        self.name = name
        self.args = args


class _Item:
    """One `<prefix>[N]` item: the values every environment agreed on, by field; the
    fields declared and resolved NOWHERE (a placeholder no environment answers —
    `unread`, rendered unresolved); and the keys environments answer DIFFERENTLY
    (`diverged` — no row, one question). Read once for `run` and `gaps` alike."""

    __slots__ = ("diverged", "index", "unread", "values")

    def __init__(self, index: int) -> None:
        self.index = index
        self.values: dict[str, str] = {}
        self.unread: set[str] = set()
        self.diverged: dict[str, dict[str, str | None]] = {}


def _indexed_items(
    config: dict[str, dict[str, str | None]], catalog: Catalog
) -> tuple[str, list[_Item]]:
    """Every item under the block's prefix, in index order, with only the fields the
    block reads — the predicate list and the peer field. `id`, `order`, `metadata` and
    `filters[…]` are not read: the served path is the predicate's, and a filter that
    rewrites it changes the UPSTREAM path (spec §7b's stated boundary). Each read key
    is settled across environments three ways — `agreed_value_of`'s one answer, split (fix
    round 1): one value everywhere is the value; a value in SOME environments, or two
    values, is true divergence (`diverged` — `run` mints nothing for the item, `gaps`
    files the question); declared and unresolved EVERYWHERE — `uri: ${ORDERS_URL}`
    with no environment answering — is `unread`, and the field renders unresolved
    while the item's other rows are minted."""
    block = catalog.matches[INDEXED]
    prefix = str(block["prefix"]) + "["
    predicates = str(block["item"]["predicates"]["field"]) + "["
    peer = str(block["item"]["peer"]["field"])
    items: dict[int, _Item] = {}
    for key, per_environment in config.items():
        if not key.startswith(prefix):
            continue
        close = key.find("].", len(prefix))
        if close < 0 or not key[len(prefix) : close].isdigit():
            continue
        index = int(key[len(prefix) : close])
        field = key[close + 2 :]
        if not (field.startswith(predicates) or field == peer):
            continue
        item = items.setdefault(index, _Item(index))
        distinct = set(per_environment.values())
        if len(distinct) > 1:
            item.diverged[key] = per_environment
        elif distinct == {None}:
            item.unread.add(field)
        elif distinct:
            item.values[field] = str(distinct.pop())
    return str(block["prefix"]), [items[index] for index in sorted(items)]


def _predicates_of(item: _Item, block: dict[str, Any]) -> list[_Predicate]:
    """The item's predicate list, in `[M]` order, each in either spelling: a scalar at
    `predicates[M]` is a shortcut string; `predicates[M].name` plus
    `predicates[M].args.<k>` is the map form, its args taken as written."""
    field = str(block["item"]["predicates"]["field"])
    positional = str(block["item"]["predicates"]["positional"])
    by_index: dict[int, _Predicate] = {}
    for key, value in item.values.items():
        if not key.startswith(field + "["):
            continue
        close = key.find("]", len(field) + 1)
        index = int(key[len(field) + 1 : close])
        rest = key[close + 1 :]
        if rest == "":
            by_index[index] = _shortcut(value, positional)
        elif rest == ".name":
            by_index.setdefault(index, _Predicate(None, {})).name = value
        elif rest.startswith(".args."):
            by_index.setdefault(index, _Predicate(None, {})).args[rest[len(".args.") :]] = value
    return [by_index[index] for index in sorted(by_index)]


def _shortcut(spelling: str, positional: str) -> _Predicate:
    """The `shortcut` grammar (CP-29 row 3): the name is everything before the FIRST
    `=` — none, and the framework refuses the definition, so the name is None here —
    and each `,`-separated token after it is a positional argument, trimmed, empties
    dropped, keyed `<positional>N` in order."""
    at = spelling.find("=")
    if at <= 0:
        return _Predicate(None, {})
    tokens = [token.strip() for token in spelling[at + 1 :].split(",")]
    return _Predicate(
        spelling[:at],
        {f"{positional}{n}": token for n, token in enumerate(t for t in tokens if t)},
    )


def _fields_of(
    predicate: _Predicate, rule: dict[str, Any], positional: str
) -> dict[str, list[str]] | None:
    """The predicate's arguments bound onto the rule's declared field order (CP-29 row
    7), or None where they cannot be read as one binding. Under `gather: list` /
    `list_tail_flag` the framework's normaliser reads `args.values()` and tests NO key
    (`ShortcutType$2`/`$3.normalize`, CP-29 row 7) — so EVERY argument is collected:
    the positional `<positional>K` by K, then the remaining keys in flattened order
    (`k[N]` by N, then by name — `args.patterns: [/a/**, /b/**]` reaches here as
    `patterns[0]`, `patterns[1]`; `args.pattern: /x/**` as one value under a key the
    framework would not have tested either), into a list under field 0. A map-form
    scalar is ONE value, never split on `,` (fix round 1: the split was unmeasured;
    the binder wraps a scalar in a one-element list).

    The tail flag is found by VALUE, not by position (fix round 2). The framework
    hands the LAST value to the flag when it parses as a boolean, but `resolved_config`
    carries no declaration order (`ORDER BY environment, key`; an OI for the docs
    round), so which value the author wrote last is unknowable here — the documented
    map form `{patterns: /foo/**, matchTrailingSlash: false}` sorts as `[false,
    /foo/**]` by key. So: among the gathered values, the one that is literally
    `true`/`false` (case-insensitive, as `Boolean.parseBoolean` reads it) is the flag
    (field 1) wherever it sits, and the rest are the list. Two or more boolean
    literals, or a boolean literal in a gather that has no tail flag, is a binding
    this engine cannot settle — None, never a choice; so is a gather left with NO value
    once the flag is taken (`Path=true`): the factory over an empty list matches
    nothing, and the route is unreachable rather than served everywhere. Without
    `gather` (`DEFAULT`)
    positional K is field K and a named key binds to its own field."""
    order = [str(name) for name in rule["args"]]
    gather = rule.get("gather")
    indexed = sorted(
        (int(key[len(positional) :]), value)
        for key, value in predicate.args.items()
        if key.startswith(positional) and key[len(positional) :].isdigit()
    )
    values = [value for _, value in indexed]
    fields: dict[str, list[str]] = {}
    if gather in GATHERS:
        values.extend(
            value
            for _, value in sorted(
                (_flattened_order(key), value)
                for key, value in predicate.args.items()
                if not (key.startswith(positional) and key[len(positional) :].isdigit())
            )
        )
        flags = [value for value in values if value.lower() in ("true", "false")]
        if len(flags) > 1 or (flags and gather != GATHER_LIST_TAIL_FLAG):
            return None
        if flags:
            fields[order[1]] = flags
            values = [value for value in values if value.lower() not in ("true", "false")]
        if not values:
            # The predicate was declared and gathers nothing (`Path=true`, a flag and no
            # pattern; fix round 3): the framework's factory over an empty list matches
            # nothing, so the route is unreachable — unread, never the any-path row a
            # route with NO such predicate serves.
            return None
        fields[order[0]] = values
        return fields
    for n, value in enumerate(values):
        if n < len(order):
            fields[order[n]] = [value]
    for key, value in predicate.args.items():
        if key in order:
            fields[key] = [value]
    return fields


def _flattened_order(key: str) -> tuple[str, int]:
    """`(base, N)` for a flattened list key `base[N]`, `(key, -1)` for a bare one —
    the order the config layer wrote a list in (`ingress/read/yaml_config.py`)."""
    if key.endswith("]") and "[" in key:
        base, _, index = key[:-1].rpartition("[")
        if index.isdigit():
            return (base, int(index))
    return (key, -1)


def derive_indexed(workspace: Workspace, catalog: Catalog) -> None:
    """One inbound row per (pattern × verb) and one outbound row per target, per item
    no environment answers differently. The rows carry no handler and no caller — a
    route declared in configuration dispatches to no method — so their identity is the
    address alone, and their requirements join the stash by `None == None`
    (`request_requirements._from_stash`). A predicate whose name the block does not
    read — neither the path, the verbs, a requirement nor a pass-through — narrows the
    served set in a way nothing here can read, and every row of that item says
    `unresolved` with the address it did read (§8: unresolved is an answer, invention
    is not); the framework's own refusal (a shortcut with no `=`) is the same answer;
    a predicate resolved in no environment is unread — the item's INBOUND rows say
    `unresolved` (the target is untouched: it was read), and where no pattern was read
    at all the path is NULL rather than the any-path pattern (nothing here names an
    address). A verb that is not one verb — a map-form scalar still carrying the
    grammar's `,` — is unread the same way: `method` NULL, the inbound row
    `unresolved` (the framework binds a method that matches nothing; publishing it as
    a verb would be a phantom). The target is written VERBATIM with `peer` NULL
    — a routing destination the framework resolves, kept whole (D02), exactly as the
    DSL sibling publishes it — or NULL and `unresolved` where no environment resolved
    it.

    Two items collapsing to ONE address (fix round 1; spec 2026-09-19 §4d, the
    combinator's `_shared` rule restated): two header-versioned routes on `/api/**`
    are two ways the framework may dispatch one address, and a request satisfying
    EITHER is served — so the row's requirements are those every alternative makes
    (an intersection, in the first item's order), and any unresolved alternative
    makes the row unresolved."""
    block = catalog.matches[INDEXED]
    item_block = block["item"]
    predicates_field = str(item_block["predicates"]["field"]) + "["
    positional = str(item_block["predicates"]["positional"])
    path_rule, method_rule = item_block["path"], item_block["method"]
    requirement_rules: dict[str, dict[str, Any]] = item_block.get("requirements", {})
    pass_through = {str(name) for name in item_block.get("pass_through", [])}
    # The verbs a route means when it names none (`combinator`'s own word, same spelling).
    # **The OUTBOUND target row is deliberately not fanned**: it is one forwarding
    # destination, and eight rows naming `lb://vets-service` would say one thing eight
    # times. The inbound rows are the endpoints the module SERVES, which is what a reader
    # asks about by method.
    # Off `matches` itself, which is where `combinator` reads it — the two spellings of
    # one gateway route must not need two declarations.
    all_methods = [str(verb) for verb in catalog.matches.get("all_methods", [])]
    peer_field = str(item_block["peer"]["field"])
    peer_direction = str(item_block["peer"].get("direction", catalog.direction))
    inbound = str(Direction.INBOUND)
    config = config_values(workspace)
    _, items = _indexed_items(config, catalog)
    # Insertion-ordered by wire identity: a later item on an address already minted
    # folds into the row rather than adding one or being dropped.
    minted: dict[tuple[str, str | None, str | int], _Minted] = {}
    for item in items:
        if item.diverged:
            continue
        patterns: list[str | None] = []
        verbs: list[str | None] = []
        requirements: list[tuple[str, str, str | None]] = []
        # `resolved` is the ITEM's: an unknown predicate name unsettles every row of it
        # (spec §7b). `served` is the inbound rows' alone: a predicate or a verb nobody
        # could read leaves the address in doubt and says nothing about the target.
        resolved = True
        served = not any(field.startswith(predicates_field) for field in item.unread)
        for predicate in _predicates_of(item, block):
            rule = (
                path_rule
                if predicate.name == path_rule["name"]
                else method_rule
                if predicate.name == method_rule["name"]
                else requirement_rules.get(str(predicate.name))
            )
            if rule is None:
                if predicate.name not in pass_through:
                    resolved = False
                continue
            fields = _fields_of(predicate, rule, positional)
            if fields is None:
                # A binding the engine could not settle (two flag literals, a flag
                # where none is declared): the address is in doubt, the target is not.
                served = False
            elif rule is path_rule:
                patterns.extend(fields.get(str(path_rule["args"][0]), []))
            elif rule is method_rule:
                for spelled in fields.get(str(method_rule["args"][0]), []):
                    if "," in spelled:
                        served = False
                    elif spelled not in verbs:
                        verbs.append(spelled)
            else:
                name = fields.get(str(rule["args"][0]))
                value = fields.get(str(rule["args"][1])) if len(rule["args"]) > 1 else None
                if name:
                    requirements.append((str(rule["kind"]), name[0], value[0] if value else None))
                else:
                    resolved = False
        if not patterns:
            patterns = [_ANY_PATH] if served else [None]
        for pattern in patterns:
            path = None if pattern is None else addressed(pattern, catalog.protocol, inbound)
            # **A route that declared no verb is one row per method the catalog says it
            # serves** (`matches.all_methods`), which is `combinator.engine._fanned`'s rule
            # applied to the config form of the same declaration — the two spellings of a
            # gateway route must not read differently. A catalog declaring no
            # `all_methods` keeps the single `method` NULL row it always had, so nothing
            # moves for the config catalogs that are not routers.
            #
            # `served` is deliberately NOT part of this: a route whose predicates could not
            # be read is one unresolved row, not eight. Fanning out a row the engine could
            # not settle would present one doubt as eight facts, which is the mistake
            # `_fanned` states for a poisoned route.
            fanned = verbs or (list(all_methods) if served else []) or [None]
            for verb in fanned:
                _mint(minted, catalog, inbound, verb, path, resolved and served, requirements)
        if peer_field in item.unread:
            _mint(minted, catalog, peer_direction, None, None, False, [])
        target = item.values.get(peer_field)
        if target is not None:
            destination = addressed(target, catalog.protocol, peer_direction)
            _mint(minted, catalog, peer_direction, None, destination, resolved, [])
    rows = [each.row for each in minted.values()]
    stash = [
        {
            "caller": None,
            "handler": None,
            "method": each.row["method"],
            "path": each.row["path"],
            "catalog_id": catalog.id,
            "kind": kind,
            "name": name,
            "value": value,
            "requirement": "required",
            "resolution": "resolved",
            "evidence": "compiler",
        }
        for each in minted.values()
        for kind, name, value in each.requirements
    ]
    workspace.derive("call_endpoints", rows=rows)
    if stash:
        workspace.derive("route_requirements_insert", rows=stash)


class _Minted:
    """One row on its way to `call_endpoints` and the requirements every item that
    collapsed onto it makes."""

    __slots__ = ("requirements", "row")

    def __init__(
        self, row: dict[str, Any], requirements: list[tuple[str, str, str | None]]
    ) -> None:
        self.row = row
        self.requirements = requirements


def _mint(
    minted: dict[tuple[str, str | None, str | int], _Minted],
    catalog: Catalog,
    direction: str,
    method: str | None,
    path: str | None,
    resolved: bool,
    requirements: list[tuple[str, str, str | None]],
) -> None:
    """Adds one row, or folds it into the row of the same identity: the requirements
    the two have in common, in the kept row's order (`combinator.engine._shared`'s rule —
    only a demand every alternative makes is one the framework enforces at that
    address), and `unresolved` if either is. A row with no address never collapses
    (SQL's `NULL = NULL` is unknown, and each is its own unread declaration) and
    carries NO requirement (fix round 2): a demand on an address nobody read states
    nothing useful, and the requirements pass keys the stash on `path`, so two such
    rows' demands would both land on whichever one it read last."""
    resolution = "resolved" if resolved else "unresolved"
    # A NULL address is keyed by its own ordinal, so it never collapses.
    identity = (direction, method, len(minted) if path is None else path)
    kept = minted.get(identity)
    if kept is None:
        minted[identity] = _Minted(
            _indexed_row(catalog, direction, method, path, resolution),
            [] if path is None else list(requirements),
        )
        return
    kept.requirements = [each for each in kept.requirements if each in requirements]
    if not resolved:
        kept.row["resolution"] = "unresolved"


def _indexed_row(
    catalog: Catalog, direction: str, method: str | None, path: str | None, resolution: str
) -> dict[str, Any]:
    """`binding_row`'s shape with the verb the item's method predicate named and the
    resolution the item's predicates earned — the one place this style writes a
    resolved address under `unresolved`, because the address WAS read and the
    predicate beside it was not."""
    return {
        **binding_row(catalog, catalog.protocol, direction, path, None, None),
        "method": method,
        "resolution": resolution,
    }


def indexed_questions(workspace: Workspace, catalog: Catalog) -> list[dict[str, Any]]:
    """One `environment_divergence` question per item some environment answers
    differently (spec §7b: a route that differs between environments is one question,
    no row) — keyed on the item's own prefix key, every disagreeing key and its
    per-environment values as the candidates, the shape `derived_resource.gaps` files
    for a base path."""
    config = config_values(workspace)
    prefix, items = _indexed_items(config, catalog)
    rows: list[dict[str, Any]] = []
    for item in items:
        if not item.diverged:
            continue
        keys = sorted(item.diverged)
        rows.append(
            {
                "protocol": catalog.protocol,
                "method": None,
                "path": f"{prefix}[{item.index}]",
                "question": _ENVIRONMENT_DIVERGENCE,
                "candidates": json.dumps(
                    [
                        {"key": key, "values": dict(sorted(item.diverged[key].items()))}
                        for key in keys
                    ],
                    sort_keys=True,
                    separators=(",", ":"),
                ),
                "evidence": f"{', '.join(f'`{key}`' for key in keys)} differs between environments",
            }
        )
    return rows
