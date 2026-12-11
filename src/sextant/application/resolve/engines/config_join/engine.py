"""Runs one catalog's vocabularies in order."""

import json
from typing import Any

from sextant.application.ports.catalogs import Catalog
from sextant.application.ports.workspace import Workspace
from sextant.application.resolve.agreed_config import agreed_value_of, config_values
from sextant.application.resolve.config import _DEFAULT_PLACEHOLDERS
from sextant.application.resolve.dependencies import _declared_coordinates, unmet_dependency
from sextant.application.resolve.engines.config_join.bindings import (
    _bean_name_questions,
    _derive_bindings,
)
from sextant.application.resolve.engines.config_join.catalog_words import _validate_matches
from sextant.application.resolve.engines.config_join.channels import (
    _Channel,
    _channel_name,
    _channels,
    _derive_channels,
)
from sextant.application.resolve.engines.config_join.indexed import (
    _derive_indexed,
    _indexed_questions,
)
from sextant.application.resolve.engines.config_join.rows import _addressed, _protocol_of, _row
from sextant.application.resolve.engines.config_join.words import (
    _ADDRESS,
    _ANNOTATION_VALUE,
    _ATTRIBUTE,
    _BINDER_PROTOCOL,
    _BINDING,
    _CHANNEL_DESTINATION,
    _CONNECTORS,
    _EXACT,
    _IGNORING_CASE,
    _INDEXED,
    _MEDIA,
    _NO_AGREED_VALUE,
    _READ_BY_PROTOCOL,
    _WIRING,
)
from sextant.domain.closed_sets import Direction

# The two REASONS a channel's destination went unanswered, kept apart because
# they are different facts and the trail is what a reader acts on: nobody was
# asked, versus somebody was asked and configuration did not answer with one
# value. Neither names a framework — the trail names the tables and the key
# this pass actually read, which is what the column is for.
_NO_KEY_TEMPLATE = (
    "this catalog declares no destination key template, so no configuration "
    "key names this channel's destination"
)
# Why a wired channel's wire or destination went unread, in the words the question's
# candidate carries — the candidate, not the trail, is what the rendered document prints.
_SPELLINGS_DISAGREE = (
    "{keys} name one attribute and give different values; which spelling wins is the "
    "configuration system's precedence, which nothing here measured"
)
_UNKNOWN_CONNECTOR = (
    "connector `{connector}` (`{key}`) is not in this catalog's connector table, so the "
    "protocol it speaks was not read"
)
_ONE_SIDED_CONNECTOR = (
    "connector `{connector}` (`{key}`) declares no {direction} destination in this "
    "catalog's connector table, so this side of it was not read"
)
_UNCHOSEN_CONNECTOR = (
    "`{connector}` is one of {count} {direction} connectors in the dependency set ({names}) and "
    "this channel configures none, so none is attached and the wire was not read"
)
_UNREAD_BESIDE = (
    "`{key}` is configured, and this catalog reads `{connector}`'s {direction} destination "
    "from `{attribute}` alone"
)
_EMPTY_DESTINATION = "`{key}` is configured empty, which names no destination"
_EMPTY_CONNECTOR = "`{key}` is configured empty, which names no connector"
_UNREAD_CONNECTOR = (
    "connector `{connector}` ({how}) is one this catalog counts and does not read — its "
    "connector-table entry carries no protocol — so the wire it carries was not read"
)
# What this pass can see is zero TABLED connectors, never zero connectors: a connector
# whose coordinates no entry lists (a Quarkiverse one — NATS JetStream, Solace) is still
# the sole one Quarkus attaches (CP-50 row 7), so the orphan is a question, not silence.
_NO_TABLED_CONNECTOR = (
    "no {direction} connector in this catalog's connector table is in the module's "
    "dependency set, so whether a connector the table does not list is attached to this "
    "orphan, and the wire it carries, were not read"
)
_CONFIGURED_BY = "configured by `{key}`"
_SOLE_IN_THE_SET = "the only {direction} connector in the dependency set"

_FED_BY = "fed_by"


