"""Reads what a `config_join` catalog says (D02 §2d): the record the engine runs on, or the
refusal of a catalog whose words cannot be honoured (`word_checks.py`). The package docstring
says what each block is for."""

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from sextant.application.ports.catalogs import Catalog, CatalogError
from sextant.application.resolve.engines.config_join.word_checks import (
    ADDRESS,
    ALL,
    BEAN_NAME,
    CHANNELS,
    CONNECTORS,
    CONTAINER,
    DIRECTION_BY_TYPE,
    EXACT,
    IGNORING_CASE,
    INDEXED,
    INJECTED,
    MEDIA,
    READ_BY_PROTOCOL,
    SOLE,
    UNSELECTED,
    WIRING,
    parallel,
    validate_address,
    validate_indexed,
    validate_media,
)
from sextant.application.resolve.shapes.rooting import catalog_symbols, check_type_names

# The vocabulary's own default separators (D02 §2d): `selected_by` names a
# LIST of bindings, and one entry may itself COMPOSE several functions into
# a single binding. Both are declarable per catalog (`selection_separator`,
# `composition_separator`) — these are only what a catalog that states
# neither gets, so the two behaviours D02 §2d describes in prose have a
# spelling even before a second framework family declares its own.
_SELECTION_SEPARATOR = ";"
_COMPOSITION_SEPARATOR = "|"


@dataclass(frozen=True)
class SuffixBinding:
    """One binding a bean declares: its suffix, its direction, and which type argument of the
    bean's functional type is the payload."""

    suffix: str
    direction: str
    payload_arg: int


@dataclass(frozen=True)
class SuffixRule:
    """`{when: {implements}, then, direction, payload_arg}`.

    `then` is a suffix or a LIST of them — D02 §2d's "both halves at once"
    case, where one declared bean is an input and an output in the same
    breath and derives TWO rows rather than a single row whose direction
    cannot say which. `direction` and `payload_arg` are read in parallel:
    a scalar applies to every suffix, a list gives each suffix its own. The
    parallel-list form is what makes the both-halves case expressible as
    data — each half of a two-argument functional type carries a different
    payload position and a different direction, and neither is derivable
    from the suffix string without the engine learning the framework's own
    naming convention.

    Defaults: the catalog's own declared `direction` where a rule states
    none, and payload position 0 — the single type argument a one-argument
    functional type carries."""

    # A LIST or a scalar (§3.1): the interface a bean is recognised by may be
    # reachable under more than one name.
    implements: tuple[str, ...]
    bindings: tuple[SuffixBinding, ...]


@dataclass(frozen=True)
class BeanBinding:
    """`binding.from: bean_name`: the name is the bean method's own."""

    # The key template of a binding's destination.
    key: str
    # In the catalog's order: the first rule that matches a bean's type is its rule.
    suffix: tuple[SuffixRule, ...]
    # The key whose value names the beans that bind.
    selected_by: str | None
    selection_separator: str
    composition_separator: str
    # `unselected_binds: sole`, where the key names nobody; else every candidate binds.
    binds_only_a_sole: bool


@dataclass(frozen=True)
class ChannelRule:
    """One annotation argument that names a channel, and the direction that argument means."""

    # A LIST or a scalar (§3.1).
    annotations: tuple[str, ...]
    arg: str
    direction: str
    # The repeatable annotation's container; then `annotations` holds one name.
    container: str | None


@dataclass(frozen=True)
class InjectedRule:
    """A channel named on an injection point."""

    annotations: tuple[str, ...]
    arg: str
    # For an injected type that `direction_by_type` does not name.
    direction: str
    # The injected type's symbol to the direction it takes.
    direction_by_type: Mapping[str, str]


@dataclass(frozen=True)
class ChannelBinding:
    """`binding.from: annotation_value`: the name is the value of an annotation's argument."""

    # The key template of a channel's destination. None: configuration is asked nothing.
    key: str | None
    # Whether `key` stands in the catalog, also with no value (`key:`): such a catalog is one
    # that mints rows, so it declares a wire identity and is no channel index.
    states_key: bool
    channels: tuple[ChannelRule, ...]
    injected: tuple[InjectedRule, ...]


@dataclass(frozen=True)
class Quote:
    """The mark a key wraps a channel's name in where the name holds `containing`."""

    containing: str
    mark: str


