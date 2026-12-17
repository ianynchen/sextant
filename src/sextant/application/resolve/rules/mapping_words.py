"""Reads a catalog's `mapping`, which says what an annotation on a declaration means, and the
`type_annotation` that gates the type around it (D02 §2).

A value no reader could take is refused here, in a catalog of any style. Which names a word may
have, and which words may stand together, the `annotation_driven` engine checks
(`engines/annotation_driven/words.py`), because they are rules about a composed address, and a
catalog that is read for its registrations composes none."""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from sextant.application.ports.catalogs import Catalog, CatalogError
from sextant.application.resolve.rules.request_params import KINDS
from sextant.application.resolve.shapes.inbound_routes import verbless_serves_of
from sextant.application.resolve.shapes.rooting import catalog_symbol, catalog_symbols

# How a class-level annotation relates to the methods inside it (F2 §3.5).
#
# `prefix` composes the two, which is right where composition is real: an HTTP
# `@RequestMapping("/api")` on the class and `@GetMapping("/orders")` on the
# method address `/api/orders`, and a WebSocket `@ServerEndpoint("/live")` whose
# `@OnMessage` methods carry no address of their own take the class's unchanged.
#
# `sibling` is right where it is not. Measured per framework in
# `scripts/probes/w14_listener_registration.md`: `@KafkaListener` and
# `@RabbitListener` are both `@Target(TYPE, METHOD)`, both declare a destination
# attribute, and both registrars declare TWO paths — `findListenerAnnotations`
# taking a `Class` beside one taking a `Method`, feeding
# `processMultiMethodListeners` beside `processKafkaListener` — with neither
# excluding the other. A class carrying both therefore registers TWO containers
# on two topics, and composing them produced `orderspayments`, a destination no
# broker carries, at `resolved`.
_PREFIX = "prefix"
_CLASS_LEVELS = (_PREFIX, "sibling")

# Whether the inheritance walk carries a catalog's declared SIBLINGS along
# with an inherited mapping (spec 2026-09-18 §3b word 3, amended after the
# final review: OPT-IN). Today's one word is 'all_or_nothing': JAX-RS §3.6's
# rule, quoted at CP-18 row 8 — a method carrying none of the catalog's
# annotations inherits the ancestor method's mapping and every declared
# sibling beside it, and one carrying ANY of its own inherits nothing.
#
# Opt-in rather than implied by the sibling lists, because naming a sibling
# says where a NAME lives and nothing about how the framework inherits:
# `microprofile-graphql.yml` declares `path_from_siblings` (`OI-35`) and a
# type gate, and SmallRye GraphQL has no §3.6 — an implementor method carrying
# only its own `@Name` must still inherit the interface's `@Query`. A catalog
# declaring no word keeps the mapping-only own-check and Spring's
# per-annotation merge, exactly as before the word existed.
#
# A closed vocabulary, because a typo read as "no rule" silently restores the
# wrong address (an inherited `@GET` with no `@Path` beside it) the word exists
# to remove.
_INHERIT_SIBLINGS = frozenset({"all_or_nothing"})

# The two keys an entry of a sibling list may carry, and no others — a closed
# SHAPE rather than a closed vocabulary, for `_UNLESS_KEYS`' reason: which
# annotation names an operation and which of its attributes carries the name is
# the framework's own convention, and an engine naming one would be naming a
# framework in code.
_SIBLING_KEYS = frozenset({"annotation", "arg"})

# The two keys a `unless` filter may carry, and no others (2I design §2,
# word 4). A closed SHAPE rather than a closed vocabulary, because the values
# are catalog data: which attribute withdraws a declaration, and at which
# value, is the framework's own convention.
_UNLESS_KEYS = frozenset({"attribute", "equals"})


@dataclass(frozen=True)
class Unless:
    """`unless`: the attribute a rule withdraws itself on, and the value that withdraws it."""

    attribute: str
    # As `json ->> key` reads it back (`_text`).
    equals: str


