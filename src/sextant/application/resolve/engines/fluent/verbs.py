"""Reads the verbs a chain serves."""

from collections.abc import Mapping, Sequence
from dataclasses import replace
from typing import Any

from sextant.application.resolve.base.value_index import ABSENT, LITERAL, STRING
from sextant.application.resolve.engines.fluent.context import DeriveContext
from sextant.application.resolve.engines.fluent.handlers import decorator_stack, making_call
from sextant.application.resolve.shapes.arguments import CAPTURED_AT, string_value
from sextant.application.resolve.shapes.chain_captures import listed_verbs, resolve_captures
from sextant.application.resolve.shapes.chain_context import ChainEnd
from sextant.application.resolve.shapes.chain_match import matching_root
from sextant.application.resolve.shapes.chain_words import VERBS_TO_READ, respell_verb
from sextant.application.resolve.shapes.member_values import static_field_value
from sextant.application.resolve.values import Path, Producer, resolve_positions_on_paths


def root_verb(end: ChainEnd, context: "DeriveContext") -> str | None:
    """The verb the chain's ROOT call named — `get("bad")`'s GET, `route(PUT, "bad")`'s PUT —
    or None for a root naming none (`route("bad")`), read as the root walk read it."""
    root = matching_root(dict(end.root), context.roots) if end.root else None
    if root is None or "http_method" not in root["captures"]:
        return None
    captured = resolve_captures({"http_method": root["captures"]["http_method"]}, dict(end.root))
    verb = captured["http_method"]
    # A verb list (N8) names the root's verb only where it holds exactly one.
    if isinstance(verb, tuple):
        verb = verb[0] if len(verb) == 1 else None
    return captured_verb(verb, context)


def root_method_kind(end: ChainEnd, context: "DeriveContext") -> str | None:
    """`root_verb`'s marker (Vert.x spec §3a): `verbless_serves` for a root that names no verb
    (`route("bad")` answers every verb), None for one that names a verb, read or not, and for
    a root the catalog's roots do not match, whose verb nobody read."""
    root = matching_root(dict(end.root), context.roots) if end.root else None
    if root is None or "http_method" in root["captures"]:
        return None
    return context.verbless_serves


def captured_verb(argument: Any, context: "DeriveContext") -> str | None:
    """One verb a chain captured: a literal the catalog spelled is that literal; one read off
    an argument (`A-C2`) is the string it reads as, or the static field `verb_values` names,
    and None where nothing could read it — the honest gap, not the root's default."""
    if isinstance(argument, str):
        return argument
    return string_value(argument) or static_field_value(argument, context.verb_fields)


def narrowed_verbs(
    handler: Any,
    narrowing: Sequence[Mapping[str, Any]],
    context: "DeriveContext",
    paths: Sequence[tuple[Producer, Path]],
) -> tuple[tuple[str | None, ...] | None, bool]:
    """The methods a handler serves where it passed a call `annotations` names (D02 §2's
    `fluent` style), read on each path of the handler value (`paths`, `handler_paths_of`): the
    stated calls the value walk passed through on that path (`Path.passed`), and on a path the
    walk read to no function, the calls written between the registration and the def as well
    (`decorator_stack`), which the walk did not reach. On one path, each such call's methods,
    intersected where several apply (each allows a method or refuses it), in the order of the
    outermost; an unread method list is no method at all (one row, `unresolved`). None where no
    path passed such a call: the route stays as its root declared it.

    Where the paths give different methods (a decorator that applies `require_POST` on one
    branch only), every method of every path, or None, the any-method row, where a path passed
    no such call; and True: no row is surer than `partial`, as a path of a class view's handler
    value that names no class leaves every row unsure (`class_view`)."""
    argument = handler[0] if isinstance(handler, tuple) and handler else handler
    at = argument.get(CAPTURED_AT) if isinstance(argument, dict) else None
    index = context.values
    if at is None or index is None:
        return None, False
    written: list[tuple[str, int]] | None = None
    found: list[tuple[str | None, ...] | None] = []
    for producer, path in paths:
        if context.path is not None and path.joined(context.path) is None:
            continue
        calls = list(path.passed())
        if producer.ended_at is None:
            if written is None:
                stack = decorator_stack(index, str(at[0]), argument, context.method_symbols)
                written = [
                    (method, int(str(named["ordinal"])))
                    for method, row in stack.calls
                    if (
                        named := making_call(index, method, row)
                        if row["name"] == "__call__"
                        else row
                    )
                    is not None
                ]
            calls.extend(written)
        sets: list[tuple[str | None, ...]] = []
        for call in dict.fromkeys(calls):
            named = index.sites.get(call)
            entry = (
                None
                if named is None
                else next(
                    (
                        one
                        for one in narrowing
                        if one["method"] == named["name"] and named.get("owner") in one["owners"]
                    ),
                    None,
                )
            )
            if entry is not None and named is not None:
                sets.append(_narrowing_verbs(entry["http_method"], named, context, path))
        found.append(
            None
            if not sets
            else (None,)
            if any(None in one for one in sets)
            else tuple(verb for verb in sets[0] if all(verb in one for one in sets[1:]))
        )
    distinct = list(dict.fromkeys(found))
    if len(distinct) <= 1:
        return (distinct[0] if distinct else None), False
    if None in distinct:
        return None, True
    return tuple(dict.fromkeys(verb for one in distinct if one is not None for verb in one)), True