def writes_only_the_channel_edge(catalog: Catalog) -> bool:
    """Whether this catalog's whole effect on the engine loop is the `read_by`
    end of the channel edge (spec 2026-09-21 §3b): an annotation-valued
    address block with no `key` — so `_derive_channels` mints no row — and no
    media block to stamp. Read by `resolve/endpoints.py`'s ordering, which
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
    address = catalog.matches.get(_ADDRESS)
    if (
        not isinstance(address, dict)
        or "key" in address
        or _WIRING in address
        or _MEDIA in catalog.matches
        or _INDEXED in catalog.matches
    ):
        return False
    binding = address.get("binding")
    return isinstance(binding, dict) and binding.get("from") == _ANNOTATION_VALUE


def derives_rows(catalog: Catalog) -> bool:
    """Whether this catalog DERIVES endpoint rows rather than only enriching
    rows other catalogs derived — read by `resolve/endpoints.py`'s ordering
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
    `_derive_channels`, which `continue`s on every name (`key` is optional for
    `annotation_value` alone, and its absence is that vocabulary's honest
    statement that the framework standardises no such key). Reading only the
    block said such a file DERIVES, which is what made `endpoints.py` demand a
    `protocol` of `spring-integration.yml` and put `amqp` on every question it
    files. The ordering half was harmless — a catalog writing no rows may sort
    anywhere — and the wire-identity half was not.

    Read defensively rather than after `_validate_matches`, because
    `endpoints.py` asks this BEFORE any engine runs: a malformed block is
    refused by `run`'s own validation, with the message that names the field."""
    address = catalog.matches.get(_ADDRESS)
    if isinstance(catalog.matches.get(_INDEXED), dict):
        # The third form always mints rows: its items ARE the declarations.
        return True
    # `wiring` is the second thing that asks configuration where a channel's destination
    # is (spec 2026-10-24 §3a): it names the attribute per connector rather than one
    # `key` per catalog, and a channel it wires mints a row.
    return isinstance(address, dict) and ("key" in address or _WIRING in address)


def run(workspace: Workspace, catalog: Catalog) -> None:
    """Runs whichever of D02 §2d's two vocabularies this catalog declares.

    Both blocks are optional and independent — a catalog may derive
    addresses, stamp media, or do both — but a `config_join` catalog
    declaring NEITHER is a broken file (it would run, read `resolved_config`,
    and produce nothing at all, which reads as "this framework configures
    nothing").
    """
    _validate_matches(catalog)
    if _ADDRESS in catalog.matches:
        if _binding_source(catalog) == _ANNOTATION_VALUE and _WIRING in catalog.matches[_ADDRESS]:
            _derive_wired_channels(workspace, catalog)
        elif _binding_source(catalog) == _ANNOTATION_VALUE:
            _derive_channels(workspace, catalog)
        else:
            _derive_bindings(workspace, catalog)
    if _INDEXED in catalog.matches:
        _derive_indexed(workspace, catalog)
    if _MEDIA in catalog.matches:
        _stamp_media(workspace, catalog)


def _binding_source(catalog: Catalog) -> str:
    """Which of `_BINDING_SOURCES` this catalog's address block names.

    Read through one accessor rather than indexed at each site: `run` and
    `gaps` both branch on it, and `_validate_matches` has already refused
    anything outside the pair, so neither caller repeats that check."""
    return str(catalog.matches[_ADDRESS]["binding"]["from"])


# --- job 1: addresses that live in configuration (D02 §2d) ----------------


# --- job 1, the third address form: `indexed:` (spec 2026-09-21 §7b) ------


# --- job 1, the second binding source: `from: annotation_value` -----------


# --- `annotation_value` with `wiring`: channels wired to a connector ------


class _Read:
    """One channel attribute as configuration answered it, over every spelling `keys`
    declares for the channel's direction: whether any spelling is configured at all, the
    one value they agree on, why there is none (`unread`), and the keys that were
    configured — which is what a reason names."""

    __slots__ = ("configured", "keys", "unread", "value")

    def __init__(
        self, configured: bool, value: str | None, unread: str | None, keys: tuple[str, ...]
    ) -> None:
        self.configured = configured
        self.value = value
        self.unread = unread
        self.keys = keys


_ABSENT = _Read(False, None, None, ())


class _Wired:
    """What the wiring made of one channel that is a boundary or a question.

    `protocol` None is a wire nobody read — no row, and `question` is the
    `binder_protocol` question asking which. A `protocol` with `destination` None is a
    row whose address is unread, and `unread` says why."""

    __slots__ = ("channel", "destination", "protocol", "question", "unread")

    def __init__(
        self,
        channel: _Channel,
        *,
        protocol: str | None = None,
        destination: str | None = None,
        unread: str | None = None,
        question: dict[str, Any] | None = None,
    ) -> None:
        self.channel = channel
        self.protocol = protocol
        self.destination = destination
        self.unread = unread
        self.question = question


