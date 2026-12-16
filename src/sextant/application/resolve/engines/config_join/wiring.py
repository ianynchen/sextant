"""Wires channels to broker connectors."""

import json
from typing import Any

from sextant.application.ports.catalogs import Catalog
from sextant.application.ports.workspace import Workspace
from sextant.application.resolve.base.dependencies import declared_coordinates, unmet_dependency
from sextant.application.resolve.engines.config_join.channels import Channel, channels
from sextant.application.resolve.engines.config_join.rows import addressed, binding_row
from sextant.application.resolve.engines.config_join.words import (
    ADDRESS,
    ATTRIBUTE,
    BINDER_PROTOCOL,
    BINDING,
    CHANNEL_DESTINATION,
    CONNECTORS,
    EXACT,
    IGNORING_CASE,
    NO_AGREED_VALUE,
    READ_BY_PROTOCOL,
    WIRING,
)
from sextant.application.resolve.rules.agreed_config import agreed_value_of, config_values
from sextant.domain.closed_sets import Direction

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
        channel: Channel,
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


def derive_wired_channels(workspace: Workspace, catalog: Catalog) -> None:
    """One row per channel the wiring connects to a broker, on that connector's protocol
    (spec 2026-10-24 §3c), and none for the rest.

    **Unlike `derive_channels`, a wired channel whose destination is unread still
    derives a row.** There a channel names an in-process pipe and the key is the only
    evidence it reaches a broker; here the CONNECTOR is that evidence — configured, or
    the one the framework attaches — so the boundary is declared and only its address is
    unread, `derive_bindings`' own case ("an unresolved address is not an absent
    endpoint"). Its question says why (`gaps`).

    No `read_by` edge is written: the edge exists so an engine that read what FEEDS an
    in-process channel can join it to the handler, and a wired channel's feeder is the
    connector this pass already read. Rows dedupe on wire identity, as `derive_channels`'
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
            binding_row(
                catalog, wired.protocol, direction, wired.destination, wired.channel.handler, None
            )
        )
    workspace.derive("call_endpoints", rows=rows)


def _wired(workspace: Workspace, catalog: Catalog) -> list[_Wired]:
    """The wiring rule over every channel `channels` found (spec 2026-10-24 ruling 2,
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

    Read once per call over `channels`, `resolved_config` and the module's dependency
    set (GUIDELINES §8.7) — `run` and `gaps` each call it once."""
    wiring = catalog.matches[ADDRESS][WIRING]
    config = config_values(workspace)
    declared = declared_coordinates(workspace) or set()
    # EVERY connector in the dependency set counts, a protocol-less entry included: the
    # framework counts every `@Connector` bean (CP-50 rows 6, 16), so Kafka beside MQTT is
    # two connectors, and attaching Kafka there would publish a wire nobody attaches.
    present = [
        connector
        for connector in wiring[CONNECTORS]
        if not declared.isdisjoint(str(entry) for entry in connector["coordinates"])
    ]
    connector_attribute = str(wiring["connector_attribute"])
    # Every channel the framework would produce — a disabled one produces none.
    live: list[tuple[Channel, _Read]] = []
    for channel in channels(workspace, catalog):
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
        if len(serving) == 1 and READ_BY_PROTOCOL not in serving[0]:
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
    channel: Channel,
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
    if READ_BY_PROTOCOL not in connector:
        how = _CONFIGURED_BY.format(key=key)
        return _Wired(channel, question=_unread_connector(channel, connector, how))
    if not _serves(connector, channel.direction):
        reason = _ONE_SIDED_CONNECTOR.format(connector=name, key=key, direction=channel.direction)
        return _Wired(channel, question=_binder_question(channel, name, reason))
    return _destined(config, wiring, channel, connector)


def _destined(
    config: dict[str, dict[str, str | None]],
    wiring: dict[str, Any],
    channel: Channel,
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
        else str(connector["default"]).replace(BINDING, channel.name)
    )
    if not raw:
        reason = _EMPTY_DESTINATION.format(key=" / ".join(read.keys))
        return _Wired(channel, protocol=protocol, unread=reason)
    return _Wired(channel, protocol=protocol, destination=addressed(raw, protocol, direction))


def _attribute(
    config: dict[str, dict[str, str | None]],
    wiring: dict[str, Any],
    channel: Channel,
    attribute: str,
) -> _Read:
    """One attribute of one channel, across every spelling `wiring.keys` declares for
    its direction. Not configured under any spelling is `_ABSENT`; configured but with no
    value every environment agrees on is unread naming that key; two spellings agreeing
    are one value, and two disagreeing are unread naming both (the controller's ruling:
    which one wins is precedence nothing here measured)."""
    name = _quoted(wiring, channel.name)
    keys = [
        str(template).replace(BINDING, name).replace(ATTRIBUTE, attribute)
        for template in wiring["keys"][channel.direction]
    ]
    present = tuple(key for key in keys if key in config)
    if not present:
        return _ABSENT
    values: dict[str, str] = {}
    for key in present:
        agreed = agreed_value_of(config, key)
        if agreed is None:
            return _Read(True, None, NO_AGREED_VALUE.format(key=key), present)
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
    config: dict[str, dict[str, str | None]], wiring: dict[str, Any], channel: Channel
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
    ignoring_case = wiring.get("connector_names", EXACT) == IGNORING_CASE
    for connector in wiring[CONNECTORS]:
        declared = str(connector["name"])
        if declared == name or (ignoring_case and declared.casefold() == name.casefold()):
            return dict(connector)
    return None


def _unchosen(channel: Channel, serving: list[dict[str, Any]]) -> dict[str, Any]:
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


def _unread_connector(channel: Channel, connector: dict[str, Any], how: str) -> dict[str, Any]:
    """The question a channel wired to a protocol-less connector earns: the connector is
    known and counted, and the wire it carries is the part nobody read."""
    name = str(connector["name"])
    return _binder_question(channel, name, _UNREAD_CONNECTOR.format(connector=name, how=how))


def _binder_question(channel: Channel, binder: str | None, reason: str) -> dict[str, Any]:
    return _binder_row(
        channel, [{"binding": channel.name, "binder": binder, "reason": reason}], reason
    )


def _binder_row(
    channel: Channel, candidates: list[dict[str, Any]], evidence: str
) -> dict[str, Any]:
    """A `binder_protocol` question about one channel: WHICH WIRE it speaks is unread, so
    `protocol` is NULL (F2 §3.4) and the channel name is the identity asked about."""
    return {
        "protocol": None,
        "method": None,
        "path": channel.name,
        "question": BINDER_PROTOCOL,
        "candidates": json.dumps(candidates, sort_keys=True, separators=(",", ":")),
        "evidence": evidence,
    }


def wired_questions(workspace: Workspace, catalog: Catalog) -> list[dict[str, Any]]:
    """The questions `_wired` leaves: a `binder_protocol` for every channel whose wire was
    not read, and a `channel_destination` for every row whose address was not — its
    candidate carrying the reason, because the candidate is what the document prints.

    Gated on the module's build, `bean_name_questions`' reason: the `service_identity`
    seam re-checks no gate, and this reads configuration a skipped module still has."""
    if unmet_dependency(workspace, catalog, style_gated=True) is not None:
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
                "question": CHANNEL_DESTINATION,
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