@dataclass(frozen=True)
class Booleans:
    """How the configuration system converts a value to a boolean (CP-50 row 21)."""

    true_values: tuple[str, ...]
    ignoring_case: bool
    trimmed: bool


@dataclass(frozen=True)
class BooleanSetting:
    """`{attribute, is}` of a channel, or `{key, is}` of the module."""

    name: str
    value: bool


@dataclass(frozen=True)
class UnreadRule:
    """An attribute that, configured beside the destination's, leaves the destination unread."""

    attribute: str
    # None: whatever value it has.
    value: bool | None


@dataclass(frozen=True)
class Orphans:
    """A channel no configuration wires takes its direction's one connector (`attach:
    sole_connector`, the one rule there is)."""

    unless: BooleanSetting | None


@dataclass(frozen=True)
class Wire:
    """What a READ connector speaks, and where its channels' destinations are."""

    protocol: str
    # A direction to the attribute that names the destination.
    destination: Mapping[str, str]
    # The destination where that attribute is not configured: a template on the channel's name.
    default: str
    # A direction to its rules.
    unread_when: Mapping[str, tuple[UnreadRule, ...]]


@dataclass(frozen=True)
class Connector:
    """One entry of the connector table."""

    name: str
    coordinates: tuple[str, ...]
    # The directions it serves: a read entry names a destination for each, a counted one lists them.
    directions: tuple[str, ...]
    # None: a COUNTED entry, one with no `protocol` (`word_checks.READ_BY_PROTOCOL`).
    wire: Wire | None


@dataclass(frozen=True)
class Wiring:
    """`address_from_config.wiring`: which connector a channel is wired to."""

    # A direction to the spellings of a channel attribute's key.
    keys: Mapping[str, tuple[str, ...]]
    connector_attribute: str
    # Whether a connector's configured name is compared without its case.
    ignoring_case: bool
    quote: Quote | None
    # With no true value where the catalog declares none: then no rule compares a boolean.
    booleans: Booleans
    # What makes a configured channel no channel at all.
    disabled_when: BooleanSetting | None
    # None: a channel no configuration wires is no boundary.
    orphans: Orphans | None
    connectors: tuple[Connector, ...]


@dataclass(frozen=True)
class AddressFromConfig:
    """`address_from_config`: a name the code carries, and the key that says what it means."""

    binding: BeanBinding | ChannelBinding
    # Beside a `ChannelBinding` alone, and then its `key` is absent.
    wiring: Wiring | None
    # The key of the binder a binding is bound to: the binding's own, then the module's default.
    binder_key: str | None
    default_binder_key: str | None
    # A configured binder's name to the protocol it speaks.
    binder_protocols: Mapping[str, str]


@dataclass(frozen=True)
class PredicateRule:
    """The predicate that states an item's path, or its verbs."""

    name: str
    # The fields its arguments bind to, in order.
    args: tuple[str, ...]
    # One of `GATHERS`. None: each argument binds to its own field.
    gather: str | None


@dataclass(frozen=True)
class RequirementPredicate:
    """A predicate that narrows who is served: a demand on the request."""

    kind: str
    args: tuple[str, ...]
    gather: str | None


@dataclass(frozen=True)
class Indexed:
    """`indexed`: routes declared wholly in configuration, as the items of one list."""

    prefix: str
    # The item's field that holds its predicates, and how the framework names an argument
    # written without a key (`<positional>N`).
    predicates_field: str
    positional: str
    path: PredicateRule
    method: PredicateRule
    # Keyed on the predicate's name.
    requirements: Mapping[str, RequirementPredicate]
    # The predicates that narrow who is served in a way no row states.
    pass_through: frozenset[str]
    # The item's field that holds the target, and the direction of the target's row.
    peer_field: str
    peer_direction: str


@dataclass(frozen=True)
class MediaRule:
    """A key whose value is a serializer class, the media column it fills (`consumes` or
    `produces`), and the rows it fills it on."""

    key: str
    fills: str
    protocol: str
    direction: str


