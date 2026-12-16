"""Finds the channel names a catalog's rules name."""

import json
from typing import Any

from sextant.application.ports.catalogs import Catalog
from sextant.application.ports.workspace import Workspace
from sextant.application.resolve.engines.config_join.rows import addressed, binding_row, protocol_of
from sextant.application.resolve.engines.config_join.words import (
    ADDRESS,
    BINDING,
    CHANNELS,
    CONTAINER,
    DIRECTION_BY_TYPE,
    INJECTED,
)
from sextant.application.resolve.rules.agreed_config import agreed_value_of, config_values
from sextant.application.resolve.rules.config import _DEFAULT_PLACEHOLDERS
from sextant.application.resolve.rules.effective_annotations import folded_rows
from sextant.application.resolve.rules.field_types import field_types_by_symbol
from sextant.application.resolve.shapes.rooting import catalog_symbols

# The two ends of the channel edge this engine touches (spec 2026-09-21 §3b): it WRITES
# `read_by` — a handler whose annotation names a channel — and READS `fed_by` in `gaps`,
# to ask only about a channel nothing fed. `sends_to` — a handler's output channel,
# written by the fluent engine — is read by nothing here (`OI-107`).
_READ_BY = "read_by"


# --- job 1, the second binding source: `from: annotation_value` -----------


class Channel:
    """One name a declared annotation argument carried: the name itself, the
    METHOD the annotation sits on, and the direction the catalog says that
    argument means."""

    __slots__ = ("direction", "handler", "name")

    def __init__(self, name: str, handler: str, direction: str) -> None:
        self.name = name
        self.handler = handler
        self.direction = direction


def derive_channels(workspace: Workspace, catalog: Catalog) -> None:
    """One row per named channel whose destination configuration ANSWERED,
    and nothing at all for the rest.

    **The asymmetry against `derive_bindings` is the point, not an
    inconsistency.** A bean-name binding whose key nobody answered still
    derives a row, because the BEAN is the declaration: it exists, the
    binding was declared, and only the address is unread (D02 §2d, "an
    unresolved address is not an absent endpoint"). A channel name is not a
    declaration of a wire — it names an in-process pipe, and whether that
    pipe reaches a broker at all is exactly what nobody answered. A row with
    `path` NULL would therefore assert a boundary no declaration in the
    module makes, which is §8's cardinal sin with the address column left
    honest. The channel is not dropped either: `gaps` files it as a
    `channel_destination` question, which is a hand-off with the channel name
    and the handler in it rather than a fabricated wire.

    Rows carry no `request_shape`. A channel annotation names a channel and
    nothing else — there is no functional type argument to root a payload
    from, and the annotated method's own signature is not one either (what a
    framework passes a channel handler is its own convention, and no probe
    has measured one), so both shape columns and `handler_signature` stay
    NULL rather than claiming a contract nobody read.

    **The same walk also writes the channel edge** (spec 2026-09-21 §3b): one
    `read_by` row per indexed channel — the handler, the direction the
    annotation's attribute means, and nothing about the wire, so `protocol` and
    `destination` are NULL and a feeder's row supplies both when the join pass
    finds one. Collected in this loop rather than in a second one so the
    annotation facts, the method symbols and `resolved_config` are each read
    once per run (GUIDELINES §8.7), and BEFORE the key-template gate below:
    the edge is written whether or not the catalog declares a `key`, and that
    is the point of the table — this catalog's destinations are not in
    configuration at all, so the only thing that can answer for a channel is
    an engine that read the adapter feeding it, and this edge is how that
    answer reaches the handler.

    The channel NAME on the edge is resolved on the way in, unlike the key
    lookup one line down, because the two ask different things. The key
    template asks configuration about the name AS WRITTEN — a project
    convention keyed on the spelling. The edge must carry the name the
    framework actually subscribes the handler to, which for a placeholder is
    the configured VALUE, or the feeder that read that value never joins
    (§0c B5).
    """
    address = catalog.matches[ADDRESS]
    template = address.get("key")
    config = config_values(workspace)
    placeholders = catalog.config_model.get("placeholders", _DEFAULT_PLACEHOLDERS)
    rows: list[dict[str, Any]] = []
    readers: list[dict[str, Any]] = []
    # Every row here has a known identity — a channel with no answered
    # destination derives nothing at all — so unlike `derive_bindings` this
    # set can never hold the NULL-path rows that must not collapse.
    seen: set[tuple[str, str, str]] = set()
    for channel in channels(workspace, catalog):
        name, resolution = channel_name(config, placeholders, channel.name)
        readers.append(
            {
                "channel": name,
                "role": _READ_BY,
                "symbol": channel.handler,
                "protocol": None,
                "direction": channel.direction,
                "destination": None,
                "catalog_id": catalog.id,
                "resolution": resolution,
            }
        )
        if template is None:
            continue
        protocol = protocol_of(config, address, channel.name, catalog)
        if protocol is None:
            # The same rule as the `bean_name` loop's, and reached the same way:
            # a configured binder the catalog maps to no protocol leaves the WIRE
            # unread, so no row. `gaps` files the question — its
            # `channel_destination` arm already runs for this shape, and
            # `_unmapped_binder_questions` covers the other.
            #
            # Unreachable for every shipped catalog of this shape today (none
            # declares `binder_protocols`), and written rather than asserted
            # away: the type says it can happen, and a shape that silently
            # published `None` as a protocol is exactly what this change exists
            # to stop.
            continue
        resolved = agreed_value_of(config, str(template).replace(BINDING, channel.name))
        if resolved is None:
            continue
        destination = addressed(resolved, protocol, channel.direction)
        identity = (protocol, channel.direction, destination)
        if identity in seen:
            continue
        seen.add(identity)
        rows.append(
            binding_row(catalog, protocol, channel.direction, destination, channel.handler, None)
        )
    workspace.derive("call_endpoints", rows=rows)
    workspace.derive("channel_bindings_insert", rows=readers)


