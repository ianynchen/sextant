"""Turns a class handler into one row per method it serves."""

import itertools
import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from typing import Any

from sextant.application.ports.workspace import Workspace
from sextant.application.resolve.base.argument_slots import UNPACKED_SLOT, argument_slot
from sextant.application.resolve.base.dispatch import Dispatch, dispatch_of
from sextant.application.resolve.base.effective_calls import effective_call_sites
from sextant.application.resolve.base.value_index import LITERAL, SYMBOL, Answer
from sextant.application.resolve.engines.fluent.context import DeriveContext, Judged
from sextant.application.resolve.engines.fluent.handlers import blocked_handler, decorator_stack
from sextant.application.resolve.engines.fluent.parts import PATH_TAIL
from sextant.application.resolve.engines.fluent.routers import bound_owners
from sextant.application.resolve.engines.fluent.verbs import narrowed_verbs
from sextant.application.resolve.shapes.arguments import CAPTURED_AT, arg_at, string_value
from sextant.application.resolve.shapes.chain_captures import listed_verbs
from sextant.application.resolve.shapes.chain_match import site_key
from sextant.application.resolve.shapes.chain_words import HANDLER_THROUGH, NARROWED_BY
from sextant.application.resolve.shapes.chains import method_symbols_of
from sextant.application.resolve.shapes.inbound_routes import UNREAD_PREFIX
from sextant.application.resolve.shapes.pass_through import ANSWERS
from sextant.application.resolve.values import (
    CLASS_BODY,
    PRODUCER_CALL,
    producer_paths,
)
from sextant.domain.symbols import (
    PY_SIGNATURE,
    bare_descriptor,
    method_descriptor,
    method_name,
    names_a_type,
    owner_of,
)


@dataclass(frozen=True)
class HandlerRead:
    """The handler argument of one registration, as `class_view` read it."""

    captures: dict[str, Any]
    # The class the catalog states for a handler that is not written (the capture's `absent_value`).
    absent: str | None
    # The call that registers it.
    site: Mapping[str, Any]


def with_tail(path: str, parts: tuple[str | None, ...], suffix: str) -> str:
    """A registered path with the parts a class row adds below it (`item_segment`, a member
    route's own part), joined by `/`, and the `path_suffix` after it. An empty path is left
    out of the join, and an empty join takes no suffix, as the framework builds it (probe:
    `register('', V)` serves `` and `<pk>/`)."""
    joined = "/".join(part for part in (path, *parts) if part)
    return joined + suffix if joined else joined


