"""Refuses a `config_join` catalog whose words the engine cannot honour. `words.py` reads the
blocks and hands them here; the record it builds is of a catalog that passed. Every value
checked here reaches either a derived row's identity columns or a bound SQL
parameter, where a typo is indistinguishable from an observation."""

from typing import Any, cast

from sextant.application.ports.catalogs import Catalog, CatalogError
from sextant.application.resolve.rules.format_words import validate_formats
from sextant.application.resolve.shapes.rooting import names_a_type
from sextant.domain.closed_sets import Direction, Protocol

ADDRESS = "address_from_config"
MEDIA = "media_from_config"
# The third address form (spec 2026-09-21 §7b): `{prefix, item}` — items are the
# `<prefix>[N]` keys the config layer flattens a list to, and `item` says which fields
# to read and how. Every word in it is catalog data: the predicate names, the field
# order each one binds its positional arguments into, the positional-key prefix the
# framework spells (`positional`), and which names narrow WHO is served and are passed
# through. The engine knows one grammar, `shortcut` — `Name=a,b`, split on the first
# `=`, tokenised on `,` — and two ways a predicate gathers its positional arguments.
INDEXED = "indexed"


_GATHER_LIST = "list"
GATHER_LIST_TAIL_FLAG = "list_tail_flag"
GATHERS = (_GATHER_LIST, GATHER_LIST_TAIL_FLAG)


# The one placeholder a key template carries. A template names the binding
# it is asking about; everything else in the key is literal.
BINDING = "{binding}"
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
BEAN_NAME = "bean_name"
ANNOTATION_VALUE = "annotation_value"


# `annotation_value`'s own rule list: one entry per `(annotation, argument)`
# pair the framework spells a name with, each carrying the direction that
# argument means. A framework uses more than one annotation and more than one
# attribute for this, and which attribute means which direction is exactly
# the knowledge that must stay in the catalog.
CHANNELS = "channels"
# A `channels` rule's repeatable CONTAINER (spec 2026-10-24 §3a): two uses of one
# repeatable annotation on one method reach the class file as the container alone (JLS
# 9.7.5), so a rule naming only the member reads neither. `annotation_driven`'s
# `mapping.annotations[].container` is the same word one style over, folded by the same
# `effective_annotations.folded_rows`.
CONTAINER = "container"
# `annotation_value`'s second rule list: a channel named on an INJECTION POINT — a field,
# or a method or constructor parameter — rather than on a method. Its direction is the
# injected TYPE's (`direction_by_type`), which is how the framework tells a producer
# handle from a stream (CP-49 rows 21, 26), and the declaration carrying it is the row's
# handler or caller.
INJECTED = "injected"
DIRECTION_BY_TYPE = "direction_by_type"
# The channel WIRING (spec 2026-10-24 §3a, rulings 1-2): which connector a channel is
# wired to, from configuration or from the dependency set, and so which protocol it speaks and
# which configured attribute names its destination. Every word in it is catalog data;
# the engine knows one attachment rule and two ways to compare a connector's name.
WIRING = "wiring"
CONNECTORS = "connectors"
ATTRIBUTE = "{attribute}"
# The one attachment rule implemented: every orphan of a direction takes that direction's
# connector when exactly one is in the module's dependency set (CP-50 rows 7, 17).
SOLE_CONNECTOR = "sole_connector"
# The key whose presence makes a connector-table entry READ: an entry with no `protocol`
# names a connector the framework counts (CP-50 rows 6, 16) and this catalog cannot read a
# wire for — MQTT, Camel — so it decides attachment and is a question wherever it wires.
READ_BY_PROTOCOL = "protocol"


EXACT = "exact"
IGNORING_CASE = "ignoring_case"


# F2 §3.4's cardinality conjunct: what binds when the selection key names
# nobody. `all` is every candidate; `sole` is the one candidate where there is
# exactly one, and NOTHING where there are several.
UNSELECTED = "unselected_binds"
ALL = "all"
SOLE = "sole"
UNSELECTED_VALUES = (ALL, SOLE)


