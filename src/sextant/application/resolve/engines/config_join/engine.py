"""Runs one catalog's vocabularies in order."""

import json
from typing import Any

from sextant.application.ports.catalogs import Catalog
from sextant.application.ports.workspace import Workspace
from sextant.application.resolve.base.run import Resolve
from sextant.application.resolve.engines.config_join.bindings import (
    bean_name_questions,
    derive_bindings,
)
from sextant.application.resolve.engines.config_join.catalog_words import validate_matches
from sextant.application.resolve.engines.config_join.channels import (
    channel_name,
    channels,
    derive_channels,
)
from sextant.application.resolve.engines.config_join.indexed import (
    derive_indexed,
    indexed_questions,
)
from sextant.application.resolve.engines.config_join.rows import protocol_of
from sextant.application.resolve.engines.config_join.wiring import (
    derive_wired_channels,
    wired_questions,
)
from sextant.application.resolve.engines.config_join.words import (
    ADDRESS,
    ANNOTATION_VALUE,
    BINDING,
    CHANNEL_DESTINATION,
    INDEXED,
    MEDIA,
    NO_AGREED_VALUE,
    WIRING,
)
from sextant.application.resolve.engines.engine import (
    CHANNEL_NAMES,
    LATE,
    STAMPS,
    Engine,
    Gaps,
    Turn,
)
from sextant.application.resolve.rules.agreed_config import agreed_value_of, config_values
from sextant.application.resolve.rules.config import DEFAULT_PLACEHOLDERS

# The two REASONS a channel's destination went unanswered, kept apart because
# they are different facts and the trail is what a reader acts on: nobody was
# asked, versus somebody was asked and configuration did not answer with one
# value. Neither names a framework — the trail names the tables and the key
# this pass actually read, which is what the column is for.
_NO_KEY_TEMPLATE = (
    "this catalog declares no destination key template, so no configuration "
    "key names this channel's destination"
)

_FED_BY = "fed_by"


def writes_only_the_channel_edge(catalog: Catalog) -> bool:
    """Whether this catalog's whole effect on the engine loop is the `read_by`
    end of the channel edge (spec 2026-09-21 §3b): an annotation-valued
    address block with no `key` — so `derive_channels` mints no row — and no
    media block to stamp. Read by `resolve/passes/endpoints.py`'s ordering, which
    runs such a catalog FIRST.

    The style runs last so that its rows meet the insert-if-absent guard after
    every observing engine has written, and its stamps reach rows that already
    exist; a catalog with neither has nothing to order after them (`derives_rows`
    already says such a file "may sort anywhere"). It has one thing to order
    BEFORE them: the names it writes are what a bean-resolving engine reads to
    tell a channel a handler subscribes to from a parameter name that is
    nothing (spec §3a's name rung, `fluent.rows._READ_BY`), and that engine runs
    in the same loop. `gaps` is unaffected: it runs from the `service_identity`
    seam, after everything.

    The shipped channel index (`spring-integration.yml`) is exactly this shape.
    A channels catalog that ALSO declares a `key` or a `wiring` keeps its last
    turn — its rows must — and its names reach no engine that ran before it.
    `smallrye-reactive-messaging.yml` is the shipped instance, and loses
    nothing by it: a wired channel writes no `read_by` edge at all."""
    address = catalog.matches.get(ADDRESS)
    if (
        not isinstance(address, dict)
        or "key" in address
        or WIRING in address
        or MEDIA in catalog.matches
        or INDEXED in catalog.matches
    ):
        return False
    binding = address.get("binding")
    return isinstance(binding, dict) and binding.get("from") == ANNOTATION_VALUE


def derives_rows(catalog: Catalog) -> bool:
    """Whether this catalog DERIVES endpoint rows rather than only enriching
    rows other catalogs derived — read by `resolve/passes/endpoints.py`'s ordering
    (fix round 1, M-3), which must run every deriving `config_join` catalog
    before any purely stamping one.

    The reason is the same one that puts this whole style last: a stamp
    cannot enrich a row that does not exist yet. Left to the filename
    tiebreak, a stamping catalog sorting alphabetically ahead of a deriving
    one would silently skip every row that deriving catalog was about to
    write — no error, just a media column that stayed NULL for reasons
    nothing in the answer explains.

    Lives here, not in the registry: which `matches` block means "derives"
    is this style's own vocabulary, and `endpoints.py` names no catalog
    vocabulary of its own.

    **An address block is not enough, and the missing conjunct was a defect**
    (OI-1). `key` is what asks configuration where a name's destination is,
    and a catalog with no `key` can only ever answer NO channel: `run` reaches
    `derive_channels`, which `continue`s on every name (`key` is optional for
    `annotation_value` alone, and its absence is that vocabulary's honest
    statement that the framework standardises no such key). Reading only the
    block said such a file DERIVES, which is what made `endpoints.py` demand a
    `protocol` of `spring-integration.yml` and put `amqp` on every question it
    files. The ordering half was harmless — a catalog writing no rows may sort
    anywhere — and the wire-identity half was not.

    Read defensively rather than after `validate_matches`, because
    `endpoints.py` asks this BEFORE any engine runs: a malformed block is
    refused by `run`'s own validation, with the message that names the field."""
    address = catalog.matches.get(ADDRESS)
    if isinstance(catalog.matches.get(INDEXED), dict):
        # The third form always mints rows: its items ARE the declarations.
        return True
    # `wiring` is the second thing that asks configuration where a channel's destination
    # is (spec 2026-10-24 §3a): it names the attribute per connector rather than one
    # `key` per catalog, and a channel it wires mints a row.
    return isinstance(address, dict) and ("key" in address or WIRING in address)


