"""Decides the path one row of a chain serves."""

from dataclasses import replace
from typing import Any

from sextant.application.resolve.engines.fluent.class_views import with_tail
from sextant.application.resolve.engines.fluent.columns import ChainColumns
from sextant.application.resolve.engines.fluent.context import DeriveContext, RowAddress
from sextant.application.resolve.engines.fluent.parts import PATH_TAIL
from sextant.application.resolve.engines.fluent.verbs import root_method_kind
from sextant.application.resolve.shapes.call_urls import query_entries
from sextant.application.resolve.shapes.inbound_routes import (
    CONCATENATE,
    EMPTY_PATH,
    SINGLE_SLASH,
    UNROOTED_PATH,
    file_refusal,
    is_unrooted,
)
from sextant.application.resolve.shapes.mount_places import weaker
from sextant.application.resolve.shapes.mount_questions import file_unread_prefix
from sextant.domain.closed_sets import PATH_KIND_PATTERN, Resolution
from sextant.domain.paths import canonical_http_path


def accepted_path(
    address: RowAddress, columns: ChainColumns, context: "DeriveContext"
) -> RowAddress | None:
    """The address with its path as the framework accepts it, canonicalised where it cleans
    paths; None where it refuses the path, the refusal filed. Asked of a path that was read."""
    path, path_kind, prefix = address.path, address.path_kind, address.prefix
    assert path is not None
    # DR-6: a path the framework refuses is recorded and never reaches the
    # canonicaliser, whose leading-slash repair would serve an address the
    # framework does not. The framework looks at the first character alone, so a
    # partly read path is refused too where that character was read (`"bad" + id`);
    # one whose first piece is unread (`prefix + "/x"`) is undecided and keeps
    # today's behaviour (`inbound_routes.is_unrooted`).
    if (
        context.words.refuses_unrooted
        and address.direction == "inbound"
        and context.refusals is not None
        and address.resolution in (str(Resolution.RESOLVED), str(Resolution.PARTIAL))
        # A pattern is never checked: Vert.x skips `checkPath` for a regex route.
        and path_kind != PATH_KIND_PATTERN
        # A join that supplies the slash (`single_slash`) roots a path behind a prefix.
        and not (prefix.text is not None and context.words.path_join == SINGLE_SLASH)
        and is_unrooted(path, address.resolution == str(Resolution.RESOLVED))
    ):
        file_refusal(
            context.refusals,
            protocol=context.catalog.protocol,
            method=columns.refused_verb,
            method_kind=root_method_kind(columns.end, context),
            path=path,
            reason=UNROOTED_PATH,
            caller=context.caller,
            handler=columns.handler,
        )
        return None
    # A framework joining by plain concatenation serves the path as written
    # (`path_join: concatenate`, ruling R23; `single_slash`, D02): nothing is cleaned.
    if context.words.path_join not in (CONCATENATE, SINGLE_SLASH):
        return replace(address, path=canonical_http_path(path, path_kind))
    return address


def served_path(
    address: RowAddress, columns: ChainColumns, captures: dict[str, Any], context: "DeriveContext"
) -> RowAddress | None:
    """The address one row publishes: its path under the row's prefix and the catalog's own,
    its query string and its word; None where the framework refuses the joined path, the refusal
    filed."""
    path, path_kind, prefix = address.path, address.path_kind, address.prefix
    resolution = address.resolution
    # **The query string is not part of the address** (`OI-151`), and it comes off HERE —
    # after the canonicaliser and before the dedup key (`identities.kept_row`), which is built
    # from the path and must be built from the one the row publishes. `single_call` makes the same
    # call at the same point in its own loop; one function answers for both, which is
    # `OI-144`'s lesson about two engines and one piece of evidence.
    # A pattern's `?` is a quantifier, not a query string: it keeps every character.
    path, query = (path, ()) if path_kind == PATH_KIND_PATTERN else query_entries(path)
    # The mount's prefix goes in front of the address the route itself named and the
    # framework accepted (spec §3c), at the weaker of the two words.
    if path is not None and PATH_TAIL in captures:
        path = with_tail(path, *captures[PATH_TAIL])
    if context.mounts is not None and path is not None:
        # A route expression's own text behind a prefix drops its leading `^`, as the
        # framework's route text does (probe: `_join_route('a/', '^in$')` is `a/in$`).
        if prefix.text and (address.peer, path, resolution) in columns.expression_kinds:
            path = path.removeprefix("^")
        path = context.mounts.joined(prefix, path, path_kind == PATH_KIND_PATTERN)
        # A mount with an empty prefix of a route whose path below it is empty too is one
        # the framework refuses (`empty_path`, plan 2026-11-08 N7): no row, the refusal
        # filed. Decided only on a route path read whole.
        if (
            context.refusals is not None
            and resolution == str(Resolution.RESOLVED)
            and any(not path[offset:] for offset in prefix.empty_after)
        ):
            file_refusal(
                context.refusals,
                protocol=context.catalog.protocol,
                method=address.verb,
                method_kind=columns.method_kind,
                path=path,
                reason=EMPTY_PATH,
                caller=context.caller,
                handler=columns.handler,
            )
            return None
        resolution = weaker(resolution, prefix.resolution)
        # A prefix not read whole says where it was not read (`mount_prefix`), filed for
        # the rows the run keeps, by the path the row publishes (`path_prefix` included).
        if prefix.unread and context.unread_prefixes is not None:
            file_unread_prefix(
                context.unread_prefixes,
                protocol=context.catalog.protocol,
                method=address.verb,
                method_kind=columns.method_kind,
                path=(
                    path
                    if context.words.path_prefix is None
                    or address.direction != "inbound"
                    or path_kind == PATH_KIND_PATTERN
                    else context.words.path_prefix + path
                ),
                path_kind=path_kind,
                prefix=prefix,
                caller=context.caller,
            )
    # The catalog's own literal goes in front of everything, mounts included; a pattern
    # is published verbatim (`url_is: pattern`).
    if (
        context.words.path_prefix is not None
        and path is not None
        and address.direction == "inbound"
        and path_kind != PATH_KIND_PATTERN
    ):
        path = context.words.path_prefix + path
    return replace(address, path=path, query=query, resolution=resolution)