def class_view(
    captures: dict[str, Any], context: "DeriveContext"
) -> list[tuple[dict[str, Any], "Judged | None", bool]] | Judged | None:
    """A handler that is a class below the catalog's `supertype` (`HANDLER_THROUGH`): where the
    value walk reads the handler argument as such a class, the captures of each row the class
    serves (`_class_rows`), each no surer than `partial` where another path of the value names
    no such class. None where no path does: the handler reads as it always has."""
    absent: str | None = captures[HANDLER_THROUGH]
    supertype = context.words.chain.supertype
    argument = captures.get("handler")
    # A handler argument that is not written, where the catalog states the class the framework
    # then uses (the capture's `absent_value`): the call is the one the `url` was captured at.
    unwritten = argument is None and absent is not None
    placed = captures.get("url") if unwritten else argument
    if not isinstance(placed, dict):
        return None
    at = placed.get(CAPTURED_AT)
    index = context.values
    if at is None or index is None or context.words.class_dispatch is None:
        return None
    site = index.calls.sites.get((str(at[0]), int(str(at[1]))))
    if site is None:
        return None
    handler = HandlerRead(captures, absent, site)
    dispatch = context.resolve.workspace.once(dispatch_of)
    members = context.resolve.workspace.once(_class_members)[0]
    # The handler value, read as a call of it is (Django calls the view): a class below the
    # catalog's `supertype` (`X.as_view()` is `X`, a value model's `returns_receiver`) answers
    # by its methods.
    owners: list[str] = []
    # The stated calls each class's paths passed (`Path.passed`: a helper's
    # `as_view(http_method_names=...)` changes the table as one in the registration does).
    passed: dict[str, list[tuple[str, int]]] = {}
    other = False
    paths = [] if unwritten else producer_paths(index, site, int(at[2]), PRODUCER_CALL)
    for producer, path in paths:
        if context.path is not None and path.joined(context.path) is None:
            continue
        held = producer.ended_at
        if held is not None and _view_class(held, supertype, dispatch, members):
            owners.append(str(held.value))
            # A class read `inexact` (a type not read may define `as_view`, OI-541) leaves
            # every row unsure, as a path that names no class does.
            other = other or held.inexact
            passed.setdefault(str(held.value), []).extend(path.passed())
        else:
            other = True
    if unwritten:
        assert absent is not None
        return _owner_rows([absent], {}, (), handler, None, False, context)
    assert isinstance(argument, dict)
    stack = decorator_stack(index, str(at[0]), argument, context.method_symbols)
    if not owners and stack.blocked is None and absent is not None:
        # A handler that is written and is read as no class below the `supertype` (a class
        # whose library ancestors were not read): the rows of the stated class, none surer
        # than `partial`, since the methods the class itself defines are not known.
        return _owner_rows([absent], {}, (), handler, None, True, context)
    if not owners:
        # A call no value model states, applied to such a class (`own_wrapper(X.as_view())`):
        # which function runs is not read here, as for a function it is applied to.
        if stack.blocked is None:
            return None
        _, row = stack.blocked
        slot = argument_slot(row["arguments"] or [], 0)
        if (
            slot is None
            or slot == UNPACKED_SLOT
            or not any(
                _view_class(producer.ended_at, supertype, dispatch, members)
                for producer, _ in producer_paths(index, row, slot, PRODUCER_CALL)
            )
        ):
            return None
        return blocked_handler(replace(stack, reaches_function=True), context)
    narrowed, unsure = (
        narrowed_verbs(argument, context, paths) if NARROWED_BY in captures else (None, False)
    )
    # The arguments of the calls the handler was made through (`as_view(http_method_names=...)`
    # changes the table: `_class_rows`).
    written = tuple(argument for _, row in stack.calls for argument in row["arguments"] or ())
    return _owner_rows(owners, passed, written, handler, narrowed, other or unsure, context)


def _owner_rows(
    owners: Sequence[str],
    passed: Mapping[str, Sequence[tuple[str, int]]],
    written: tuple[Any, ...],
    handler: HandlerRead,
    narrowed: tuple[str | None, ...] | None,
    unsure: bool,
    context: "DeriveContext",
) -> list[tuple[dict[str, Any], "Judged | None", bool]]:
    """`class_view`'s rows for the classes `owners` that `handler`, one registration's, was
    read as, `written` the arguments of the calls it was made through and `passed` those
    of the calls each class's paths passed; every row no surer than `partial` where `unsure`."""
    assert context.values is not None
    rows: list[tuple[dict[str, Any], Judged | None, bool]] = []
    changed = _changed_router(handler.site, context) or _configured_router(handler.site, context)
    for owner in dict.fromkeys(owners):
        made = {
            "arguments": written
            + tuple(
                argument
                for call in dict.fromkeys(passed.get(owner, ()))
                if (named := context.values.calls.sites.get(call)) is not None
                for argument in named["arguments"] or ()
            )
        }
        for filled, handled, inexact in _class_rows(
            owner,
            made,
            handler.captures,
            context.words.chain.supertype,
            context,
            narrowed,
            owner == handler.absent,
        ):
            # A path of the handler value that names no class, or that allows other methods,
            # leaves every row unsure. So does a registration made on an object of a class the
            # module writes (`_changed_router`).
            rows.append((filled, handled, inexact or unsure or changed))
    return rows