def run(resolve: Resolve, catalog: Catalog) -> None:
    """Runs whichever of D02 §2d's two vocabularies this catalog declares.

    Both blocks are optional and independent — a catalog may derive
    addresses, stamp media, or do both — but a `config_join` catalog
    declaring NEITHER is a broken file (it would run, read `resolved_config`,
    and produce nothing at all, which reads as "this framework configures
    nothing").
    """
    workspace = resolve.workspace
    validate_matches(catalog)
    if ADDRESS in catalog.matches:
        if _binding_source(catalog) == ANNOTATION_VALUE and WIRING in catalog.matches[ADDRESS]:
            derive_wired_channels(workspace, catalog)
        elif _binding_source(catalog) == ANNOTATION_VALUE:
            derive_channels(workspace, catalog)
        else:
            derive_bindings(workspace, catalog)
    if INDEXED in catalog.matches:
        derive_indexed(workspace, catalog)
    if MEDIA in catalog.matches:
        _stamp_media(workspace, catalog)


def _binding_source(catalog: Catalog) -> str:
    """Which of `_BINDING_SOURCES` this catalog's address block names.

    Read through one accessor rather than indexed at each site: `run` and
    `gaps` both branch on it, and `validate_matches` has already refused
    anything outside the pair, so neither caller repeats that check."""
    return str(catalog.matches[ADDRESS]["binding"]["from"])


def gaps(resolve: Resolve, catalog: Catalog) -> list[dict[str, Any]]:
    """The `channel_destination` open questions this catalog's unanswered
    channels earn — one per `(channel, handler)` whose destination
    configuration did not give.

    **Why this is a `gaps` function and not a write inside `run`.** The ledger
    is emptied ONCE per resolve, from the pipeline, and that reset runs AFTER
    the engine loop (`resolve/passes/pipeline.py`, `resolve/base/open_questions.py`'s own
    module docstring): a row written during `run` would be erased before
    anything read it, silently. Every shipped writer sits after the reset, and
    this one rides the same seam (`resolve/passes/service_identity.py`).

    Inert for a `media_from_config`-only catalog by construction: it has no
    address block.

    A `bean_name` catalog answers most of its unresolved bindings with a row
    (D02 §2d), so a question there would duplicate what the endpoint table
    already carries — with ONE exception, which is why this function no longer
    returns early for that shape: a binding whose configured binder maps to no
    protocol produces NO row (F2 §3.4), because the wire it speaks is unread.
    That one earns a question, and without it the binding vanishes silently.

    A binding that binds nothing for CARDINALITY reasons earns none, and the
    distinction is worth stating because both produce no row. Where two or more
    candidates exist and the selection names nobody, the framework binds nothing
    — so "no row" is the complete and correct answer, not a gap. Where the
    binder maps to no protocol, the module DOES bind something and we cannot say
    on what wire. The first is knowledge; the second is a question.

    Called for every catalog of this style whatever the two gates said — the
    `service_identity` seam re-checks neither `requires` nor the dependency
    gate — and that costs nothing: this walk reads the same annotation facts
    `run` did, so a module that declares none of the catalog's annotations
    finds nothing here either.
    """
    workspace = resolve.workspace
    validate_matches(catalog)
    # The third form's questions ride beside whichever address arm follows (spec
    # 2026-09-21 §7b): one per item some environment answers differently.
    indexed = indexed_questions(workspace, catalog) if INDEXED in catalog.matches else []
    if ADDRESS not in catalog.matches:
        return indexed
    if _binding_source(catalog) != ANNOTATION_VALUE:
        return indexed + bean_name_questions(workspace, catalog)
    address = catalog.matches[ADDRESS]
    if WIRING in address:
        return indexed + wired_questions(workspace, catalog)
    template = address.get("key")
    config = config_values(workspace)
    placeholders = catalog.config_model.get("placeholders", DEFAULT_PLACEHOLDERS)
    # A channel some engine FED (spec 2026-09-21 §3b) has its destination answered — the
    # join pass minted the row, or the feeder's own chain derived it — so the question
    # would ask a human for what the document states. Any direction and any protocol:
    # an outbound handler bean's edge says `outbound` and answers the channel just the
    # same. An `unresolved` feeder counts too: it both mints an `unresolved` row and
    # suppresses this question, so the human hand-off for that unread destination is the
    # feeding engine's own row, not a `channel_destination` question here. Keyed on the
    # name the framework uses, which for a placeholder-spelled channel is the configured
    # value the feeder read, never the handler's spelling.
    fed = {
        str(row["channel"]) for row in workspace.query("channel_bindings") if row["role"] == _FED_BY
    }
    rows: list[dict[str, Any]] = []
    # One question per channel-and-handler pair, not per direction: the
    # question is "what destination does this channel carry", and a method
    # that both consumes from and publishes to one channel is still asking it
    # once.
    seen: set[tuple[str, str]] = set()
    for channel in channels(workspace, catalog):
        key = None if template is None else str(template).replace(BINDING, channel.name)
        if key is not None and agreed_value_of(config, key) is not None:
            continue
        name, resolution = channel_name(config, placeholders, channel.name)
        if resolution == "resolved" and name in fed:
            continue
        if (channel.name, channel.handler) in seen:
            continue
        seen.add((channel.name, channel.handler))
        rows.append(
            {
                # NULL where the binder maps to no protocol: a question that
                # named one would assert the very thing it reports as unread.
                "protocol": protocol_of(config, address, channel.name, catalog),
                "method": None,
                # The channel name IS the identity this question is about;
                # there is no address, which is the whole question.
                "path": channel.name,
                "question": CHANNEL_DESTINATION,
                # A list of dicts, the shape every other question kind and
                # every renderer arm uses (`egress/render/detail_items.py`).
                "candidates": json.dumps(
                    [{"channel": channel.name, "handler": channel.handler}],
                    sort_keys=True,
                    separators=(",", ":"),
                ),
                "evidence": _NO_KEY_TEMPLATE if key is None else NO_AGREED_VALUE.format(key=key),
            }
        )
    return indexed + rows


