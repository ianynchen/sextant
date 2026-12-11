"""Refuses a broken catalog at load."""

from typing import Any, cast

from sextant.application.ports.catalogs import Catalog, CatalogError
from sextant.application.resolve.engines.config_join.words import (
    _ADDRESS,
    _ALL,
    _ANNOTATION_VALUE,
    _ATTRIBUTE,
    _BEAN_NAME,
    _BINDING,
    _CHANNELS,
    _CONNECTORS,
    _CONTAINER,
    _DIRECTION_BY_TYPE,
    _EXACT,
    _GATHER_LIST_TAIL_FLAG,
    _GATHERS,
    _IGNORING_CASE,
    _INDEXED,
    _INJECTED,
    _MEDIA,
    _READ_BY_PROTOCOL,
    _SOLE_CONNECTOR,
    _UNSELECTED,
    _UNSELECTED_VALUES,
    _WIRING,
    _parallel,
)
from sextant.application.resolve.shapes.rooting import names_a_type
from sextant.domain.closed_sets import Direction, Protocol

_SHORTCUT = "shortcut"
# The four requirement kinds the stash's readers know (`request_requirements.py`,
# the combinator's `_REQUIREMENT_KINDS`) — closed for the same reason `_FILLABLE` is.
_REQUIREMENT_KINDS = ("header", "query", "cookie", "param")


_BINDING_SOURCES = (_ANNOTATION_VALUE, _BEAN_NAME)
_ATTACH_RULES = (_SOLE_CONNECTOR,)
_NAME_MATCHING = (_EXACT, _IGNORING_CASE)
# D01 §3's two media columns — the closed set `fills` may name.
_FILLABLE = ("consumes", "produces")


def _validate_matches(catalog: Catalog) -> None:
    """Refuses a broken catalog before anything is read (the
    `interface_implementation._validate_matches` precedent): every value
    below reaches either a derived row's identity columns or a bound SQL
    parameter, where a typo is indistinguishable from an observation."""
    matches = catalog.matches
    if _ADDRESS not in matches and _MEDIA not in matches and _INDEXED not in matches:
        raise CatalogError(
            f"loading catalog {catalog.source}: `matches` declares none of "
            f"`{_ADDRESS}`, `{_INDEXED}` and `{_MEDIA}` — a `config_join` catalog declares at "
            f"least one of D02 §2d's vocabularies"
        )
    if _ADDRESS in matches:
        _validate_address(catalog, matches[_ADDRESS])
    if _INDEXED in matches:
        _validate_indexed(catalog, matches[_INDEXED])
    if _MEDIA in matches:
        _validate_media(catalog, matches[_MEDIA])


def _validate_indexed(catalog: Catalog, block: Any) -> None:
    """The third form's shape (spec 2026-09-21 §7b). Every value below reaches a
    derived row's identity, the stash, or the key match against `resolved_config`, so
    a misspelling is a silent miss or a wrong row: the one grammar and the two gather
    words are closed; a requirement's `kind` is one of the stash readers' four; the
    peer's direction is D00's; `args` is the field order a rule binds positional
    arguments into, so it is a non-empty list of names."""
    where = f"loading catalog {catalog.source}: `{_INDEXED}`"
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
            and ("gather" not in declared or declared["gather"] in _GATHERS)
        )
        if not shaped:
            raise CatalogError(
                f"{where}.item.{name} must be `{{{'kind' if kind else 'name'}, args: [<field>, ...], "
                f"gather?: {' | '.join(_GATHERS)}}}` — got {declared!r}"
            )
        if declared.get("gather") == _GATHER_LIST_TAIL_FLAG and len(declared["args"]) < 2:
            raise CatalogError(
                f"{where}.item.{name}: `gather: {_GATHER_LIST_TAIL_FLAG}` needs two fields"
            )
        if kind:
            _closed_string(
                catalog, f"{_INDEXED}.item.{name}.kind", declared.get("kind"), _REQUIREMENT_KINDS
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
        f"{_INDEXED}.item.peer.direction",
        peer.get("direction", catalog.direction),
        Direction,
    )