@dataclass(frozen=True)
class MappedAnnotation:
    """One entry of `mapping.annotations`: what differs about THIS annotation (D02 §2). Every
    name of an annotation is the symbol the facts write."""

    fqn: str
    # None for an annotation that pre-sets no method, which the derivation reads as every method
    # in `all_methods`.
    methods: tuple[str, ...] | None
    # 2H design §1: this annotation names a member of a scope, so a declaration under it has no
    # address at all until the scope is found.
    requires_qualifier: bool
    # 2I design §2, word 4. None on an annotation that withdraws nothing.
    unless: Unless | None
    # `OI-5`: the fallback name rule, as ONE word for this annotation — the entry's own where it
    # states one, the mapping's otherwise — so that the SQL never has to know which level wrote
    # it.
    path_fallback: str | None
    # The container annotation whose `value` array holds uses of this one (`OI-36`). Read in
    # Python only: the folded uses reach the query as ordinary synthetic annotation rows, so
    # there is no container in the SQL at all.
    #
    # Usually javac's, and not necessarily: CP-17 rows 2a/2b, 3a/3b and 6a/6b measured
    # `@PulsarListeners`, an author-written container for an annotation that is NOT
    # `@Repeatable`, whose post-processor registers the union of the direct use and every
    # member. The class file is the same shape either way, so this reads them the same way and
    # asks whose it is nowhere.
    container: str | None


@dataclass(frozen=True)
class Sibling:
    """A value on ANOTHER annotation of the same declaration: the annotation, and its attribute
    that carries the value."""

    annotation: str
    arg: str


@dataclass(frozen=True)
class TypeMedia:
    """`type_media_from_siblings`: the class-level media default, read off a TYPE-level sibling
    (spec 2026-09-18 §3b word 2)."""

    produces: tuple[Sibling, ...]
    consumes: tuple[Sibling, ...]


@dataclass(frozen=True)
class MappingWords:
    """`matches.mapping`, a field for each key. A `*_from` word holds names of attributes in the
    order the framework consults them, the first that is present wins, and is empty where the
    catalog writes none. Every annotation is the symbol the facts write."""

    annotations: tuple[MappedAnnotation, ...]
    # The class-level annotation that carries the prefix, or None for a framework with no such
    # shape (Retrofit, spring-jms).
    prefix_annotation: tuple[str, ...] | None
    # `peer_from` reads off THIS annotation. MicroProfile REST Client's prefix sits on `@Path`
    # and its peer on `@RegisterRestClient` (CP-22 row 2, spec §3f), while `@FeignClient` carries
    # both, so it is `prefix_annotation` where a catalog names none.
    peer_annotation: tuple[str, ...] | None
    # `_CLASS_LEVELS`. `prefix` where a catalog says nothing: every catalog written before the
    # word assumed composition. That is no claim that composition is right for such a catalog,
    # only that this key is how one says otherwise.
    class_level: str

    path_from: tuple[str, ...]
    # `OI-35`: consulted only where every `path_from` attribute is absent.
    path_from_siblings: tuple[Sibling, ...]
    prefix_from: tuple[str, ...]
    peer_from: tuple[str, ...]
    method_from: str | None
    all_methods: tuple[str, ...]
    # Vert.x spec §3a: `any` where a mapping naming no method serves every method of an open set,
    # so the derivation writes ONE row marked `method_kind = any` instead of fanning
    # `all_methods` out. None for Spring's closed-enum fan-out too.
    verbless_serves: str | None
    # The attributes whose value is a regular expression, not a path: the derivation publishes
    # it verbatim as a pattern row.
    pattern_from: tuple[str, ...]
    consumes_from: tuple[str, ...]
    produces_from: tuple[str, ...]
    # Spec 2026-09-18 §3b word 1: `@Produces`/`@Consumes` on a JAX-RS method sit beside a verb
    # annotation that declares no attribute at all (CP-18 row 1). Read only where every
    # `produces_from`/`consumes_from` attribute is absent.
    produces_from_siblings: tuple[Sibling, ...]
    consumes_from_siblings: tuple[Sibling, ...]
    # Applied only where the method itself, its own siblings included, declares none.
    type_media_from_siblings: TypeMedia | None

    # What the declared name is when every `path_from` attribute is absent (2H design §1). The
    # mapping's own word, for the one row with no annotation to read a word off: an unannotated
    # exposed member (`members`).
    path_fallback: str | None
    # Spec 2026-09-22 §2b: the attribute of the declaring type's own `type_annotation` use that
    # carries the prefix `prefixed_capitalized_construct_name` composes.
    #
    # A key of its own rather than `prefix_from`, and the two must not be conflated:
    # `derive_endpoints.sql` feeds a `prefix_from` value into `type_prefix`, which joins the FRONT
    # of every address the catalog composes — so a catalog naming the prefix there would compose
    # it a SECOND time onto every row, including the explicitly-named member that must not carry
    # it at all.
    fallback_prefix_attr: str | None
    # Spec 2026-09-22 §1d: what `declaring_type_scoped_name` puts between the declaring type's
    # simple name and the name that won. Catalog data, never a literal in the engine: which
    # punctuation joins two halves of an address is a framework's convention.
    fallback_scope_separator: str | None
    # A scope named on the SAME annotation, composed in front of the name (2H design §1), and
    # what joins the two: a separator, or a format where no separator can say it (2I design §2).
    qualifier_from: tuple[str, ...]
    qualifier_separator: str | None
    qualifier_format: str | None
    # What the scope is when the attribute carrying it is absent (2I design §2, word 2).
    namespace_default: str | None
    # What a class gate exposes with no member-level annotation anywhere (2I design §2, word 3).
    members: str | None
    # What joins a TYPE-level prefix to the address it prefixes, and the character deduped where
    # both halves already spell it. None for a catalog composing a Kafka topic, which has no
    # segments to join.
    path_separator: str | None
    # 2O Task 7 Step 3: a CONSTANT prefix the framework itself puts in front of every address —
    # not read from any annotation, because no annotation states it.
    path_prefix: str | None

    # `conflict` where the framework refuses two handlers on one address. None means several are
    # ordinary: Kafka, JMS, SQS, AMQP, STOMP, GraphQL and the rest.
    duplicate: str | None
    # The attributes the framework compares two mappings by, beside the address (W28).
    discriminators: tuple[str, ...]
    # The type whose subclass can register a condition that no class file states (W28).
    custom_condition: str | None
    # Attribute name to the `kind` of the request requirement it states (spec 2026-09-19 §5c).
    request_requirement_attrs: Mapping[str, str]

    # Whether the inheritance walk carries the siblings with an inherited mapping
    # (`_INHERIT_SIBLINGS`).
    inherit_siblings: bool
    # Whether a concrete class serves the mapped methods it INHERITS without overriding, under
    # its own prefix (ruling 8 of the 2026-10-30 object-identity design). A catalog says `true`
    # only after a probe measured its framework doing it — CP-58 measured Spring MVC, Jersey,
    # Quarkus REST and Micronaut — because a framework that does not would have a row published
    # for an address it never answers.
    inherit_unoverridden: bool
    # Spec 2026-11-05 §2: the annotations that select a registration by one of its PARAMETERS
    # (`@Observes`).
    selected_by_parameter: frozenset[str]


