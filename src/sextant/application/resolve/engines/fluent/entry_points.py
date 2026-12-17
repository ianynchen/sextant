"""Writes the rows of a `root_kind: entry_point` catalog."""

from collections.abc import Mapping
from typing import Any

from sextant.application.ports.catalogs import Catalog
from sextant.application.resolve.base.dispatch import dispatch_of
from sextant.application.resolve.base.run import Resolve
from sextant.application.resolve.base.value_index import LITERAL, STRING, ValueIndex
from sextant.application.resolve.engines.fluent.context import EntryPoints
from sextant.application.resolve.engines.fluent.handlers import entry_handlers
from sextant.application.resolve.engines.fluent.parts import PUBLISHED_PARTS
from sextant.application.resolve.engines.fluent.routers import mounts_of
from sextant.application.resolve.rules.request_param_calls import request_param_rows
from sextant.application.resolve.rules.request_params import request_params_of
from sextant.application.resolve.shapes.arguments import CAPTURED_AT
from sextant.application.resolve.shapes.call_facts import declared_parameters_of
from sextant.application.resolve.shapes.chain_context import ChainEnd
from sextant.application.resolve.shapes.chain_entries import ChainWords, with_heirs
from sextant.application.resolve.shapes.chain_match import matching_root, site_key
from sextant.application.resolve.shapes.chains import chain_ends
from sextant.application.resolve.shapes.inbound_routes import (
    WORDS,
    fallback_word,
    join_prefix,
    validated_word_fallback,
)
from sextant.application.resolve.shapes.mount_places import ROOT, UNREAD_PROGRAM, Mount
from sextant.application.resolve.shapes.mount_rules import MountRules
from sextant.application.resolve.shapes.mounts import MountReader
from sextant.application.resolve.shapes.rooting import catalog_symbols
from sextant.application.resolve.shapes.router_identity import programs_of
from sextant.application.resolve.values import decorators_passed, resolve_positions
from sextant.domain.closed_sets import Evidence, RootKind
from sextant.domain.symbols import bare_descriptor, method_name


def run_entry_points(
    resolve: Resolve,
    catalog: Catalog,
    matches: Mapping[str, Any],
    mount_rules: MountRules | None,
    index: ValueIndex,
    refuses_unrooted: bool,
    method_symbols: Mapping[str, str],
    chain: ChainWords,
) -> None:
    """A `root_kind: entry_point` catalog (design 2026-11-06-reading-decorators §5): each
    chain that reaches its terminal is a program entry point, one `roots` row per command
    path that reaches its handler, `protocol`, `method` and the two markers NULL; and each
    decorator its handler passed that a `request_params` entry names is one
    `endpoint_metadata` row against it (`caller` the handler, `row_id` NULL: there is no
    `endpoints` row).

    - **The handler** is the terminal's `handler` capture, followed back with the producer
      walk as a call of it would be (`functions`): through each decorator a value model
      states hands the function back (`result_returns`), into module code, and to the
      function. Where no path names a function (a library decorator no value model states),
      the command's row keeps its path with `handler` NULL: it is registered, and which code
      runs is not read. It gets no parameter rows.
    - **The words**: the root's `url` capture, else the handler's name respelled by
      `path_fallback`; behind each group mount's word (`router_arg: chain_result`), joined
      by one space; the outermost router's word is the program's name (`MountReader`).
    - **The rows are this engine's own**, written to `roots` beside the two kinds
      `record_roots` derives, which keeps them (`roots.record_roots`)."""
    where = f"loading catalog {catalog.source}"
    entry_points = EntryPoints(
        fallback=validated_word_fallback(matches.get("path_fallback"), where),
        root_fallbacks=tuple(
            (
                catalog_symbols(root.get("owner"), f"{where}: roots[].owner"),
                str(root["method"]),
                fallback,
            )
            for root in matches["roots"]
            if (fallback := validated_word_fallback(root.get("path_fallback"), where)) is not None
        ),
        method_symbols=method_symbols,
        programs=programs_of(resolve.workspace, index),
    )
    calls = {} if (params := request_params_of(catalog)) is None else params.calls
    # Each handler's own parameter names (`request_param_rows`): a string a parameter
    # decorator writes that is one of them names the parameter, not an input anyone types.
    declared = resolve.workspace.once(declared_parameters_of)

    def parameter_names(handler: str) -> frozenset[str] | None:
        """The handler's parameter names; None where it takes `**kwargs`, which may receive
        any name, so no string can be told to be a parameter's rather than a spelling."""
        parameters = declared.get(handler, ())
        if any(parameter.get("kind") == "var_keyword" for parameter in parameters):
            return None
        return frozenset(
            str(parameter["name"]) for parameter in parameters if parameter.get("name") is not None
        )

    ends = list(chain_ends(resolve, catalog, chain, PUBLISHED_PARTS))
    mounts: MountReader | None = None
    mounted: dict[tuple[str, int], Mount] = {}
    if mount_rules is not None:
        mounts, mounted, _ = mounts_of(
            ends, mount_rules, index, resolve, refuses_unrooted, chain, entry_points
        )
    registrations = with_heirs(chain, resolve.workspace.once(dispatch_of)).roots
    roots: dict[tuple[str | None, str | None], None] = {}
    metadata: list[dict[str, Any]] = []
    borrowed = {str(row["symbol"]) for row in resolve.workspace.query("header_symbols")}
    for end in ends:
        terminal = end.terminal
        if terminal is None or site_key(end.root) in mounted or site_key(terminal) in mounted:
            # A group's chain makes the router its commands are mounted on: no row of its own.
            continue
        # A chain end is a command only where its root is a declared registration, matched as
        # the walk matches one (`matching_root`: a subclass's call is its base's, as a
        # `class MyGroup(click.Group)`'s `command` is). The walk also hands back ends with no
        # declared root (a `__call__` walked back to nothing), which register nothing.
        if matching_root(dict(end.root), registrations) is None:
            continue
        # F4 §5.2 (W24): a registration written in a library body the header document holds
        # (`Group.command`'s own code) is the library's; a root row has no caller for
        # `drop_borrowed_endpoints.sql` to key on, so it is left out here.
        if str(end.root["caller"]) in borrowed:
            continue
        captured = end.captures.get("handler")
        at = captured.get(CAPTURED_AT) if isinstance(captured, dict) else None
        site = index.sites.get((str(at[0]), int(str(at[1])))) if at is not None else None
        if site is None or at is None:
            continue
        handlers = entry_handlers(index, site, int(at[2]), entry_points.method_symbols)
        if not handlers:
            # The walk ended at a library decorator no value model states (`pass_context`,
            # `with_appcontext`): the command is registered, and which function runs is not
            # read. Its row keeps its path with no handler, and no parameter row, since no
            # decorator can be linked to a function nothing names.
            for path in _entry_paths(end, None, mounts, entry_points, index):
                roots.setdefault((None, path))
            continue
        decorators = decorators_passed(index, site, int(at[2]))
        for handler in handlers:
            for path in _entry_paths(end, handler, mounts, entry_points, index):
                roots.setdefault((handler, path))
                for maker in decorators:
                    row = index.sites[maker]
                    entry = calls.get((str(row.get("owner")), str(row["name"])))
                    if entry is None:
                        continue
                    for kind, name, requirement, resolution in request_param_rows(
                        entry, list(row["arguments"] or []), parameter_names(handler)
                    ):
                        metadata.append(
                            {
                                "protocol": None,
                                "direction": "inbound",
                                "method": None,
                                "path": path,
                                "caller": handler,
                                "kind": kind,
                                "name": name,
                                "value": None,
                                "resolution": resolution,
                                "evidence": str(Evidence.DECLARED),
                                "requirement": requirement,
                            }
                        )
    rows = [
        _root_row(handler, path)
        for handler, path in sorted(
            roots, key=lambda key: (key[0] is not None, key[0] or "", key[1] or "")
        )
    ]
    if rows:
        resolve.workspace.derive("roots_insert", rows=rows)
    if metadata:
        resolve.workspace.derive("endpoint_metadata_insert", rows=metadata)


