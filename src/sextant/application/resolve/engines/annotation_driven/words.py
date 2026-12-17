"""Reads what an `annotation_driven` catalog says (D02 §2): the record the engine runs on, or the
refusal of a catalog whose words cannot be honoured.

`mapping` and `type_annotation` are read by `rules/mapping_words.py`, because the passes ask for
them too, and its check of a value's form stands there. Here is what only the engine knows: which
names a word may have, and which words need another beside them."""

from dataclasses import dataclass

from sextant.application.ports.catalogs import Catalog, CatalogError
from sextant.application.resolve.engines.annotation_driven.direction import direction_rule
from sextant.application.resolve.rules.mapping_words import (
    MappedAnnotation,
    MappingWords,
    demand,
    mapping_words,
    type_gate_of,
)
from sextant.application.resolve.rules.request_params import request_params_of
from sextant.application.resolve.shapes.made_by import MadeBy, made_by_of
from sextant.application.resolve.shapes.request_body import RequestBody, request_body_of
from sextant.application.resolve.shapes.rooting import (
    catalog_symbol,
    catalog_symbols,
    check_type_names,
)
from sextant.domain.closed_sets import Direction
from sextant.domain.symbols import dotted_type

# The sources a declared name may fall back to when the annotation carries
# none (2H design §1, form 1). A closed vocabulary rather than a boolean, so
# a second source is a new word here instead of a second catalog key — and so
# a typo is refused rather than read as "no fallback", which would silently
# restore the empty path this form exists to remove.
#
# A MAPPING rather than a set since `OI-5`, and for `NAMESPACE_DEFAULTS`'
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
# naming a framework in code. `_check_scope_separator` refuses the
# word without it and it without the word.
_SCOPED_FALLBACK = "declaring_type_scoped_name"

PATH_FALLBACKS: dict[str, tuple[str, ...]] = {
    "construct_name": (),
    "read_accessor_property": ("get", "is"),
    "write_accessor_property": ("set",),
    "declaring_type_simple_name": (),
    "declaring_type_qualified_name": (),
    "prefixed_capitalized_construct_name": (),
    _SCOPED_FALLBACK: (),
}

# The one word above that composes a prefix, which `mapping.fallback_prefix_attr` names. A
# catalog reaching for this word leaves the ordinary prefix machinery inert (`prefix_from: []`,
# no `path_prefix`/`path_separator`).
_PREFIXED_FALLBACK = "prefixed_capitalized_construct_name"

# The one name fallback a REGISTRATION reads (spec 2026-11-05 §2): where the annotation
# names no class, the key is the type of the payload parameter `request_body` picks. Every
# `PATH_FALLBACKS` word composes an ADDRESS out of a name; a registration has a key, and a
# method or type name keys nothing a value is dispatched by.
PAYLOAD_TYPE = "payload_type"

# How a scope composes with the name it qualifies, where a single separator
# cannot say it (2I design §2, word 1). Today's one word is 'qname': the
# XML-namespace notation `{scope}name`, one bracketed token whose closing
# brace has no separator equivalent at all — which is exactly why it is a
# format word and not a two-character `qualifier_separator`, a value
# `_check_qualifier` refuses outright because the seam dedupe trims a SET of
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
# A closed vocabulary rather than a boolean for `PATH_FALLBACKS`'s reason,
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
NAMESPACE_DEFAULTS = {"reversed_package": "http://%s/"}

# What a CLASS GATE exposes on its own, with no member-level annotation
# anywhere (2I design §2, word 3). Today's one word is 'public_methods': the
# framework exposes the gated construct's public members, and a member-level
# rule overrides the member rule for the member it names — one row per member,
# never two.
#
# A closed vocabulary for `PATH_FALLBACKS`'s reason, and an especially sharp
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

# WHICH construct kinds a catalog may confine itself to (2I design §4). A
# subset of D00's own ConstructKind set rather than the whole of it, because
# only a TYPE can enclose the methods this engine derives from — naming a
# method kind here would gate every row out and read as "this catalog derives
# nothing", which is not something a file should be able to say by accident.
_DECLARED_ON = frozenset({"class", "interface"})

# The words of `mapping` a catalog writes out even where they say nothing (`prefix_from: []`):
# what reads its registrations asks for the first two, and what derives its rows for all six. And
# the words that are lists there, which a key with no value is not.
_REGISTERING = ("annotations", "prefix_annotation")
_DERIVING = (*_REGISTERING, "path_from", "prefix_from", "method_from", "all_methods")
_LISTS = (
    "annotations",
    "path_from",
    "prefix_from",
    "peer_from",
    "all_methods",
    "pattern_from",
    "consumes_from",
    "produces_from",
    "qualifier_from",
)