def _closed_string(catalog: Catalog, field: str, value: Any, values: tuple[str, ...]) -> None:
    if value not in values:
        raise CatalogError(
            f"loading catalog {catalog.source}: `{field}: {value}` is not one of "
            f"{', '.join(values)} (NFR-5)"
        )


def _validate_address(catalog: Catalog, address: Any) -> None:
    if not isinstance(address, dict) or not isinstance(address.get("binding"), dict):
        raise CatalogError(
            f"loading catalog {catalog.source}: `{_ADDRESS}` needs `key` and `binding` (D02 §2d)"
        )
    source = address["binding"].get("from")
    if source not in _BINDING_SOURCES:
        raise CatalogError(
            f"loading catalog {catalog.source}: `{_ADDRESS}.binding.from` must be one of "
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
    if _WIRING in address and source != _ANNOTATION_VALUE:
        raise CatalogError(
            f"loading catalog {catalog.source}: `{_ADDRESS}.{_WIRING}` wires channels, so it "
            f"needs `binding.from: {_ANNOTATION_VALUE}` (D02 §2d)"
        )
    if _WIRING in address and "key" in address:
        raise CatalogError(
            f"loading catalog {catalog.source}: `{_ADDRESS}` declares both `key` and "
            f"`{_WIRING}` — a wired channel's destination attribute is its connector's, so "
            f"one catalog-wide key would answer for every connector (D02 §2d)"
        )
    if source == _BEAN_NAME and "key" not in address:
        raise CatalogError(
            f"loading catalog {catalog.source}: `{_ADDRESS}` needs `key` and `binding` (D02 §2d)"
        )
    # Both per-binding templates take the same check (fix round 1, M-8):
    # `binder_key` is as per-binding as `key` is, and one missing placeholder
    # is the whole difference between "what does THIS binding speak" and "read
    # one key and answer it for every bean in the module". `default_binder_key`
    # is deliberately not in this list — it is the module-wide fallback, and
    # naming no binding is exactly what makes it that.
    for field in ("key", "binder_key"):
        template = address.get(field)
        if template is not None and _BINDING not in str(template):
            raise CatalogError(
                f"loading catalog {catalog.source}: `{_ADDRESS}.{field}` must carry the "
                f"`{_BINDING}` placeholder — a per-binding key template naming no "
                f"binding resolves the same answer for every bean (D02 §2d)"
            )
    binding = address["binding"]
    if source == _ANNOTATION_VALUE:
        channels = binding.get(_CHANNELS)
        if not isinstance(channels, list) or not channels:
            raise CatalogError(
                f"loading catalog {catalog.source}: `{_ADDRESS}.binding.{_CHANNELS}` must "
                f"be a non-empty list of rules (D02 §2d)"
            )
        for rule in channels:
            _validate_channel_rule(catalog, rule)
        injected = binding.get(_INJECTED, [])
        if not isinstance(injected, list):
            raise CatalogError(
                f"loading catalog {catalog.source}: `{_ADDRESS}.binding.{_INJECTED}` must be "
                f"a list of rules (D02 §2d)"
            )
        for rule in injected:
            _validate_injected_rule(catalog, rule)
        if _WIRING in address:
            _validate_wiring(catalog, address[_WIRING], [*channels, *injected])
    else:
        suffix = binding.get("suffix")
        if not isinstance(suffix, list) or not suffix:
            raise CatalogError(
                f"loading catalog {catalog.source}: `{_ADDRESS}.binding.suffix` must be "
                f"a non-empty list of rules (D02 §2d)"
            )
        for rule in suffix:
            _validate_suffix_rule(catalog, rule)
        _validate_unselected(catalog, binding)
    for name, protocol in (address.get("binder_protocols") or {}).items():
        _closed(catalog, f"{_ADDRESS}.binder_protocols.{name}", protocol, Protocol)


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
            f"loading catalog {catalog.source}: every `{_ADDRESS}.binding.{_CHANNELS}` "
            f"entry must be `{{annotation: <type>|[<type>, ...], arg: <attribute>, "
            f"direction: <direction>}}`, "
            f"got {rule!r}"
        )
    _closed(
        catalog,
        f"{_ADDRESS}.binding.{_CHANNELS}.direction",
        rule.get("direction", catalog.direction),
        Direction,
    )
    container = rule.get(_CONTAINER)
    if container is not None and not (
        isinstance(container, str) and container and isinstance(rule["annotation"], str)
    ):
        raise CatalogError(
            f"loading catalog {catalog.source}: `{_ADDRESS}.binding.{_CHANNELS}.{_CONTAINER}` "
            f"must name ONE container type beside ONE annotation — a container folds into a "
            f"single member — got {rule!r}"
        )