@dataclass(frozen=True)
class MediaFromConfig:
    """`media_from_config`. Its two tables answer different questions about the same
    declared class — what MIME it implies, and what is actually on the wire — and a class may
    legitimately appear in one and not the other. They stand beside the rules because those
    already say WHICH configuration key holds a serializer and which rows it covers."""

    rules: tuple[MediaRule, ...]
    # A serializer class to its MIME type.
    values: Mapping[str, str]
    # A serializer class to its format, which the format ladder reads (`passes/format.py`).
    format_from: Mapping[str, str]


@dataclass(frozen=True)
class ConfigJoinWords:
    """What one catalog of the style says: at least one of the three blocks."""

    address: AddressFromConfig | None
    indexed: Indexed | None
    media: MediaFromConfig | None
    # The verbs a route of `indexed` means when it names none (`combinator`'s own word, same
    # spelling). It stands in `matches` itself, which is where `combinator` reads it — the two
    # spellings of one gateway route must not need two declarations. Empty with no `indexed`.
    all_methods: tuple[str, ...]


def words_of(catalog: Catalog) -> ConfigJoinWords:
    matches = catalog.matches
    for path in (("suffix", "when", "implements"), (CHANNELS, "annotation")):
        check_type_names(matches, (ADDRESS, "binding", *path), f"{catalog.source}: matches")
    if ADDRESS not in matches and MEDIA not in matches and INDEXED not in matches:
        raise CatalogError(
            f"loading catalog {catalog.source}: `matches` declares none of "
            f"`{ADDRESS}`, `{INDEXED}` and `{MEDIA}` — a `config_join` catalog declares at "
            f"least one of D02 §2d's vocabularies"
        )
    indexed = _indexed(catalog, matches[INDEXED]) if INDEXED in matches else None
    return ConfigJoinWords(
        address=_address(catalog, matches[ADDRESS]) if ADDRESS in matches else None,
        indexed=indexed,
        media=_media(catalog, matches[MEDIA]) if MEDIA in matches else None,
        all_methods=(
            () if indexed is None else tuple(str(verb) for verb in matches.get("all_methods", []))
        ),
    )


def _address(catalog: Catalog, address: Any) -> AddressFromConfig:
    validate_address(catalog, address)
    binding = address["binding"]
    return AddressFromConfig(
        binding=(
            _bean_binding(catalog, address["key"], binding)
            if binding["from"] == BEAN_NAME
            else _channel_binding(catalog, address, binding)
        ),
        wiring=_wiring(address[WIRING]) if WIRING in address else None,
        binder_key=_text(address.get("binder_key")),
        default_binder_key=_text(address.get("default_binder_key")),
        binder_protocols=dict(address.get("binder_protocols") or {}),
    )


def _text(value: Any) -> str | None:
    return None if value is None else str(value)


def _bean_binding(catalog: Catalog, key: Any, binding: dict[str, Any]) -> BeanBinding:
    return BeanBinding(
        key=str(key),
        suffix=tuple(_suffix_rule(catalog, rule) for rule in binding["suffix"]),
        selected_by=_text(binding.get("selected_by")),
        selection_separator=str(binding.get("selection_separator", _SELECTION_SEPARATOR)),
        composition_separator=str(binding.get("composition_separator", _COMPOSITION_SEPARATOR)),
        binds_only_a_sole=binding.get(UNSELECTED, ALL) == SOLE,
    )


def _suffix_rule(catalog: Catalog, rule: dict[str, Any]) -> SuffixRule:
    then = rule["then"]
    suffixes = then if isinstance(then, list) else [then]
    directions = parallel(rule.get("direction", catalog.direction), len(suffixes))
    payload_args = parallel(rule.get("payload_arg", 0), len(suffixes))
    return SuffixRule(
        implements=catalog_symbols(rule["when"]["implements"], "config_join: when.implements"),
        bindings=tuple(
            SuffixBinding(str(suffix), direction, int(payload_arg))
            for suffix, direction, payload_arg in zip(
                suffixes, directions, payload_args, strict=True
            )
        ),
    )


def _channel_binding(
    catalog: Catalog, address: dict[str, Any], binding: dict[str, Any]
) -> ChannelBinding:
    return ChannelBinding(
        key=_text(address.get("key")),
        states_key="key" in address,
        channels=tuple(_channel_rule(catalog, rule) for rule in binding[CHANNELS]),
        injected=tuple(_injected_rule(catalog, rule) for rule in binding.get(INJECTED, [])),
    )