def type_gate_of(catalog: Catalog) -> tuple[str, ...] | None:
    """`matches.type_annotation`, one name or a list (§3.1), as the facts write it: the
    annotation a type must carry for its declarations to count. None where a catalog declares no
    such gate."""
    declared = catalog.matches.get("type_annotation")
    if declared is None:
        return None
    return catalog_symbols(declared, f"{catalog.source}: matches.type_annotation")


def mapping_words(catalog: Catalog) -> MappingWords | None:
    """`matches.mapping`, or None where the catalog declares none. An empty block is a mapping
    that is not finished, and the engine refuses it. A key it leaves out reads as nothing: a pass
    asks for the few it reads, and what a derivation cannot do without the engine demands."""
    mapping = catalog.matches.get("mapping")
    if mapping is None:
        return None
    prefix = mapping.get("prefix_annotation")
    peer = mapping.get("peer_annotation")
    prefix_annotation = (
        None
        if prefix is None
        else catalog_symbols(prefix, f"{catalog.source}: matches.mapping.prefix_annotation")
    )
    condition = mapping.get("custom_condition")
    return MappingWords(
        annotations=tuple(
            _mapped_annotation(catalog, mapping, entry)
            for entry in mapping.get("annotations") or ()
        ),
        prefix_annotation=prefix_annotation,
        peer_annotation=catalog_symbols(peer, f"{catalog.source}: mapping.peer_annotation")
        if peer
        else prefix_annotation,
        class_level=_class_level(catalog, mapping),
        path_from=_listed(mapping, "path_from"),
        path_from_siblings=_siblings(catalog, mapping, "path_from_siblings"),
        prefix_from=_listed(mapping, "prefix_from"),
        peer_from=_listed(mapping, "peer_from"),
        method_from=mapping.get("method_from"),
        all_methods=_listed(mapping, "all_methods"),
        verbless_serves=verbless_serves_of(mapping, catalog.source, catalog.style),
        pattern_from=_listed(mapping, "pattern_from"),
        consumes_from=_listed(mapping, "consumes_from"),
        produces_from=_listed(mapping, "produces_from"),
        produces_from_siblings=_siblings(catalog, mapping, "produces_from_siblings"),
        consumes_from_siblings=_siblings(catalog, mapping, "consumes_from_siblings"),
        type_media_from_siblings=_type_media(catalog, mapping),
        path_fallback=mapping.get("path_fallback"),
        fallback_prefix_attr=mapping.get("fallback_prefix_attr"),
        fallback_scope_separator=mapping.get("fallback_scope_separator"),
        qualifier_from=_listed(mapping, "qualifier_from"),
        qualifier_separator=mapping.get("qualifier_separator"),
        qualifier_format=mapping.get("qualifier_format"),
        namespace_default=mapping.get("namespace_default"),
        members=mapping.get("members"),
        path_separator=_path_separator(catalog, mapping),
        path_prefix=_path_prefix(catalog, mapping),
        duplicate=mapping.get("duplicate"),
        discriminators=tuple(str(name) for name in mapping.get("discriminators") or ()),
        custom_condition=None if condition is None else catalog_symbol(str(condition)),
        request_requirement_attrs=_request_requirement_attrs(catalog, mapping),
        inherit_siblings=_inherit_siblings(catalog, mapping),
        inherit_unoverridden=_inherit_unoverridden(catalog, mapping),
        selected_by_parameter=_selected_by_parameter(catalog, mapping),
    )


