"""Reads the catalog's annotation blocks, refused when malformed."""

from typing import Any

from sextant.application.ports.catalogs import Catalog, CatalogError
from sextant.application.resolve.engines.annotation_driven.direction import _direction_rule
from sextant.application.resolve.shapes.rooting import _catalog_symbol
from sextant.domain.closed_sets import Direction

# The sources a declared name may fall back to when the annotation carries
# none (2H design §1, form 1). A closed vocabulary rather than a boolean, so
# a second source is a new word here instead of a second catalog key — and so
# a typo is refused rather than read as "no fallback", which would silently
# restore the empty path this form exists to remove.
#
# A MAPPING rather than a set since `OI-5`, and for `_NAMESPACE_DEFAULTS`'
# reason: each word owes the derivation a rule as well as a name, and the rule
# here is WHICH bean-accessor prefixes the word strips off the construct's own
# name before publishing it. `construct_name` strips none, which is what it
# always did.
#
# **The two accessor words are MEASURED, not conventional** (CP-15 rows 3a-5b,
# smallrye-graphql-schema-builder 2.0.0 and 2.18.5, row 5 compiled and RUN).
# The framework's un-named-operation fallback is direction-dependent and the
# direction is chosen by which operation annotation matched: the read direction
# strips `get` and `is`, the write direction strips `set` and nothing else.
# That is why the word sits on an ANNOTATION ENTRY as well as on the catalog —
# one word for the file would make one of the two annotations newly wrong.
#
# The prefixes are engine data rather than catalog data because they are the
# accessor convention of the LANGUAGE these facts come from, not any one
# framework's naming choice; what a catalog states is which direction an
# annotation faces, which is the framework's own fact. The strip's three
# conditions — the prefix, a name longer than it, and an upper-case character
# AT THE SEAM — and the lowercasing of that single character are spelled in
# `derive_endpoints.sql`, because that is where the construct's own name is
# read. `getURL -> uRL` is the edge that tells this rule apart from every
# plausible paraphrase of it, and it is asserted.
#
# **THE FOUR DECLARING-TYPE WORDS** (spec 2026-09-22 §2b and §1d, CP-30 rows
# 1-3 and row 10) bind an EMPTY tuple, and the empty tuple says something
# different for them than it does for `construct_name`: they do not read the
# construct's own name the way the accessor words do, so there is no prefix to
# strip off it. The derivation branches on the WORD for all four, which is why
# they live in this mapping rather than in a second one beside it — a second
# vocabulary would let a typo be refused by one check and read as "no fallback"
# by the other, and the refusal is the whole reason this is a closed set.
#
# Three of them are reached only by a declaration that named NOTHING itself.
# The fourth, `declaring_type_scoped_name`, is not, and its own block below the
# dict says why that asymmetry is the rule rather than an inconsistency.
#
# `declaring_type_simple_name` — the simple name of the type that DECLARED the
# annotated member, which is NOT the handler's own class. Under the inheritance
# walk the declaration sits on the interface while the row's handler is the
# implementor's override, and the two coming apart is the whole of the rule:
# CP-30 Q1 disassembles the constructor that takes `getSimpleName()` of the
# INTERFACE on one branch (offset 101) and the reflected method's own name on
# every other (offset 122). Reading the handler's class instead would publish
# the implementor's name, which is a type no caller ever names.
#
# `declaring_type_qualified_name` — the same type, fully qualified, nothing
# stripped (CP-30's row 3 framework has no simple-name step at all).
#
# `prefixed_capitalized_construct_name` — the declaring type's own prefix
# attribute (named by `mapping.fallback_prefix_attr`, read off that type's
# `type_annotation` use) in front of the construct name with its first
# character upper-cased. Both halves are measured: CP-30 Q2 shows the
# empty-name test at offset 50 GUARDING the prefix composition at offset 66,
# and Q3 shows the default name is `substring(0, 1).toUpperCase()` appended to
# `substring(1)`. Composing the prefix INSIDE the fallback is what makes the
# named-member edge free — a member carrying its own name never reaches a
# fallback, so it skips the prefix BY CONSTRUCTION rather than by a flag, and a
# member named `Charge` under the prefix `billing_` is `Charge` and never
# `billing_Charge`. That edge is what tells this rule from every paraphrase of
# it, and it is asserted.
#
# What a misread costs here is the accessor words' cost one step worse: read as
# `construct_name`, a declaring-type word publishes a MEMBER name where a TYPE
# name belongs — an identity nothing answers, at `resolved`/`compiler` where
# nothing downstream can tell it from an observation.
# `declaring_type_scoped_name` — the declaring type's simple name, a
# catalog-stated separator, and THE NAME THAT WON: the declaration's own name
# where it wrote one, the construct's name where it did not.
#
# **IT IS THE ONE ENTRY IN THIS VOCABULARY THAT ALSO COMPOSES AROUND A NAME THE
# DECLARATION DID WRITE**, and that is the rule rather than an inconsistency.
# Every other word answers "what is the name when the annotation carries none";
# this one answers a different question, because the SCOPE is not a framework
# default at all. Temporal's own name for a signal IS the bare member name
# (CP-30 Q1, offset 122) or the annotation's own (`Optional.orElse`, offset 81)
# — the workflow type in front of it is spec 2026-09-22 §1d's IDENTITY rule,
# which exists so that two workflows' `cancel` are two endpoints. A scope
# applied only to the members that named nothing would leave
# `@SignalMethod(name = "Abort")` publishing a bare `Abort` — the colliding
# identity §2f refuses for `WorkflowStub.signal("cancel", …)`, reached by the
# other route. So the word composes either way and the derivation hoists it out
# of the named-nothing branch; the composition is still written INSIDE the
# fallback expression, so every catalog that does not declare it derives
# byte-identically.
#
# The separator is CATALOG DATA (`mapping.fallback_scope_separator`), never a
# literal in the engine, for the reason `$path_separator` and
# `$qualifier_separator` already state: which punctuation joins two halves of an
# address is a framework's convention, and an engine that picked one would be
# naming a framework in code. `_validate_fallback_scope_separator` refuses the
# word without it and it without the word.
_SCOPED_FALLBACK = "declaring_type_scoped_name"
_FALLBACK_SCOPE_SEPARATOR = "fallback_scope_separator"