def _derive_wired_channels(workspace: Workspace, catalog: Catalog) -> None:
    """One row per channel the wiring connects to a broker, on that connector's protocol
    (spec 2026-10-24 §3c), and none for the rest.

    **Unlike `_derive_channels`, a wired channel whose destination is unread still
    derives a row.** There a channel names an in-process pipe and the key is the only
    evidence it reaches a broker; here the CONNECTOR is that evidence — configured, or
    the one the framework attaches — so the boundary is declared and only its address is
    unread, `_derive_bindings`' own case ("an unresolved address is not an absent
    endpoint"). Its question says why (`gaps`).

    No `read_by` edge is written: the edge exists so an engine that read what FEEDS an
    in-process channel can join it to the handler, and a wired channel's feeder is the
    connector this pass already read. Rows dedupe on wire identity, as `_derive_channels`'
    do."""
    rows: list[dict[str, Any]] = []
    seen: set[tuple[str, str, str]] = set()
    for wired in _wired(workspace, catalog):
        if wired.protocol is None:
            continue
        direction = wired.channel.direction
        if wired.destination is not None:
            identity = (wired.protocol, direction, wired.destination)
            if identity in seen:
                continue
            seen.add(identity)
        rows.append(
            _row(catalog, wired.protocol, direction, wired.destination, wired.channel.handler, None)
        )
    workspace.derive("call_endpoints", rows=rows)


def _wired(workspace: Workspace, catalog: Catalog) -> list[_Wired]:
    """The wiring rule over every channel `_channels` found (spec 2026-10-24 ruling 2,
    mirroring the framework's own wiring step as CP-50 read it):

    1. A channel whose `connector_attribute` is configured is CONNECTOR-MANAGED. One
       whose `disabled_when` holds as well produces no channel at all, so it is dropped
       before anything else reads the set (CP-50 rows 3-4).
    2. A managed channel is wired to its configured connector, whatever the dependency set
       holds — a configured connector wins (rows 1, 8). One the table does not know, and a
       COUNTED one (no `protocol`), is a question naming it.
    3. An unmanaged channel whose NAME the other direction also carries is an in-memory
       pipe — never an orphan (row 1) — and gives nothing.
    4. Every other unmanaged channel is an ORPHAN. Under `orphans.attach:
       sole_connector`, and unless `orphans.unless` holds, it takes its direction's
       connector when exactly one connector in the dependency set serves that direction
       (row 7) — a sole COUNTED one is a question naming it; two or more is a question
       naming each; none is a question naming none. "None" is none the TABLE lists: a
       connector whose coordinates no entry carries is still one Quarkus attaches, so
       silence would drop a boundary nobody can see was dropped.

    Read once per call over `_channels`, `resolved_config` and the module's dependency
    set (GUIDELINES §8.7) — `run` and `gaps` each call it once."""
    wiring = catalog.matches[_ADDRESS][_WIRING]
    config = config_values(workspace)
    declared = _declared_coordinates(workspace) or set()
    # EVERY connector in the dependency set counts, a protocol-less entry included: the
    # framework counts every `@Connector` bean (CP-50 rows 6, 16), so Kafka beside MQTT is
    # two connectors, and attaching Kafka there would publish a wire nobody attaches.
    present = [
        connector
        for connector in wiring[_CONNECTORS]
        if not declared.isdisjoint(str(entry) for entry in connector["coordinates"])
    ]
    connector_attribute = str(wiring["connector_attribute"])
    # Every channel the framework would produce — a disabled one produces none.
    live: list[tuple[_Channel, _Read]] = []
    for channel in _channels(workspace, catalog):
        read = _attribute(config, wiring, channel, connector_attribute)
        if read.configured and _disabled(config, wiring, channel):
            continue
        live.append((channel, read))
    carried = {
        direction: {channel.name for channel, _read in live if channel.direction == direction}
        for direction in (Direction.INBOUND, Direction.OUTBOUND)
    }
    attaching = _attaching(config, wiring)
    wired: list[_Wired] = []
    for channel, read in live:
        if read.configured:
            wired.append(_configured(config, wiring, channel, read))
            continue
        other = Direction.OUTBOUND if channel.direction == Direction.INBOUND else Direction.INBOUND
        if channel.name in carried[other]:
            continue
        if not attaching:
            continue
        serving = [c for c in present if _serves(c, channel.direction)]
        if len(serving) == 1 and _READ_BY_PROTOCOL not in serving[0]:
            how = _SOLE_IN_THE_SET.format(direction=channel.direction)
            wired.append(_Wired(channel, question=_unread_connector(channel, serving[0], how)))
        elif len(serving) == 1:
            wired.append(_destined(config, wiring, channel, serving[0]))
        elif serving:
            wired.append(_Wired(channel, question=_unchosen(channel, serving)))
        else:
            reason = _NO_TABLED_CONNECTOR.format(direction=channel.direction)
            wired.append(_Wired(channel, question=_binder_question(channel, None, reason)))
    return wired