def demand(catalog: Catalog, keys: Sequence[str], lists: Sequence[str]) -> None:
    """Stops the run where the mapping leaves out one of `keys`, or writes one of `lists` with no
    value: the same errors that the derivation raised where it read the word."""
    mapping = catalog.matches["mapping"]
    for key in keys:
        mapping[key]
    for key in lists:
        iter(mapping.get(key, ()))


def _listed(mapping: Mapping[str, Any], key: str) -> tuple[str, ...]:
    declared = mapping.get(key)
    return () if declared is None else tuple(declared)


def _mapped_annotation(
    catalog: Catalog, mapping: Mapping[str, Any], entry: Mapping[str, Any]
) -> MappedAnnotation:
    where = f"loading catalog {catalog.source}:"
    methods = entry.get("method")
    if methods is not None and not isinstance(methods, list):
        raise CatalogError(
            f"{where} `method: {methods!r}` on `{entry.get('fqn')}` is not a list of methods"
        )
    fallback = entry.get("path_fallback", mapping.get("path_fallback"))
    container = entry.get("container")
    if container is not None and not (isinstance(container, str) and container):
        # Read as absent, a malformed value restores exactly the silent under-report this key
        # exists to remove — a method carrying two of this annotation derives NOTHING, beside a
        # single-use neighbour that derives normally — and an absence is the harder of the two
        # failures to notice, because there is no wrong row to see.
        raise CatalogError(
            f"{where} `container: {container!r}` on "
            f"`{entry.get('fqn')}` is not a non-empty annotation fqn — it names the container "
            f"annotation whose `value` array holds uses of that annotation (`OI-36`)"
        )
    return MappedAnnotation(
        fqn=catalog_symbol(entry["fqn"]),
        methods=None if methods is None else tuple(methods),
        requires_qualifier=bool(entry.get("requires_qualifier", False)),
        unless=_unless(catalog, entry),
        path_fallback=None if fallback is None else str(fallback),
        container=None if container is None else catalog_symbol(container),
    )


def _unless(catalog: Catalog, entry: Mapping[str, Any]) -> Unless | None:
    """Exactly `attribute` (a string) and `equals` (present, any scalar), and nothing else. A
    misspelled or missing key would leave the filter matching nothing — the rule would derive
    every declaration including the ones the framework itself withdraws, which is a published
    endpoint nobody serves rather than a missing one."""
    declared = entry.get("unless")
    if declared is None:
        return None
    valid = (
        isinstance(declared, dict)
        and set(declared) == _UNLESS_KEYS
        and isinstance(declared.get("attribute"), str)
        and declared.get("equals") is not None
    )
    if not valid:
        raise CatalogError(
            f"loading catalog {catalog.source}: `unless` on `{entry.get('fqn')}` must name "
            f"exactly `attribute` (a string) and `equals`, got {declared!r} (2I design §2)"
        )
    return Unless(declared["attribute"], _text(declared["equals"]))