_PATH_FALLBACKS: dict[str, tuple[str, ...]] = {
    "construct_name": (),
    "read_accessor_property": ("get", "is"),
    "write_accessor_property": ("set",),
    "declaring_type_simple_name": (),
    "declaring_type_qualified_name": (),
    "prefixed_capitalized_construct_name": (),
    _SCOPED_FALLBACK: (),
}

# The one word above that composes a prefix, and the mapping key naming WHICH
# attribute of the declaring type's `type_annotation` use carries it.
#
# A key of its own rather than `mapping.prefix_from`, and the two must not be
# conflated: `derive_endpoints.sql` feeds a `prefix_from` value into
# `type_prefix`, which joins the FRONT of every address the catalog composes —
# so a catalog naming the prefix there would compose it a SECOND time onto
# every row, including the explicitly-named member that must not carry it at
# all. A catalog reaching for this word therefore leaves the ordinary prefix
# machinery inert (`prefix_from: []`, no `path_prefix`/`path_separator`) and
# states the attribute here instead.
_PREFIXED_FALLBACK = "prefixed_capitalized_construct_name"
_FALLBACK_PREFIX_ATTR = "fallback_prefix_attr"


def _mapping_annotation(mapping: dict[str, Any], entry: dict[str, Any]) -> dict[str, object]:
    """One `mapping.annotations` entry as the STRUCT row the derivation binds.

    Every field but `fqn` answers "what differs about THIS annotation", which is
    the section's own statement of the shape (D02 §2) — and each is the inert
    value on an entry that declares nothing, so a catalog written before any of
    these words binds exactly what it always did.
    """
    fallback = _entry_fallback(mapping, entry)
    return {
        "fqn": _catalog_symbol(entry["fqn"]),
        "methods": entry.get("method"),
        # 2H design §1: this annotation names a member of a scope, so a
        # declaration under it has no address at all until the scope is
        # found. Absent (the default) on every annotation that names a
        # top-level identity, which is every annotation shipped before it.
        "requires_qualifier": bool(entry.get("requires_qualifier", False)),
        # 2I design §2, word 4: the attribute this rule withdraws itself on,
        # and the value that withdraws it. Both NULL on every annotation
        # that withdraws nothing, which is every annotation shipped before
        # this word — the pair is read as "no filter" and the rule derives
        # exactly what it always did.
        "unless_attribute": _unless_attribute(entry),
        "unless_equals": _unless_equals(entry),
        # `OI-5`: the fallback name rule, resolved to ONE word for this
        # annotation — the entry's own where it states one, the catalog's
        # otherwise. Resolved here rather than coalesced in the query, so the
        # SQL reads one value and never has to know which level wrote it.
        "path_fallback": fallback,
        # `.get`: a word outside `_PATH_FALLBACKS` is refused before any derivation
        # (`_validate_naming`), but a registration catalog's `payload_type` reaches here
        # through `effective_annotation_uses`, which reads the annotations and never the
        # name rule — it strips no prefix.
        "path_fallback_prefixes": list(_PATH_FALLBACKS.get(fallback, ())) if fallback else [],
    }


def _entry_fallback(mapping: dict[str, Any], entry: dict[str, Any]) -> str | None:
    """This annotation's own fallback word, or the catalog's where it declares
    none — `None` where neither does, which is every catalog that declares no
    fallback at all."""
    declared = entry.get("path_fallback", mapping.get("path_fallback"))
    return None if declared is None else str(declared)


def _sibling_sources(
    catalog: Catalog,
    mapping: dict[str, Any],
    key: str = "path_from_siblings",
    shown: str | None = None,
) -> list[dict[str, object]]:
    """`mapping.<key>` as `{ordinal, annotation, arg}` rows, the ordinal counting
    from the order the catalog wrote (`OI-35`). `key` defaults to the name
    word, `path_from_siblings`; `produces_from_siblings`/`consumes_from_siblings`
    (Spec 2026-09-18 §3b word 1) read the identical shape through the same
    function, for the same reason — the framework's media types sit on a
    sibling exactly the way its name does.

    `shown`, where given, names the mapping key printed in the refusal instead
    of `key` — for `_type_media_sources` (Spec 2026-09-18 §3b word 2), which
    reuses this function's shape check under a synthetic one-key mapping
    (`{"_": [...]}`) so it does not have to duplicate the check, and needs the
    refusal to name the real key (`type_media_from_siblings.produces`) rather
    than the synthetic one (`_`).

    The ORDER is the rule and not a presentation detail: CP-15 rows 1a-1b show
    `getOneOfTheseMethodAnnotationsValue` taking the FIRST source with a value
    out of an array whose `iconst_N` indices ARE that order, so a set would not
    say which name a declaration carrying two of them is served under. It is
    carried as a column because a list's order is not one, and the query's
    "first present wins" is a `min_by` over it.

    Refused rather than ignored when malformed, the `_validate_naming`
    discipline: an unread entry is indistinguishable from a typo, and a typo
    here leaves the operation published under the name the framework does not
    serve it at — a wrong address, which is what this key exists to remove.
    """
    declared = mapping.get(key)
    if declared is None:
        return []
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
            f"loading catalog {catalog.source}: `mapping.{shown or key}` must be a non-empty "
            f"list of `{{{', '.join(sorted(_SIBLING_KEYS))}}}` entries naming an annotation and "
            f"one of its attributes, in the order the framework consults them — got {declared!r} "
            f"(`OI-35`)"
        )
    return [
        {
            "ordinal": ordinal,
            "annotation": _catalog_symbol(source["annotation"]),
            "arg": str(source["arg"]),
        }
        for ordinal, source in enumerate(declared, start=1)
    ]