def _validate_injected_rule(catalog: Catalog, rule: Any) -> None:
    """One `injected` entry: the annotation(s) and attribute as `channels` takes them,
    the direction for any injected type, and `direction_by_type` mapping a direction to
    the types that take it. Every half is matched verbatim against a fact, so a typo
    declines silently and forever."""
    where = f"loading catalog {catalog.source}: `{_ADDRESS}.binding.{_INJECTED}`"
    by_type = rule.get(_DIRECTION_BY_TYPE, {}) if isinstance(rule, dict) else None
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
            f"direction: <direction>, {_DIRECTION_BY_TYPE}: {{<direction>: [<type>, ...]}}}}`, "
            f"got {rule!r}"
        )
    _closed(
        catalog,
        f"{_ADDRESS}.binding.{_INJECTED}.direction",
        rule.get("direction", catalog.direction),
        Direction,
    )
    for direction in cast(dict[str, Any], by_type):
        _closed(
            catalog, f"{_ADDRESS}.binding.{_INJECTED}.{_DIRECTION_BY_TYPE}", direction, Direction
        )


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
    where = f"loading catalog {catalog.source}: `{_ADDRESS}.{_WIRING}`"
    if not isinstance(wiring, dict):
        raise CatalogError(f"{where} must be a mapping (D02 §2d)")
    keys = wiring.get("keys")
    if not isinstance(keys, dict) or not keys:
        raise CatalogError(f"{where}.keys must map a direction to its key templates")
    for direction, templates in keys.items():
        _closed(catalog, f"{_ADDRESS}.{_WIRING}.keys", direction, Direction)
        if (
            not isinstance(templates, list)
            or not templates
            or not all(isinstance(t, str) and _BINDING in t and _ATTRIBUTE in t for t in templates)
        ):
            raise CatalogError(
                f"{where}.keys.{direction} must be a non-empty list of templates each carrying "
                f"`{_BINDING}` and `{_ATTRIBUTE}`, got {templates!r}"
            )
    for rule in rules:
        direction = rule.get("direction", catalog.direction)
        named = [direction, *((rule.get(_DIRECTION_BY_TYPE) or {}).keys())]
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
        f"{_ADDRESS}.{_WIRING}.connector_names",
        wiring.get("connector_names", _EXACT),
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
                f"{where}.{name} compares a boolean, so `{_WIRING}.booleans` must say how the "
                f"configuration system converts one"
            )

    if wiring.get("disabled_when") is not None:
        boolean_rule("disabled_when", wiring["disabled_when"], "attribute")
    orphans = wiring.get("orphans")
    if orphans is not None:
        if not isinstance(orphans, dict):
            raise CatalogError(f"{where}.orphans must be `{{attach, unless?}}`, got {orphans!r}")
        _closed_string(
            catalog, f"{_ADDRESS}.{_WIRING}.orphans.attach", orphans.get("attach"), _ATTACH_RULES
        )
        if orphans.get("unless") is not None:
            boolean_rule("orphans.unless", orphans["unless"], "key")
    connectors = wiring.get(_CONNECTORS)
    if not isinstance(connectors, list) or not connectors:
        raise CatalogError(f"{where}.{_CONNECTORS} must be a non-empty list (D02 §2d)")
    names: set[str] = set()
    ignoring_case = wiring.get("connector_names", _EXACT) == _IGNORING_CASE
    for connector in connectors:
        _validate_connector(catalog, connector, keys, booleans is not None)
        name = str(connector["name"])
        folded = name.casefold() if ignoring_case else name
        if folded in names:
            raise CatalogError(
                f"{where}.{_CONNECTORS} names `{name}` twice — a configured name would match "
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
    where = f"loading catalog {catalog.source}: `{_ADDRESS}.{_WIRING}.{_CONNECTORS}`"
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
    if _READ_BY_PROTOCOL not in entry:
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
            _closed(catalog, f"{_ADDRESS}.{_WIRING}.{_CONNECTORS}.directions", direction, Direction)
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
    _closed(catalog, f"{_ADDRESS}.{_WIRING}.{_CONNECTORS}.protocol", entry["protocol"], Protocol)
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
                f"`{_WIRING}.booleans` must say how the configuration system converts one"
            )