# D02 §1's capability id for "the scanner reads annotation arguments". A capability name,
# not a framework's: it names what a SCAN produces, which is why `requires` is spelled in
# the same vocabulary on every catalog that reads an attribute at all.
_ANNOTATION_ARGS = "annotation_args"

# Every key a `metadata_from` entry may carry (spec 2026-09-22 §1f). `absent_value` is
# the one optional: an attribute the declaration did not write reaches the class file
# nowhere at all, so a catalog that has MEASURED the annotation's own `AnnotationDefault`
# states it here and cites the probe beside the line. A catalog that has not measured one
# writes nothing for an absent attribute — silence is the honest answer, and a default
# nobody measured must never be invented (GUIDELINES §8.2).
_METADATA_FROM_KEYS = frozenset({"annotation", "attribute", "kind", "absent_value"})


@dataclass(frozen=True)
class Reply:
    """`reply`: the annotation a listener names its reply's destinations with (`@SendTo`)."""

    annotations: tuple[str, ...]
    # The attribute that holds them.
    destination_from: str


@dataclass(frozen=True)
class QualifyingAttribute:
    """One `metadata_from` entry (spec 2026-09-22 §1f): an attribute of an annotation, and the
    `kind` its value is recorded under."""

    annotation: str
    attribute: str
    kind: str
    # What the attribute is where the declaration does not write it, which the class file holds
    # nowhere: only from a catalog that has MEASURED the annotation's own `AnnotationDefault`.
    absent_value: str | None


@dataclass(frozen=True)
class AnnotationWords:
    """What one catalog of the style says. Every name of an annotation is the symbol the facts
    write.

    `metadata_from` and `request_params` are not here: their passes read them from a catalog of
    any style (`metadata_words`, `request_params_of`)."""

    # None only for a catalog whose one effect is the questions of `corroborates`: `words_of`
    # refuses every other one that has none.
    mapping: MappingWords | None
    # None: no type-level gate.
    type_gate: tuple[str, ...] | None
    # 2I design §4: WHICH KIND of construct this catalog's rules describe,
    # or None where the catalog describes declarations on any construct. One annotation family
    # can mark both a service and the generated client stub of one, and the
    # two are opposite directions of the same wire; without this the two
    # catalogs would each derive both, and a module would be reported as
    # calling the very operations it serves.
    declared_on: str | None
    # None for a catalog with no second-row rule: the HTTP catalogs, which never see `@SendTo`.
    reply: Reply | None
    # The CLASS-LEVEL annotations that mark a class as serving something without naming what it
    # serves (2O design §1b, fix round 2's I-2).
    corroborates: tuple[str, ...] | None
    made_by: MadeBy | None
    request_body: RequestBody | None
    # The direction a matching row takes, and the annotations its condition asks for.
    direction_rule: tuple[str, tuple[str, ...]] | None


def words_of(catalog: Catalog) -> AnnotationWords:
    mapping = mapping_words(catalog)
    type_gate = type_gate_of(catalog)
    # A catalog that declares in-process `dispatch` is read for its registrations
    # (`registrations.py`) and derives no row. It composes no address, so it may leave out what an
    # address needs and write a word beside none of those that give it an effect. Its one name
    # fallback is one that no address has.
    registers = catalog.dispatch is not None and "key" in catalog.dispatch
    if not registers:
        check_type_names(catalog.matches, ("reply", "annotation"), f"{catalog.source}: matches")
    if mapping is not None:
        if registers:
            _check_registration(catalog, mapping)
            demand(catalog, _REGISTERING, ("annotations",))
        else:
            _check_naming(catalog, mapping, type_gate)
            demand(catalog, _DERIVING, _LISTS)
    corroborates = _corroborates(catalog)
    if mapping is None and (registers or corroborates is None):
        # Nothing says what the catalog's annotations mean, so no pass that runs it has an answer.
        raise CatalogError(
            f"loading catalog {catalog.source}: `matches` is missing `mapping` — "
            + (
                "an `annotation_driven` catalog that declares `dispatch` needs `mapping`, which "
                "its registrations are read from (spec 2026-11-05 §2)"
                if registers
                else "`annotation_driven` needs `mapping`, or `corroborates` where its one effect "
                "is a question (2O design §1b)"
            )
        )
    # `record_request_requirements` reads it. Here for its refusal alone, so that a broken one
    # stops the run before a table is emptied.
    request_params_of(catalog)
    # What adds to derived rows is read where there are any.
    derives = mapping is not None and not registers
    return AnnotationWords(
        mapping=mapping,
        type_gate=type_gate,
        declared_on=_declared_on(catalog),
        reply=_reply(catalog) if derives else None,
        corroborates=corroborates,
        made_by=made_by_of(catalog) if derives else None,
        request_body=request_body_of(catalog),
        direction_rule=direction_rule(catalog),
    )