def _root_row(handler: str | None, path: str | None) -> dict[str, Any]:
    """The `roots` row of one command: an entry point is of no protocol and no method."""
    return {
        "handler": handler,
        "root_kind": str(RootKind.ENTRY_POINT),
        "protocol": None,
        "method": None,
        "path": path,
        "method_kind": None,
        "path_kind": None,
    }


def _entry_paths(
    end: ChainEnd,
    handler: str | None,
    mounts: MountReader | None,
    entry_points: EntryPoints,
    index: ValueIndex,
) -> tuple[str | None, ...]:
    """Every command path `end` registers `handler` at: its own word (the `url` capture, else
    `path_fallback` over the handler's name) behind each prefix its router is served under,
    words joined by one space, the outermost word the program's name. NULL where the
    command's own word was not read."""
    words = _own_words(end, handler, entry_points, index)
    prefixes = mounts.of_route(end.root, end.path) if mounts is not None else (ROOT,)
    terminal = end.terminal
    program = (
        None if terminal is None else entry_points.programs.get(site_key(terminal), UNREAD_PROGRAM)
    )
    found: list[str | None] = []
    for prefix in prefixes:
        for word in words:
            path: str | None
            if word is None:
                path = None
            elif prefix.text is not None:
                path = join_prefix(prefix.text, word, WORDS)
            elif mounts is not None and any(place[-1][0] for place in prefix.places):
                path = mounts.outermost(prefix, word)
            elif _made_on_something(end.root):
                # Registered ON an object the router walk could not pin to a call (a group a
                # subclass's constructor made): there is a router, and which program it is
                # cannot be read, so the command's word stays behind the hole.
                path = join_prefix(UNREAD_PROGRAM, word, WORDS)
            else:
                # No router: the command is the program, started by its installed name.
                path = program
            if path not in found:
                found.append(path)
    return tuple(found)


def _made_on_something(site: Mapping[str, Any]) -> bool:
    """Whether a call is made on a receiver at all (D00 §5: a value id, a field or a
    parameter), rather than on nothing, as a module function is called."""
    return any(
        site.get(key) is not None for key in ("receiver", "receiver_field", "receiver_parameter")
    )


def _own_words(
    end: ChainEnd,
    handler: str | None,
    entry_points: EntryPoints,
    index: ValueIndex,
) -> tuple[str | None, ...]:
    """A command's own word(s): each string the root's `url` capture reads on the chain's
    path, or, where the root writes no argument for it, the handler's name as the
    `path_fallback` respells it; None where neither gives a word."""
    url = end.captures.get("url")
    if url is None:
        fallback = entry_points.fallback_of(end.root)
        # A word from the handler's name needs a handler: an unread one names no word.
        if fallback is None or handler is None:
            return (None,)
        return (fallback_word(fallback, method_name(bare_descriptor(handler))),)
    at = url.get(CAPTURED_AT) if isinstance(url, dict) else None
    site = index.sites.get((str(at[0]), int(str(at[1])))) if at is not None else None
    if site is None or at is None:
        return (None,)
    words: list[str | None] = []
    for answers in resolve_positions(index, {"url": (site, int(at[2]))}, within=end.path):
        answer = answers["url"]
        word = (
            str(answer.value)
            if answer.kind == LITERAL and answer.literal_kind == STRING and not answer.inexact
            else None
        )
        if word not in words:
            words.append(word)
    return tuple(words) or (None,)