def channels(workspace: Workspace, catalog: Catalog) -> list[Channel]:
    """Every name a declared `channels` rule found, deterministically ordered.

    **The target must be a METHOD**, and that is a conjunct rather than
    housekeeping — the `scheduled_work._declarations` rule, one table over. An
    annotation that names a channel is `@Target`-legal on an ANNOTATION TYPE
    too, which is how a module composes its own stereotype; that declaration
    wires nothing to any channel, so publishing it would name a boundary
    against a type the framework never invokes and a handler nobody calls.

    **The value must be a non-empty STRING.** An argument the extractor
    recorded as an array, a nested annotation or a number is not a channel
    name, and spelling one as text would ask configuration about a name
    nobody wrote; an argument written empty is not a name either, and the key
    template built from it would carry an answer belonging to nothing.

    Nothing is resolved on the way in: a name still carrying a placeholder
    expression is asked about exactly as written, which is the phase-wide
    rule (rows keep expressions, `resolved_config` keeps values).

    **A rule's `container` is folded first** (spec 2026-10-24 §3a): every use the
    container holds is read as a use of the rule's own annotation on the same method,
    through the same `folded_rows` `annotation_driven` folds its containers with. And
    the `injected` rules add the channels named on injection points
    (`_injected_channels`). A catalog declaring neither word reads exactly what it read
    before either existed.
    """
    binding = catalog.matches[ADDRESS]["binding"]
    by_annotation: dict[str, list[dict[str, Any]]] = {}
    containers: dict[str, str] = {}
    for rule in binding[CHANNELS]:
        # A LIST or a scalar (§3.1): one rule reachable under several annotation
        # names files under each, which is what a dict keyed by symbol already
        # expects — the rule object itself is shared, not copied.
        symbols = catalog_symbols(rule["annotation"], f"{catalog.source}: rule.annotation")
        for symbol in symbols:
            by_annotation.setdefault(symbol, []).append(rule)
        if rule.get(CONTAINER) is not None:
            # One member: `_validate_channel_rule` refuses a container beside a list.
            container = catalog_symbols(rule[CONTAINER], f"{catalog.source}: rule.container")
            containers[container[0]] = symbols[0]
    methods = {str(row["symbol"]) for row in workspace.query("method_symbols")}
    rows = [
        {
            "target": str(row["target"]),
            "annotation": str(row["annotation"]),
            "args": _annotation_arguments(row["args"]),
        }
        for row in workspace.query("annotations")
    ]
    found: list[Channel] = []
    seen: set[tuple[str, str, str]] = set()
    for row in [*rows, *folded_rows(rows, containers)]:
        target = row["target"]
        if target not in methods:
            continue
        for rule in by_annotation.get(row["annotation"], []):
            value = row["args"].get(str(rule["arg"]))
            if not isinstance(value, str) or not value:
                continue
            direction = str(rule.get("direction", catalog.direction))
            if (value, direction, target) in seen:
                continue
            seen.add((value, direction, target))
            found.append(Channel(value, target, direction))
    for channel in _injected_channels(workspace, catalog, rows):
        if (channel.name, channel.direction, channel.handler) in seen:
            continue
        seen.add((channel.name, channel.direction, channel.handler))
        found.append(channel)
    # Sorted here rather than relying on the `annotations` query's own order:
    # the order rows reach `call_endpoints` and the ledger is a property of
    # this pass (NFR-1), and two rules of one catalog may answer for the same
    # annotation fact.
    return sorted(found, key=lambda channel: (channel.name, channel.direction, channel.handler))