def _declared_on(catalog: Catalog) -> str | None:
    """An unrecognised word read as "no gate" is the dangerous direction: a
    catalog written to describe generated client stubs would derive an
    OUTBOUND row for every server class carrying the same annotations, and a
    module would be published as calling the operations it serves."""
    declared = catalog.matches.get("declared_on")
    if declared is not None and declared not in _DECLARED_ON:
        raise CatalogError(
            f"loading catalog {catalog.source}: `declared_on: {declared}` is not one of "
            f"{', '.join(sorted(_DECLARED_ON))} (2I design §4)"
        )
    return None if declared is None else str(declared)


def _reply(catalog: Catalog) -> Reply | None:
    if "reply" not in catalog.matches:
        return None
    reply = catalog.matches["reply"]
    return Reply(
        catalog_symbols(reply["annotation"], f"{catalog.source}: reply.annotation"),
        reply["destination_from"],
    )


def _corroborates(catalog: Catalog) -> tuple[str, ...] | None:
    """Refused rather than ignored when malformed: an unread key is indistinguishable from a
    typo, and a typo here would silently restore the silence I-2 removes."""
    declared = catalog.matches.get("corroborates")
    if declared is None:
        return None
    annotations = declared.get("class_annotations") if isinstance(declared, dict) else None
    if (
        not isinstance(annotations, list)
        or not annotations
        or not all(isinstance(fqn, str) and fqn for fqn in annotations)
    ):
        raise CatalogError(
            f"loading catalog {catalog.source}: `corroborates.class_annotations` must be "
            f"a non-empty list of class-level annotation fqns (2O design §1b), got {annotations!r}"
        )
    return tuple(catalog_symbol(fqn) for fqn in annotations)


def _check_registration(catalog: Catalog, mapping: MappingWords) -> None:
    fallback = mapping.path_fallback
    if fallback is not None and fallback != PAYLOAD_TYPE:
        raise CatalogError(
            f"loading catalog {catalog.source}: `mapping.path_fallback: {fallback}` on a "
            f"catalog declaring `dispatch`; a registration's key is a class, so its one "
            f"fallback is `{PAYLOAD_TYPE}` (spec 2026-11-05 §2)"
        )


def _check_naming(
    catalog: Catalog, mapping: MappingWords, type_gate: tuple[str, ...] | None
) -> None:
    """Refuses a mapping whose naming vocabulary cannot be honoured.

    Every check here catches a file that would otherwise derive a quietly
    WRONG address rather than fail — and a wrong address is worse than a
    missing one, because it is published at `resolved`/`compiler` where
    nothing downstream can tell it from something observed. That is the same
    reason the loader checks `protocol`/`direction` at the edge (NFR-5).
    """
    # A prefix and the address it prefixes are two SEGMENTED halves, and
    # what joins them is the same seam `path_separator` governs. Without
    # one they concatenate bare — `/actuator` + `health` is
    # `/actuatorhealth`, an address the framework does not serve,
    # published at `resolved`/`compiler`. Declared together or not at all.
    # This stays right for as long as every constant prefix is segmented;
    # a framework prefixing an OPAQUE name (a broker destination, which
    # has no segments to join) would need this pair relaxed rather than
    # a separator invented for it.
    if mapping.path_prefix is not None and mapping.path_separator is None:
        raise CatalogError(
            f"loading catalog {catalog.source}: `mapping.path_prefix: {mapping.path_prefix}` is "
            f"declared with no `mapping.path_separator` — the two halves would concatenate bare "
            f"into an address the framework does not serve"
        )
    fallback = mapping.path_fallback
    if fallback is not None and fallback not in PATH_FALLBACKS:
        # An unrecognised word would fall through to the empty default,
        # silently restoring the empty path the form exists to remove.
        raise CatalogError(
            f"loading catalog {catalog.source}: `mapping.path_fallback: {fallback}` is not one "
            f"of {', '.join(sorted(PATH_FALLBACKS))} (2H design §1)"
        )
    if mapping.members is not None:
        _check_members(catalog, mapping, mapping.members, type_gate)
    for one in mapping.annotations:
        _check_entry_fallback(catalog, one)
    # AFTER the entry loop, and the order is the rule rather than a placement:
    # this check READS every entry's own fallback word, so a misspelled one
    # reaches it as an unrecognised word and would be reported as "the
    # attribute names a rule nothing runs" — a refusal naming the wrong key,
    # which sends a catalog author to fix a line that is correct. The
    # closed-set check above says what is actually wrong, so it runs first.
    _check_prefix_attr(catalog, mapping, type_gate)
    _check_scope_separator(catalog, mapping)
    _check_qualifier(catalog, mapping)