_SHORTCUT = "shortcut"
# The four requirement kinds the stash's readers know (`request_requirements.py`,
# the combinator's `_REQUIREMENT_KINDS`) — closed for the same reason `_FILLABLE` is.
_REQUIREMENT_KINDS = ("header", "query", "cookie", "param")


_BINDING_SOURCES = (ANNOTATION_VALUE, BEAN_NAME)
_ATTACH_RULES = (SOLE_CONNECTOR,)
_NAME_MATCHING = (EXACT, IGNORING_CASE)
# D01 §3's two media columns — the closed set `fills` may name.
_FILLABLE = ("consumes", "produces")


def parallel(value: Any, count: int) -> list[Any]:
    """A scalar repeated, or a list taken as written — `_validate_suffix_rule`
    has already refused a list of the wrong length."""
    return list(value) if isinstance(value, list) else [value] * count


def validate_indexed(catalog: Catalog, block: Any) -> None:
    """The third form's shape (spec 2026-09-21 §7b). Every value below reaches a
    derived row's identity, the stash, or the key match against `resolved_config`, so
    a misspelling is a silent miss or a wrong row: the one grammar and the two gather
    words are closed; a requirement's `kind` is one of the stash readers' four; the
    peer's direction is D00's; `args` is the field order a rule binds positional
    arguments into, so it is a non-empty list of names."""
    where = f"loading catalog {catalog.source}: `{INDEXED}`"
    item = block.get("item") if isinstance(block, dict) else None
    if not isinstance(
        block.get("prefix") if isinstance(block, dict) else None, str
    ) or not isinstance(item, dict):
        raise CatalogError(f"{where} needs `prefix` and `item` (D02 §2d)")
    predicates = item.get("predicates")
    if (
        not isinstance(predicates, dict)
        or not isinstance(predicates.get("field"), str)
        or not isinstance(predicates.get("positional"), str)
        or predicates.get("grammar") != _SHORTCUT
    ):
        raise CatalogError(
            f"{where}.item.predicates must be `{{field, grammar: {_SHORTCUT}, positional}}` — "
            f"the one grammar this engine reads — got {predicates!r}"
        )

    def rule(name: str, declared: Any, *, kind: bool = False) -> None:
        shaped = (
            isinstance(declared, dict)
            and (kind or isinstance(declared.get("name"), str))
            and isinstance(declared.get("args"), list)
            and declared["args"]
            and all(isinstance(field, str) for field in declared["args"])
            and ("gather" not in declared or declared["gather"] in GATHERS)
        )
        if not shaped:
            raise CatalogError(
                f"{where}.item.{name} must be `{{{'kind' if kind else 'name'}, args: [<field>, ...], "
                f"gather?: {' | '.join(GATHERS)}}}` — got {declared!r}"
            )
        if declared.get("gather") == GATHER_LIST_TAIL_FLAG and len(declared["args"]) < 2:
            raise CatalogError(
                f"{where}.item.{name}: `gather: {GATHER_LIST_TAIL_FLAG}` needs two fields"
            )
        if kind:
            _closed_string(
                catalog, f"{INDEXED}.item.{name}.kind", declared.get("kind"), _REQUIREMENT_KINDS
            )

    rule("path", item.get("path"))
    rule("method", item.get("method"))
    requirements = item.get("requirements", {})
    if not isinstance(requirements, dict):
        raise CatalogError(
            f"{where}.item.requirements must map a predicate name to `{{kind, args}}`"
        )
    for name, declared in requirements.items():
        rule(f"requirements.{name}", declared, kind=True)
    if not isinstance(item.get("pass_through", []), list):
        raise CatalogError(f"{where}.item.pass_through must be a list of predicate names")
    peer = item.get("peer")
    if not isinstance(peer, dict) or not isinstance(peer.get("field"), str):
        raise CatalogError(f"{where}.item.peer must be `{{field, direction?}}`, got {peer!r}")
    _closed(
        catalog,
        f"{INDEXED}.item.peer.direction",
        peer.get("direction", catalog.direction),
        Direction,
    )