def _text(value: object) -> str:
    """The withdrawing value, spelled the way `json ->> key` reads it back.

    A JSON boolean reads back as the lowercase text `true`/`false`, a number
    as its digits, a string as itself — so the comparison happens on ONE
    representation and a YAML `equals: true` matches the boolean checkpoint
    item 4 pins in the bytecode (`@WebMethod(exclude = true)` emits a real
    JSON boolean, never the string `"true"`). `str(True)` is `'True'`, which
    would match nothing at all, so the bool case is spelled out first — bools
    are ints in Python, and the order of these branches is load-bearing.
    """
    if isinstance(value, bool):
        return "true" if value else "false"
    return str(value)


def _siblings(
    catalog: Catalog, holder: Mapping[str, Any], key: str, within: str = "mapping"
) -> tuple[Sibling, ...]:
    """A list of siblings, `key` of the block `within`.

    The ORDER is the rule and not a presentation detail: CP-15 rows 1a-1b show
    `getOneOfTheseMethodAnnotationsValue` taking the FIRST source with a value
    out of an array whose `iconst_N` indices ARE that order, so a set would not
    say which name a declaration carrying two of them is served under.

    Refused rather than ignored when malformed: an unread entry is
    indistinguishable from a typo, and a typo here leaves the operation
    published under the name the framework does not serve it at — a wrong
    address, which is what this key exists to remove.
    """
    declared = holder.get(key)
    if declared is None:
        return ()
    valid = isinstance(declared, list) and bool(declared)
    if valid:
        valid = all(
            isinstance(source, dict)
            and set(source) == _SIBLING_KEYS
            and isinstance(source.get("annotation"), str)
            and source["annotation"]
            and isinstance(source.get("arg"), str)
            and source["arg"]
            for source in declared
        )
    if not valid:
        raise CatalogError(
            f"loading catalog {catalog.source}: `{within}.{key}` must be a non-empty "
            f"list of `{{{', '.join(sorted(_SIBLING_KEYS))}}}` entries naming an annotation and "
            f"one of its attributes, in the order the framework consults them — got {declared!r} "
            f"(`OI-35`)"
        )
    return tuple(Sibling(catalog_symbol(one["annotation"]), one["arg"]) for one in declared)


def _type_media(catalog: Catalog, mapping: Mapping[str, Any]) -> TypeMedia | None:
    declared = mapping.get("type_media_from_siblings")
    if declared is None:
        return None
    if (
        not isinstance(declared, dict)
        or not declared
        or not set(declared) <= {"produces", "consumes"}
    ):
        raise CatalogError(
            f"loading catalog {catalog.source}: `mapping.type_media_from_siblings` must be a "
            f"mapping of `produces`/`consumes` to sibling-source lists — got {declared!r}"
        )
    within = "mapping.type_media_from_siblings"
    return TypeMedia(
        produces=_siblings(catalog, declared, "produces", within),
        consumes=_siblings(catalog, declared, "consumes", within),
    )


def _class_level(catalog: Catalog, mapping: Mapping[str, Any]) -> str:
    declared = mapping.get("class_level", _PREFIX)
    if declared not in _CLASS_LEVELS:
        raise CatalogError(
            f"loading catalog {catalog.source}: `mapping.class_level: {declared!r}` is not "
            f"one of {list(_CLASS_LEVELS)} (F2 §3.5). `prefix` composes a class-level "
            f"address with each method's; `sibling` lets a method that names its own "
            f"destination stand alone. A typo falls through to the default and composes "
            f"silently, which is the failure the conjunct exists to stop."
        )
    return str(declared)