def _type_media_sources(catalog: Catalog, mapping: dict[str, Any]) -> list[dict[str, object]]:
    """`mapping.type_media_from_siblings` flattened to `{column, ordinal, annotation, arg}`
    rows — the class-level media default read off a TYPE-level sibling (spec 2026-09-18
    §3b word 2). Refused unless a mapping of `produces`/`consumes` to sibling lists."""
    declared = mapping.get("type_media_from_siblings")
    if declared is None:
        return []
    if (
        not isinstance(declared, dict)
        or not declared
        or not set(declared) <= {"produces", "consumes"}
    ):
        raise CatalogError(
            f"loading catalog {catalog.source}: `mapping.type_media_from_siblings` must be a "
            f"mapping of `produces`/`consumes` to sibling-source lists — got {declared!r}"
        )
    rows: list[dict[str, object]] = []
    for column in ("produces", "consumes"):
        if column in declared:
            for source in _sibling_sources(
                catalog, {"_": declared[column]}, "_", shown=f"type_media_from_siblings.{column}"
            ):
                rows.append({"column": column, **source})
    return rows


# The two keys a `path_from_siblings` entry may carry, and no others — a closed
# SHAPE rather than a closed vocabulary, for `_UNLESS_KEYS`' reason: which
# annotation names an operation and which of its attributes carries the name is
# the framework's own convention, and an engine naming one would be naming a
# framework in code.
_SIBLING_KEYS = frozenset({"annotation", "arg"})

# The `mapping.annotations` entry key naming the container annotation whose
# `value` array holds uses of that annotation (`OI-36`). Read in Python only —
# the folded uses reach the query as ordinary synthetic annotation rows, so
# there is no container in the SQL at all.
#
# Usually javac's, and not necessarily: CP-17 rows 2a/2b, 3a/3b and 6a/6b
# measured `@PulsarListeners`, an author-written container for an annotation
# that is NOT `@Repeatable`, whose post-processor registers the union of the
# direct use and every member. The class file is the same shape either way, so
# this reads them the same way and asks whose it is nowhere.
_CONTAINER = "container"

# How a scope composes with the name it qualifies, where a single separator
# cannot say it (2I design §2, word 1). Today's one word is 'qname': the
# XML-namespace notation `{scope}name`, one bracketed token whose closing
# brace has no separator equivalent at all — which is exactly why it is a
# format word and not a two-character `qualifier_separator`, a value
# `_validate_naming` refuses outright because the seam dedupe trims a SET of
# characters. Absent means the separator composition, which is what every
# catalog written before this word already gets.
_QUALIFIER_FORMATS = frozenset({"qname"})

# What the scope IS when the attribute carrying it is absent (2I design §2,
# word 2). Today's one word is 'reversed_package': the JAX-WS default
# `targetNamespace`, `"http://"` + the declaring type's package tokens
# reversed and dot-joined + a trailing `"/"` — pinned against BOTH reference
# implementations (Phase 2I Task 2 checkpoint item 2:
# `com.sun.xml.ws.model.RuntimeModeler#getNamespace` and Apache CXF's
# independent `PackageUtils#getNamespace`, which agree character for
# character, trailing slash included).
#
# A closed vocabulary rather than a boolean for `_PATH_FALLBACKS`'s reason,
# and the stakes are higher here: a typo read as "no default" still derives
# every row, just without the namespace the framework gives them — a wrong
# address that looks like a right one, at `resolved`/`compiler` where nothing
# downstream can tell it from an observation.
#
# A MAPPING rather than a set, because each word owes the derivation a
# template as well as a name — and the template is where the scheme lives.
# That is not a stylistic choice: `storage/` may not name a protocol
# (ARCHITECTURE §10, `tests/architecture/test_source_rules.py::
# test_storage_names_no_framework_language_or_protocol`), and a scheme IS one,
# so the SQL composes the package half and this layer supplies the wrapper it
# goes in. The `%s` is DuckDB's `printf` placeholder, filled with the reversed
# dot-joined package.
_NAMESPACE_DEFAULTS = {"reversed_package": "http://%s/"}

# What a CLASS GATE exposes on its own, with no member-level annotation
# anywhere (2I design §2, word 3). Today's one word is 'public_methods': the
# framework exposes the gated construct's public members, and a member-level
# rule overrides the member rule for the member it names — one row per member,
# never two.
#
# A closed vocabulary for `_PATH_FALLBACKS`'s reason, and an especially sharp
# one here: this is the only word in the mapping vocabulary that derives rows
# for declarations carrying NO annotation at all, so a word read as something
# it is not mints endpoints out of ordinary methods.
#
# `declared_type_methods` is the second word (spec 2026-09-22 §2c, M-3), and it
# exists because `public_methods` is WRONG for a framework whose contract lives
# on a type the implementor inherits. The gate annotation is inherited onto the
# implementing class — that is what makes the class a gate type at all — so
# `public_methods` enumerates the implementor's OWN declarations too, and a
# public helper beside the contract methods publishes as an operation nothing
# calls. §2c's example is a class implementing a two-method contract and
# declaring a `reloadRates()` of its own: `public_methods` publishes it.
#
# The new word is `public_methods` plus one conjunct — the member's DECLARING
# type must carry the gate as a REAL annotation row, never the synthetic one
# the inheritance walk wrote — so only members declared where the contract is
# declared are enumerated. CP-30 Q4 is why such a catalog needs a member rule
# at all: the qualification predicate returns true at offset 73 for an
# UNANNOTATED non-static, non-synthetic method, so the contract's members are
# operations whether or not anything marks them.
#
# Read as `public_methods` this word costs exactly what M-3 costs: one endpoint
# per helper method on every implementing class, at `resolved`/`compiler`.
# Read as "no member rule" it costs the whole contract — every member of it,
# silently, because none of them carries an annotation to derive from.
_MEMBER_RULES = frozenset({"public_methods", "declared_type_methods"})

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
# A closed vocabulary for `_PATH_FALLBACKS`'s reason: a typo read as "no
# rule" silently restores the wrong address (an inherited `@GET` with no
# `@Path` beside it) the word exists to remove.
_INHERIT_SIBLINGS = frozenset({"all_or_nothing"})