def _closed_string(catalog: Catalog, field: str, value: Any, values: tuple[str, ...]) -> None:
    if value not in values:
        raise CatalogError(
            f"loading catalog {catalog.source}: `{field}: {value}` is not one of "
            f"{', '.join(values)} (NFR-5)"
        )


def validate_address(catalog: Catalog, address: Any) -> None:
    if not isinstance(address, dict) or not isinstance(address.get("binding"), dict):
        raise CatalogError(
            f"loading catalog {catalog.source}: `{ADDRESS}` needs `key` and `binding` (D02 §2d)"
        )
    source = address["binding"].get("from")
    if source not in _BINDING_SOURCES:
        raise CatalogError(
            f"loading catalog {catalog.source}: `{ADDRESS}.binding.from` must be one of "
            f"{', '.join(f'`{name}`' for name in _BINDING_SOURCES)} — the binding-name "
            f"sources this engine implements (D02 §2d)"
        )
    # `key` is required for `bean_name` and OPTIONAL for `annotation_value`,
    # and the split is a claim about the two sources rather than a relaxation.
    # A bean-name binding with no key template asks configuration nothing and
    # can then only ever derive the degraded rows below — a file that reads as
    # a whole framework's bindings and means none of them. A framework whose
    # channels have NO standard configuration key is a real case, and the
    # honest catalog for it declares none: it enumerates the names, derives
    # nothing, and files each one as a question. Requiring a key there would
    # force a template to be invented, which is a convention no framework
    # states.
    if WIRING in address and source != ANNOTATION_VALUE:
        raise CatalogError(
            f"loading catalog {catalog.source}: `{ADDRESS}.{WIRING}` wires channels, so it "
            f"needs `binding.from: {ANNOTATION_VALUE}` (D02 §2d)"
        )
    if WIRING in address and "key" in address:
        raise CatalogError(
            f"loading catalog {catalog.source}: `{ADDRESS}` declares both `key` and "
            f"`{WIRING}` — a wired channel's destination attribute is its connector's, so "
            f"one catalog-wide key would answer for every connector (D02 §2d)"
        )
    if source == BEAN_NAME and "key" not in address:
        raise CatalogError(
            f"loading catalog {catalog.source}: `{ADDRESS}` needs `key` and `binding` (D02 §2d)"
        )
    # Both per-binding templates take the same check (fix round 1, M-8):
    # `binder_key` is as per-binding as `key` is, and one missing placeholder
    # is the whole difference between "what does THIS binding speak" and "read
    # one key and answer it for every bean in the module". `default_binder_key`
    # is deliberately not in this list — it is the module-wide fallback, and
    # naming no binding is exactly what makes it that.
    for field in ("key", "binder_key"):
        template = address.get(field)
        if template is not None and BINDING not in str(template):
            raise CatalogError(
                f"loading catalog {catalog.source}: `{ADDRESS}.{field}` must carry the "
                f"`{BINDING}` placeholder — a per-binding key template naming no "
                f"binding resolves the same answer for every bean (D02 §2d)"
            )
    binding = address["binding"]
    if source == ANNOTATION_VALUE:
        channels = binding.get(CHANNELS)
        if not isinstance(channels, list) or not channels:
            raise CatalogError(
                f"loading catalog {catalog.source}: `{ADDRESS}.binding.{CHANNELS}` must "
                f"be a non-empty list of rules (D02 §2d)"
            )
        for rule in channels:
            _validate_channel_rule(catalog, rule)
        injected = binding.get(INJECTED, [])
        if not isinstance(injected, list):
            raise CatalogError(
                f"loading catalog {catalog.source}: `{ADDRESS}.binding.{INJECTED}` must be "
                f"a list of rules (D02 §2d)"
            )
        for rule in injected:
            _validate_injected_rule(catalog, rule)
        if WIRING in address:
            _validate_wiring(catalog, address[WIRING], [*channels, *injected])
    else:
        suffix = binding.get("suffix")
        if not isinstance(suffix, list) or not suffix:
            raise CatalogError(
                f"loading catalog {catalog.source}: `{ADDRESS}.binding.suffix` must be "
                f"a non-empty list of rules (D02 §2d)"
            )
        for rule in suffix:
            _validate_suffix_rule(catalog, rule)
        _validate_unselected(catalog, binding)
    for name, protocol in (address.get("binder_protocols") or {}).items():
        _closed(catalog, f"{ADDRESS}.binder_protocols.{name}", protocol, Protocol)


