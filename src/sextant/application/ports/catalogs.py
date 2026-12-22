"""The CatalogSource port (ARCHITECTURE §7). Catalogs are Sextant's own
framework knowledge (D02) — not the analysed module's configuration, which is
read as facts by an ArtifactReader.

A port rather than a directory argument because D02 §6 loads two sets together
and privileges neither: the catalogs shipped with Sextant, and a repository's
own. Both arrive as one list, and the layer that interprets them never learns
where they came from."""

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Protocol


@dataclass(frozen=True)
class Catalog:
    id: str
    style: str
    # D00's closed sets, and the EMPTY STRING where the catalog declares
    # neither — which is a catalog claiming no wire identity at all, not a
    # catalog that forgot one (2O design §4).
    #
    # Every style before this phase derives rows into `endpoints`, whose
    # identity IS (protocol, direction, method, path), so a missing protocol
    # there is a broken file and the loader still refuses it. The two NON-WIRE
    # styles are the first that derive into a table with no such columns: work
    # started on a clock speaks no protocol, and an exception handler is not a
    # boundary anyone can address. Writing one of D00's twelve protocols on
    # those catalogs to satisfy a required field would put a wire claim in a
    # shipped file that nothing reads and every reader believes.
    #
    # The catalog's engine is where the two cases are told apart
    # (`Engine.mints_endpoints`), and `resolve/passes/declared_catalogs.py` refuses a catalog
    # that declares the wrong one, as it refuses a style with no engine: the loader
    # knows neither.
    protocol: str
    direction: str
    requires: tuple[str, ...]
    matches: dict[str, Any]
    # Where this came from. Carried so a defect found after loading — a style
    # no engine implements — can still name the file, which is the only place
    # it is cheap to fix.
    source: Path
    # D02 §1's `detect.coordinates`: the dependency coordinates that make this
    # catalog's framework rule applicable to a module. Declared by every
    # shipped catalog since day one and read by NOTHING until 2O Task 6
    # (ruling R9, `docs/open-issues.md` OI-83 entry #1) — it is read
    # here now, and consumed by the one style whose framework rule is
    # CONDITIONAL on the dependency: `derived_resource` derives an HTTP API
    # from a repository interface that names no HTTP anywhere, so applying it
    # to a module that does not declare Spring Data REST would apply a rule
    # whose precondition is unmet (2O design §2a).
    #
    # **It is deliberately NOT yet a module-wide catalog-activation gate**,
    # which is what D02 §12 describes: that would deactivate ~40 catalogs on
    # every module whose recorded coordinates do not name their framework, and
    # on Maven — where a starter's OWN dependencies are transitives F1 does not
    # resolve — a module declaring `spring-boot-starter-web` would lose
    # `spring-mvc.yml` outright. Making the key real for one style is what this phase's scope
    # covers; the activation gate needs a resolved classpath first, and the
    # register entry stays open until it has one.
    detect_coordinates: tuple[str, ...] = ()
    # Whether `detect_coordinates` is a CONJUNCT for this catalog rather than an
    # unread hint (F2 §3.6). False for every catalog but the two that need it,
    # which is what keeps the paragraph above true: this is not the module-wide
    # activation gate D02 §12 describes, and it deactivates nothing that was
    # deriving before.
    #
    # It exists because `Engine.dependency_gated` is keyed on STYLE, and style turned
    # out to be a proxy for the real question — "is this catalog's evidence
    # enough to name its framework". For 20 of the 22 `annotation_driven`
    # catalogs it is: `@GetMapping` is Spring MVC's and nobody else's. For
    # `spring-stomp` and `spring-rsocket` it is NOT, because `@MessageMapping`
    # belongs to both and Spring's own handlers do not distinguish them on the
    # class either (`scripts/probes/w16_rsocket_versus_stomp.md`). Those two are
    # the first catalogs whose framework rule is conditional on a library while
    # their style's is not.
    detect_required: bool = False
    # The annotations that answer the dependency question on their own, in the
    # catalog-symbol form (`a/b/C#`) the `annotations` table holds (F2 §3.6).
    #
    # `detect_required` exists because `@MessageMapping` names no framework. Its
    # RSocket sibling `@ConnectMapping` does: it lives in
    # `messaging/rsocket/annotation`, STOMP has no counterpart, and no other
    # shipped catalog claims it — so a class carrying one is running RSocket
    # whatever the build recorded, which §3.6 states in as many words ("positive
    # RSocket evidence regardless of the build").
    #
    # Without this the claim was unreachable: the gate answers BEFORE any
    # matching runs, so a module whose build did not name `rsocket-core` derived
    # nothing from a `@ConnectMapping` class and asked nothing either — silent,
    # in exactly the case the sentence was written for. Declared per catalog
    # rather than computed as "an annotation only one catalog claims", because a
    # rule that changes when an unrelated catalog is added is a rule nobody can
    # read off the file that states it.
    detect_satisfied_by: tuple[str, ...] = ()
    # `detect.coordinates`' negative twin (B/C Task 10 fix round 1): the
    # coordinates whose presence in the module's recorded build means ANOTHER
    # catalog is the implementation of THIS catalog's rule, so this one does
    # not run there.
    #
    # It exists because `jakarta-jaxrs.yml` and `quarkus-rest.yml` read the
    # SAME `jakarta.ws.rs` annotations — Quarkus REST implements the JAX-RS
    # specification with the specification's own annotation classes — and
    # derive the byte-identical wire identity for every resource method a
    # Quarkus module declares. Unlike `spring-web.yml`/`spring-mvc.yml` (D02
    # §5's precedent, whose two catalogs' rules agree wherever they overlap),
    # the two JAX-RS catalogs' BODY rules genuinely differ, so which one wins
    # the insert-if-absent tie-break is not cosmetic — and that tie-break is a
    # filename comparison with no notion of which catalog is more specific. On
    # a module that records one of `detect_superseded_by`'s coordinates, the
    # framework's own fact is that the superseding catalog IS the
    # implementation and this catalog's rule does not apply at all — so the
    # gate refuses to run it rather than let it win a race it should not be
    # in.
    #
    # Read the same way `detect_coordinates` is (`declared_coordinates`,
    # `resolve/base/dependencies.py`) — module-fact coordinates only, no
    # transitives on Maven — and gated the same visible way a missing
    # capability or an unmet dependency already is: a superseded catalog is
    # SKIPPED and reported, never silently absent.
    detect_superseded_by: tuple[str, ...] = ()
    # D02's declared SLICE (F2 §3.8): the part of its framework's surface this
    # catalog does not read, named method by method with the reason.
    #
    # A catalog with no slice claims its framework entire, and a catalog whose
    # slice was written from memory claims whatever its author last looked at.
    # Both read identically to a consumer — which is why this is not prose. Its
    # consumer is `tests/architecture/test_catalog_slice_coverage.py`, which reads
    # the enumeration `scripts/probes/w19_catalog_surface.md` generated and
    # requires every addressable method the catalog does not read to be named
    # here. A framework release that adds one fails that audit until somebody
    # decides which side of the line it is on.
    #
    # Each entry is `{owner, why}` plus exactly one of `method_names`,
    # `annotation_names` or `type_names` — because three of the six slices §3.8 names
    # are not questions about methods at all. `spring-integration`'s is about which
    # channel-declaring ANNOTATIONS the catalog claims (2 of the 10 the framework
    # ships), and `spring-data-rest`'s is about which repository CONTRACTS its roster
    # names (6 of 24 across seven artifacts). One key per kind rather than one
    # overloaded list, so the audit can check each against the enumeration that
    # measured it. `why` is required and load-bearing:
    # "not modelled" and "not a boundary" are different claims, and a reader
    # deciding whether this catalog covers their code needs to know which.
    slice_outside: tuple[dict[str, object], ...] = ()
    # D02 §2a, §2e, §2f, §2g. Default to empty so a catalog that declares none
    # of them — every catalog before Task 8, and the invented catalogs tests
    # construct by hand — still loads. **All four are read today**:
    # `wrappers` by `resolve/shapes/shape_rules.py`'s `rules_of` and
    # `engines/error_advice/engine.py`, and `nullability`, `serialization` and
    # `known_types` by the same `rules_of`. *This comment read
    # "only Task 9's wrapper unwrapping reads `wrappers` today, the rest wait on
    # Tasks 10 and 11" until the 2O documentation sweep (`A-Mi10`); the wait
    # ended when those tasks landed and the sentence did not.*
    wrappers: list[dict[str, Any]] = field(default_factory=list)
    nullability: dict[str, Any] = field(default_factory=dict)
    serialization: dict[str, Any] = field(default_factory=dict)
    known_types: list[dict[str, Any]] = field(default_factory=list)
    # D02 §2j (F7 §8.2, W30): what a call REACHES, where the call is a terminal. Each
    # entry names a `kind` from D00 §4's `terminal_kind` set and one of three ways to
    # recognise the callee — an `owner` type, a `supertype` it implements, or the
    # `scanned_by` annotation whose package list registers it. It is the framework
    # knowledge D00 named as the missing piece: a data-access call is `persistence` only
    # to something that knows the callee is one. Every catalog declaring none contributes
    # none, which is every catalog that describes a wire rather than a store.
    terminals: list[dict[str, Any]] = field(default_factory=list)
    # D02 §2i: a new top-level, optional block, one per framework family —
    # the family's base catalog carries it (Spring's ships on spring-web.yml).
    # `resolve/rules/config.py`'s pass 2 collects every catalog's own non-empty
    # block; every other catalog's default `{}` means it contributes none.
    config_model: dict[str, Any] = field(default_factory=dict)
    # 2G design §7's format vocabulary, three optional top-level blocks read
    # only by `resolve/passes/format.py`'s ladder. Each is shipped by the catalog
    # that OWNS the knowledge — a protocol's constant format by the catalog
    # declaring that protocol, the MIME table and the default-converter
    # markers by the family's HTTP catalogs — so no format name is ever an
    # engine's to know. Every catalog that declares none contributes none.
    #
    # `format_fixed`  -- protocol -> format, for a protocol whose wire is
    #                    constant by definition (rung 1).
    # `media_formats` -- MIME string -> format (rung 2).
    # `json_default_markers` -- markers whose presence anywhere in a module is
    #                    evidence that a JSON default converter is on the
    #                    classpath (rung 5). One flat list, two forms: a bare
    #                    string is a PACKAGE FAMILY, matched against the fqns
    #                    the module names; a `{coordinate: "group:artifact"}`
    #                    mapping is a CLASSPATH COORDINATE (2O design §7,
    #                    CP-6), matched against the coordinates this analysis
    #                    recorded. The second form exists because the framework
    #                    itself acts on the jar's mere presence — a module can
    #                    carry the converter and name none of its packages —
    #                    and both forms are checked where the ladder reads
    #                    them (`resolve/passes/format.py`), which is where every other
    #                    format value is checked too.
    # D02's framework-contract media default (D01 §4's evidence kind (b)),
    # specified since 2E and used by nothing until 2O Task 6 (register entry
    # #6): the media type the FRAMEWORK enforces where no mapping declares one.
    # Read as a TOP-LEVEL key rather than under `mapping:` where D02 first
    # sketched it, because the catalog that finally needs it declares no
    # `mapping` at all — its rows are a framework rule, not annotation
    # attributes — and the contract belongs to the framework rather than to any
    # one annotation (D02 amended in the same commit).
    #
    # `default_consumes` stays unread: Data REST negotiates the REQUEST side
    # the way Spring MVC does, so there is still no catalog that could declare
    # one honestly, and reserving the key without a consumer is what put the
    # pair in the register in the first place.
    default_produces: tuple[str, ...] = ()
    format_fixed: dict[str, str] = field(default_factory=dict)
    media_formats: dict[str, str] = field(default_factory=dict)
    # `format_any` -- every row THIS catalog mints is a pass-through: the
    # endpoint forwards a body it never parses, so no format constraint
    # exists and `format` is `any` at `resolved` (`OI-140`). Per catalog and
    # not per protocol, which is why it is not an entry in `format_fixed`:
    # `{http: any}` there would claim it of every HTTP endpoint in the
    # estate, and a gateway's rows are the exception rather than the rule.
    format_any: bool = False
    # **The configuration key under which a module registers the name OTHER modules
    # call it by** (the reactor-linking spec, 2026-10-19; `D01`'s `participants.aliases`
    # and `M05`'s "alias index").
    #
    # Why this is a catalog key and not a line in the stitcher: a build coordinate is
    # not a service name. `spring-petclinic-customers-service` is the artifactId, and
    # every client in that system states `customers-service` — the name the module
    # registers in discovery, which it declares in its own configuration. Which KEY
    # holds it is framework knowledge, so it is declared here and the matcher only ever
    # asks "what is this participant's registered name?".
    #
    # Read by the system tier, which is why nothing in `resolve/` consults it: it names
    # a participant, and a participant is a system-scope idea. A catalog declaring none
    # contributes none, and a participant whose module declares no value keeps its
    # artifactId — measured on `petclinic`, 7 of 8 modules declare one.
    participant_name_key: str | None = None
    json_default_markers: list[str | dict[str, str]] = field(default_factory=list)
    # 2G design §7's fourth format vocabulary, read only by
    # `resolve/shapes/parse_binding.py`: `{bytes_payloads: [...], calls:
    # [...]}` — which payload parameter types mean "this channel carries the
    # wire's bytes, not a decoded object", and which calls turn those bytes
    # into a typed payload. Carried through unread here, like every block
    # above; the pass that reads it refuses a malformed one.
    parse_calls: dict[str, Any] = field(default_factory=dict)
    # 2H design §6's `protocol_hint` vocabulary, read only by
    # `resolve/passes/protocol_hint.py`: `{protocol: <target>, hint_media: [...],
    # hint_returns: [...]}` — what evidence turns a row of THIS catalog's own
    # protocol into a row of another one. Carried through unread here, like
    # every block above; the pass that reads it refuses a malformed one.
    protocol_hint: dict[str, Any] = field(default_factory=dict)
    # D02 §2c: the per-match resolution rules that override this catalog's
    # DECLARED defaults above. `direction` is the only half of that section
    # that shipped, and the only key any engine reads (`format` turned out not
    # to be resolvable per match at all and is answered by a late pass instead
    # — D02 says so in the section itself). Empty on every catalog but the one
    # whose annotation family genuinely faces both ways, and inert while empty.
    #
    # Carried through unread here, like every block above; the engine that
    # reads it refuses a malformed one, because which conditions an engine can
    # honour is knowledge of `application/resolve` rather than of this port.
    resolves: dict[str, Any] = field(default_factory=dict)
    # D02 §1c: the dependency-injection model this catalog resolves bean
    # references through (spec 2026-09-21 §3a) — the mapping of the
    # `bean-models/<id>.yml` file the catalog named with `bean_model: <id>`,
    # resolved by the loader the way `shape_model` is, and `{}` for a catalog
    # naming none. Carried whole and unread here, like every block above: the
    # keys are interpreted by the one fold that reads them (`resolve/base/beans.py`
    # — the declaring annotation and its name attributes, the qualifier
    # annotation, the channel types), so no container's spellings reach this
    # port or the resolve layer as anything but data.
    bean_model: dict[str, Any] = field(default_factory=dict)
    # D02 §1c (spec 2026-11-05 di-recipe-hop §2): EVERY bean model the source holds, by id. The
    # value walk reads all of them, whatever model this catalog names: which value a
    # container-filled parameter receives is a fact about the module's container, not about
    # the catalog that asks. The source reads it once and hands every catalog the same
    # mapping, as `value_model` below.
    bean_models: dict[str, dict[str, Any]] = field(default_factory=dict)
    # Every catalog's `field_sources.value_annotation` (dotted, sorted): the annotations that
    # make the container fill a slot from configuration. The source hands every catalog the
    # same tuple; the value walk's recipe table reads it (a configured slot is no recipe's).
    value_annotations: tuple[str, ...] = ()
    # D02 §1f (spec 2026-09-22 §2): every PRODUCING call this source knows the identity
    # of — which of its arguments carries the value its result stands for. The walk that
    # answers *what is this value* finds the producing call on its own and is then stuck
    # (§0b: a `Queue` object, and nothing in the facts says what string identifies one);
    # this table is the framework half, and §1e is the line it draws — the walk answers
    # what a value is, the catalog still says what it means.
    #
    # **The same table on every catalog, and that is what it means rather than a
    # duplication** (§2): an identity is declared ONCE PER PRODUCER, not once per
    # consuming catalog, which is the whole point of hoisting it — so it is a property of
    # the source a catalog came from, not of the file. The loader builds it once and hands
    # every catalog the same list. A source that declares none contributes none, which is
    # the state of a repository's own catalog set (D02 §6) that ships no `value-models/`
    # and writes no hop declaration.
    #
    # Carried whole and unread here, like every block above: the entries are interpreted
    # by the walk (`resolve/values/`), which is where a non-integer `arg` and a roled
    # entry are passed over and where the reason for each is stated.
    value_model: list[dict[str, Any]] = field(default_factory=list)

    # The owner classes whose calls take a value WITHOUT handing it off (`value-models/`'s
    # `not_hand_offs`): the value walk's `escapes` window reads a call to one as nothing.
    # The user's ruling of 2026-11-02 on a compiler's null checks is the one entry shipped.
    # The source reads it once and hands every catalog the same tuple, as `value_model`.
    not_hand_offs: tuple[str, ...] = ()

    # What a DECLARED call does to a value handed to it, per argument, as measured
    # (`value-models/`'s `hand_off_effects`, spec 2026-11-02 rule 7, ruled by the user that
    # day): `{owner, method, descriptor, arg, binds, refuses, by}`, the owner a type symbol
    # and each argument an index. The value walk reads a hand-off one of these states as a
    # step of its path rather than `escapes`, and a reader of the part it binds applies the
    # statement. The source reads it once and hands every catalog the same tuple.
    hand_off_effects: tuple[dict[str, Any], ...] = ()

    # Which types may stand where another is declared (`type-models/*.yml`), as
    # `{subtype, supertype, by}`. The source reads it once and hands every catalog the
    # same list, exactly as `value_model` above.
    #
    # It is what lets an engine refuse a producer whose return type cannot be the type
    # its row declares at that position — the LANGUAGE separates two overloads by their
    # parameter types, and §8.1 says mirroring a language's own rule is not optional. Declared rather than
    # scanned because `type_hierarchy` only ever describes the module's own classes, and
    # these types live in the JDK and in dependency jars; `yaml_source.type_model` carries
    # the measurement.
    #
    # Carried whole and unread here. The relation is CONFORMANCE, not `extends`, so a
    # reader must not treat an entry as a direct supertype edge.
    type_model: list[dict[str, Any]] = field(default_factory=list)

    # The SERVER's own path prefix as configuration keys (`server-models/*.yml`, spec
    # 2026-10-18 §3), per framework and version range. The source reads it once and hands
    # every catalog the same list, exactly as the two models above.
    #
    # It is not a per-catalog fact and deliberately not declared as one: a context path
    # belongs to the embedded container, so it moves rows every catalog in the module
    # derived, including ones that know nothing about it.
    #
    # Carried whole and unread here. `resolve/passes/path_prefix.py` interprets it, and is also
    # where a version range is compared against the module's own and where a key whose
    # environments disagree is refused.
    server_model: list[dict[str, Any]] = field(default_factory=list)

    # What serves this catalog's inbound rows inside the module's server — one of the
    # `dispatchers` the server model names, or None where the catalog names none (ruling 3 of the
    # 2026-10-30 object-identity design). It is how a row finds its configured prefix: the
    # server model says which dispatchers each key applies to, and a catalog naming none
    # takes no configured prefix at all, because Spring Boot's keys do not configure it.
    dispatcher: str | None = None

    # How this catalog's in-process dispatch works (spec 2026-11-05 §1-§2), the `dispatch`
    # setting: `{key, match, mechanism}` (`{mechanism}` alone on a catalog of key rows whose
    # handlers are registrations), `key` `type` (the handed value's class picks the handler) or
    # `object` (receivers of the same channel object take it), `match` `first` (the first
    # matching registration in its group), `all` (every matching one) or `one` (each value
    # to one receiver, decided at run time). None for a catalog declaring no dispatch.
    # Checked by the loader; every dispatch block below needs it.
    dispatch: dict[str, str] | None = None

    # The registrations this catalog declares under `matches.dispatch_registrations` (spec
    # 2026-11-05 §2): per call, by its exact overload, which argument holds the key's class
    # literal or the equal value, the handler and any predicate, and whether the handler's
    # return is a value delivered back to its own receiver. `{owner, method, descriptor,
    # class_arg, value_arg, predicate_arg, handler_arg, returns_value}`, the owner a type
    # symbol, each position an index or None. Checked by the loader; read by
    # `resolve/passes/dispatch_registrations.py`.
    dispatch_registrations: tuple[dict[str, Any], ...] = ()

    # The sends this catalog declares under `matches.dispatch_sends` (spec 2026-11-05 §2):
    # per call, by its exact overload, which argument holds the value handed over. `{owner,
    # method, descriptor, value_arg}`, the owner a type symbol. Checked by the loader; read by
    # `resolve/passes/dispatch_hops.py`, which writes each send's hops under this catalog's
    # `protocol`.
    dispatch_sends: tuple[dict[str, Any], ...] = ()

    # The receive sites this catalog declares under `matches.dispatch_receives` (spec
    # 2026-11-05 §2), for an object key: per call, by its exact overload, the object it
    # takes from (`receiver`) and where its handler is (`enclosing`, the method making the
    # call, or `lambda_arg`, a function argument). `{owner, method, descriptor, object,
    # handler}`, the owner a type symbol; a `lambda_arg` receive also carries `handler_arg`,
    # `handler_method` and `handler_descriptor` (which argument, and the method the library calls
    # on it). Checked by the loader.
    dispatch_receives: tuple[dict[str, Any], ...] = ()

    # The calls this catalog declares under `matches.dispatch_views` (spec 2026-11-05 §3) as
    # handing back a VIEW of an object: another reference to the same object, which the object
    # walk passes through. `{owner, method, descriptor, object}`, `object` the position of the
    # object viewed (`receiver` or `argN`). Checked by the loader; read by `ObjectKeys`.
    dispatch_views: tuple[dict[str, Any], ...] = ()

    # `matches.handler_sends` (design 2026-12-21 §5c): the methods that send to a handler of
    # this catalog's rows through the handler itself, and the views that hand it on,
    # `{methods, views}`. Read by `resolve/passes/handler_sends.py`.
    handler_sends: dict[str, tuple[str, ...]] | None = None

    # The registrations made by IMPLEMENTING an interface, under
    # `matches.dispatch_implementations` (spec 2026-11-05 §4 item 5): each module class
    # implementing `owner` registers its own `method` of that descriptor (the method its
    # compiler bridge forwards to, where it wrote one), keyed by the type of that method's
    # parameter at `value_arg`. `{owner, method, descriptor, value_arg}`, the owner a type
    # symbol. Checked by the loader; read by `resolve/passes/dispatch_registrations.py`.
    dispatch_implementations: tuple[dict[str, Any], ...] = ()

    # What this catalog's rows ARE where they are not endpoints (design
    # 2026-11-06-reading-decorators §5, approved): `entry_point` sends each chain's row to
    # `roots` as a program entry point, with no wire identity, so the catalog declares no
    # `protocol` or `direction`. None for every catalog whose rows are endpoints. Checked by
    # the loader (D00 §4's `root_kind`, the one member a catalog produces); read by
    # `resolve/engines/fluent/` and `Engine.mints_endpoints`.
    root_kind: str | None = None

    # What a stated library call does with one of its arguments (`value-models/`'s
    # `returns_argument`, design 2026-11-06-reading-decorators §3d/§3e, approved):
    # `{owner, method, form, arg, by}`, the owner a type symbol, `form` one of `returns` (the
    # call returns argument `arg`), `result_returns` (calling its result returns that call's
    # argument `arg`) or `result_calls` (calling its result runs the call's argument `arg`),
    # `arg` a position. The value walk reads them (`StatedReturns.by_call`). The source
    # reads them once and hands every catalog the same tuple, as `hand_off_effects`.
    returns_arguments: tuple[dict[str, Any], ...] = ()

    @property
    def is_in_process_dispatch(self) -> bool:
        """Whether this catalog declares in-process `dispatch` (spec 2026-11-05 §1-§2): it
        describes registrations, sends and receives, never endpoint rows — a dispatch is a hop. A
        `fluent` chain catalog carrying `dispatch_registrations` is one whose chain ends are
        registrations; an `annotation_driven` catalog is one whose mapping reads each annotated
        method as a registration (`annotation_driven.registrations`). It mints no row, stamps none
        and feeds no boundary kind, so no engine runs it: it is left out of the engine loop whole
        — no endpoint validation, and no skip or run reported for it — and read by its own passes,
        `resolve/passes/dispatch_registrations.py` and `dispatch_hops.py`, after every engine.
        Decided by the setting rather than by a style of its own, so each style keeps its one
        vocabulary. A catalog of KEY rows declares `dispatch: {mechanism}` alone (no `key`): its
        rows are endpoint rows, and it runs as any catalog of its style."""
        return self.dispatch is not None and "key" in self.dispatch


class CatalogError(ValueError):
    """A catalog that cannot be trusted. An unchecked value does not stay in
    the file: it is bound straight into the derivation and published as
    `protocol` in metadata.json, where a typo is indistinguishable from an
    observation."""


class CatalogSource(Protocol):
    def load(self) -> list[Catalog]:
        """Every catalog this source holds, in a deterministic order."""
