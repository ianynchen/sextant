"""Builds the rows that stand beside an endpoint row."""

from collections.abc import Iterable, Sequence
from typing import Any

from sextant.application.resolve.engines.fluent.context import DeriveContext
from sextant.application.resolve.rules.registration_conditions import Conjunction, Existence, Site
from sextant.application.resolve.shapes.arguments import string_value, walked_with
from sextant.application.resolve.shapes.chain_context import ChainEnd
from sextant.application.resolve.shapes.chain_match import site_key
from sextant.application.resolve.shapes.mount_places import ANY_ROUTER, Prefix
from sextant.domain.redaction import REDACTED, Redactor

# F5 §6.2 (W29): the BUILT-IN rule set, used where a metadata value is read.
#
# The built-ins are the credential names — `authorization`, `token`, `secret`, `apikey`,
# `credential`, `password`, `passphrase`, `privatekey` — and the design's own position is
# that they are "exactly this table's shape", so nothing needed adding.
#
# **A module's own `.sextant.yml` `redact:` additions do NOT widen this** (`OI-71`), and
# that is a real limit rather than a decision: those additions reach the export's redactor
# through the composition root, and no redactor reaches a resolve engine. Threading one
# would widen all thirteen engines' signature for one engine's need. The direction of the
# gap is the safe one only because the built-ins already cover credential-named headers;
# a repository adding a pattern for a header name of its own gets no masking from it.
_REDACTOR = Redactor.from_rules()


def existence_of(
    end: ChainEnd,
    prefix: Prefix,
    direction: str,
    context: "DeriveContext",
    through: tuple[tuple[tuple[str, str], ...], ...] = ((),),
) -> Existence | None:
    """Where the calls making an inbound row run (OI-368, `registration_conditions`): every
    include or mount on one serving place of `prefix`, outermost first, then the route's root
    and terminal calls — OR-ed across the places. Each place is read in the calling context
    the row was derived in: the calls its own path and its routers' paths chose (review Major
    1), and the paths its prefix's words were read on (re-review R1-1). A place whose router
    was reached on a path that disagrees with the row's is not one the row was served
    through. `through` holds the writes under a test another value of the row was read
    through (a verb list), one entry per path that read it: each is one more way the row is
    served. None for an outbound row, and where no call of the module is
    under a test."""
    if context.conditions is None or direction != "inbound":
        return None
    own = [site_key(site) for site in (end.root, end.terminal) if site]
    walked = context.path or end.path
    found: set[Conjunction] = set()
    untied: set[Conjunction] = set()
    places = prefix.places or (ANY_ROUTER,)
    read = False
    for place in places:
        paths = [router[1] for router, _ in place if router is not None]
        joined = walked
        for path in paths:
            joined = path if joined is None else joined.joined(path)
            if joined is None:
                break
        if paths and joined is None:
            continue
        mounts = [at[0] for _, at in place if at is not None]
        # The calls that gave the prefix its words count too (re-review R1-1): a helper called
        # with two prefix values is two calls, each its own row's.
        contexts = [joined]
        if prefix.chosen_on:
            contexts = [
                on if joined is None else joined.joined(on)
                for on in sorted(prefix.chosen_on, key=repr)
            ]
            contexts = [one for one in contexts if one is not None]
        for context_path in contexts:
            chosen = context_path.calls_into() if context_path is not None else {}
            # A write under a test the row's lists were read through (`field_write.guards`,
            # ruling R1 of 2026-11-25) is one more thing its registration ran through.
            writes = context_path.written_under() if context_path is not None else ()
            for more in through:
                sites: list[Site] = [*mounts, *writes, *more, *own]
                read = True
                found |= context.conditions.of_sites(sites, chosen, on=context_path)
                untied |= context.conditions.of_sites(sites, chosen, untied=True, on=context_path)
    if not read:
        # Every place disagreed with the row's path: read them in no calling context.
        for place in places:
            mounts = [at[0] for _, at in place if at is not None]
            for more in through:
                found |= context.conditions.of_sites([*mounts, *more, *own])
                untied |= context.conditions.of_sites([*mounts, *more, *own], untied=True)
    return Existence(frozenset(found), frozenset(untied), tuple(own))


def registered(
    context: "DeriveContext", rows: Iterable[dict[str, Any]], existence: Existence | None
) -> None:
    """Each of `rows` made by calls that run where `existence` says (`existence_of`)."""
    if existence is None or context.registrations is None:
        return
    context.registrations.extend((row, existence) for row in rows)


def registered_at(end: ChainEnd) -> tuple[str, int]:
    root = end.root
    return (str(root["caller"]), int(str(root["ordinal"]))) if root else (end.caller, -1)