def _validate_channel_rule(catalog: Catalog, rule: Any) -> None:
    """One `channels` entry. Both halves are matched VERBATIM against a fact —
    the annotation's fully qualified name and the argument's attribute name —
    so a typo in either declines silently and forever, which is why they are
    checked for shape here and paired with a near-miss and a positive in the
    suite (§10)."""
    valid = (
        isinstance(rule, dict)
        and names_a_type(rule.get("annotation"))
        and isinstance(rule.get("arg"), str)
    )
    if not valid:
        raise CatalogError(
            f"loading catalog {catalog.source}: every `{ADDRESS}.binding.{CHANNELS}` "
            f"entry must be `{{annotation: <type>|[<type>, ...], arg: <attribute>, "
            f"direction: <direction>}}`, "
            f"got {rule!r}"
        )
    _closed(
        catalog,
        f"{ADDRESS}.binding.{CHANNELS}.direction",
        rule.get("direction", catalog.direction),
        Direction,
    )
    container = rule.get(CONTAINER)
    if container is not None and not (
        isinstance(container, str) and container and isinstance(rule["annotation"], str)
    ):
        raise CatalogError(
            f"loading catalog {catalog.source}: `{ADDRESS}.binding.{CHANNELS}.{CONTAINER}` "
            f"must name ONE container type beside ONE annotation — a container folds into a "
            f"single member — got {rule!r}"
        )


def _validate_injected_rule(catalog: Catalog, rule: Any) -> None:
    """One `injected` entry: the annotation(s) and attribute as `channels` takes them,
    the direction for any injected type, and `direction_by_type` mapping a direction to
    the types that take it. Every half is matched verbatim against a fact, so a typo
    declines silently and forever."""
    where = f"loading catalog {catalog.source}: `{ADDRESS}.binding.{INJECTED}`"
    by_type = rule.get(DIRECTION_BY_TYPE, {}) if isinstance(rule, dict) else None
    valid = (
        isinstance(rule, dict)
        and names_a_type(rule.get("annotation"))
        and isinstance(rule.get("arg"), str)
        and isinstance(by_type, dict)
        and all(names_a_type(types) for types in by_type.values())
    )
    if not valid:
        raise CatalogError(
            f"{where} entries must be `{{annotation: <type>|[<type>, ...], arg: <attribute>, "
            f"direction: <direction>, {DIRECTION_BY_TYPE}: {{<direction>: [<type>, ...]}}}}`, "
            f"got {rule!r}"
        )
    _closed(
        catalog,
        f"{ADDRESS}.binding.{INJECTED}.direction",
        rule.get("direction", catalog.direction),
        Direction,
    )
    for direction in cast(dict[str, Any], by_type):
        _closed(catalog, f"{ADDRESS}.binding.{INJECTED}.{DIRECTION_BY_TYPE}", direction, Direction)