def _check_members(
    catalog: Catalog, mapping: MappingWords, members: str, type_gate: tuple[str, ...] | None
) -> None:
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
    if mapping.path_fallback is None:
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
    if type_gate is None and not mapping.annotations:
        raise CatalogError(
            f"loading catalog {catalog.source}: `mapping.members: {members}` is declared with "
            f"no class gate — neither `type_annotation` nor any `mapping.annotations` entry "
            f"that could mark one, so the rule names no class to enumerate (2I design §2)"
        )


def _check_entry_fallback(catalog: Catalog, one: MappedAnnotation) -> None:
    """Refuses an annotation entry whose own fallback word is not one this
    engine knows (`OI-5`).

    The catalog-level word is checked in `_check_naming` above and this is
    the same check one level down, for the same reason and with higher stakes:
    an unrecognised word read as "no fallback" restores the empty path the form
    exists to remove, and one read as a fallback it does not mean publishes the
    method's own name where the framework serves a stripped one. Both are a
    wrong address at `resolved`/`compiler`, and both are worse than a refused
    file.
    """
    if one.path_fallback is not None and one.path_fallback not in PATH_FALLBACKS:
        raise CatalogError(
            f"loading catalog {catalog.source}: `path_fallback: {one.path_fallback}` on "
            f"`{dotted_type(one.fqn)}` is not one of {', '.join(sorted(PATH_FALLBACKS))} (`OI-5`)"
        )