def _configured(
    config: dict[str, dict[str, str | None]],
    wiring: dict[str, Any],
    channel: _Channel,
    read: _Read,
) -> _Wired:
    """A connector-managed channel, wired to the connector its configuration names."""
    key = " / ".join(read.keys)
    if read.unread is not None:
        return _Wired(channel, question=_binder_question(channel, None, read.unread))
    name = str(read.value)
    if not name.strip():
        reason = _EMPTY_CONNECTOR.format(key=key)
        return _Wired(channel, question=_binder_question(channel, None, reason))
    connector = _connector_named(wiring, name)
    if connector is None:
        reason = _UNKNOWN_CONNECTOR.format(connector=name, key=key)
        return _Wired(channel, question=_binder_question(channel, name, reason))
    if _READ_BY_PROTOCOL not in connector:
        how = _CONFIGURED_BY.format(key=key)
        return _Wired(channel, question=_unread_connector(channel, connector, how))
    if not _serves(connector, channel.direction):
        reason = _ONE_SIDED_CONNECTOR.format(connector=name, key=key, direction=channel.direction)
        return _Wired(channel, question=_binder_question(channel, name, reason))
    return _destined(config, wiring, channel, connector)


def _destined(
    config: dict[str, dict[str, str | None]],
    wiring: dict[str, Any],
    channel: _Channel,
    connector: dict[str, Any],
) -> _Wired:
    """A channel wired to `connector`: its protocol, and its destination read from the
    attribute the connector names for the channel's direction — or the connector's own
    `default` where that attribute is not configured. Unread where an `unread_when`
    attribute is configured, where the spellings disagree, or where the value is empty."""
    protocol = str(connector["protocol"])
    direction = channel.direction
    attribute = str(connector["destination"][direction])
    for rule in (connector.get("unread_when") or {}).get(direction, []):
        beside = _attribute(config, wiring, channel, str(rule["attribute"]))
        if not beside.configured:
            continue
        if (
            beside.unread is not None
            or "is" not in rule
            or _boolean(wiring, beside.value) is rule["is"]
        ):
            reason = _UNREAD_BESIDE.format(
                key=" / ".join(beside.keys),
                connector=connector["name"],
                direction=direction,
                attribute=attribute,
            )
            return _Wired(channel, protocol=protocol, unread=reason)
    read = _attribute(config, wiring, channel, attribute)
    if read.unread is not None:
        return _Wired(channel, protocol=protocol, unread=read.unread)
    raw = (
        str(read.value)
        if read.configured
        else str(connector["default"]).replace(_BINDING, channel.name)
    )
    if not raw:
        reason = _EMPTY_DESTINATION.format(key=" / ".join(read.keys))
        return _Wired(channel, protocol=protocol, unread=reason)
    return _Wired(channel, protocol=protocol, destination=_addressed(raw, protocol, direction))


def _attribute(
    config: dict[str, dict[str, str | None]],
    wiring: dict[str, Any],
    channel: _Channel,
    attribute: str,
) -> _Read:
    """One attribute of one channel, across every spelling `wiring.keys` declares for
    its direction. Not configured under any spelling is `_ABSENT`; configured but with no
    value every environment agrees on is unread naming that key; two spellings agreeing
    are one value, and two disagreeing are unread naming both (the controller's ruling:
    which one wins is precedence nothing here measured)."""
    name = _quoted(wiring, channel.name)
    keys = [
        str(template).replace(_BINDING, name).replace(_ATTRIBUTE, attribute)
        for template in wiring["keys"][channel.direction]
    ]
    present = tuple(key for key in keys if key in config)
    if not present:
        return _ABSENT
    values: dict[str, str] = {}
    for key in present:
        agreed = agreed_value_of(config, key)
        if agreed is None:
            return _Read(True, None, _NO_AGREED_VALUE.format(key=key), present)
        values[key] = agreed
    if len(set(values.values())) > 1:
        spelled = " and ".join(f"`{key}` = `{value}`" for key, value in values.items())
        return _Read(True, None, _SPELLINGS_DISAGREE.format(keys=spelled), present)
    return _Read(True, next(iter(values.values())), None, present)