# Whether a concrete class serves the mapped methods it INHERITS without
# overriding, under its own prefix (ruling 8 of the 2026-10-30 object-identity
# design). A catalog says `true` only after a probe measured its framework doing
# it — CP-58 measured Spring MVC, Jersey, Quarkus REST and Micronaut — because a
# framework that does not would have a row published for an address it never
# answers. Closed to the two booleans: a quoted `"true"` or a misspelled word
# read as "off" would silently drop every row the key exists to add.
_INHERIT_UNOVERRIDDEN = frozenset({True, False})

# The two keys a `unless` filter may carry, and no others (2I design §2,
# word 4). A closed SHAPE rather than a closed vocabulary, because the values
# are catalog data: which attribute withdraws a declaration, and at which
# value, is the framework's own convention.
_UNLESS_KEYS = frozenset({"attribute", "equals"})


def _validate_naming(catalog: Catalog, mapping: dict[str, Any]) -> None:
    """Refuses a mapping block whose naming vocabulary cannot be honoured.

    Every check here catches a file that would otherwise derive a quietly
    WRONG address rather than fail — and a wrong address is worse than a
    missing one, because it is published at `resolved`/`compiler` where
    nothing downstream can tell it from something observed. That is the same
    reason the loader checks `protocol`/`direction` at the edge (NFR-5).
    """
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
    prefix = mapping.get("path_prefix")
    if prefix is not None:
        # A constant the derivation binds straight into the composed address,
        # so an unusable value is a wrong address rather than a missing one —
        # `yaml_source.py`'s own reason for checking at the edge. A non-string
        # scalar would compose whatever `str()` made of it; an empty one
        # declares a prefix with nothing in it, which is what omitting the key
        # already says, so it is refused rather than silently doing the same
        # thing (the `path_separator` precedent).
        if not isinstance(prefix, str) or prefix == "":
            raise CatalogError(
                f"loading catalog {catalog.source}: `mapping.path_prefix: {prefix!r}` is not a "
                f"non-empty string — it is bound into every address this catalog composes, and "
                f"a value that is not one would prefix characters nobody wrote"
            )
        # A prefix and the address it prefixes are two SEGMENTED halves, and
        # what joins them is the same seam `path_separator` governs. Without
        # one they concatenate bare — `/actuator` + `health` is
        # `/actuatorhealth`, an address the framework does not serve,
        # published at `resolved`/`compiler`. Declared together or not at all.
        # This stays right for as long as every constant prefix is segmented;
        # a framework prefixing an OPAQUE name (a broker destination, which
        # has no segments to join) would need this pair relaxed rather than
        # a separator invented for it.
        if mapping.get("path_separator") is None:
            raise CatalogError(
                f"loading catalog {catalog.source}: `mapping.path_prefix: {prefix}` is declared "
                f"with no `mapping.path_separator` — the two halves would concatenate bare into "
                f"an address the framework does not serve"
            )
    fallback = mapping.get("path_fallback")
    if fallback is not None and fallback not in _PATH_FALLBACKS:
        # An unrecognised word would fall through to the empty default,
        # silently restoring the empty path the form exists to remove.
        raise CatalogError(
            f"loading catalog {catalog.source}: `mapping.path_fallback: {fallback}` is not one "
            f"of {', '.join(sorted(_PATH_FALLBACKS))} (2H design §1)"
        )
    members = mapping.get("members")
    if members is not None:
        if members not in _MEMBER_RULES:
            # An unrecognised word read as "no member rule" loses every
            # unannotated member silently; read as a member rule it does not
            # mean would mint endpoints out of ordinary methods. Both are
            # worse than a refused file.
            raise CatalogError(
                f"loading catalog {catalog.source}: `mapping.members: {members}` is not one of "
                f"{', '.join(sorted(_MEMBER_RULES))} (2I design §2)"
            )
        # A member carries NO annotation, so it carries no name attribute
        # either — every alias is absent by construction, which is exactly the
        # case `path_fallback` exists for. Without it every member row composes
        # the EMPTY path: a resolved endpoint addressing nothing, the failure
        # `path_from` and `qualifier_from` are both already checked for,
        # reached by a third route.
        if mapping.get("path_fallback") is None:
            raise CatalogError(
                f"loading catalog {catalog.source}: `mapping.members: {members}` is declared with "
                f"no `mapping.path_fallback` — a member carries no annotation and so no name "
                f"attribute at all, and every member row would compose an empty address "
                f"(2I design §2)"
            )
        # THE CLASS GATE. A member rule enumerates the members OF something,
        # so something has to gate the class — and where nothing does, the
        # rule is not inert, it is catastrophic: every public method in the
        # module becomes an endpoint. The gate may be `type_annotation` — one
        # name or, since §3.1, a list of spellings — or one of this catalog's
        # own `mapping.annotations` found on a TYPE, which is how a framework
        # that gates on the mapping annotation itself and declares no separate
        # type-level annotation still names a class. That is the same
        # type-level join `qualifier_scopes` reads a class-level scope through.
        # (The reason recorded here used to be that `type_annotation` was one
        # fqn and could not carry two spellings; it carries a list now.)
        # A catalog declaring neither names no class at all.
        if catalog.matches.get("type_annotation") is None and not mapping["annotations"]:
            raise CatalogError(
                f"loading catalog {catalog.source}: `mapping.members: {members}` is declared with "
                f"no class gate — neither `type_annotation` nor any `mapping.annotations` entry "
                f"that could mark one, so the rule names no class to enumerate (2I design §2)"
            )
    for entry in mapping["annotations"]:
        _validate_unless(catalog, entry)
        _validate_entry_fallback(catalog, entry)
        _validate_container(catalog, entry)
    # AFTER the entry loop, and the order is the rule rather than a placement:
    # this check READS every entry's own fallback word, so a misspelled one
    # reaches it as an unrecognised word and would be reported as "the
    # attribute names a rule nothing runs" — a refusal naming the wrong key,
    # which sends a catalog author to fix a line that is correct. The
    # closed-set check above says what is actually wrong, so it runs first.
    _validate_fallback_prefix_attr(catalog, mapping)
    _validate_fallback_scope_separator(catalog, mapping)
    _sibling_sources(catalog, mapping)
    inherit_siblings = mapping.get("inherit_siblings")
    if inherit_siblings is not None and inherit_siblings not in _INHERIT_SIBLINGS:
        # An unrecognised word read as "no rule" keeps the mapping-only walk,
        # and an inherited verb then lands on the implementor WITHOUT the
        # `@Path` beside it — the wrong address the word exists to remove.
        raise CatalogError(
            f"loading catalog {catalog.source}: `mapping.inherit_siblings: {inherit_siblings}` "
            f"is not one of {', '.join(sorted(_INHERIT_SIBLINGS))} (spec 2026-09-18 §3b word 3)"
        )
    inherit_unoverridden = mapping.get("inherit_unoverridden")
    if inherit_unoverridden is not None and not (
        isinstance(inherit_unoverridden, bool) and inherit_unoverridden in _INHERIT_UNOVERRIDDEN
    ):
        raise CatalogError(
            f"loading catalog {catalog.source}: `mapping.inherit_unoverridden: "
            f"{inherit_unoverridden!r}` is not true or false (ruling 8, 2026-10-30)"
        )
    qualifier_format = mapping.get("qualifier_format")
    if qualifier_format is not None and qualifier_format not in _QUALIFIER_FORMATS:
        # An unrecognised word would fall through to the separator
        # composition — and for a catalog that declares no separator (which
        # every catalog reaching for a format does, since the two are
        # exclusive below) that is the un-composed bare name, silently
        # restoring the un-scoped address the form exists to remove.
        raise CatalogError(
            f"loading catalog {catalog.source}: `mapping.qualifier_format: {qualifier_format}` is "
            f"not one of {', '.join(sorted(_QUALIFIER_FORMATS))} (2I design §2)"
        )
    namespace_default = mapping.get("namespace_default")
    if namespace_default is not None and namespace_default not in _NAMESPACE_DEFAULTS:
        raise CatalogError(
            f"loading catalog {catalog.source}: `mapping.namespace_default: {namespace_default}` "
            f"is not one of {', '.join(sorted(_NAMESPACE_DEFAULTS))} (2I design §2)"
        )
    if qualifier_format is not None and mapping.get("qualifier_separator") is not None:
        # Two composition rules for one seam is one too many: which of them
        # the engine applied would decide the address, and a file declaring
        # both states no preference. Refused rather than resolved by a
        # precedence nobody wrote down. `is not None` rather than a truth
        # test, so an explicitly EMPTY separator is caught here too — it is
        # still the key spelled, still a second rule declared.
        raise CatalogError(
            f"loading catalog {catalog.source}: `mapping.qualifier_format: {qualifier_format}` and "
            f"`mapping.qualifier_separator: {mapping.get('qualifier_separator')!r}` are mutually "
            f"exclusive — a format states the WHOLE composition (`{{scope}}name` has no single "
            f"joining character), so a separator beside it declares a second rule for one seam "
            f"(2I design §2)"
        )
    if not mapping.get("qualifier_from"):
        # Both new words describe the SCOPE — how it composes, and what it is
        # when unstated — so neither means anything on a catalog that reads no
        # scope at all. Refused rather than accepted and silently ignored: a
        # file whose author believed they had asked for the framework's own
        # default would otherwise get nothing, with nothing saying so.
        for word, value in (
            ("qualifier_format", qualifier_format),
            ("namespace_default", namespace_default),
        ):
            if value is not None:
                raise CatalogError(
                    f"loading catalog {catalog.source}: `mapping.{word}: {value}` is declared "
                    f"with no `mapping.qualifier_from` — it describes a scope this catalog "
                    f"never reads (2I design §2)"
                )
        return
    separator = mapping.get("qualifier_separator")
    # A format states the whole composition, so the separator checks below —
    # which exist to refuse a scope joined by nothing or by the wrong number
    # of characters — have nothing to rule on. `path_fallback` is still
    # required past this branch: a format composing onto an EMPTY name yields
    # a dangling `{scope}`, which is the same confidently-wrong address a
    # dangling `Parent.` is.
    if qualifier_format is None:
        # An ABSENT separator joins a scope to a name with nothing between
        # them (`Parentmember`); an explicitly EMPTY one does exactly the same
        # thing while passing an `is None` check, so both are refused by the
        # same message here. An empty separator has no honest use: a framework
        # that concatenates the two halves with nothing between them has no
        # composition to declare.
        if separator is None or separator == "":
            raise CatalogError(
                f"loading catalog {catalog.source}: `mapping.qualifier_from` is declared with no "
                f"usable `mapping.qualifier_separator` (got {separator!r}) — what joins a scope "
                f"to the name it qualifies is catalog data, and this engine names no punctuation "
                f"of its own (2H design §1)"
            )
        # Anything else that isn't exactly one STRING character (a YAML
        # int/bool, a multi-character string) would compose an address nobody
        # serves — the same failure mode `path_separator` is checked for, and
        # the same reason.
        if not isinstance(separator, str) or len(separator) != 1:
            raise CatalogError(
                f"loading catalog {catalog.source}: `mapping.qualifier_separator: {separator!r}` "
                f"is not a single character — what joins a scope to the name it qualifies is a "
                f"single piece of punctuation, and a value that isn't exactly one character "
                f"would compose an address the framework does not serve"
            )
    # Without a fallback, an annotation carrying a scope and no name composes
    # the scope and the separator onto nothing — a dangling `Parent.`, which
    # is the confidently-wrong-address class again. The two forms are declared
    # together or not at all.
    if mapping.get("path_fallback") is None:
        raise CatalogError(
            f"loading catalog {catalog.source}: `mapping.qualifier_from` is declared with no "
            f"`mapping.path_fallback` — a scoped declaration that names no member would compose "
            f"a scope and a separator onto an empty name (2H design §1)"
        )