def _narrowing_verbs(
    declared: Any, row: Mapping[str, Any], context: "DeriveContext", path: Path
) -> tuple[str | None, ...]:
    """One `annotations` entry's methods on the call `row`: its literal verb or verbs, or the
    list its argument reference reads, as written (the list form's read, `listed_verbs`), read
    on `path`, the path the walk took to the handler through that call."""
    if isinstance(declared, str):
        return (declared,)
    if isinstance(declared, list):
        return tuple(declared)
    listed = listed_verbs(declared, dict(row))
    if unread_verbs(listed):
        listed, _ = walked_verbs(listed, replace(context, path=path))
    values = listed if isinstance(listed, tuple) else (listed,)
    return tuple(dict.fromkeys(captured_verb(each, context) for each in values)) or (None,)


def unread_verbs(declared: Any) -> bool:
    """Whether an `http_method` capture is a verb list the call did not write as literals
    (`chain_captures.listed_verbs`), which the value walk reads."""
    return isinstance(declared, dict) and VERBS_TO_READ in declared


def walked_verbs(
    declared: Any, context: "DeriveContext"
) -> tuple[Any, dict[Any, tuple[tuple[tuple[str, str], ...], ...]]]:
    """A verb list read through the value walk (N8, M1): one verb per value the walk reads
    (a module constant's elements, a parameter's arguments), respelled; the `absent` verb for
    an explicit `None`; no verb at all where every value is an empty list (a refusal); and an
    unread argument (no verb) for each value not read, beside the rest (one read through a
    callee the path entered on two calls is not read: the walk's rule,
    `resolve_positions_on_paths`). Beside the verbs, the writes under a test each was read through,
    one entry per path that read it (`Path.written_under`)."""
    case, absent = declared[VERBS_TO_READ]
    at = declared.get(CAPTURED_AT)
    site = (
        None
        if at is None or context.values is None
        else context.values.sites.get((str(at[0]), int(str(at[1]))))
    )
    if site is None or at is None or context.workspace is None:
        return None, {}
    verbs: list[Any] = []
    under: dict[Any, list[tuple[tuple[str, str], ...]]] = {}
    for read, answers in resolve_positions_on_paths(
        context.workspace, {"verb": (site, int(at[2]))}, context.values, within=context.path
    ):
        answer = answers["verb"]
        if answer.kind == LITERAL and answer.literal_kind == STRING and not answer.inexact:
            verbs.append(respell_verb(str(answer.value), case))
        elif answer.kind == ABSENT and answer.null:
            verbs.append(absent)
        elif answer.kind == ABSENT:
            continue
        else:
            verbs.append(None)
        under.setdefault(verbs[-1], []).append(read.written_under())
    return tuple(dict.fromkeys(verbs)), {
        verb: tuple(dict.fromkeys(writes)) for verb, writes in under.items()
    }