# --- job 2: serializer media stamping (D02 §2d's `media_from_config`) -----


def _stamp_media(workspace: Workspace, catalog: Catalog) -> None:
    """Stamps each declared rule's media type onto the rows it names.

    The ENGINE computes the value and the SQL only applies it, the same
    division every Python-built derivation in this codebase keeps: agreement
    across environments and the class-to-MIME lookup are both decisions, and
    a decision belongs where the vocabulary is read.

    **Agreement is strict** (D02 §2d): every environment must carry the same
    resolved class. An environment that resolves a different class, and an
    environment that never resolved the key at all, both leave the column
    NULL — `consumes`/`produces` are single-valued, so a per-environment
    split cannot be folded into one column without inventing an answer
    neither environment gave. **An unknown class stamps nothing**: it is
    still in `resolved_config` for a later pass to read, and a class absent
    from `values` is a gap to grow the catalog from, not a guess.

    First-writer discipline lives in the SQL (`stamp_media.sql` only ever
    fills a column that IS NULL), so a row another evidence kind already
    answered is never overwritten by a module-level default.
    """
    media = catalog.matches[MEDIA]
    values = media.get("values") or {}
    config = config_values(workspace)
    for rule in media["rules"]:
        declared = agreed_value_of(config, str(rule["key"]))
        if declared is None:
            continue
        mime = values.get(declared)
        if mime is None:
            continue
        on = rule["on"]
        workspace.derive(
            "stamp_media",
            column=str(rule["fills"]),
            # The same JSON-array-of-strings shape every other evidence kind
            # writes into these two columns (D01 §3): one declared type here,
            # since a module-level default is a single class.
            value=json.dumps([str(mime)]),
            protocol=str(on["protocol"]),
            direction=str(on["direction"]),
        )


def _turn(catalog: Catalog) -> Turn:
    """The one style whose catalogs differ: the channel index writes names other engines read,
    a catalog with a destination mints rows, and the rest only stamp."""
    if writes_only_the_channel_edge(catalog):
        return CHANNEL_NAMES
    return LATE if derives_rows(catalog) else STAMPS


ENGINE = Engine(
    style="config_join",
    derive=run,
    turn=_turn,
    mints_endpoints=derives_rows,
    # `spring-cloud-stream.yml` matches methods that return a standard function interface,
    # which ordinary code has too. `spring-kafka-media.yml` names its framework by its key and
    # is gated all the same: it mints nothing, so it costs a media stamp and no row.
    dependency_gated=True,
    gaps=Gaps(gaps, gated=False),
)