def metadata_from(catalog: Catalog) -> list[dict[str, Any]]:
    """The catalog's `metadata_from` entries, validated and converted to the
    descriptor form the `annotations` view spells, or empty where it declares
    none (spec 2026-09-22 §1f).

    Read here rather than in `endpoint_attributes.py` because the key is this
    engine's — a `metadata_from` entry names an ANNOTATION and one of its
    attributes, which is the same vocabulary `mapping.annotations` is written
    in — and because the one check that needs the catalog's direction rule
    (`_direction_rule`) lives in this module.
    """
    declared = catalog.matches.get("metadata_from")
    if declared is None:
        return []
    where = f"loading catalog {catalog.source}: `metadata_from`"
    if not isinstance(declared, list) or not declared:
        raise CatalogError(
            f"{where} must be a non-empty list of entries, got {declared!r} — a catalog that "
            f"declares the key and names no attribute records nothing while reading as though "
            f"it did"
        )
    _validate_metadata_from(catalog, where)
    return [_metadata_entry(entry, where) for entry in declared]


def _validate_metadata_from(catalog: Catalog, where: str) -> None:
    """Refuses `metadata_from` on a catalog whose rows can only ever be
    OUTBOUND, and that is a claim rather than a limit nobody has lifted yet.

    Spec 2026-09-22 §1f rules that a qualifying attribute belongs to the side
    of the wire that DECLARES it. Every attribute this key reads sits on a
    listener or on an implementation — the receiving side — so an outbound
    catalog declaring it would be stating a peer's configuration as its own:
    a row saying "this call is made under consumer group X" when X is a fact
    about whoever answers.

    A catalog's DECLARED direction is not the test, because one of the first
    consumers declares `outbound` and reaches `inbound` through a
    `resolves.direction` flip (the flip is what keeps a contract's own
    declaration as the row while rebinding the handler to the implementor's
    override). So the question asked here is the honest one: can this catalog
    own an inbound row at all? Its declared direction, or the direction its
    flip resolves to, must be inbound. The PASS then reads each row's own
    `direction` column, which is final by the time it runs.
    """
    # The key reads an annotation's ARGUMENTS and nothing else, so a catalog that does
    # not require the capability producing them is one whose every `args` map is empty
    # on a scanner that does not read them. Every attribute would then read as ABSENT,
    # and an entry declaring `absent_value` would write its measured default against
    # every endpoint the catalog owns — a default attributed to declarations nobody
    # looked at, which is the exact fabrication `absent_value` is fenced against (D02 §1:
    # a catalog states what it needs, and the gate skips it VISIBLY where a scan cannot
    # supply it). Refused here rather than left to the gate because the gate only skips a
    # catalog that ASKED; one that never asked is the silent case.
    if _ANNOTATION_ARGS not in catalog.requires:
        raise CatalogError(
            f"{where} reads annotation arguments, so the catalog must declare "
            f"`requires: [{_ANNOTATION_ARGS}]` — without it a scanner that does not read "
            f"arguments leaves every attribute reading as absent, and a declared "
            f"`absent_value` would be written against every endpoint as though the default "
            f"had been measured there"
        )
    rule = _direction_rule(catalog)
    reachable = {catalog.direction} | ({rule[0]} if rule is not None else set())
    if Direction.INBOUND.value in reachable:
        return
    raise CatalogError(
        f"{where} is declared on a catalog whose rows are {'/'.join(sorted(reachable))} — a "
        f"qualifying attribute belongs to the side of the wire that declares it (spec "
        f"2026-09-22 §1f), and every attribute this key reads sits on the receiving side, so "
        f"an outbound entry would state a peer's configuration as this module's own"
    )


