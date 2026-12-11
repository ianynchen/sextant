"""Names the catalog's key words."""

from typing import Any

_ADDRESS = "address_from_config"
_MEDIA = "media_from_config"
# The third address form (spec 2026-09-21 §7b): `{prefix, item}` — items are the
# `<prefix>[N]` keys the config layer flattens a list to, and `item` says which fields
# to read and how. Every word in it is catalog data: the predicate names, the field
# order each one binds its positional arguments into, the positional-key prefix the
# framework spells (`positional`), and which names narrow WHO is served and are passed
# through. The engine knows one grammar, `shortcut` — `Name=a,b`, split on the first
# `=`, tokenised on `,` — and two ways a predicate gathers its positional arguments.
_INDEXED = "indexed"


_GATHER_LIST = "list"
_GATHER_LIST_TAIL_FLAG = "list_tail_flag"
_GATHERS = (_GATHER_LIST, _GATHER_LIST_TAIL_FLAG)


# The one placeholder a key template carries. A template names the binding
# it is asking about; everything else in the key is literal.
_BINDING = "{binding}"
# The two `binding.from` sources this engine implements. A catalog naming
# anything else is refused rather than silently read as one of them.
#
# `bean_name` (D02 §2d: "its bean name is the method's own name") was the
# only one until Task 9. `annotation_value` is the second: the name is the
# value of the argument `channels` declares, on the annotation `channels`
# declares. Measured before it was built on (§8.1) — the probe found those
# arguments reaching the fact stream verbatim, keyed by attribute name, on
# both the consuming and the producing side of one flow
# (`scripts/probes/spring-integration-destinations.md`, Q2/Q3).
_BEAN_NAME = "bean_name"
_ANNOTATION_VALUE = "annotation_value"


# `annotation_value`'s own rule list: one entry per `(annotation, argument)`
# pair the framework spells a name with, each carrying the direction that
# argument means. A framework uses more than one annotation and more than one
# attribute for this, and which attribute means which direction is exactly
# the knowledge that must stay in the catalog.
_CHANNELS = "channels"
# A `channels` rule's repeatable CONTAINER (spec 2026-10-24 §3a): two uses of one
# repeatable annotation on one method reach the class file as the container alone (JLS
# 9.7.5), so a rule naming only the member reads neither. `annotation_driven`'s
# `mapping.annotations[].container` is the same word one style over, folded by the same
# `effective_annotations.folded_rows`.
_CONTAINER = "container"
# `annotation_value`'s second rule list: a channel named on an INJECTION POINT — a field,
# or a method or constructor parameter — rather than on a method. Its direction is the
# injected TYPE's (`direction_by_type`), which is how the framework tells a producer
# handle from a stream (CP-49 rows 21, 26), and the declaration carrying it is the row's
# handler or caller.
_INJECTED = "injected"
_DIRECTION_BY_TYPE = "direction_by_type"
# The channel WIRING (spec 2026-10-24 §3a, rulings 1-2): which connector a channel is
# wired to, from configuration or from the dependency set, and so which protocol it speaks and
# which configured attribute names its destination. Every word in it is catalog data;
# the engine knows one attachment rule and two ways to compare a connector's name.
_WIRING = "wiring"
_CONNECTORS = "connectors"
_ATTRIBUTE = "{attribute}"
# The one attachment rule implemented: every orphan of a direction takes that direction's
# connector when exactly one is in the module's dependency set (CP-50 rows 7, 17).
_SOLE_CONNECTOR = "sole_connector"
# The key whose presence makes a connector-table entry READ: an entry with no `protocol`
# names a connector the framework counts (CP-50 rows 6, 16) and this catalog cannot read a
# wire for — MQTT, Camel — so it decides attachment and is a question wherever it wires.
_READ_BY_PROTOCOL = "protocol"


_EXACT = "exact"
_IGNORING_CASE = "ignoring_case"


# The 2K hand-off this style files (2G design §6's closed set, extended by 2O
# design §0 — `resolve/open_questions.py` is where the set lives and where a
# value outside it is refused).
_CHANNEL_DESTINATION = "channel_destination"
_BINDER_PROTOCOL = "binder_protocol"


_NO_AGREED_VALUE = "resolved_config carries no value every environment agrees on for `{key}`"


# F2 §3.4's cardinality conjunct: what binds when the selection key names
# nobody. `all` is every candidate; `sole` is the one candidate where there is
# exactly one, and NOTHING where there are several.
_UNSELECTED = "unselected_binds"
_ALL = "all"
_SOLE = "sole"
_UNSELECTED_VALUES = (_ALL, _SOLE)


def _parallel(value: Any, count: int) -> list[Any]:
    """A scalar repeated, or a list taken as written — `_validate_matches`
    has already refused a list of the wrong length."""
    return list(value) if isinstance(value, list) else [value] * count