def _validate_wiring(catalog: Catalog, wiring: Any, rules: list[Any]) -> None:
    """The `wiring` block (spec 2026-10-24 §3a). Every value reaches a configuration key
    looked up verbatim, a row's protocol, or the dependency-set test, so each is checked for
    shape here — a misspelt attribute reads as "not configured" and a channel silently
    takes its default.

    - `keys` maps every direction a rule can name to a non-empty list of templates, each
      carrying `{binding}` and `{attribute}`;
    - `connector_attribute` is a name; `connector_names` one of the closed pair;
    - `quote`, `booleans`, `disabled_when` and `orphans` have their declared shapes,
      `orphans.attach` the closed set this engine implements, and a rule's `is` a boolean
      that only a declared `booleans` can answer;
    - `connectors` is a non-empty list of distinct names (`_validate_connector`)."""
    where = f"loading catalog {catalog.source}: `{ADDRESS}.{WIRING}`"
    if not isinstance(wiring, dict):
        raise CatalogError(f"{where} must be a mapping (D02 §2d)")
    keys = wiring.get("keys")
    if not isinstance(keys, dict) or not keys:
        raise CatalogError(f"{where}.keys must map a direction to its key templates")
    for direction, templates in keys.items():
        _closed(catalog, f"{ADDRESS}.{WIRING}.keys", direction, Direction)
        if (
            not isinstance(templates, list)
            or not templates
            or not all(isinstance(t, str) and BINDING in t and ATTRIBUTE in t for t in templates)
        ):
            raise CatalogError(
                f"{where}.keys.{direction} must be a non-empty list of templates each carrying "
                f"`{BINDING}` and `{ATTRIBUTE}`, got {templates!r}"
            )
    for rule in rules:
        direction = rule.get("direction", catalog.direction)
        named = [direction, *((rule.get(DIRECTION_BY_TYPE) or {}).keys())]
        missing = [entry for entry in named if entry not in keys]
        if missing:
            raise CatalogError(
                f"{where}.keys declares no templates for {', '.join(map(str, missing))}, a "
                f"direction a channel rule names — its channels would read no attribute"
            )
    if not isinstance(wiring.get("connector_attribute"), str):
        raise CatalogError(f"{where}.connector_attribute must name the connector attribute")
    _closed_string(
        catalog,
        f"{ADDRESS}.{WIRING}.connector_names",
        wiring.get("connector_names", EXACT),
        _NAME_MATCHING,
    )
    quote = wiring.get("quote")
    if quote is not None and not (
        isinstance(quote, dict)
        and isinstance(quote.get("containing"), str)
        and quote["containing"]
        and isinstance(quote.get("with"), str)
        and quote["with"]
    ):
        raise CatalogError(f"{where}.quote must be `{{containing, with}}`, got {quote!r}")
    booleans = wiring.get("booleans")
    if booleans is not None and not (
        isinstance(booleans, dict)
        and isinstance(booleans.get("true_values"), list)
        and booleans["true_values"]
        and all(isinstance(entry, str) and entry for entry in booleans["true_values"])
        and isinstance(booleans.get("ignoring_case", False), bool)
        and isinstance(booleans.get("trimmed", False), bool)
    ):
        raise CatalogError(
            f"{where}.booleans must be `{{true_values: [<string>, ...], ignoring_case?: <bool>, "
            f"trimmed?: <bool>}}` — quote every value, or YAML reads `ON` as a boolean — got "
            f"{booleans!r}"
        )

    def boolean_rule(name: str, rule: Any, first: str) -> None:
        shaped = isinstance(rule, dict) and isinstance(rule.get(first), str)
        if not shaped or not isinstance(rule.get("is"), bool):
            raise CatalogError(f"{where}.{name} must be `{{{first}, is: <bool>}}`, got {rule!r}")
        if booleans is None:
            raise CatalogError(
                f"{where}.{name} compares a boolean, so `{WIRING}.booleans` must say how the "
                f"configuration system converts one"
            )

    if wiring.get("disabled_when") is not None:
        boolean_rule("disabled_when", wiring["disabled_when"], "attribute")
    orphans = wiring.get("orphans")
    if orphans is not None:
        if not isinstance(orphans, dict):
            raise CatalogError(f"{where}.orphans must be `{{attach, unless?}}`, got {orphans!r}")
        _closed_string(
            catalog, f"{ADDRESS}.{WIRING}.orphans.attach", orphans.get("attach"), _ATTACH_RULES
        )
        if orphans.get("unless") is not None:
            boolean_rule("orphans.unless", orphans["unless"], "key")
    connectors = wiring.get(CONNECTORS)
    if not isinstance(connectors, list) or not connectors:
        raise CatalogError(f"{where}.{CONNECTORS} must be a non-empty list (D02 §2d)")
    names: set[str] = set()
    ignoring_case = wiring.get("connector_names", EXACT) == IGNORING_CASE
    for connector in connectors:
        _validate_connector(catalog, connector, keys, booleans is not None)
        name = str(connector["name"])
        folded = name.casefold() if ignoring_case else name
        if folded in names:
            raise CatalogError(
                f"{where}.{CONNECTORS} names `{name}` twice — a configured name would match "
                f"whichever came first"
            )
        names.add(folded)