def _quoted(wiring: dict[str, Any], name: str) -> str:
    """A channel name as a key spells it: wrapped in `quote.with` where it contains
    `quote.containing` and is not wrapped already, verbatim otherwise."""
    quote = wiring.get("quote")
    if not quote:
        return name
    mark = str(quote["with"])
    if str(quote["containing"]) in name and not name.startswith(mark):
        return f"{mark}{name}{mark}"
    return name


def _disabled(
    config: dict[str, dict[str, str | None]], wiring: dict[str, Any], channel: _Channel
) -> bool:
    rule = wiring.get("disabled_when")
    if not rule:
        return False
    read = _attribute(config, wiring, channel, str(rule["attribute"]))
    return read.unread is None and _boolean(wiring, read.value) is rule["is"]


def _attaching(config: dict[str, dict[str, str | None]], wiring: dict[str, Any]) -> bool:
    """Whether an orphan takes the sole connector: `orphans` declared, and its `unless`
    key not configured, in every environment, to a value `booleans` reads as its `is`."""
    orphans = wiring.get("orphans")
    if not orphans:
        return False
    unless = orphans.get("unless")
    if not unless:
        return True
    return _boolean(wiring, agreed_value_of(config, str(unless["key"]))) is not unless["is"]


def _boolean(wiring: dict[str, Any], raw: str | None) -> bool | None:
    """A configured value as the configuration system converts a boolean (`wiring.booleans`,
    CP-50 row 21): trimmed where `trimmed`, an empty value no value at all (None — the
    setting's own default applies), and otherwise `True` exactly when it is one of
    `true_values` (compared ignoring case where `ignoring_case`) and `False` for every other
    value."""
    if raw is None:
        return None
    booleans = wiring["booleans"]
    value = raw.strip() if booleans.get("trimmed") else raw
    if not value:
        return None
    truths = [str(entry) for entry in booleans["true_values"]]
    if booleans.get("ignoring_case"):
        return value.casefold() in {entry.casefold() for entry in truths}
    return value in truths


def _serves(connector: dict[str, Any], direction: str) -> bool:
    """Whether a connector-table entry serves `direction`: a read entry by naming a
    destination for it, a protocol-less one by listing it in `directions`."""
    return direction in (connector.get("destination") or {}) or direction in (
        connector.get("directions") or []
    )


def _connector_named(wiring: dict[str, Any], name: str) -> dict[str, Any] | None:
    ignoring_case = wiring.get("connector_names", _EXACT) == _IGNORING_CASE
    for connector in wiring[_CONNECTORS]:
        declared = str(connector["name"])
        if declared == name or (ignoring_case and declared.casefold() == name.casefold()):
            return dict(connector)
    return None


def _unchosen(channel: _Channel, serving: list[dict[str, Any]]) -> dict[str, Any]:
    names = sorted(str(connector["name"]) for connector in serving)
    listed = ", ".join(names)
    candidates = [
        {
            "binding": channel.name,
            "binder": name,
            "reason": _UNCHOSEN_CONNECTOR.format(
                connector=name, count=len(names), direction=channel.direction, names=listed
            ),
        }
        for name in names
    ]
    return _binder_row(channel, candidates, candidates[0]["reason"])


def _unread_connector(channel: _Channel, connector: dict[str, Any], how: str) -> dict[str, Any]:
    """The question a channel wired to a protocol-less connector earns: the connector is
    known and counted, and the wire it carries is the part nobody read."""
    name = str(connector["name"])
    return _binder_question(channel, name, _UNREAD_CONNECTOR.format(connector=name, how=how))


def _binder_question(channel: _Channel, binder: str | None, reason: str) -> dict[str, Any]:
    return _binder_row(
        channel, [{"binding": channel.name, "binder": binder, "reason": reason}], reason
    )