# D02 §1's capability id for "the scanner reads annotation arguments". A capability name,
# not a framework's: it names what a SCAN produces, which is why `requires` is spelled in
# the same vocabulary on every catalog that reads an attribute at all.
_ANNOTATION_ARGS = "annotation_args"


def _metadata_entry(entry: object, where: str) -> dict[str, Any]:
    """One `{annotation, attribute, kind}` triple, with an optional
    `absent_value`.

    The SHAPE is checked and the vocabulary is not: `endpoint_metadata.kind`'s
    own comment says the set of kinds is per protocol and the catalog names it,
    exactly as `semantics` on a wrapper is — so `task_queue`,
    `consumer_group`, `selector` are the catalog's words and this engine has no
    list to check them against. What IS checked is that each is a non-empty
    string, because an empty `kind` or `attribute` read as written would put a
    nameless row in a published table.

    `absent_value` is a STRING and a YAML boolean is refused rather than
    coerced: the value lands in a TEXT column beside values read off the class
    file, where `true` is the text a JSON boolean reads back as (`_unless_equals`
    states the same rule), and `str(True)` is `'True'` — a spelling nothing
    else in this repository writes. Quoting it in the catalog is one character
    and removes the question.
    """
    if not isinstance(entry, dict) or not set(entry) <= _METADATA_FROM_KEYS:
        raise CatalogError(
            f"{where} entries carry only {'/'.join(sorted(_METADATA_FROM_KEYS))}, got {entry!r}"
        )
    for key in ("annotation", "attribute", "kind"):
        value = entry.get(key)
        if not isinstance(value, str) or not value:
            raise CatalogError(f"{where} `{key}` must be a non-empty string: {entry!r}")
    absent = entry.get("absent_value")
    if absent is not None and (not isinstance(absent, str) or not absent):
        raise CatalogError(
            f"{where} `absent_value` must be a non-empty string — quoted, so a YAML `true` is "
            f"the text the value reads back as rather than a boolean: {entry!r}"
        )
    return {
        "annotation": _catalog_symbol(str(entry["annotation"])),
        "attribute": str(entry["attribute"]),
        "kind": str(entry["kind"]),
        "absent_value": None if absent is None else str(absent),
    }