def _channel_rule(catalog: Catalog, rule: dict[str, Any]) -> ChannelRule:
    container = rule.get(CONTAINER)
    return ChannelRule(
        annotations=catalog_symbols(rule["annotation"], f"{catalog.source}: rule.annotation"),
        arg=rule["arg"],
        direction=rule.get("direction", catalog.direction),
        container=(
            None
            if container is None
            else catalog_symbols(container, f"{catalog.source}: rule.container")[0]
        ),
    )


def _injected_rule(catalog: Catalog, rule: dict[str, Any]) -> InjectedRule:
    where = f"{catalog.source}: {INJECTED}"
    return InjectedRule(
        annotations=catalog_symbols(rule["annotation"], f"{where}.annotation"),
        arg=rule["arg"],
        direction=rule.get("direction", catalog.direction),
        direction_by_type={
            symbol: direction
            for direction, types in rule.get(DIRECTION_BY_TYPE, {}).items()
            for symbol in catalog_symbols(types, f"{where}.{DIRECTION_BY_TYPE}")
        },
    )


def _wiring(wiring: dict[str, Any]) -> Wiring:
    quote = wiring.get("quote")
    booleans = wiring.get("booleans") or {}
    orphans = wiring.get("orphans")
    return Wiring(
        keys={direction: tuple(templates) for direction, templates in wiring["keys"].items()},
        connector_attribute=wiring["connector_attribute"],
        ignoring_case=wiring.get("connector_names", EXACT) == IGNORING_CASE,
        quote=None if quote is None else Quote(quote["containing"], quote["with"]),
        booleans=Booleans(
            true_values=tuple(booleans.get("true_values", [])),
            ignoring_case=booleans.get("ignoring_case", False),
            trimmed=booleans.get("trimmed", False),
        ),
        disabled_when=_setting(wiring.get("disabled_when"), "attribute"),
        orphans=None if orphans is None else Orphans(_setting(orphans.get("unless"), "key")),
        connectors=tuple(_connector(entry) for entry in wiring[CONNECTORS]),
    )


def _setting(rule: dict[str, Any] | None, name: str) -> BooleanSetting | None:
    return None if rule is None else BooleanSetting(rule[name], rule["is"])


def _connector(entry: dict[str, Any]) -> Connector:
    wire = (
        Wire(
            protocol=entry["protocol"],
            destination=dict(entry["destination"]),
            default=entry["default"],
            unread_when={
                direction: tuple(UnreadRule(rule["attribute"], rule.get("is")) for rule in rules)
                for direction, rules in entry.get("unread_when", {}).items()
            },
        )
        if READ_BY_PROTOCOL in entry
        else None
    )
    return Connector(
        name=entry["name"],
        coordinates=tuple(entry["coordinates"]),
        directions=tuple(entry["directions"] if wire is None else wire.destination),
        wire=wire,
    )


def _indexed(catalog: Catalog, block: Any) -> Indexed:
    validate_indexed(catalog, block)
    item = block["item"]
    predicates, peer = item["predicates"], item["peer"]
    return Indexed(
        prefix=block["prefix"],
        predicates_field=predicates["field"],
        positional=predicates["positional"],
        path=_predicate(item["path"]),
        method=_predicate(item["method"]),
        requirements={
            name: RequirementPredicate(rule["kind"], tuple(rule["args"]), rule.get("gather"))
            for name, rule in item.get("requirements", {}).items()
        },
        pass_through=frozenset(str(name) for name in item.get("pass_through", [])),
        peer_field=peer["field"],
        peer_direction=peer.get("direction", catalog.direction),
    )


def _predicate(rule: dict[str, Any]) -> PredicateRule:
    return PredicateRule(rule["name"], tuple(rule["args"]), rule.get("gather"))


def _media(catalog: Catalog, media: Any) -> MediaFromConfig:
    validate_media(catalog, media)
    format_from = media.get("format_from")
    return MediaFromConfig(
        rules=tuple(
            MediaRule(rule["key"], rule["fills"], rule["on"]["protocol"], rule["on"]["direction"])
            for rule in media["rules"]
        ),
        # A class with no MIME type written beside it is one the table does not name.
        values={
            declared: str(mime)
            for declared, mime in (media.get("values") or {}).items()
            if mime is not None
        },
        format_from=dict(format_from) if isinstance(format_from, dict) else {},
    )