def _validate_connector(
    catalog: Catalog, connector: Any, keys: dict[str, Any], has_booleans: bool
) -> None:
    """One connector-table entry, in one of its two shapes, each with its `by:` probe record:

    - READ: `{name, by, protocol, coordinates, destination: {<direction>: <attribute>},
      default, unread_when?}` — a closed-set `protocol`, a destination for at least one
      direction `keys` declares;
    - COUNTED: `{name, by, coordinates, directions: [<direction>, ...]}` — no `protocol`,
      `destination`, `default` or `unread_when`: a connector the framework counts and this
      catalog reads no wire for."""
    where = f"loading catalog {catalog.source}: `{ADDRESS}.{WIRING}.{CONNECTORS}`"
    entry = connector if isinstance(connector, dict) else {}
    coordinates = entry.get("coordinates")
    common = (
        isinstance(connector, dict)
        and isinstance(entry.get("name"), str)
        and entry["name"]
        and isinstance(entry.get("by"), str)
        and entry["by"]
        and isinstance(coordinates, list)
        and coordinates
        and all(isinstance(item, str) and item for item in coordinates)
    )
    if not common:
        raise CatalogError(
            f"{where} entries must carry `name`, `by` (the probe record that read them) and a "
            f"non-empty `coordinates` list, got {connector!r}"
        )
    name = entry["name"]
    if READ_BY_PROTOCOL not in entry:
        directions = entry.get("directions")
        counted = (
            isinstance(directions, list)
            and directions
            and not any(key in entry for key in ("destination", "default", "unread_when"))
        )
        if not counted:
            raise CatalogError(
                f"{where}: `{name}` declares no `protocol`, so it is a COUNTED entry — "
                f"`{{name, by, coordinates, directions: [...]}}` and no destination — got "
                f"{connector!r}"
            )
        for direction in cast(list[Any], directions):
            _closed(catalog, f"{ADDRESS}.{WIRING}.{CONNECTORS}.directions", direction, Direction)
            if direction not in keys:
                raise CatalogError(
                    f"{where}: `{name}` names direction `{direction}`, for which `keys` "
                    f"declares no templates"
                )
        return
    destination = entry.get("destination")
    read = (
        isinstance(destination, dict)
        and destination
        and all(isinstance(attribute, str) and attribute for attribute in destination.values())
        and isinstance(entry.get("default"), str)
        and "directions" not in entry
    )
    if not read:
        raise CatalogError(
            f"{where} entries with a `protocol` must be `{{name, by, protocol, coordinates: "
            f"[...], destination: {{<direction>: <attribute>}}, default, unread_when?}}`, got "
            f"{connector!r}"
        )
    _closed(catalog, f"{ADDRESS}.{WIRING}.{CONNECTORS}.protocol", entry["protocol"], Protocol)
    unread = entry.get("unread_when", {})
    if not isinstance(unread, dict):
        raise CatalogError(f"{where}.unread_when must map a direction to rules, got {unread!r}")
    for direction in [*cast(dict[str, Any], destination), *unread]:
        if direction not in keys:
            raise CatalogError(
                f"{where}: `{name}` names direction `{direction}`, for which "
                f"`keys` declares no templates"
            )
    for direction, rules in unread.items():
        if not isinstance(rules, list) or not all(
            isinstance(rule, dict)
            and isinstance(rule.get("attribute"), str)
            and isinstance(rule.get("is", False), bool)
            for rule in rules
        ):
            raise CatalogError(
                f"{where}: `{name}`'s unread_when.{direction} must be a list of "
                f"`{{attribute, is?: <bool>}}`, got {rules!r}"
            )
        if not has_booleans and any("is" in rule for rule in rules):
            raise CatalogError(
                f"{where}: `{name}`'s unread_when.{direction} compares a boolean, so "
                f"`{WIRING}.booleans` must say how the configuration system converts one"
            )