# Every key a `metadata_from` entry may carry (spec 2026-09-22 §1f). `absent_value` is
# the one optional: an attribute the declaration did not write reaches the class file
# nowhere at all, so a catalog that has MEASURED the annotation's own `AnnotationDefault`
# states it here and cites the probe beside the line. A catalog that has not measured one
# writes nothing for an absent attribute — silence is the honest answer, and a default
# nobody measured must never be invented (GUIDELINES §8.2).
_METADATA_FROM_KEYS = frozenset({"annotation", "attribute", "kind", "absent_value"})


def _validate_unless(catalog: Catalog, entry: dict[str, Any]) -> None:
    """Refuses an `unless` filter whose shape the derivation cannot honour.

    Exactly `attribute` (a string) and `equals` (present, any scalar), and
    nothing else. A misspelled or missing key would leave the filter reading
    NULL and matching nothing — the rule would derive every declaration
    including the ones the framework itself withdraws, which is a published
    endpoint nobody serves rather than a missing one.
    """
    declared = entry.get("unless")
    if declared is None:
        return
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


def _validate_entry_fallback(catalog: Catalog, entry: dict[str, Any]) -> None:
    """Refuses an annotation entry whose own fallback word is not one this
    engine knows (`OI-5`).

    The catalog-level word is checked in `_validate_naming` above and this is
    the same check one level down, for the same reason and with higher stakes:
    an unrecognised word read as "no fallback" restores the empty path the form
    exists to remove, and one read as a fallback it does not mean publishes the
    method's own name where the framework serves a stripped one. Both are a
    wrong address at `resolved`/`compiler`, and both are worse than a refused
    file.
    """
    declared = entry.get("path_fallback")
    if declared is not None and declared not in _PATH_FALLBACKS:
        raise CatalogError(
            f"loading catalog {catalog.source}: `path_fallback: {declared}` on "
            f"`{entry.get('fqn')}` is not one of {', '.join(sorted(_PATH_FALLBACKS))} (`OI-5`)"
        )


def _validate_fallback_prefix_attr(catalog: Catalog, mapping: dict[str, Any]) -> None:
    """Refuses a mapping that declares the prefix-composing fallback word
    without naming the attribute carrying the prefix or without the type gate
    that attribute is read off, and one that names the attribute with no word
    reading it (spec 2026-09-22 §2b).

    None of the three is symmetry for its own sake. WITHOUT the attribute, or
    without a `type_annotation` to read it off, the word composes an empty
    prefix onto every row it names — an address that is a fragment of the one
    the framework serves, published at `resolved`/`compiler`, which is the
    confidently-wrong-address failure the whole naming vocabulary is checked
    for. WITH the attribute and no word reading it, the catalog states a rule
    nothing runs, and a reader of the file believes the prefix is composed
    somewhere: the `_RESOLVES` discipline, and the one this engine applies to
    every key it would otherwise ignore.

    Both LEVELS are consulted, because either can name the word (`OI-5`): the
    attribute belongs to the FILE, since the type it is read off is the file's
    own gate, but the word that needs it may sit on one annotation entry.
    """
    declared = {mapping.get("path_fallback")}
    declared |= {
        entry.get("path_fallback") for entry in mapping["annotations"] if isinstance(entry, dict)
    }
    attribute = mapping.get(_FALLBACK_PREFIX_ATTR)
    if _PREFIXED_FALLBACK in declared:
        # A non-string scalar or an empty name is refused rather than read as
        # absent, the `path_prefix` precedent: `str()` of a YAML int is an
        # attribute name nobody wrote, and an empty one reads every row's
        # prefix as absent while looking like a file that states one.
        if not isinstance(attribute, str) or attribute == "":
            raise CatalogError(
                f"loading catalog {catalog.source}: `path_fallback: {_PREFIXED_FALLBACK}` is "
                f"declared with no `mapping.{_FALLBACK_PREFIX_ATTR}` naming a non-empty "
                f"attribute — got {attribute!r}. The word composes the declaring type's own "
                f"prefix, and with nothing to read it from every row would carry the bare "
                f"member name the framework does not serve (spec 2026-09-22 §2b)"
            )
        # AND THE TYPE GATE, the `members` class-gate check's shape one key
        # over. The attribute is read off the declaring type's
        # `type_annotation` USE and nowhere else, so a catalog that declares no
        # `type_annotation` has no annotation row to read it from — every
        # address the word composes is then the bare member name, which is a
        # FRAGMENT of the one the framework serves and exactly what the two
        # refusals above exist to prevent. It is refused rather than left
        # inert, because a fragment published at `resolved`/`compiler` is
        # indistinguishable downstream from an address that was observed.
        if catalog.matches.get("type_annotation") is None:
            raise CatalogError(
                f"loading catalog {catalog.source}: `path_fallback: {_PREFIXED_FALLBACK}` is "
                f"declared with no `type_annotation` — `mapping.{_FALLBACK_PREFIX_ATTR}: "
                f"{attribute}` is read off the declaring type's own `type_annotation` use, so "
                f"with no such gate every row would compose the bare member name without the "
                f"prefix in front of it (spec 2026-09-22 §2b)"
            )
    elif attribute is not None:
        raise CatalogError(
            f"loading catalog {catalog.source}: `mapping.{_FALLBACK_PREFIX_ATTR}: {attribute}` is "
            f"declared with no `path_fallback: {_PREFIXED_FALLBACK}` to read it — no other word "
            f"composes a prefix, so the attribute names a rule nothing runs "
            f"(spec 2026-09-22 §2b)"
        )