def _changed_router(site: Mapping[str, Any], context: "DeriveContext") -> bool:
    """Whether the registration `site` is made on an object of a class the module writes that
    defines a method of its own, there or in a class of the module it extends (`class
    R(DefaultRouter)` that overrides `get_lookup_regex`, or changes `self.routes` in its
    `__init__`): the class may change which routes a registration gives, in a way a catalog
    cannot state, so no row of it is surer than `partial` (ruled 2026-11-29; the role of
    `bypassed_by` for the object the routes are registered on)."""
    # The catalog's `router_object` whose name the module writes (`sites.site = OwnSite()`)
    # holds an object the module made: its registrations are no surer, by whichever call.
    # shortcut: any write counts, a plain object of the library class too; read the written
    # object's class when a project writes one that defines nothing.
    held = context.words.chain.router_object
    index = context.values
    if (
        held is not None
        and index is not None
        and any(
            held.field in written
            for written in (index.writes.constants, index.edges.writers, index.writes.produced)
        )
    ):
        return True
    owner = site.get("owner") or context.resolve.kept(bound_owners).get(site_key(site))
    dispatch = context.resolve.workspace.once(dispatch_of)
    if owner is None or owner not in dispatch.scanned:
        return False
    members, _, fields = context.resolve.workspace.once(_class_members)
    # The class body itself is a method of the facts, and no method of the class. A field the
    # class body writes changes the object as a method does (`routes = [...]`).
    written = {type_ for type_, name in members if name != CLASS_BODY.rstrip("(")} | {
        owner_of(field) for field in fields
    }
    order, _ = dispatch.order_through_headers(str(owner))
    # Only the classes below the one the catalog declares the registration on: where the module
    # writes that class itself (Home Assistant's `HomeAssistantHTTP`), its methods are the
    # framework's own.
    declared = {owner for root in context.words.chain.roots for owner in root.owners}
    below = itertools.takewhile(lambda type_: type_ not in declared, order)
    return any(type_ in dispatch.scanned and type_ in written for type_ in below)


def _configured_router(site: Mapping[str, Any], context: "DeriveContext") -> bool:
    """Whether the object the registration `site` is made on was built with an argument, for a
    catalog whose paths take a `path_suffix` the object holds (`SimpleRouter(trailing_slash=
    False)` serves `users`, not `users/`): the catalog states the default alone, so a
    construction that writes an argument gives rows no surer than `partial`."""
    table = context.words.class_dispatch
    if table is None or table.path_suffix is None or context.mounts is None:
        return False
    index = context.values
    assert index is not None
    return any(
        made is not None
        and made[0] == "call"
        and bool((index.calls.sites.get((made[1], made[2])) or {}).get("arguments"))
        for made, _ in context.mounts.routers_of(site)
    )


def _view_class(
    held: Answer | None,
    owners: Sequence[str],
    dispatch: Dispatch,
    members: Mapping[tuple[str, str], str],
) -> bool:
    """Whether a value is a class below one of `owners`, or an object of such a class that
    defines no `__call__` in its lookup order (one that does is called, row "A handler that is
    an object"). Such an object answers as its class: a framework that makes the object itself
    (Home Assistant's `register_view`) or calls a class method on it (Flask-RESTful's
    `as_view`) serves the class's methods, and one that calls the object fails, so no program
    that runs registers one there (measured 2026-12-02: `scripts/probes/django_rules.md` "Class views",
    `scripts/probes/flask_rules.md` "Flask-RESTful", `scripts/probes/aiohttp_server_rules.md`)."""
    if (
        held is None
        or held.declared
        or held.kind != LITERAL
        or held.literal_kind != SYMBOL
        or not names_a_type(str(held.value))
        or not is_below(str(held.value), owners, dispatch)
    ):
        return False
    if held.class_object:
        return True
    order, unread = dispatch.order_through_headers(str(held.value))
    return unread is None and not any((type_, "__call__") in members for type_ in order)


def is_below(owner: str, owners: Sequence[str], dispatch: Dispatch) -> bool:
    """Whether the type `owner` is one of `owners` or has one among its read ancestors."""
    pending, seen = [owner], set()
    while pending:
        type_ = pending.pop()
        if type_ in owners:
            return True
        if type_ not in seen:
            seen.add(type_)
            pending.extend(str(ancestor) for ancestor, _, _ in dispatch.ancestors.get(type_, ()))
    return False