def edge(
    role: str,
    channel: str,
    symbol: str,
    context: DeriveContext,
    direction: str,
    destination: str | None = None,
    resolution: str = "resolved",
    *,
    protocol: str | None = "",
) -> dict[str, Any]:
    """One `channel_bindings` row (spec 2026-09-21 §3b): `fed_by` carries the
    wire (this catalog's protocol, the destination, the row's own resolution
    — the edge stands in for the row); `read_by` carries the reader and
    nothing about the wire (`protocol=None`, no destination — a reader knows
    only the channel's name); `sends_to` the sender under this catalog's
    protocol, the wire it hands on being the sender's own concern (no
    destination)."""
    return {
        "channel": channel,
        "role": role,
        "symbol": symbol,
        "protocol": context.catalog.protocol if protocol == "" else protocol,
        "direction": direction,
        "destination": destination,
        "catalog_id": context.catalog.id,
        "resolution": resolution,
    }


def metadata_row(
    entry: dict[str, Any],
    context: "DeriveContext",
    direction: str,
    verb: str | None,
    path: str | None,
) -> dict[str, Any]:
    """One `endpoint_metadata` row, keyed to the endpoint this chain just derived and
    **redacted here, where the value is read** (F5 §6.2, W29).

    Nothing in this system reads a metadata value — no pass substitutes one into an
    address the way `resolved_config.value` is substituted into a peer — so masking at the
    origin costs no analysis and there is no export query to add for THIS column. A
    compiled-in `Authorization: Bearer …` is realistic and the bundle is the trust
    boundary.

    **It is not the only place the value is written down**, and saying so here was wrong
    until `redact_json` gained its paired rule. The same literal is a `call_site` fact,
    and therefore also `call_sites.arguments` and `raw_facts.payload`; measured on this
    repo's own fixture, `Bearer sk-live-fixture-secret` shipped verbatim in two
    `graph/*.parquet` files of a bundle whose `endpoint_metadata` said `«redacted»`. The
    mask that closes it is the export exit's, keyed on the same name by the same rule —
    so the two agree because they ask the same redactor the same question, not because
    this row is the only copy.

    The redactor keys on the entry's own NAME, which is exactly the shape it was built for
    (`redact_value(key, value)`): `BUILTIN_KEY_PATTERNS` already holds `authorization`,
    `token`, `secret`, `apikey`, `credential`, `password`, `passphrase` and `privatekey`.

    A value that is not a literal — a variable, a field, a method result — resolves to
    None and the row is `unresolved`. That is the distinction the trust columns exist for:
    *this call sends an `Authorization` header whose value we could not read* is a
    materially different statement from *this call sends no such header*, and a table
    that recorded only readable values could not tell them apart.
    """
    name = string_value(entry["name"]) if entry["name"] is not None else None
    literal = string_value(entry["value"])
    # A root's keyword (`metadata`, D3) is read by the walk, so a constant has its text.
    if literal is None and entry.get("walk"):
        read = walked_with(entry["value"], context.values, [])
        if read is not None and len(read) == 1:
            literal = read[0][1]
    return {
        "protocol": context.catalog.protocol,
        "direction": direction,
        "method": verb,
        "path": path,
        "caller": context.caller,
        "kind": entry["kind"],
        "name": name,
        # A value whose NAME could not be read is masked WHOLE. The rule keys on the
        # name, so an unread name is an unanswerable question — and `redact_value("")`
        # answers it "not a secret", which is the one direction this module refuses to
        # guess in: a header assembled from a constant field is exactly where a
        # compiled-in credential hides. No live instance on the fixture or the corpora
        # (zero rows carry a value with no name), so this closes a hole rather than
        # changing an answer.
        "value": None
        if literal is None
        else (REDACTED if name is None else _REDACTOR.redact_value(name, literal)),
        "resolution": "resolved" if literal is not None else "unresolved",
        "evidence": "compiler",
        # An entry a call SENDS has no requirement (spec 2026-09-19 §5a) — stated on the
        # row, because a row missing a declared struct key takes the statement's
        # per-value retry route (`workspace.derive`), which the pipeline test forbids.
        "requirement": None,
    }


def host_entries(
    prefix: Prefix,
    context: "DeriveContext",
    direction: str,
    verb: str | None,
    path: str | None,
    handler: str | None,
) -> list[dict[str, Any]]:
    """The `host` entry of a row served through a mount with a host (`host_arg`, OI-368): kind
    `host`, named for the header it matches, as vertx-web's `virtualHost` writes one, valued
    with the host the walk read and that read's own word. Its `caller` is the row's handler,
    as on every inbound entry, so the entry is bound to its row."""
    if prefix.host is None:
        return []
    text, resolution = prefix.host
    row = metadata_row(
        {
            "kind": "host",
            "name": {"kind": "string", "value": "Host"},
            "value": None if text is None else {"kind": "string", "value": text},
        },
        context,
        direction,
        verb,
        path,
    )
    return [{**row, "caller": handler, "resolution": resolution}]


def recipe_roots(
    context: "DeriveContext",
    recipes: Sequence[str],
    verb: str | None,
    path: str | None,
    method_kind: str | None,
    path_kind: str | None,
) -> None:
    """One `roots` row per recipe the row's framework runs before its handler (N11): at the
    row's own address, `inbound_endpoint`, so the trace from that address starts at each."""
    if context.recipe_roots is None:
        return
    for recipe in recipes:
        context.recipe_roots.setdefault(
            (
                recipe,
                context.catalog.protocol,
                verb,
                path,
                method_kind,
                path_kind if path is not None else None,
            )
        )