def _injected_channels(
    workspace: Workspace, catalog: Catalog, annotation_rows: list[dict[str, Any]]
) -> list[Channel]:
    """The channels the `injected` rules name on INJECTION POINTS (spec 2026-10-24 §3a): a
    field carrying the rule's annotation, and a method or constructor parameter carrying
    it. Its direction is `direction_by_type`'s for the injected type — the field's
    declared type, the parameter's erased one — and the rule's own `direction` for any
    other type; the field, or the declaration whose parameter it is, is the channel's
    symbol.

    A parameter's annotations live inside its declaration's signature and are never their
    own `annotation` fact (Task 6 checkpoint (3), `shapes/call_facts.py`'s reader), so the
    parameter half is a second read — of the declarations, once, and only for a catalog
    declaring the word."""
    rules = catalog.matches[ADDRESS]["binding"].get(INJECTED) or []
    if not rules:
        return []
    fields = field_types_by_symbol(workspace)
    parameter_lists = _parameter_lists(workspace)
    found: list[Channel] = []
    for rule in rules:
        where = f"{catalog.source}: {INJECTED}"
        annotations = set(catalog_symbols(rule["annotation"], f"{where}.annotation"))
        by_type = {
            symbol: str(direction)
            for direction, types in (rule.get(DIRECTION_BY_TYPE) or {}).items()
            for symbol in catalog_symbols(types, f"{where}.{DIRECTION_BY_TYPE}")
        }
        otherwise = str(rule.get("direction", catalog.direction))
        arg = str(rule["arg"])
        for row in annotation_rows:
            if row["annotation"] not in annotations or row["target"] not in fields:
                continue
            value = row["args"].get(arg)
            if isinstance(value, str) and value:
                direction = by_type.get(fields[row["target"]], otherwise)
                found.append(Channel(value, row["target"], direction))
        for symbol, parameters in parameter_lists:
            for parameter in parameters:
                type_symbol = str(
                    parameter.get("erased_symbol")
                    or (parameter.get("type") or {}).get("symbol")
                    or ""
                )
                for use in parameter.get("annotations") or []:
                    if use.get("annotation") not in annotations:
                        continue
                    value = (use.get("args") or {}).get(arg)
                    if isinstance(value, str) and value:
                        found.append(Channel(value, symbol, by_type.get(type_symbol, otherwise)))
    return found


def _parameter_lists(workspace: Workspace) -> list[tuple[str, list[dict[str, Any]]]]:
    """Every declared method's and constructor's own parameter list, keyed by its
    module-prefixed symbol. `method_declarations` hands its signature over decoded and
    `constructor_declarations` as JSON text (`named_sql._DECODED_COLUMNS`), so both
    shapes are read."""
    lists: list[tuple[str, list[dict[str, Any]]]] = []
    for name in ("method_declarations", "constructor_declarations"):
        for row in workspace.query(name):
            signature = row["signature"]
            if isinstance(signature, str):
                signature = json.loads(signature)
            parameters = signature.get("parameters") if isinstance(signature, dict) else None
            if parameters:
                lists.append((str(row["symbol"]), list(parameters)))
    return lists


def channel_index(workspace: Workspace, catalog: Catalog) -> list[Channel]:
    """`channels` under its public name (spec 2026-09-21 §3a): the channel names a
    module's handlers subscribe to, which a bean-identity caller reads to resolve a
    channel reference by name — the container auto-creates a channel under any
    referenced name, so a name this index knows is a channel whether or not a method
    declares it. Each entry carries `name`, `handler` and `direction`."""
    return channels(workspace, catalog)


def channel_name(
    config: dict[str, dict[str, str | None]], placeholders: dict[str, str], raw: str
) -> tuple[str, str]:
    """The channel name the framework subscribes a handler to, and whether it was read:
    `(value, "resolved")` for a name whose every placeholder configuration answered
    with one value (`agreed_value_of`), `(raw, "unresolved")` where any placeholder went
    unanswered, and `(raw, "resolved")` for a name carrying no placeholder at all —
    nothing was asked, so nothing went unanswered.

    The delimiters are the config model's, read as `resolve/rules/config.py` reads them and
    defaulting as it defaults, never hard-coded here. An opening delimiter with no
    closing one is text, as it is there. A `default_separator` inside a placeholder
    splits the KEY off for the lookup and nothing more: a spelled default is not
    substituted when configuration does not answer, so such a name stays `unresolved`
    rather than resolving to a default this pass did not verify the framework applies
    under every layering — the conservative answer, revisited if a fixture spells one."""
    open_ = placeholders.get("open", "${")
    close_ = placeholders.get("close", "}")
    separator = placeholders.get("default_separator", ":")
    parts: list[str] = []
    index = 0
    while True:
        start = raw.find(open_, index)
        if start == -1:
            parts.append(raw[index:])
            break
        end = raw.find(close_, start + len(open_))
        if end == -1:
            parts.append(raw[index:])
            break
        key = raw[start + len(open_) : end].split(separator, 1)[0]
        value = agreed_value_of(config, key)
        if value is None:
            return raw, "unresolved"
        parts.append(raw[index:start])
        parts.append(value)
        index = end + len(close_)
    return "".join(parts), "resolved"


def _annotation_arguments(raw: object) -> dict[str, Any]:
    """One annotation's arguments, decoded — an empty mapping where the fact
    carries none, which is what an annotation written with no arguments is
    (the `scheduled_work._arguments` precedent)."""
    if raw is None:
        return {}
    decoded = json.loads(str(raw))
    return decoded if isinstance(decoded, dict) else {}