def _class_rows(
    owner: str,
    row: Mapping[str, Any],
    captures: dict[str, Any],
    framework: Sequence[str],
    context: "DeriveContext",
    narrowed: tuple[str | None, ...] | None = None,
    stated: bool = False,
) -> list[tuple[dict[str, Any], Judged | None, bool]]:
    """The rows the class `owner` serves through the call `row` (D02 §2's `fluent` style), each
    as its captures, its handler and whether it is no surer than `partial`. Each member is
    looked up in the class's lookup order (`Dispatch.order_through_headers`), on the types whose
    methods were read, the module's and the libraries' class bodies; one the `supertype`
    itself defines is the framework's own answer and never a row. A `bypassed_by` method the
    class's chain defines, down to the `supertype`'s own, replaces the dispatch unless it
    calls the method it overrides on its parent on some path (a `special` call of its name in
    its body, a module's or a library's alike; the servlet precedent): the first that does not
    is one row serving any method, that method the handler. One whose body was not read leaves
    the rows `partial`. An `annotations` call wrapping the registration narrows the rows
    (`_narrowed_rows`).
    Otherwise one row per `dispatch` method the class defines, that method the handler. Every
    row is `partial` where the order meets a type whose methods were not read (it may define
    more), where a bypass is a library's whose body was not read, or where the class writes a
    `bypassed_by` member as a value or the call passes one as a keyword (the table is changed
    in a way not read here), or where a class of the module on the chain defines a
    `changed_by` method (it builds the routes itself). A class read of no row past such a type
    is one row naming no method. A class of no method row whose bypass was not read is that bypass's any-method row,
    `partial`. `stated`: `owner` is the class the catalog names for a handler that is not
    written (the capture's `absent_value`), so the table is its own: every entry is a row, the
    handler named where the class's methods were read, and the class not read leaves no row
    unsure."""
    assert context.words.class_dispatch is not None
    assert context.values is not None
    dispatch = context.resolve.workspace.once(dispatch_of)
    members, read, fields = context.resolve.workspace.once(_class_members)
    table = context.words.class_dispatch
    order, unread = dispatch.order_through_headers(owner)
    if unread is None:
        unread = next((type_ for type_ in order if type_ not in read), None)
    if unread is not None:
        # Past a type not read the order is not known: the read types' own order stands for
        # it, every row `partial`, since that type may define the members itself (OI-541).
        order = [type_ for type_ in dispatch.order_past_unread(owner) if type_ in read]
    inexact = (
        (unread is not None and unread not in framework and not stated)
        or any(
            name in {argument.get("keyword") for argument in row["arguments"] or ()}
            or any(f"{type_}{name}." in fields for type_ in order if type_ not in framework)
            for name in table.bypassed
        )
        or any(
            type_ in dispatch.scanned and (type_, name) in members
            for type_ in order
            for name in table.changed
        )
    )

    def defined(name: str) -> str | None:
        for type_ in order:
            if (type_, name) in members:
                return None if type_ in framework else members[(type_, name)]
        return None

    base = {
        key: value for key, value in captures.items() if key not in (HANDLER_THROUGH, NARROWED_BY)
    }
    # The first bypass whose body was not read: where the class serves no method row, it is
    # what runs, and may answer every method itself (OI-549).
    unread_bypass: str | None = None
    for name in table.bypassed:
        # Every override on the chain, in lookup order, down to the `supertype`'s own: each
        # one that hands the request back (`super().<name>(...)` on some path; what it answers
        # on another is the handler's own behaviour, as a pass-through decorator's) lets the
        # next one run; the first one read that does not is the one that answers.
        for type_ in order:
            if type_ in framework:
                break
            symbol = members.get((type_, name))
            if symbol is None:
                continue
            # A library class a module class extends has its bodies read too (ruling
            # 2026-11-23, option B): its method is then a declared one, read alike.
            if type_ in dispatch.scanned or bare_descriptor(symbol) in dispatch.declared:
                delegates = any(
                    site["invoke_kind"] == "special" and site["name"] == name
                    for site in context.facts.sites_by_caller.get(symbol, ())
                )
            else:
                inexact = True
                unread_bypass = unread_bypass or symbol
                continue
            if not delegates:
                return _narrowed_rows([(base, Judged(symbol, ANSWERS), inexact)], narrowed)
    tailed = table.item_segment is not None or table.path_suffix is not None

    def tail(*parts: str | None) -> dict[str, Any]:
        """The path parts a row adds below the registered path (`with_tail`)."""
        return {PATH_TAIL: (tuple(parts), table.path_suffix or "")} if tailed else {}

    rows: list[tuple[dict[str, Any], Judged | None, bool]] = [
        (
            {
                **base,
                **({} if verb is None else {"http_method": verb}),
                **tail(table.item_segment if item else None, part),
            },
            Judged(symbol, ANSWERS),
            inexact,
        )
        for name, verb, item, part in table.verbs
        for symbol in [None if name is None else defined(name)]
        if name is None or symbol is not None or stated
    ]
    for symbol, verbs, item_part, own, unsure in _member_routes(order, framework, members, context):
        rows.extend(
            (
                {
                    **base,
                    "http_method": verb,
                    **tail(table.item_segment if item_part else None, own),
                },
                Judged(symbol, ANSWERS),
                inexact or unsure,
            )
            for verb in verbs
        )
    if not rows and unread is not None and unread not in framework:
        return _narrowed_rows([(base, Judged(None, ANSWERS), True)], narrowed)
    if not rows and unread_bypass is not None:
        return _narrowed_rows([(base, Judged(unread_bypass, ANSWERS), True)], narrowed)
    return _narrowed_rows(rows, narrowed)