def _check_prefix_attr(
    catalog: Catalog, mapping: MappingWords, type_gate: tuple[str, ...] | None
) -> None:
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
    declared = {mapping.path_fallback} | {one.path_fallback for one in mapping.annotations}
    attribute = mapping.fallback_prefix_attr
    if _PREFIXED_FALLBACK in declared:
        # A non-string scalar or an empty name is refused rather than read as
        # absent, the `path_prefix` precedent: `str()` of a YAML int is an
        # attribute name nobody wrote, and an empty one reads every row's
        # prefix as absent while looking like a file that states one.
        if not isinstance(attribute, str) or attribute == "":
            raise CatalogError(
                f"loading catalog {catalog.source}: `path_fallback: {_PREFIXED_FALLBACK}` is "
                f"declared with no `mapping.fallback_prefix_attr` naming a non-empty "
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
        if type_gate is None:
            raise CatalogError(
                f"loading catalog {catalog.source}: `path_fallback: {_PREFIXED_FALLBACK}` is "
                f"declared with no `type_annotation` — `mapping.fallback_prefix_attr: "
                f"{attribute}` is read off the declaring type's own `type_annotation` use, so "
                f"with no such gate every row would compose the bare member name without the "
                f"prefix in front of it (spec 2026-09-22 §2b)"
            )
    elif attribute is not None:
        raise CatalogError(
            f"loading catalog {catalog.source}: `mapping.fallback_prefix_attr: {attribute}` is "
            f"declared with no `path_fallback: {_PREFIXED_FALLBACK}` to read it — no other word "
            f"composes a prefix, so the attribute names a rule nothing runs "
            f"(spec 2026-09-22 §2b)"
        )


def _check_scope_separator(catalog: Catalog, mapping: MappingWords) -> None:
    """Refuses a mapping that declares the type-scoping fallback word without
    the separator it composes with, and one that names the separator with no
    word reading it (spec 2026-09-22 §1d).

    `_check_prefix_attr`'s two refusals, one key over, and they are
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
    declared = {mapping.path_fallback} | {one.path_fallback for one in mapping.annotations}
    separator = mapping.fallback_scope_separator
    if _SCOPED_FALLBACK in declared:
        # A non-string scalar and an empty string are refused rather than read
        # as absent, `_check_prefix_attr`'s own reading: an empty
        # separator composes the two halves into one token that is neither.
        if not isinstance(separator, str) or separator == "":
            raise CatalogError(
                f"loading catalog {catalog.source}: `path_fallback: {_SCOPED_FALLBACK}` is "
                f"declared with no `mapping.fallback_scope_separator` naming a non-empty "
                f"separator — got {separator!r}. The word joins the declaring type's simple "
                f"name to the declared name, and with nothing between them every row would "
                f"carry one token that is neither half (spec 2026-09-22 §1d)"
            )
    elif separator is not None:
        raise CatalogError(
            f"loading catalog {catalog.source}: `mapping.fallback_scope_separator: "
            f"{separator!r}` is declared with no `path_fallback: {_SCOPED_FALLBACK}` to read "
            f"it — no other word composes a scope, so the separator names a rule nothing runs "
            f"(spec 2026-09-22 §1d)"
        )


def _check_qualifier(catalog: Catalog, mapping: MappingWords) -> None:
    qualifier_format = mapping.qualifier_format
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
    namespace_default = mapping.namespace_default
    if namespace_default is not None and namespace_default not in NAMESPACE_DEFAULTS:
        raise CatalogError(
            f"loading catalog {catalog.source}: `mapping.namespace_default: {namespace_default}` "
            f"is not one of {', '.join(sorted(NAMESPACE_DEFAULTS))} (2I design §2)"
        )
    if qualifier_format is not None and mapping.qualifier_separator is not None:
        # Two composition rules for one seam is one too many: which of them
        # the engine applied would decide the address, and a file declaring
        # both states no preference. Refused rather than resolved by a
        # precedence nobody wrote down. `is not None` rather than a truth
        # test, so an explicitly EMPTY separator is caught here too — it is
        # still the key spelled, still a second rule declared.
        raise CatalogError(
            f"loading catalog {catalog.source}: `mapping.qualifier_format: {qualifier_format}` and "
            f"`mapping.qualifier_separator: {mapping.qualifier_separator!r}` are mutually "
            f"exclusive — a format states the WHOLE composition (`{{scope}}name` has no single "
            f"joining character), so a separator beside it declares a second rule for one seam "
            f"(2I design §2)"
        )
    if not mapping.qualifier_from:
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
    separator = mapping.qualifier_separator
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
    if mapping.path_fallback is None:
        raise CatalogError(
            f"loading catalog {catalog.source}: `mapping.qualifier_from` is declared with no "
            f"`mapping.path_fallback` — a scoped declaration that names no member would compose "
            f"a scope and a separator onto an empty name (2H design §1)"
        )


def metadata_words(catalog: Catalog) -> tuple[QualifyingAttribute, ...]:
    """The `metadata_from` entries of a catalog of any style, or empty where it declares none
    (spec 2026-09-22 §1f).

    Read here rather than in `endpoint_attributes.py` because the key is this
    engine's — a `metadata_from` entry names an ANNOTATION and one of its
    attributes, which is the same vocabulary `mapping.annotations` is written
    in — and because one check needs the catalog's direction rule
    (`direction_rule`).
    """
    declared = catalog.matches.get("metadata_from")
    if declared is None:
        return ()
    where = f"loading catalog {catalog.source}: `metadata_from`"
    if not isinstance(declared, list) or not declared:
        raise CatalogError(
            f"{where} must be a non-empty list of entries, got {declared!r} — a catalog that "
            f"declares the key and names no attribute records nothing while reading as though "
            f"it did"
        )
    _check_metadata_from(catalog, where)
    return tuple(_qualifying_attribute(entry, where) for entry in declared)


def _check_metadata_from(catalog: Catalog, where: str) -> None:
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
    rule = direction_rule(catalog)
    reachable = {catalog.direction} | ({rule[0]} if rule is not None else set())
    if Direction.INBOUND.value in reachable:
        return
    raise CatalogError(
        f"{where} is declared on a catalog whose rows are {'/'.join(sorted(reachable))} — a "
        f"qualifying attribute belongs to the side of the wire that declares it (spec "
        f"2026-09-22 §1f), and every attribute this key reads sits on the receiving side, so "
        f"an outbound entry would state a peer's configuration as this module's own"
    )


def _qualifying_attribute(entry: object, where: str) -> QualifyingAttribute:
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
    file, where `true` is the text a JSON boolean reads back as (`mapping_words._text`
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
    return QualifyingAttribute(
        catalog_symbol(entry["annotation"]), entry["attribute"], entry["kind"], absent
    )