def _path_separator(catalog: Catalog, mapping: Mapping[str, Any]) -> str | None:
    separator = mapping.get("path_separator")
    # `derive_endpoints.sql` dedupes the prefix seam with `rtrim`/`ltrim`,
    # which trim a SET of characters: a two-character separator would strip
    # each of its characters individually from either half, composing an
    # address the framework does not serve. An explicitly EMPTY one declares a
    # composition with nothing between the halves, which is what a catalog
    # declaring no separator at all already gets — omitting the key is the
    # supported way to say that, so the key spelled empty is refused instead
    # of silently doing the same thing. A non-string YAML scalar (an int, a
    # bool) is refused for the same reason: `len(str(5))` coerces to `"5"`
    # and would pass a naive length check, joining paths with a character
    # nobody wrote. All three are refused here rather than read as something
    # they are not.
    if separator is not None and (not isinstance(separator, str) or len(separator) != 1):
        raise CatalogError(
            f"loading catalog {catalog.source}: `mapping.path_separator: {separator!r}` is not a "
            f"single character — the prefix seam is deduped character-wise, so a separator that "
            f"isn't exactly one character would compose an address the framework does not serve"
        )
    return separator


def _path_prefix(catalog: Catalog, mapping: Mapping[str, Any]) -> str | None:
    prefix = mapping.get("path_prefix")
    # A constant the derivation binds straight into the composed address,
    # so an unusable value is a wrong address rather than a missing one. A non-string
    # scalar would compose whatever `str()` made of it; an empty one
    # declares a prefix with nothing in it, which is what omitting the key
    # already says, so it is refused rather than silently doing the same
    # thing (the `path_separator` precedent).
    if prefix is not None and (not isinstance(prefix, str) or prefix == ""):
        raise CatalogError(
            f"loading catalog {catalog.source}: `mapping.path_prefix: {prefix!r}` is not a "
            f"non-empty string — it is bound into every address this catalog composes, and "
            f"a value that is not one would prefix characters nobody wrote"
        )
    return prefix


def _inherit_siblings(catalog: Catalog, mapping: Mapping[str, Any]) -> bool:
    declared = mapping.get("inherit_siblings")
    if declared is not None and declared not in _INHERIT_SIBLINGS:
        # An unrecognised word read as "no rule" keeps the mapping-only walk,
        # and an inherited verb then lands on the implementor WITHOUT the
        # `@Path` beside it — the wrong address the word exists to remove.
        raise CatalogError(
            f"loading catalog {catalog.source}: `mapping.inherit_siblings: {declared}` "
            f"is not one of {', '.join(sorted(_INHERIT_SIBLINGS))} (spec 2026-09-18 §3b word 3)"
        )
    return declared is not None


def _inherit_unoverridden(catalog: Catalog, mapping: Mapping[str, Any]) -> bool:
    declared = mapping.get("inherit_unoverridden")
    # A quoted `"true"` or a misspelled word read as "off" would silently drop every row the key
    # exists to add.
    if declared is not None and not isinstance(declared, bool):
        raise CatalogError(
            f"loading catalog {catalog.source}: `mapping.inherit_unoverridden: "
            f"{declared!r}` is not true or false (ruling 8, 2026-10-30)"
        )
    return declared is True


def _selected_by_parameter(catalog: Catalog, mapping: Mapping[str, Any]) -> frozenset[str]:
    """Refused unless a list of names: a bare string would be read as its
    characters and name nothing — every observer of the catalog silently absent."""
    declared = mapping.get("selected_by_parameter")
    if declared is None:
        return frozenset()
    if not isinstance(declared, list) or not all(
        isinstance(name, str) and name for name in declared
    ):
        raise CatalogError(
            f"loading catalog {catalog.source}: `mapping.selected_by_parameter` must be a list "
            f"of annotation names, got {declared!r} (spec 2026-11-05 §2)"
        )
    return frozenset(catalog_symbol(name) for name in declared)


def _request_requirement_attrs(catalog: Catalog, mapping: Mapping[str, Any]) -> dict[str, str]:
    """Closed vocabulary, refused naming the file, as `request_params` is."""
    if "request_requirement_attrs" not in mapping:
        return {}
    declared = mapping["request_requirement_attrs"]
    where = f"loading catalog {catalog.source}: `mapping.request_requirement_attrs`"
    if not isinstance(declared, dict):
        raise CatalogError(f"{where} must be a mapping of attribute name to kind, got {declared!r}")
    for attribute, kind in declared.items():
        if not isinstance(attribute, str) or not attribute:
            raise CatalogError(f"{where} keys are attribute names, got {attribute!r}")
        if kind not in KINDS:
            raise CatalogError(f"{where} `kind` must be one of {sorted(KINDS)}, got {kind!r}")
    return dict(declared)