def _member_routes(
    order: Sequence[str],
    framework: Sequence[str],
    members: Mapping[tuple[str, str], str],
    context: "DeriveContext",
) -> list[tuple[str, tuple[str | None, ...], bool, str, bool]]:
    """The routes the methods of a class are by a `member_routes` decorator (`@action(detail=
    True, methods=['post'], url_path='set')` on a viewset method): for each name, the first
    type of the lookup order that defines it, where that method carries the decorator; as its
    symbol, its methods (`method_from`), whether it serves an item (`item_from`, a written
    `True` or `False`), its own path part (`path_from`, the method's name where the argument
    is not written), and whether a part was not read (the row is `partial`: its methods are
    then none, or its path part the hole)."""
    table = context.words.class_dispatch
    assert table is not None
    if not table.members:
        return []
    decorated = context.resolve.workspace.once(_decorated_members)
    found: list[tuple[str, tuple[str | None, ...], bool, str, bool]] = []
    seen: set[str] = set()
    for type_ in order:
        if type_ in framework:
            continue
        for (owner, name), symbol in sorted(members.items()):
            if owner != type_ or name in seen:
                continue
            seen.add(name)
            for made in decorated.get(bare_descriptor(symbol), ()):
                entry = next(
                    (
                        one
                        for one in table.members
                        if one.method == made["name"] and made.get("owner") in one.owners
                    ),
                    None,
                )
                if entry is None:
                    continue
                listed = listed_verbs(entry.method_from, dict(made))
                verbs = listed if isinstance(listed, tuple) else (listed,)
                read = tuple(
                    dict.fromkeys(
                        string_value(dict(verb)) if isinstance(verb, Mapping) else verb
                        for verb in verbs
                    )
                )
                item = arg_at(made["arguments"], entry.item_from)
                path = arg_at(made["arguments"], entry.path_from)
                # An empty `url_path` is the method's name too (the framework's `or`).
                own = (
                    name
                    if path is None
                    else (string_value(path) if string_value(path) != "" else name)
                )
                unsure = (
                    not read
                    or any(verb is None for verb in read)
                    or item is None
                    or item.get("kind") != "boolean"
                    or own is None
                )
                found.append(
                    (
                        symbol,
                        tuple(verb for verb in read if verb is not None) or (None,),
                        bool(item is not None and item.get("value")),
                        UNREAD_PREFIX if own is None else own,
                        unsure,
                    )
                )
    return found


def _decorated_function(
    site: Mapping[str, Any], by_result: Mapping[int, Mapping[str, Any]], depth: int = 0
) -> str | None:
    """The function a decorator call is applied to, bare: its first argument, or what the call
    that made that argument is applied to (a decorator below it), four deep at most."""
    first = argument_slot(site["arguments"] or [], 0)
    if first is None or first == UNPACKED_SLOT or depth > 4:
        return None
    argument = site["arguments"][first]
    if argument.get("kind") == "lambda" and argument.get("symbol"):
        return bare_descriptor(str(argument["symbol"]))
    below = (
        by_result.get(int(str(argument["source"]))) if argument.get("source") is not None else None
    )
    return None if below is None else _decorated_function(below, by_result, depth + 1)