def _validate_fallback_scope_separator(catalog: Catalog, mapping: dict[str, Any]) -> None:
    """Refuses a mapping that declares the type-scoping fallback word without
    the separator it composes with, and one that names the separator with no
    word reading it (spec 2026-09-22 §1d).

    `_validate_fallback_prefix_attr`'s two refusals, one key over, and they are
    the same two failures rather than symmetry. WITHOUT the separator the word
    composes `OrderWorkflowcancel` — one token that is neither half, published
    at `resolved`/`compiler` where nothing downstream can tell it from an
    address somebody observed. WITH the separator and no word reading it, the
    catalog states a punctuation rule nothing runs, and a reader of the file
    believes the scope is composed somewhere.

    There is no third refusal here, and the absence is deliberate: unlike
    `prefixed_capitalized_construct_name`, this word reads no ANNOTATION at all
    — the declaring type comes off the declaration's own symbol — so there is
    no `type_annotation` for it to be missing.

    Both LEVELS are consulted for the word, because either can name it
    (`OI-5`), while the separator belongs to the FILE: a catalog whose
    operations are scoped by their declaring type scopes all of them the same
    way, and a per-entry separator would let one annotation's rows carry a
    punctuation the others do not.
    """
    declared = {mapping.get("path_fallback")}
    declared |= {
        entry.get("path_fallback") for entry in mapping["annotations"] if isinstance(entry, dict)
    }
    separator = mapping.get(_FALLBACK_SCOPE_SEPARATOR)
    if _SCOPED_FALLBACK in declared:
        # A non-string scalar and an empty string are refused rather than read
        # as absent, `_validate_fallback_prefix_attr`'s own reading: an empty
        # separator composes the two halves into one token that is neither.
        if not isinstance(separator, str) or separator == "":
            raise CatalogError(
                f"loading catalog {catalog.source}: `path_fallback: {_SCOPED_FALLBACK}` is "
                f"declared with no `mapping.{_FALLBACK_SCOPE_SEPARATOR}` naming a non-empty "
                f"separator — got {separator!r}. The word joins the declaring type's simple "
                f"name to the declared name, and with nothing between them every row would "
                f"carry one token that is neither half (spec 2026-09-22 §1d)"
            )
    elif separator is not None:
        raise CatalogError(
            f"loading catalog {catalog.source}: `mapping.{_FALLBACK_SCOPE_SEPARATOR}: "
            f"{separator!r}` is declared with no `path_fallback: {_SCOPED_FALLBACK}` to read "
            f"it — no other word composes a scope, so the separator names a rule nothing runs "
            f"(spec 2026-09-22 §1d)"
        )


def _validate_container(catalog: Catalog, entry: dict[str, Any]) -> None:
    """Refuses a `container` that is not a usable annotation fqn (`OI-36`).

    Read as absent, a malformed value restores exactly the silent under-report
    this key exists to remove — a method carrying two of this annotation derives
    NOTHING, beside a single-use neighbour that derives normally — and an
    absence is the harder of the two failures to notice, because there is no
    wrong row to see. So it is refused rather than ignored, the
    `_validate_naming` discipline.
    """
    declared = entry.get(_CONTAINER)
    if declared is not None and not (isinstance(declared, str) and declared):
        raise CatalogError(
            f"loading catalog {catalog.source}: `{_CONTAINER}: {declared!r}` on "
            f"`{entry.get('fqn')}` is not a non-empty annotation fqn — it names the container "
            f"annotation whose `value` array holds uses of that annotation (`OI-36`)"
        )


def _unless_attribute(entry: dict[str, Any]) -> str | None:
    declared = entry.get("unless")
    return None if declared is None else str(declared["attribute"])


def _unless_equals(entry: dict[str, Any]) -> str | None:
    """The withdrawing value, spelled the way `json ->> key` reads it back.

    A JSON boolean reads back as the lowercase text `true`/`false`, a number
    as its digits, a string as itself — so the comparison happens on ONE
    representation and a YAML `equals: true` matches the boolean checkpoint
    item 4 pins in the bytecode (`@WebMethod(exclude = true)` emits a real
    JSON boolean, never the string `"true"`). `str(True)` is `'True'`, which
    would match nothing at all, so the bool case is spelled out first — bools
    are ints in Python, and the order of these branches is load-bearing.
    """
    declared = entry.get("unless")
    if declared is None:
        return None
    value = declared["equals"]
    if isinstance(value, bool):
        return "true" if value else "false"
    return str(value)