def _binder_row(
    channel: _Channel, candidates: list[dict[str, Any]], evidence: str
) -> dict[str, Any]:
    """A `binder_protocol` question about one channel: WHICH WIRE it speaks is unread, so
    `protocol` is NULL (F2 §3.4) and the channel name is the identity asked about."""
    return {
        "protocol": None,
        "method": None,
        "path": channel.name,
        "question": _BINDER_PROTOCOL,
        "candidates": json.dumps(candidates, sort_keys=True, separators=(",", ":")),
        "evidence": evidence,
    }


def _wired_questions(workspace: Workspace, catalog: Catalog) -> list[dict[str, Any]]:
    """The questions `_wired` leaves: a `binder_protocol` for every channel whose wire was
    not read, and a `channel_destination` for every row whose address was not — its
    candidate carrying the reason, because the candidate is what the document prints.

    Gated on the module's build, `_bean_name_questions`' reason: the `service_identity`
    seam re-checks no gate, and this reads configuration a skipped module still has."""
    if unmet_dependency(workspace, catalog) is not None:
        return []
    rows: list[dict[str, Any]] = []
    for wired in _wired(workspace, catalog):
        if wired.question is not None:
            rows.append(wired.question)
            continue
        if wired.destination is not None:
            continue
        rows.append(
            {
                "protocol": wired.protocol,
                "method": None,
                "path": wired.channel.name,
                "question": _CHANNEL_DESTINATION,
                "candidates": json.dumps(
                    [
                        {
                            "channel": wired.channel.name,
                            "handler": wired.channel.handler,
                            "reason": wired.unread,
                        }
                    ],
                    sort_keys=True,
                    separators=(",", ":"),
                ),
                "evidence": wired.unread,
            }
        )
    return rows


def gaps(workspace: Workspace, catalog: Catalog) -> list[dict[str, Any]]:
    """The `channel_destination` open questions this catalog's unanswered
    channels earn — one per `(channel, handler)` whose destination
    configuration did not give.

    **Why this is a `gaps` function and not a write inside `run`.** The ledger
    is emptied ONCE per resolve, from the pipeline, and that reset runs AFTER
    the engine loop (`resolve/pipeline.py`, `resolve/open_questions.py`'s own
    module docstring): a row written during `run` would be erased before
    anything read it, silently. Every shipped writer sits after the reset, and
    this one rides the same seam (`resolve/service_identity.py`).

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
    _validate_matches(catalog)
    # The third form's questions ride beside whichever address arm follows (spec
    # 2026-09-21 §7b): one per item some environment answers differently.
    indexed = _indexed_questions(workspace, catalog) if _INDEXED in catalog.matches else []
    if _ADDRESS not in catalog.matches:
        return indexed
    if _binding_source(catalog) != _ANNOTATION_VALUE:
        return indexed + _bean_name_questions(workspace, catalog)
    address = catalog.matches[_ADDRESS]
    if _WIRING in address:
        return indexed + _wired_questions(workspace, catalog)
    template = address.get("key")
    config = config_values(workspace)
    placeholders = catalog.config_model.get("placeholders", _DEFAULT_PLACEHOLDERS)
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
    for channel in _channels(workspace, catalog):
        key = None if template is None else str(template).replace(_BINDING, channel.name)
        if key is not None and agreed_value_of(config, key) is not None:
            continue
        name, resolution = _channel_name(config, placeholders, channel.name)
        if resolution == "resolved" and name in fed:
            continue
        if (channel.name, channel.handler) in seen:
            continue
        seen.add((channel.name, channel.handler))
        rows.append(
            {
                # NULL where the binder maps to no protocol: a question that
                # named one would assert the very thing it reports as unread.
                "protocol": _protocol_of(config, address, channel.name, catalog),
                "method": None,
                # The channel name IS the identity this question is about;
                # there is no address, which is the whole question.
                "path": channel.name,
                "question": _CHANNEL_DESTINATION,
                # A list of dicts, the shape every other question kind and
                # every renderer arm uses (`egress/render/document.py`).
                "candidates": json.dumps(
                    [{"channel": channel.name, "handler": channel.handler}],
                    sort_keys=True,
                    separators=(",", ":"),
                ),
                "evidence": _NO_KEY_TEMPLATE if key is None else _NO_AGREED_VALUE.format(key=key),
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
    media = catalog.matches[_MEDIA]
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


# --- catalog validation ---------------------------------------------------