def _decorated_members(workspace: "Workspace") -> dict[str, list[Mapping[str, Any]]]:
    """Each method a class body decorates, bare, with the calls that made its decorators
    (`@action(...)` is `action(...)` and a `__call__` of its result on the function, D00 §5):
    the makers of every `__call__` whose first argument is the function, or is what another
    call in the same body gives (a decorator below it in the stack, `@atomic` or
    `@schema(...)`: what it is applied to is its first argument). Read once per workspace."""
    sites = effective_call_sites(workspace)
    by_method: dict[str, dict[int, Mapping[str, Any]]] = {}
    for site in sites:
        by_method.setdefault(str(site["caller"]), {})[int(str(site["ordinal"]))] = site
    found: dict[str, list[Mapping[str, Any]]] = {}
    for method, own in by_method.items():
        if CLASS_BODY not in method:
            continue
        by_result = {
            int(str(made["result"])): made
            for made in own.values()
            if made.get("result") is not None
        }

        for call in own.values():
            maker = (
                by_result.get(int(str(call["receiver"])))
                if call.get("receiver") is not None
                else None
            )
            if call["name"] != "__call__" or maker is None:
                continue
            decorates = _decorated_function(call, by_result)
            if decorates is not None:
                found.setdefault(decorates, []).append(maker)
    return found


def _narrowed_rows(
    rows: list[tuple[dict[str, Any], Judged | None, bool]], narrowed: tuple[str | None, ...] | None
) -> list[tuple[dict[str, Any], Judged | None, bool]]:
    """A class's rows where a call `annotations` names wraps the registration (`narrowed_verbs`):
    each verb row the narrowing allows, and an any-method row as one row per allowed method.
    Unchanged where no such call wraps it."""
    if narrowed is None:
        return rows
    kept: list[tuple[dict[str, Any], Judged | None, bool]] = []
    for captures, handled, inexact in rows:
        if "http_method" not in captures:
            kept.extend(({**captures, "http_method": verb}, handled, inexact) for verb in narrowed)
        elif captures["http_method"] in narrowed or None in narrowed:
            kept.append(
                (
                    captures if None not in narrowed else {**captures, "http_method": None},
                    handled,
                    inexact,
                )
            )
    return kept


def _class_members(
    workspace: "Workspace",
) -> tuple[dict[tuple[str, str], str], frozenset[str], frozenset[str]]:
    """Each method whose body or header was read, by its bare type and name, as its full symbol
    (one of that name on that type alone); the types whose methods were read: the module's
    (`Dispatch.declared`) and the libraries' class bodies a header lists (`type_header_bodies`);
    and every field declared, bare. Read once per workspace."""
    dispatch = workspace.once(dispatch_of)
    symbols = workspace.once(method_symbols_of)
    found: dict[tuple[str, str], str | None] = {}
    read: set[str] = set(dispatch.scanned)

    def add(type_: str, name: str, symbol: str) -> None:
        key = (type_, name)
        found[key] = symbol if found.get(key, symbol) == symbol else None

    for bare in dispatch.declared:
        type_ = owner_of(bare)
        if type_ is not None and bare in symbols:
            add(type_, method_name(bare), symbols[bare])
    for header in workspace.query("type_header_bodies"):
        full = str(header["symbol"])
        type_ = bare_descriptor(full)
        prefix = full[: len(full) - len(type_)]
        listed = header["methods"]
        listed = json.loads(listed) if isinstance(listed, str) else listed
        read.add(type_)
        for entry in listed if isinstance(listed, list) else ():
            name = str(entry["name"])
            # Python's one method descriptor: a header lists its methods by name alone.
            symbol = prefix + method_descriptor(type_, name, PY_SIGNATURE)
            add(type_, name, symbol)
    fields = frozenset(bare_descriptor(str(row["symbol"])) for row in workspace.query("fields"))
    return (
        {key: symbol for key, symbol in found.items() if symbol is not None},
        frozenset(read),
        fields,
    )