def _validate_unselected(catalog: Catalog, binding: dict[str, Any]) -> None:
    """Refuses an `unselected_binds` value outside the closed pair, at LOAD time.

    `_unselected` also refuses it, and that was the only check — reached solely
    when a module's configuration failed to answer the selection key. So a typo
    shipped, behaved normally on every module that configured the key, and raised
    mid-derivation on one that did not. Shape is knowable without running
    anything, which is where it belongs.
    """
    declared = binding.get(_UNSELECTED, _ALL)
    if declared not in _UNSELECTED_VALUES:
        raise CatalogError(
            f"loading catalog {catalog.source}: `{_ADDRESS}.binding.{_UNSELECTED}: "
            f"{declared!r}` is not one of {list(_UNSELECTED_VALUES)} (F2 §3.4). `all` binds "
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
            f"loading catalog {catalog.source}: every `{_ADDRESS}.binding.suffix` "
            f"entry must be `{{when: {{implements: <type>|[<type>, ...]}}, "
            f"then: <suffix>|[<suffix>...]}}`, "
            f"got {rule!r}"
        )
    count = len(rule["then"]) if isinstance(rule["then"], list) else 1
    for field in ("direction", "payload_arg"):
        value = rule.get(field)
        if isinstance(value, list) and len(value) != count:
            raise CatalogError(
                f"loading catalog {catalog.source}: `{_ADDRESS}.binding.suffix` "
                f"declares {count} suffixes and {len(value)} `{field}` values — a "
                f"parallel list must name one per suffix (D02 §2d)"
            )
    for declared in _parallel(rule.get("direction", catalog.direction), count):
        _closed(catalog, f"{_ADDRESS}.binding.suffix.direction", declared, Direction)


def _validate_media(catalog: Catalog, media: Any) -> None:
    rules = media.get("rules") if isinstance(media, dict) else None
    if not isinstance(rules, list) or not rules:
        raise CatalogError(
            f"loading catalog {catalog.source}: `{_MEDIA}.rules` must be a non-empty list (D02 §2d)"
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
                f"loading catalog {catalog.source}: every `{_MEDIA}.rules` entry "
                f"must be `{{key, fills, on: {{protocol, direction}}}}`, got {rule!r}"
            )
        if rule.get("fills") not in _FILLABLE:
            raise CatalogError(
                f"loading catalog {catalog.source}: `{_MEDIA}.rules` declares "
                f"`fills: {rule.get('fills')!r}` — one of {', '.join(_FILLABLE)} "
                f"(D01 §3's two media columns)"
            )
        _closed(catalog, f"{_MEDIA}.rules.on.protocol", rule["on"]["protocol"], Protocol)
        _closed(catalog, f"{_MEDIA}.rules.on.direction", rule["on"]["direction"], Direction)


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