def _validate_unselected(catalog: Catalog, binding: dict[str, Any]) -> None:
    """Refuses an `unselected_binds` value outside the closed pair, at LOAD time.

    The word is read solely when a module's configuration fails to answer the selection
    key. Checked there, a typo shipped, behaved normally on every module that configured
    the key, and raised mid-derivation on one that did not. Shape is knowable without
    running anything, which is where it belongs.
    """
    declared = binding.get(UNSELECTED, ALL)
    if declared not in UNSELECTED_VALUES:
        raise CatalogError(
            f"loading catalog {catalog.source}: `{ADDRESS}.binding.{UNSELECTED}: "
            f"{declared!r}` is not one of {list(UNSELECTED_VALUES)} (F2 §3.4). `all` binds "
            f"every candidate when the selection key names nobody; `sole` binds one only "
            f"where there is exactly one, and files a question otherwise."
        )


def _validate_suffix_rule(catalog: Catalog, rule: Any) -> None:
    valid = (
        isinstance(rule, dict)
        and isinstance(rule.get("when"), dict)
        and names_a_type(rule["when"].get("implements"))
        and "then" in rule
    )
    if not valid:
        raise CatalogError(
            f"loading catalog {catalog.source}: every `{ADDRESS}.binding.suffix` "
            f"entry must be `{{when: {{implements: <type>|[<type>, ...]}}, "
            f"then: <suffix>|[<suffix>...]}}`, "
            f"got {rule!r}"
        )
    count = len(rule["then"]) if isinstance(rule["then"], list) else 1
    for field in ("direction", "payload_arg"):
        value = rule.get(field)
        if isinstance(value, list) and len(value) != count:
            raise CatalogError(
                f"loading catalog {catalog.source}: `{ADDRESS}.binding.suffix` "
                f"declares {count} suffixes and {len(value)} `{field}` values — a "
                f"parallel list must name one per suffix (D02 §2d)"
            )
    for declared in parallel(rule.get("direction", catalog.direction), count):
        _closed(catalog, f"{ADDRESS}.binding.suffix.direction", declared, Direction)


def validate_media(catalog: Catalog, media: Any) -> None:
    rules = media.get("rules") if isinstance(media, dict) else None
    if not isinstance(rules, list) or not rules:
        raise CatalogError(
            f"loading catalog {catalog.source}: `{MEDIA}.rules` must be a non-empty list (D02 §2d)"
        )
    for rule in rules:
        valid = (
            isinstance(rule, dict)
            and isinstance(rule.get("key"), str)
            and isinstance(rule.get("on"), dict)
            and "protocol" in rule["on"]
            and "direction" in rule["on"]
        )
        if not valid:
            raise CatalogError(
                f"loading catalog {catalog.source}: every `{MEDIA}.rules` entry "
                f"must be `{{key, fills, on: {{protocol, direction}}}}`, got {rule!r}"
            )
        if rule.get("fills") not in _FILLABLE:
            raise CatalogError(
                f"loading catalog {catalog.source}: `{MEDIA}.rules` declares "
                f"`fills: {rule.get('fills')!r}` — one of {', '.join(_FILLABLE)} "
                f"(D01 §3's two media columns)"
            )
        _closed(catalog, f"{MEDIA}.rules.on.protocol", rule["on"]["protocol"], Protocol)
        _closed(catalog, f"{MEDIA}.rules.on.direction", rule["on"]["direction"], Direction)
    format_from = media.get("format_from")
    if isinstance(format_from, dict):
        validate_formats(catalog, f"{MEDIA}.format_from", format_from)


def _closed(catalog: Catalog, field: str, value: Any, values: Any) -> None:
    """One catalog value against one of D00's closed sets — the same check
    the loader (`ingress/catalogs/yaml_source.py`) applies to a catalog's own
    top-level `protocol`/`direction`, applied here because these values live
    inside `matches`, which the loader carries through unread. A value
    outside a closed set is a mistake, and the file it came from is the only
    place it is still cheap to name (NFR-5)."""
    allowed = sorted(member.value for member in values)
    if value not in allowed:
        raise CatalogError(
            f"loading catalog {catalog.source}: `{field}: {value}` is not one of "
            f"{', '.join(allowed)} — D00's closed sets are closed (NFR-5)"
        )
